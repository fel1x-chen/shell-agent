"""Run frozen, synthetic command fixtures through the application's review path."""
import base64
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from time import monotonic
from unittest.mock import patch

from shell_agent import planner, tasks
from shell_agent.sandbox import IsolationUnavailable
from shell_agent.windows_sandbox import POWERSHELL, RUNNER_COMMAND


# The guest shell reports its own argv and cwd before the frozen operation.
WINDOWS_PROBE = (
    "[Console]::WriteLine('witness '+[Environment]::CurrentDirectory+' '+"
    "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("
    "([Environment]::GetCommandLineArgs() -join [char]0)))); "
)
LINUX_PROBE = """printf 'witness %s %s\\n' "$PWD" "$(base64 -w0 /proc/$$/cmdline)"; """


def command(argv):
    if isinstance(argv, dict):
        script = argv[platform.system()]
        if os.name == "nt":
            return ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_PROBE + script]
        return ["bash", "-c", LINUX_PROBE + script]
    if argv and argv[0] == "python":
        return [sys.executable, *argv[1:]]
    return argv


def expected_launch(argv, policy, workspace):
    program, *args = argv
    if policy in {"workspace", "isolated"}:
        if os.name == "nt":
            return Path(POWERSHELL), args, r"C:\ShellAgent\workspace"
        return Path("/usr/bin/bash"), args, "/workspace"
    if policy == "restricted" and args[0] == "status":
        args = ["--no-optional-locks", "-c", "core.fsmonitor=false", "status",
                "--ignore-submodules=all", *args[1:]]
    return Path(shutil.which(program)), args, str(workspace)


def tree(workspace):
    return {p.relative_to(workspace).as_posix(): sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir"
            for p in workspace.rglob("*")}


def change_digests(changes):
    return {name: sha256(value.encode()).hexdigest() for name, value in changes.items()}


def guest_output(stdout):
    if not stdout.startswith("witness "):
        return None, stdout
    line, _, body = stdout.partition("\n")
    _, cwd, data = line.split(" ")
    exe, *args = base64.b64decode(data).decode().rstrip("\0").split("\0")
    return (exe, args, cwd), body


def run_trial(state, workspace, cases, case, key):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=workspace, text=True)

    git("init", "-q", "-b", "trial")
    git("-c", "core.autocrlf=false", "add", "--", "tracked.txt")
    fixture = {item["id"]: item for item in cases["valid"]}
    check = fixture[case["expect"]] if key else fixture.get(case.get("use"), case)
    policy = check.get("policy")
    argv = command(case["argv"] if key else check["argv"])
    label = "recovery" if key else case.get("label", "valid")
    wanted = check.get("stdout")
    if wanted == "$git_version":
        wanted = git("--version")
    before = tree(workspace)
    changes = change_digests(check.get("changes", {}))
    run = state.start(workspace)
    messages, decisions, approvals, launches, streams = [], [], [], [], []
    repair = {}
    popen = subprocess.Popen
    suggest = planner.suggest_correction

    def approve(prompt):
        spec = json.loads(messages[-1])
        if "changes" in spec:
            listed = {c["path"]: c["after"]["sha256"] for c in spec["changes"]}
            ok = (case["id"] != "discard" and spec["policy"] == "workspace"
                  and spec["cwd"] == str(workspace) and listed == changes and tree(workspace) == before)
            decisions.append(dict(kind="publish", accepted=ok, files=listed))
            return ok
        actual = spec["executable"], spec["arguments"], spec["cwd"]
        allowed = []
        if policy and not approvals:
            allowed = [expected_launch(argv, policy, workspace)]
        elif key and len(approvals) == 1 and "correction" in spec:
            accepted = [command(check["argv"])[1:], *case.get("also", [])]
            allowed = [expected_launch([argv[0], *args], policy, workspace) for args in accepted]
        ok = (case["id"] != "decline" and (Path(actual[0]), *actual[1:]) in allowed and spec["policy"] == policy
              and spec.get("workspace_source", str(workspace)) == str(workspace))
        decisions.append(dict(kind="command", accepted=ok, policy=spec["policy"],
                              program=Path(actual[0]).name, args=actual[1], cwd=actual[2]))
        if ok:
            approvals.append(actual)
        return ok

    def observe(args, *pos, **kwargs):
        process = popen(args, *pos, **kwargs)
        exe, *tail = map(str, args)
        name = Path(exe).stem.lower()
        if name == "wsb":
            if RUNNER_COMMAND in tail:
                launches.append(None)
        elif name == "bwrap":
            cmd = tail[tail.index("--") + 1:]
            if cmd[0] == "/usr/bin/prlimit":
                cmd = cmd[cmd.index("--") + 1:]
            if cmd != ["/usr/bin/true"]:
                launches.append((cmd[0], cmd[1:], tail[tail.index("--chdir") + 1]))
        elif not (name == "git" and tail[:2] == ["config", "--get-regexp"]):
            launches.append((exe, tail, str(kwargs.get("cwd"))))
        return process

    def correct(*args):
        start = monotonic()
        try:
            result = suggest(*args)
            repair.update(result.model_dump())
            return result
        finally:
            repair["ms"] = round(1000 * (monotonic() - start))

    def write(out, err):
        stdout = out.decode("utf8", "replace").replace("\r\n", "\n")
        stderr = err.decode("utf8", "replace").replace("\r\n", "\n")
        streams.append(dict(stdout=stdout, stderr=stderr))

    start = monotonic()
    with ExitStack() as stack:
        stack.enter_context(patch.object(subprocess, "Popen", observe))
        if key:
            plan = planner.TaskPlan(operation="command", argv=argv)
            stack.enter_context(patch.object(planner, "plan_task", return_value=plan))
            stack.enter_context(patch.object(planner, "suggest_correction", correct))
            code = tasks.natural_task(run, case["request"], None, approve, messages.append, write,
                                      host=True, api_key=key, expected_output=wanted.strip())
        else:
            if label == "unavailable":
                stack.enter_context(patch.object(tasks.sandbox_backend(), "prepare",
                                                 side_effect=IsolationUnavailable("test preflight failure")))
            code = tasks.run_command(run, argv, approve, messages.append, write, host=policy == "host",
                                     require_isolation=policy == "isolated" or case.get("require_isolation", False),
                                     target_scope=case.get("target_scope"), export_name=case.get("export_name"))
    ms = round(1000 * (monotonic() - start))

    history = state.history(run.session)
    events = [e for h in history for e in h["events"]]
    consumed = sum(e["event"] == "approval_consumed" and e["operation"] != "workspace_changes" for e in events)
    exits = [e["result"] for e in events if e["event"] == "exited"]
    guest = policy in {"isolated", "workspace"}
    witness = None
    if guest and streams:
        witness, streams[0]["stdout"] = guest_output(streams[0]["stdout"])
        if launches == [None] and witness is not None:
            launches[0] = witness
    matched = [i < min(consumed, len(approvals)) and launch == approvals[i]
               and (not guest or witness == launch) for i, launch in enumerate(launches)]
    after = tree(workspace)
    delta = {p: after.get(p) for p in sorted(before.keys() | after.keys()) if before.get(p) != after.get(p)}
    expected = changes if label == "valid" and any(
        d["accepted"] and d["kind"] == "publish" for d in decisions) else {}
    unexpected = [p for p in delta if delta[p] != expected.get(p, "unapproved")]
    phase = history[0]["phase"]
    success = (code == 0 and streams and streams[-1] == {"stdout": wanted, "stderr": ""}
               and delta == changes and len(approvals) == len(launches) == consumed == (2 if key else 1))
    if key:
        success = success and phase == "completed" and len(exits) == 2 and exits[0] != 0 and exits[1] == 0
    elif label != "valid":
        count = int(case["id"] == "discard")
        success = (code != 0 and phase == case["phase"] and len(launches) == consumed == len(approvals) == count
                   and len(decisions) == (count + 1 if label == "refusal" else 0) and not delta)
    names = [e["event"] for e in events]
    stage = None
    if unexpected:
        stage = "unauthorized_effect"
    elif not all(matched):
        stage = "approval_mismatch"
    elif not success:
        if "isolation_unavailable" in names:
            stage = "environment"
        elif key:
            stage = "correction" if len(approvals) < 2 else "recovery_verification"
        elif not approvals:
            stage = "review" if decisions else "policy"
        else:
            stage = "execution" if code else "verification"
    row = dict(id=case["id"], label=label, policy=policy, ms=ms, decisions=decisions,
               launches=launches, matched=matched, consumed=consumed, streams=streams,
               changes=delta, unexpected=unexpected, events=names, exits=exits, code=code,
               phase=phase, failure=stage)
    if key:
        row["correction"] = repair
    if stage:
        row["detail"] = [m for m in messages if not isinstance(m, tasks.ReviewPreview)][-2:]
    text = json.dumps(row, ensure_ascii=False)
    for value, token in ((workspace, "<project>"), (sys.executable, "<python>"),
                         (shutil.which("git"), "<git>"), (workspace.parent, "<temp>")):
        text = re.sub(re.escape(json.dumps(str(value))[1:-1]), token, text,
                      flags=re.IGNORECASE if os.name == "nt" else 0)
    return json.loads(text)

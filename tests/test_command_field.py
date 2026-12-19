"""Known-answer commands for the field fixtures. No provider or generated code is used."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from scripts.command_trials import command as guest_command, guest_output, tree
from shell_agent import tasks
from shell_agent.command_input import format_command, parse_command_line
from shell_agent.sandbox import IsolationUnavailable
from shell_agent.state import State


WINDOWS = os.name == "nt"
NATIVE_FLAG = "SHELL_AGENT_TEST_WINDOWS_SANDBOX" if WINDOWS else "SHELL_AGENT_TEST_SANDBOX"


def shell(windows, linux):
    if WINDOWS:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", windows]
    return ["bash", "-c", linux]


def digest(data):
    return sha256(data).hexdigest()


PREFIX = ("Get-Content feedback.txt | Where-Object { $_ -cmatch '^NO:' }", "cat feedback.txt | grep '^NO:'")
JOINED = "t\r\nz\r\n".encode("utf-16") if WINDOWS else b"t\nz\n"
# Each delta describes the entire expected change. None means a removed path.
WRITES = (
    ("mkdir", "New-Item -ItemType Directory -Path 'releases/July build/docs' -Force | Out-Null",
     "mkdir -p 'releases/July build/docs'", {"releases/July build": "dir", "releases/July build/docs": "dir"}),
    ("join", "Get-Content -LiteralPath 'first file.txt','second file.txt' > combined.txt",
     "cat 'first file.txt' 'second file.txt' > combined.txt", {"combined.txt": digest(JOINED)}),
    ("replace", "Copy-Item -LiteralPath settings.new -Destination settings.old -Force",
     "cp settings.new settings.old", {"settings.old": digest(b"new\n")}),
    ("rename", "Rename-Item -LiteralPath 'first file.txt' -NewName 'ready now.txt'",
     "mv 'first file.txt' 'ready now.txt'", {"first file.txt": None, "ready now.txt": digest(b"t\n")}),
)


class CommandFieldTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project = root / "field project"
        self.project.mkdir()
        self.state = State(root / "state")
        self.addCleanup(self.state.db.close)
        data = json.loads(Path(__file__).with_name("command_field.json").read_text(encoding="utf-8"))
        for name, content in data["files"].items():
            path = self.project / name
            if name.endswith("/"):
                path.mkdir(parents=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode())

    def check_changes(self, before, changes):
        after = tree(self.project)
        delta = {p: after.get(p) for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
        self.assertEqual(delta, changes)

    def check_local(self, argv, expected, *, policy, changes=None, accept=True):
        before = tree(self.project)
        run = self.state.start(self.project)
        reviews, messages, launches = [], [], []
        write = Mock()
        popen = subprocess.Popen

        def approve(prompt):
            self.assertFalse(reviews)
            spec = json.loads(messages[-1])
            self.assertEqual(spec["policy"], policy)
            self.assertEqual(spec["cwd"], str(self.project))
            self.assertEqual(Path(spec["executable"]), Path(shutil.which(argv[0])))
            self.assertEqual(spec["mode"], "shell" if argv[0] in ("powershell", "bash") else "direct")
            if policy == "host":
                self.assertEqual(spec["arguments"], argv[1:])
            reviews.append(spec)
            return accept

        def observe(args, *pos, **options):
            exe, *tail = map(str, args)
            self.assertTrue(accept and reviews)
            self.assertEqual(options["cwd"], self.project)
            self.assertEqual(exe, reviews[0]["executable"])
            if policy != "restricted" or tail[:2] != ["config", "--get-regexp"]:
                self.assertFalse(launches)
                self.assertEqual(tail, reviews[0]["arguments"])
                self.assertEqual(self.state.history(run.session)[-1]["events"][-1]["event"], "approval_consumed")
                launches.append(tail)
            return popen(args, *pos, **options)

        edited = parse_command_line(format_command(argv))
        self.assertEqual(edited, argv)
        with patch.object(subprocess, "Popen", observe), \
             patch.object(tasks, "prepare_isolation", side_effect=AssertionError("Unexpected sandbox route")):
            code = tasks.run_command(run, edited, approve, messages.append, write, host=policy == "host")
        self.assertEqual(code, 0 if accept else 1, messages)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(len(launches), int(accept))
        record = self.state.history(run.session)[-1]
        self.assertEqual(record["phase"], "completed" if accept else "declined")
        self.assertEqual(sum(e["event"] == "approval_consumed" for e in record["events"]), int(accept))
        self.check_changes(before, changes or {})
        if accept:
            write.assert_called_once()
            out, err = write.call_args.args
            self.assertEqual(err, b"")
            self.assertEqual(out.decode().replace("\r\n", "\n"), expected)
        else:
            write.assert_not_called()

    def test_restricted_git_history_index_and_worktree(self):
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH") if k in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "--literal-pathspecs", *args], cwd=self.project, env=env, text=True,
            )

        git("init", "-q", "-b", "field")
        revisions = []
        for name, title in (("entry.txt", "Initial"), ("monthly summary.md", "Draft"),
                            ("monthly summary.md", "Final"), ("v[8].md", "Literal"), ("v8.md", "Plain")):
            (self.project / name).write_bytes((title + "\n").encode())
            git("add", "--", name)
            git("commit", "-q", "-m", title)
            revisions.insert(0, (git("rev-parse", "HEAD").strip()[:7], title))

        git("add", "--", "settings.old")
        (self.project / "entry.txt").write_bytes(b"working copy\n")
        entries = [f"{oid} {title}" for oid, title in revisions]
        cases = [
            (["--version"], git("--version")),
            (["branch", "--show-current"], "field\n"),
            (["ls-files"], "entry.txt\nmonthly summary.md\nsettings.old\nv8.md\nv[8].md\n"),
            (["ls-files", "--modified"], "entry.txt\n"),
            (["ls-files", "--others", "--exclude-standard", "--", "read me (2).md"], "read me (2).md\n"),
            (["rev-parse", "--short", "HEAD"], revisions[0][0] + "\n"),
            (["rev-parse", "--abbrev-ref", "HEAD"], "field\n"),
            (["status", "--porcelain", "--untracked-files=no"], " M entry.txt\nA  settings.old\n"),
            (["diff", "--name-only"], "entry.txt\n"),
            (["diff", "--cached", "--name-only"], "settings.old\n"),
            (["diff", "--staged", "--name-status"], "A\tsettings.old\n"),
            (["show", "-s", "--format=%s", "HEAD"], "Plain\n"),
            (["log", "-4", "--oneline"], "\n".join(entries[:4]) + "\n"),
            (["log", "-n", "2", "--pretty=format:%h %s"], "\n".join(entries[:2])),
            (["log", "-1", "--format=%ae"], "fixture@example.invalid\n"),
            (["log", "-1", "--format=%s", "--", "monthly summary.md"], "Final\n"),
            (["log", "-2", "--format=%s", "--", "monthly summary.md"], "Final\nDraft\n"),
            (["--literal-pathspecs", "log", "-1", "--format=%s", "--", "v[8].md"], "Literal\n"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.check_local(["git", *args], expected, policy="restricted")

    def test_python_literal_arguments_and_unicode_filename(self):
        (self.project / "cli.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
        for args in (["", "$HOME", "blue sky"], ["雪", 'a"b', "x|y", "C:\\a b\\", ""]):
            with self.subTest(args=args):
                self.check_local([sys.executable, "cli.py", *args], json.dumps(args) + "\n", policy="host")
        self.check_local([sys.executable, "-m", "json.tool", "项目 42 复盘.json"],
                         '{\n    "ok": true\n}\n', policy="host")

    def test_host_identity_and_version(self):
        if WINDOWS:
            account = os.getlogin()
            version = ".".join(map(str, sys.getwindowsversion()[:3]))
        else:
            import pwd
            account = pwd.getpwuid(os.geteuid()).pw_name
            version = os.uname().release
        self.check_local(shell("[Environment]::UserName", "id -un"), account + "\n", policy="host")
        self.check_local(shell("[Environment]::OSVersion.Version.ToString(3)", "uname -r"),
                         version + "\n", policy="host")

    def test_host_shell_reads(self):
        for name, size in (("small", 511), ("limit", 512), (".hidden", 513), ("logs/large", 1024)):
            (self.project / name).write_bytes(b"x" * size)
        if WINDOWS:
            import ctypes
            import stat
            self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(
                str(self.project / ".hidden"), stat.FILE_ATTRIBUTE_HIDDEN))
        (self.project / "raw1.bin").write_bytes(b"wrong")
        (self.project / "logs/set 2/deeper").mkdir()
        (self.project / "logs/set 2/deeper/trap.log").touch()
        (self.project / "logs/set 2/not.log.txt").touch()
        with (self.project / "feedback.txt").open("ab") as feedback:
            feedback.write(b"ONE\none more\n")
        cases = (
            ("bracket-path", "Get-Content -LiteralPath 'v[8].md' -Tail 1", "tail -n 1 'v[8].md'", "entry\n"),
            ("segment", "Get-Content -LiteralPath 'err 03.txt' | Select-Object -Skip 1 -First 3",
             "sed -n '2,4p' 'err 03.txt'", "line 2\nline 3\nline 4\n"),
            ("starts", *PREFIX, "NO:zero\nNO: one\n"),
            ("ends", "(Get-Content feedback.txt | Where-Object { $_ -cmatch 'one$' } | Measure-Object).Count",
             "cat feedback.txt | grep -c 'one$'", "1\n"),
            ("numbers", "Get-Content weights.txt | Sort-Object { [int]$_ } -Descending | Select-Object -First 3",
             "sort -nr weights.txt | head -n 3", "12\n12\n9\n"),
            ("nesting", "Get-ChildItem -LiteralPath 'logs/set 2' -File -Filter '*.log' -Name | Sort-Object",
             r"find 'logs/set 2' -maxdepth 1 -type f -name '*.log' -printf '%f\n' | sort", "a.log\nb.log\n"),
            ("exclude", "Get-ChildItem -LiteralPath logs -File -Filter '*.log' -Name | Where-Object { $_ -ne 'debug.log' }",
             r"find logs -maxdepth 1 -type f -name '*.log' ! -name debug.log -printf '%f\n'", "new.log\n"),
            ("threshold", "Get-ChildItem -File -Force | Where-Object { $_.Length -ge 512 } | Sort-Object Name | ForEach-Object Name",
             r"find . -maxdepth 1 -type f -size +511c -printf '%f\n' | sort", ".hidden\nlimit\n"),
            ("digest", "(Get-FileHash -LiteralPath 'raw[1].bin' -Algorithm SHA256).Hash.ToLowerInvariant()",
             "sha256sum 'raw[1].bin' | cut -d ' ' -f 1", digest(b"abc") + "\n"),
        )
        for name, windows, linux, expected in cases:
            with self.subTest(name=name):
                self.check_local(shell(windows, linux), expected, policy="host")

    def test_host_file_changes(self):
        for name, windows, linux, delta in WRITES:
            with self.subTest(name=name):
                self.check_local(shell(windows, linux), "", policy="host", changes=delta)

    def test_refusals_and_unavailable_isolation_after_explicit_host_access(self):
        argv = shell("Copy-Item settings.new settings.old", "cp settings.new settings.old")
        self.check_local(argv, "", policy="host", accept=False)
        self.check_local(["git", "--version"], "", policy="restricted", accept=False)
        self.check_local(argv, "", policy="host", changes={"settings.old": digest(b"new\n")})
        (self.project / "settings.old").write_bytes(b"restored\n")
        before = tree(self.project)
        for isolated in (False, True):
            with self.subTest(isolated=isolated), \
                 patch.object(tasks.sandbox_backend(), "prepare", side_effect=IsolationUnavailable("fixture")), \
                 patch.object(subprocess, "Popen") as launch:
                confirm = Mock()
                run = self.state.start(self.project)
                code = tasks.run_command(run, argv, confirm, Mock(), Mock(), require_isolation=isolated)
                self.assertEqual(code, 2)
                confirm.assert_not_called()
                launch.assert_not_called()
                self.assertEqual(self.state.history(run.session)[-1]["phase"], "unsupported")
                self.check_changes(before, {})

    @unittest.skipUnless(os.getenv(NATIVE_FLAG) == "1", "Requires opt-in native isolation.")
    def test_native_workspace_and_export(self):
        read = ("starts", *PREFIX, {})
        export = ("export", r"Set-Content -LiteralPath 'C:\ShellAgent\result\export\verdict.md' "
                  "-Value PASS -Encoding ASCII -NoNewline", "printf PASS > /result/verdict.md",
                  {"verdict.md": digest(b"PASS")})
        for name, windows, linux, delta in (read, *WRITES, export):
            with self.subTest(name=name):
                argv = guest_command({"Windows": windows, "Linux": linux})
                before = tree(self.project)
                run = self.state.start(self.project)
                messages, reviews = [], []
                write = Mock()
                publishing = name == "export"
                removals = {p: None for p in delta if delta[p] is None}

                def approve(prompt):
                    spec = json.loads(messages[-1])
                    self.check_changes(before, {})
                    if not reviews:
                        self.assertEqual(spec["policy"], "isolated" if publishing else "workspace")
                        self.assertEqual(spec["mode"], "shell")
                        self.assertEqual(spec["workspace_source"], str(self.project))
                        self.assertEqual(spec["cwd"], tasks.sandbox_backend().guest_workspace)
                        self.assertEqual(spec["arguments"], argv[1:])
                        if publishing:
                            self.assertEqual(spec["destination"], str(self.project / "verdict.md"))
                            self.assertEqual(spec["guest_output"], str(tasks.sandbox_backend().guest_export / "verdict.md"))
                    elif publishing:
                        self.assertEqual(spec["destination"], str(self.project / "verdict.md"))
                        self.assertEqual(spec["sha256"], delta["verdict.md"])
                    else:
                        self.assertEqual(spec["policy"], "workspace")
                        self.assertEqual(spec["cwd"], str(self.project))
                        listed = {item["path"]: item["after"].get("sha256", "dir") if "after" in item else None
                                  for item in spec["changes"]}
                        self.assertEqual(listed, delta if len(reviews) == 1 else removals)
                    reviews.append(spec)
                    return True

                code = tasks.run_command(run, argv, approve, messages.append, write,
                                         export_name="verdict.md" if publishing else None)
                self.assertEqual(code, 0, messages)
                self.assertEqual(len(reviews), 1 + bool(delta) + bool(removals))
                events = self.state.history(run.session)[-1]["events"]
                self.assertEqual(sum(e["event"] == "approval_consumed" and e["operation"] == "command"
                                     for e in events), 1)
                write.assert_called_once()
                out, err = write.call_args.args
                self.assertEqual(err, b"")
                launch, body = guest_output(out.decode().replace("\r\n", "\n"))
                self.assertEqual(launch, tuple(reviews[0][k] for k in ("executable", "arguments", "cwd")))
                self.assertEqual(body, "NO:zero\nNO: one\n" if name == "starts" else "")
                self.check_changes(before, delta)

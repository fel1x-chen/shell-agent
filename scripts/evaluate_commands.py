"""Emit one environment record and one JSON line per frozen command trial."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from openai import OpenAIError

from shell_agent import chat, tasks
from shell_agent.state import State


CASES = Path(__file__).resolve().parents[1] / "tests" / "command_release.json"
SOURCE = "1de439d123d58428f58e7956f48e51083b157fd4e5cfd213aff5e461a8a8891c"
FIXTURE = "d310162977fc194c5e6eb1578b5195e49b2e17bf5de9f61dd523defa35f6255d"


def emit(**data):
    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")), flush=True)


def source_digest():
    digest = sha256()
    for path in sorted(Path(chat.__file__).parent.iterdir(), key=lambda p: p.name):
        if path.suffix in (".py", ".json", ".ps1"):
            digest.update((path.name + "\0" + path.read_text(encoding="utf8")).encode())
    return digest.hexdigest()


def check_inputs():
    raw = CASES.read_text(encoding="utf8")
    if source_digest() != SOURCE or sha256(raw.encode()).hexdigest() != FIXTURE:
        raise SystemExit("Candidate source or frozen fixtures changed.")
    return json.loads(raw)


def populate(root, cases):
    workspace = root / "project"
    workspace.mkdir()
    for name, contents in cases["files"].items():
        path = workspace / name
        if name.endswith("/"):
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents.encode())
    return workspace


def preview(client, state, workspace, case, language, *, model=None):
    # Capture before Chat validates scope and optionally requests a correction.
    attempts = []
    original = chat.reply

    def record(*args, **kwargs):
        start = monotonic()
        attempt = {}
        attempts.append(attempt)
        try:
            answer = original(*args, **kwargs)
            attempt.update(answer.model_dump(exclude={"title", "task_request"}))
            return answer
        except (ValueError, OpenAIError) as exc:
            attempt["error"] = type(exc).__name__
            raise
        finally:
            attempt["ms"] = round(1000 * (monotonic() - start))

    result = dict(id=case["id"], language=language, permission=case["permission"], attempts=attempts)
    session = state.manage("new")
    with patch.object(chat, "reply", record):
        try:
            answer, notes = chat.ask(state, session, client, case[language], workspace=workspace, model=model,
                                     host=case["permission"] == "host",
                                     require_isolation=case["permission"] == "isolated")
            result["sources"] = [r["title"] for r in notes]
            result["offered"] = answer.command is not None
            if not attempts or not result["offered"]:
                result["message"] = answer.explanation
            elif answer.target_scope != attempts[-1]["target_scope"]:
                result["effective_scope"] = answer.target_scope
        except (ValueError, OpenAIError) as exc:
            result["error"] = type(exc).__name__
    return result


def review_cases(path, cases):
    """Check whether the final preview can reach review. Always decline it."""
    header, *rows = map(json.loads, path.read_text(encoding="utf8").splitlines())
    if (header["source"], header["fixture"], header["platform"]) != (SOURCE, FIXTURE, platform.platform()):
        raise SystemExit("Replay the original candidate and platform.")
    for row in rows:
        record = dict(id=row["id"], language=row["language"])
        if not row.get("offered"):
            emit(**record, phase="no_preview")
            continue
        proposal = row["attempts"][-1]
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            state = State(root / "state")
            with closing(state.db), patch.object(tasks, "execute", side_effect=AssertionError("No execution")):
                run = state.start(populate(root, cases), kind="command")
                output = []
                tasks.run_command(run, proposal["command"], lambda _: False, output.append, None,
                                  host=row["permission"] == "host", require_isolation=row["permission"] == "isolated",
                                  target_scope=proposal["target_scope"], export_name=proposal["sandbox_output"])
                result = state.history(run.session)[0]
                spec = next((json.loads(m) for m in output if isinstance(m, tasks.ReviewPreview)), {})
                event = result["events"][0]
                emit(**record, phase=result["phase"], policy=spec.get("policy"),
                     reason=json.loads(event["details"] or "{}").get("reason", event["event"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["generation", "fixed", "recovery", "review"])
    parser.add_argument("--previews", type=Path)
    parser.add_argument("--key-stdin", action="store_true")
    args = parser.parse_args()
    cases = check_inputs()
    live = args.stage in {"generation", "recovery"}
    if live:
        key = sys.stdin.readline().strip() if args.key_stdin else os.environ["DEEPSEEK_API_KEY"]
        if not key:
            raise SystemExit("A provider key is required for live trials.")
    emit(stage=args.stage, revision=cases["candidate"], source=SOURCE, fixture=FIXTURE,
         started=datetime.now(timezone.utc).isoformat(), platform=platform.platform(),
         python=platform.python_version(), openai=version("openai"), pydantic=version("pydantic"),
         git=subprocess.check_output(["git", "--version"], text=True).strip(),
         model=chat.DEEPSEEK_MODEL if live else None,
         retrieval="keyword, top 2, fresh session" if args.stage == "generation" else "off")
    if args.stage == "review":
        if not args.previews:
            parser.error("review requires --previews")
        review_cases(args.previews, cases)
    elif args.stage == "generation":
        with chat.chat_client(key) as client:
            for case in cases["generation"]:
                for language in ("en", "zh"):
                    with TemporaryDirectory() as tmp:
                        root = Path(tmp).resolve()
                        state = State(root / "state")
                        with closing(state.db):
                            emit(**preview(client, state, populate(root, cases), case, language))
    else:
        from command_trials import run_trial
        selected = cases["valid"] + cases["controls"] if not live else cases["recovery"]
        for case in selected:
            with TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                state = State(root / "state")
                with closing(state.db):
                    emit(**run_trial(state, populate(root, cases), cases, case, key if live else None))


if __name__ == "__main__":
    main()

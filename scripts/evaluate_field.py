"""Collect fresh preview evidence or decline every recorded launch at review."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evaluate_commands import CASES, FIXTURE, SOURCE, populate, preview, source_digest
from shell_agent import chat, tasks
from shell_agent.providers import select_model
from shell_agent.state import State

REVISIONS = {
    "ba33fdef581e91df49c41f22b80803b6bae71b6b2bd0ef72ef902c76de1f572b": "9773cab49cfbd42474d3c5541ce2507254d1f8c7",
    "dee96976476f1d19fa08ca813e103a1640ad02280f7e2b1a5a9b0e96763648d8": "e316d1e970a004151aa2c6ceedef9b451b0d18f5",
    "32fbd0e63f2c1ec4809a7ae4ac26fb9c94171101bbd52c5b7d6cd6851b4a5b12": "719b5425ea686955f720d65f78b7e3a03120eeda",
    "f34c19431209748cbcae9303f7a78f1a4edad0ad8293b57af83669d2b667be37": "360d2878430161a6d1b0ae37aabe43cd408d9f9d",
    "b32dd984ceb2825f50621e94a7ba43546394214be4a1022ef92b324b1cc5fe03": "e77d4e0c899e33dd44148c284de47aa94db47e9e",
}
FIELD = "55c5d16168273000bc6d9ecbd42a905bbb95cf592f6bbe668908587ada37a90d"


def emit(**row):
    print(json.dumps(row, separators=(",", ":")), flush=True)


def decline(state, workspace, row):
    if not row.get("offered"):
        return dict(phase="no_preview")
    proposal = row["attempts"][-1]
    run = state.start(workspace, kind="command")
    previews = []
    host_selected = False

    def decide(prompt, *, host_request=False):
        nonlocal host_selected
        if host_request:
            host_selected = True
        return host_request  # Select host review if offered. Never approve a launch.

    def record(message):
        if isinstance(message, tasks.ReviewPreview):
            previews.append(json.loads(message))

    with patch.object(tasks, "execute", side_effect=AssertionError("Unexpected launch")):
        tasks.run_command(run, proposal["command"], decide, record, None,
                          host=row["permission"] == "host", require_isolation=row["permission"] == "isolated",
                          target_scope=row.get("effective_scope", proposal["target_scope"]),
                          export_name=proposal["sandbox_output"], offer_host=True)
    result = state.history(run.session)[0]
    event = result["events"][-1]
    if any(e["event"] == "launch_requested" for e in result["events"]):
        raise AssertionError("A review requested execution.")
    return dict(phase=result["phase"], policy=previews[-1]["policy"] if previews else None,
                host_selected=host_selected, reason=json.loads(event["details"] or "{}").get("reason", event["event"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, help="Replay a generation JSONL file with no launch approval")
    parser.add_argument("--baseline", action="store_true", help="Replay the earlier frozen release previews")
    parser.add_argument("--key-stdin", action="store_true")
    parser.add_argument("--provider", choices=("deepseek", "openai"), default="deepseek")
    parser.add_argument("--model")
    args = parser.parse_args()
    if args.baseline and not args.review:
        parser.error("--baseline requires --review")
    path = CASES if args.baseline else CASES.with_name("command_field.json")
    raw = path.read_text(encoding="utf8")
    fixture = FIXTURE if args.baseline else FIELD
    package = source_digest()
    if package not in REVISIONS or sha256(raw.encode()).hexdigest() != fixture:
        raise SystemExit("Select a recorded revision and its unmodified fixtures.")
    cases = json.loads(raw)
    header = dict(revision=REVISIONS[package], source=package, fixture=fixture, platform=platform.platform(),
                  started=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
                  openai=version("openai"), pydantic=version("pydantic"))
    inputs = [(case, lang) for case in cases["generation"] for lang in ("en", "zh")]
    if args.review:
        data = args.review.read_text(encoding="utf-8-sig")
        env, *rows = map(json.loads, data.splitlines())
        if (env["stage"] != "generation" or env["fixture"] != fixture or env["platform"] != header["platform"]
                or env["source"] != (SOURCE if args.baseline else package) or
                [(r["id"], r["language"], r["permission"]) for r in rows] !=
                [(case["id"], lang, case["permission"]) for case, lang in inputs]):
            raise SystemExit("Mismatched platform, previews or inputs.")
        emit(stage="review", **header, previews=sha256(data.encode()).hexdigest())
        for row in rows:
            with TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                state = State(root / "state")
                with closing(state.db):
                    emit(id=row["id"], language=row["language"], **decline(state, populate(root, cases), row))
        return
    model = select_model(args.model, args.provider)
    key = sys.stdin.readline().strip() if args.key_stdin else None
    with chat.chat_client(key, model) as client:
        emit(stage="generation", **header, provider=model.provider, model=model.name,
             retrieval="keyword, top 2, fresh session")
        for case, language in inputs:
            with TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                state = State(root / "state")
                with closing(state.db):
                    emit(**preview(client, state, populate(root, cases), case, language, model=model))


if __name__ == "__main__":
    main()

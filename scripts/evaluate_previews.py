"""Record the first live Chat proposal for manual review. Never execute it."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openai import OpenAIError

from shell_agent import chat
from shell_agent.state import State


CASES = Path(__file__).resolve().parents[1] / "tests" / "command_previews.json"


def capture(client, question):
    with TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "workspace"
        workspace.mkdir()
        for name in ("项目 notes.txt", "server log.txt", "server.log", "args.py"):
            (workspace / name).touch()
        state = State(Path(tmp) / "state")
        first = {}
        original = chat.reply

        def record(*args, **kwargs):
            result = original(*args, **kwargs)
            if not first:
                first.update(result.model_dump(include={"command", "explanation", "sandbox_output", "target_scope"}))
            return result

        try:
            session = state.manage("new")
            with patch.object(chat, "reply", side_effect=record) as calls:
                final, _ = chat.ask(state, session, client, question, workspace=workspace)
                if calls.call_count > 1:
                    first["after_correction"] = final.model_dump(exclude={"title"})
        except (ValueError, OpenAIError) as error:
            first["error"] = type(error).__name__
        finally:
            state.db.close()
        first["calls"] = calls.call_count
        return first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--cases", type=Path, default=CASES)
    args = parser.parse_args()
    data = args.cases.read_text(encoding="utf8").encode("utf8")
    context = dict(revision=args.revision, platform=platform.platform(), model=chat.DEEPSEEK_MODEL,
                   fixture=sha256(data).hexdigest(), rag=True)
    with chat.chat_client(os.environ["DEEPSEEK_API_KEY"]) as client, args.output.open("x", encoding="utf8") as out:
        for case in json.loads(data):
            for language in ("en", "zh"):
                row = dict(context, case=case["id"], language=language, **capture(client, case[language]))
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)


if __name__ == "__main__":
    main()

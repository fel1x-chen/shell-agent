import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from deepseek_fixture import deepseek_http_fixture
from shell_agent.execution import ProcessResult
from shell_agent.sandbox import IsolationUnavailable, LinuxSandbox
from shell_agent.state import State
from shell_agent.tasks import run_command, sandbox_backend


class SandboxPublicationTests(unittest.TestCase):
    def test_chat_preview_keeps_publication_destination_until_review(self):
        from shell_agent.chat import chat

        with TemporaryDirectory() as folder:
            state = State(Path(folder))
            destination = sandbox_backend().guest_export / "hello.txt"
            command = (["powershell", "-NoProfile", "-Command", f"Set-Content '{destination}' hi"]
                       if os.name == "nt" else ["bash", "-c", f"echo hi > {destination}"])
            response = json.dumps({"command": command, "sandbox_output": "hello.txt", "explanation": "Write text."})
            with patch("shell_agent.chat.chat_client") as client, patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture"}), \
                    patch("builtins.input", side_effect=["Show a command to create hello.txt", "/run", "/exit"]), \
                    patch("builtins.print"), patch("shell_agent.chat.run_command") as review:
                create = client.return_value.__enter__.return_value.chat.completions.create
                create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=response))])
                self.assertEqual(chat(state), 0)
                self.assertEqual(review.call_count, 1)
                self.assertEqual(review.call_args.args[1], command)
                self.assertEqual(review.call_args.kwargs["export_name"], "hello.txt")
            state.db.close()

    def test_publication_failures_preserve_workspace(self):
        for reason in ("declined", "cancelled", "already exists", "racing writer", "workspace changed", "command failed"):
            with self.subTest(reason=reason), TemporaryDirectory() as folder:
                root = Path(folder)
                project = root / "workspace"
                project.mkdir()
                output = project / "result.txt"
                info = project.stat()
                backend = sandbox_backend()(project, (info.st_dev, info.st_ino), Path("unused"))
                state = State(root / "state")
                try:
                    prompts = []
                    if reason == "already exists":
                        output.write_bytes(b"original")

                    def confirm(prompt):
                        prompts.append(prompt)
                        if prompt.startswith("Publish"):
                            if reason == "workspace changed":
                                project.rename(root / "original")
                                project.mkdir()
                            if reason == "racing writer":
                                output.write_bytes(b"original")
                            return reason != "declined"
                        return True

                    result = ProcessResult(int(reason == "command failed"), b"", b"", 0.1, False, b"result")
                    command = ["powershell"] if os.name == "nt" else ["true"]
                    with patch("shell_agent.tasks.execute", return_value=(result, "exited")) as launch:
                        status = run_command(state.start(project), command, confirm, lambda _: None, lambda *_: None,
                                             sandbox=backend, export_name="result.txt",
                                             cancelled=lambda: reason == "cancelled")
                    self.assertNotEqual(status, 0)
                    self.assertEqual(launch.call_count, int(reason != "already exists"))
                    self.assertEqual(len(prompts), {
                        "declined": 2, "racing writer": 2, "workspace changed": 2,
                        "already exists": 0, "command failed": 1, "cancelled": 1,
                    }[reason])
                    if reason in {"already exists", "racing writer"}:
                        self.assertEqual(output.read_bytes(), b"original")
                    else:
                        self.assertFalse(output.exists())
                    self.assertFalse(list(root.rglob(".shell-agent-*")))
                finally:
                    state.db.close()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Requires Bubblewrap on Linux.")
    def test_linux_isolated_staging_and_task_review(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "workspace"
            project.mkdir()
            try:
                sandbox = LinuxSandbox.prepare(project)
            except IsolationUnavailable as error:
                if os.getenv("SHELL_AGENT_TEST_SANDBOX") == "1":
                    raise
                self.skipTest(str(error))
            state = State(root / "state")
            try:
                cases = (
                    ("true", None),
                    (": > /result/result.txt", b""),
                    ("printf test > /result/result.txt; exit 4", None),
                    ("head -c 262145 /dev/zero > /result/result.txt", None),
                )
                for script, expected in cases:
                    with self.subTest(script=script):
                        status = run_command(state.start(project), ["bash", "-c", script],
                                             lambda _: True, lambda _: None, lambda *_: None,
                                             sandbox=sandbox, export_name="result.txt")
                        target = project / "result.txt"
                        if expected is None:
                            self.assertNotEqual(status, 0)
                            self.assertFalse(target.exists())
                        else:
                            self.assertEqual(status, 0)
                            self.assertEqual(target.read_bytes(), expected)
                            target.unlink()
            finally:
                state.db.close()
            (project / "source.txt").write_bytes(b"first\nsecond\n")
            plan = {"operation": "command", "argv": ["bash", "-c", "tail -1 source.txt > /result/last.txt"],
                    "sandbox_output": "last.txt", "output_files": [{"path": "last.txt", "contains": "second"}]}
            with deepseek_http_fixture(lambda _: plan) as (provider, requests):
                result = subprocess.run(
                    [sys.executable, "-m", "shell_agent", "task", "--require-isolation",
                     "Save the last line of source.txt to last.txt containing second."],
                    input="y\ny\n", cwd=project, text=True, capture_output=True, timeout=30,
                    env={**os.environ, **provider, "XDG_STATE_HOME": str(root / "cli-state")},
                )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Publish sandbox output?", result.stdout)
            self.assertIn("/result/NAME", requests[0]["messages"][0]["content"])
            self.assertEqual((project / "source.txt").read_bytes(), b"first\nsecond\n")
            self.assertEqual((project / "last.txt").read_bytes(), b"second\n")
            self.assertEqual(sorted(p.name for p in project.iterdir()), ["last.txt", "source.txt"])

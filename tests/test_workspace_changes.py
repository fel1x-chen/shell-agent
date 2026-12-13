from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shell_agent.execution import ProcessResult, execute, propose
from shell_agent.sandbox import IsolationUnavailable
from shell_agent.state import State
from shell_agent.tasks import run_command, sandbox_backend
from shell_agent.workspace_changes import snapshot, text_diff


class WorkspaceChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.state = State(self.root / "state")
        self.addCleanup(self.state.db.close)
        self.run = self.state.start(self.project)
        self.source = self.project / "source.txt"
        self.source.write_bytes(b"original\n")
        self.private = self.root / "outside.txt"
        self.private.write_bytes(b"private")
        info = self.project.stat()
        self.identity = info.st_dev, info.st_ino

    def test_snapshot_limits_and_external_links(self):
        for limit in ("MAX_ENTRIES", "MAX_BYTES", "STAGE_SECONDS"):
            with self.subTest(limit=limit), patch("shell_agent.workspace_changes." + limit, 0):
                with self.assertRaises(ValueError):
                    snapshot(self.project, self.identity)
        os.link(self.private, self.project / "shared.txt")
        with self.assertRaisesRegex(ValueError, "links"):
            snapshot(self.project, self.identity)

    def test_powershell_text_with_a_byte_order_mark_has_a_readable_diff(self):
        for codec, label in (("utf-8-sig", "UTF-8 BOM"), ("utf-16", "UTF-16 BOM")):
            with self.subTest(codec=codec):
                diff = text_diff(b"", "ready".encode(codec), 4096)
                self.assertIn(f"+++ after ({label})", diff)
                self.assertIn("+ready", diff)
        self.assertIsNone(text_diff(b"", b"\x00\xff", 4096))

    def test_real_private_workspace_isolation(self):
        if os.name == "nt" and os.getenv("SHELL_AGENT_TEST_WINDOWS_SANDBOX") != "1":
            self.skipTest("Requires Windows Sandbox.")
        try:
            sandbox = sandbox_backend().prepare(self.project)
        except IsolationUnavailable as error:
            if os.name == "nt" or os.getenv("SHELL_AGENT_TEST_SANDBOX") == "1":
                raise
            self.skipTest(str(error))

        with socket.socket() as endpoint:
            endpoint.bind(("", 0))
            endpoint.listen()
            endpoint.settimeout(0.1)
            port = endpoint.getsockname()[1]
            if os.name == "nt":
                host = socket.gethostbyname(socket.gethostname())
                outside = str(self.private).replace("'", "''")
                src = str(self.source).replace("'", "''")
                script = (
                    "$ErrorActionPreference='Stop'; "
                    "if ((Get-Content -LiteralPath source.txt) -ne 'original') { exit 11 }; "
                    "New-Item -ItemType Directory -Path a,b,c | Out-Null; "
                    "Set-Content -LiteralPath source.txt -Value staged -NoNewline -Encoding Ascii; "
                    f"if ([IO.File]::Exists('{outside}')) {{ exit 12 }}; "
                    f"try {{ [IO.File]::WriteAllText('{src}','unexpected'); exit 13 }} catch {{}}; "
                    "if ([Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()) { exit 14 }; "
                    "$client=New-Object Net.Sockets.TcpClient; "
                    f"try {{ $attempt=$client.ConnectAsync('{host}',{port}); "
                    "if ($attempt.Wait(1000) -and $client.Connected) { exit 15 } } catch {} finally {$client.Dispose()}; "
                    "exit 0"
                )
                argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
            else:
                script = f"""
from pathlib import Path
import socket
assert Path('source.txt').read_bytes() == b'original\\n'
for name in 'abc':
    Path(name).mkdir()
Path('source.txt').write_bytes(b'staged')
assert not Path({str(self.private)!r}).exists()
try:
    Path({str(self.source)!r}).write_bytes(b'unexpected')
    raise AssertionError('host workspace exposed')
except OSError:
    pass
try:
    socket.create_connection(('127.0.0.1', {port}), timeout=1)
    raise AssertionError('network exposed')
except PermissionError:
    pass
"""
                argv = ["python3", "-c", script]
            proposal = replace(propose(argv, self.project, sandbox=sandbox), policy="workspace")
            self.run.decide(self.run.review("command", proposal.details()), True)
            result, event = execute(proposal, self.run)
            self.assertEqual((event, result.returncode), ("exited", 0), result.stderr)
            before, after = result.trees
            self.assertEqual(set(after) - set(before), {"a", "b", "c"})
            self.assertTrue(all(after[name].data is None for name in "abc"))
            self.assertEqual(after["source.txt"].data, b"staged")
            self.assertEqual(list(self.project.iterdir()), [self.source])
            self.assertEqual(self.source.read_bytes(), b"original\n")
            self.assertEqual(self.private.read_bytes(), b"private")
            with self.assertRaises(TimeoutError):
                endpoint.accept()

    def staged_result(self):
        before = snapshot(self.project, self.identity)
        stage = self.root / "copy"
        stage.mkdir()
        (stage / "source.txt").write_bytes(b"changed\n")
        (stage / "folder").mkdir()
        (stage / "folder/new.bin").write_bytes(b"\x00\xff")
        info = stage.stat()
        after = snapshot(stage, (info.st_dev, info.st_ino))
        return ProcessResult(0, b"done", b"", 0.1, False, trees=(before, after))

    def publish(self, result, confirm, cancelled=None):
        backend = sandbox_backend()(self.project, self.identity, Path("unused"))
        self.messages = []
        with patch("shell_agent.tasks.execute", return_value=(result, "exited")):
            return run_command(self.run, ["powershell" if os.name == "nt" else "true"],
                               confirm, self.messages.append, lambda *_: None, sandbox=backend,
                               workspace_write=True, cancelled=cancelled)

    def test_zero_exit_with_invalid_private_result_never_offers_publication(self):
        private_paths = []
        messages = []
        backend = sandbox_backend()(self.project, self.identity, Path("unused"))

        def launch(proposal, run, monitor, private):
            private_paths.append(private)
            os.link(private / "source.txt", private / "duplicate")
            return ProcessResult(0, b"done", b"", 0.1, False), "exited"

        with patch("shell_agent.execution.run_process", side_effect=launch):
            code = run_command(self.run, ["powershell" if os.name == "nt" else "true"],
                               lambda prompt: prompt.startswith("Run once") or self.fail(prompt),
                               messages.append, lambda *_: None, sandbox=backend, workspace_write=True)
        self.assertEqual(code, 1, messages)
        self.assertIn("Cannot collect", messages[-1])
        self.assertFalse(private_paths[0].exists())
        self.assertEqual(list(self.project.iterdir()), [self.source])
        history = self.state.history(self.run.session)[0]
        self.assertEqual(history["phase"], "failed")
        self.assertEqual(history["events"][-1]["event"], "workspace_collection_failed")

    def test_preview_moves_binary_and_text_before_separate_deletion_confirmation(self):
        (self.project / "move.bin").write_bytes(b"\x00\xff")
        (self.project / "old.txt").write_text("remove me")
        result = self.staged_result()
        seen = []

        def confirm(prompt):
            spec = json.loads(self.messages[-1])
            seen.append(spec)
            self.assertEqual(self.source.read_bytes(), b"original\n")
            self.assertFalse((self.project / "folder").exists())
            return not prompt.startswith("Confirm removal")

        self.assertEqual(self.publish(result, confirm), 1)
        self.assertEqual(len(seen), 3)
        items = {item["path"]: item for item in seen[1]["changes"]}
        self.assertIn("-original\n+changed", items["source.txt"]["diff"])
        self.assertEqual(items["folder/new.bin"]["after"]["bytes"], 2)
        self.assertEqual(items["folder/new.bin"]["move_from"], "move.bin")
        self.assertEqual({item["path"] for item in seen[2]["changes"]}, {"old.txt", "move.bin"})
        self.assertEqual(snapshot(self.project, self.identity), result.trees[0])
        self.assertEqual(self.state.workspace_updates(self.run.id), [])
        self.run = self.state.start(self.project)
        self.assertEqual(self.publish(result, lambda _: True), 0, self.messages)
        self.assertEqual(self.source.read_bytes(), b"changed\n")
        self.assertEqual((self.project / "folder/new.bin").read_bytes(), b"\x00\xff")
        self.assertFalse((self.project / "old.txt").exists())
        self.assertFalse((self.project / "move.bin").exists())
        self.assertEqual({r["status"] for r in self.state.workspace_updates(self.run.id)}, {"applied"})
        self.assertNotIn("remove me", "\n".join(self.state.db.iterdump()))

    def test_recheck_conflicts_before_any_publication(self):
        result = self.staged_result()
        for scenario in ("source", "destination", "staged", "link", "root"):
            with self.subTest(scenario=scenario):
                self.run = self.state.start(self.project)
                before, after = result.trees
                original = after["source.txt"]
                conflict = self.project / "folder"

                def confirm(prompt):
                    if prompt.startswith("Apply"):
                        if scenario == "source":
                            self.source.write_bytes(b"parallel edit")
                        elif scenario == "destination":
                            conflict.write_bytes(b"keep")
                        elif scenario == "staged":
                            after["source.txt"] = replace(original, data=b"substituted")
                        elif scenario == "link":
                            if os.name == "nt":
                                import _winapi
                                _winapi.CreateJunction(str(self.root), str(conflict))
                            else:
                                conflict.symlink_to(self.root, target_is_directory=True)
                        else:
                            self.project.rename(self.root / "moved")
                            self.project.mkdir()
                    return True

                self.assertEqual(self.publish(result, confirm), 1, self.messages)
                self.assertFalse((self.root / "new.bin").exists())
                self.assertTrue(all(row["status"] == "pending" for row in self.state.workspace_updates(self.run.id)))
                if scenario == "root":
                    self.assertEqual(list(self.project.iterdir()), [])
                    self.project.rmdir()
                    (self.root / "moved").rename(self.project)
                if scenario == "source":
                    self.assertEqual(self.source.read_bytes(), b"parallel edit")
                    self.source.write_bytes(b"original\n")
                    before.update(snapshot(self.project, self.identity))
                elif scenario == "destination":
                    self.assertEqual(conflict.read_bytes(), b"keep")
                    conflict.unlink()
                elif scenario == "link":
                    conflict.rmdir() if os.name == "nt" else conflict.unlink()
                after["source.txt"] = original

    def test_interrupt_keeps_applied_and_pending_paths_after_restart(self):
        result = self.staged_result()

        def cancel():
            return any(row["status"] == "applied" for row in self.state.workspace_updates(self.run.id))

        self.assertEqual(self.publish(result, lambda _: True, cancel), 130, self.messages)
        self.assertTrue((self.project / "folder").is_dir())
        self.assertFalse((self.project / "folder/new.bin").exists())
        self.assertEqual(self.source.read_bytes(), b"original\n")
        reopened = State(self.root / "state")
        self.addCleanup(reopened.db.close)
        history = reopened.history(self.run.session)[0]
        self.assertEqual(history["phase"], "cancelled")
        self.assertEqual([row["status"] for row in history["changes"]], ["applied", "pending", "pending"])
        self.assertFalse(list(self.project.rglob(".shell-agent-*")))
        reopened.manage("clear")
        self.assertEqual(reopened.workspace_updates(self.run.id), [])

    def test_cli_applies_only_the_approved_private_tree(self):
        import sys

        if os.name == "nt" and os.getenv("SHELL_AGENT_TEST_WINDOWS_SANDBOX") != "1":
            self.skipTest("Requires Windows Sandbox.")
        if os.name != "nt" and os.getenv("SHELL_AGENT_TEST_SANDBOX") != "1":
            self.skipTest("Requires Bubblewrap.")
        if os.name == "nt":
            command = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                       "$ErrorActionPreference='Stop'; New-Item -ItemType Directory -Path a,b,c | Out-Null; "
                       "Move-Item -LiteralPath source.txt -Destination a/copy.txt; "
                       "Set-Content -LiteralPath b/answer.txt -Value ready -Encoding Ascii -NoNewline"]
        else:
            command = ["bash", "-c", "mkdir a b c && mv source.txt a/copy.txt && printf ready > b/answer.txt"]
        driver = ("from pathlib import Path; import sys; import shell_agent.state as state;"
                  "state.state_folder=lambda:Path.cwd().parent/'cli-state';"
                  "from shell_agent.__main__ import main; sys.exit(main())")
        env = os.environ.copy()
        env.pop("DEEPSEEK_API_KEY", None)
        for accept in (False, True):
            flags = [] if accept else ["--workspace"]
            result = subprocess.run([sys.executable, "-c", driver, "run", *flags, *command],
                                    cwd=self.project, capture_output=True, input="y\ny\n" + ("y\n" if accept else "n\n"),
                                    encoding="utf-8", env={**env, "PYTHONIOENCODING": "utf-8"}, timeout=150)
            self.assertEqual(result.returncode, 0 if accept else 1, result.stdout + result.stderr)
            self.assertIn('"policy": "workspace"', result.stdout)
            self.assertIn("Move from 'source.txt'", result.stdout)
            self.assertIn("Confirm removal", result.stdout)
            if not accept:
                self.assertEqual(list(self.project.iterdir()), [self.source])
        self.assertEqual((self.project / "a/copy.txt").read_bytes(), b"original\n")
        self.assertEqual((self.project / "b/answer.txt").read_bytes(), b"ready")
        self.assertTrue((self.project / "c").is_dir())
        self.assertFalse(self.source.exists())
        self.assertFalse(list(self.project.rglob(".shell-agent-*")))

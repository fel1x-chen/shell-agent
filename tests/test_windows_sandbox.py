import os
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from shell_agent.execution import ProcessResult
from shell_agent.state import State
from shell_agent.tasks import run_command
from shell_agent.windows_sandbox import EXPORT_LIMIT, RUNNER_COMMAND, WindowsSandbox, config_xml, copy_workspace


class WindowsSandboxTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows snapshot handles are required.")
    def test_cold_start_does_not_consume_the_reviewed_command_timeout(self):
        with TemporaryDirectory() as name:
            workspace = Path(name).resolve()
            info = workspace.stat()
            backend = WindowsSandbox(workspace, (info.st_dev, info.st_ino), Path("unused"))
            clock = [0]
            phases = []

            def invoke(args, *, deadline, cancelled):
                if args[0] == "start":
                    phases.append("start")
                    clock[0] += 10
                    return json.dumps({"Id": args[2]}).encode()
                if args[0] == "stop":
                    phases.append("stop")
                    return b""
                if args[-1] != RUNNER_COMMAND:
                    phases.append("ready")
                    self.assertEqual(deadline, 75)
                    if not guest_ready:
                        raise subprocess.TimeoutExpired(args, 75)
                    clock[0] += 50
                    return b""
                phases.append("command")
                self.assertEqual(deadline - clock[0], 15)
                raise subprocess.TimeoutExpired(args, 15)
            for guest_ready in (False, True):
                clock[0] = 0
                phases.clear()
                with patch("shell_agent.windows_sandbox.monotonic", side_effect=lambda: clock[0]), patch.object(
                    WindowsSandbox, "invoke", side_effect=invoke
                ):
                    _, event = backend.run(["powershell", "-NoProfile"], lambda: None, None, 4096)
                expected = ["start", "ready", "command", "stop"] if guest_ready else ["start", "ready", "stop"]
                self.assertEqual((phases, event), (expected, "timed_out"))

    def test_configuration_grants_only_the_result_mapping_write_access(self):
        config = ElementTree.fromstring(config_xml(Path("test & output")))
        for name in ("Networking", "ClipboardRedirection", "AudioInput", "VideoInput", "PrinterRedirection"):
            self.assertEqual(config.findtext(name), "Disable")
        self.assertEqual([x.findtext("ReadOnly") for x in config.findall("./MappedFolders/MappedFolder")],
                         ["true", "true", "false"])

    @unittest.skipUnless(os.name == "nt", "Windows path handles are required.")
    def test_snapshot_skips_files_with_external_hard_links(self):
        with TemporaryDirectory() as name:
            root = Path(name).resolve()
            outside = root / "outside.txt"
            outside.write_text("private")
            workspace = root / "project"
            workspace.mkdir()
            (workspace / "linked.txt").hardlink_to(outside)
            (workspace / "inside.txt").write_text("project")
            info = workspace.stat()
            copy_workspace(workspace, root / "snapshot", (info.st_dev, info.st_ino))
            self.assertEqual(list((root / "snapshot").iterdir()), [root / "snapshot" / "inside.txt"])

    @unittest.skipUnless(os.name == "nt", "Windows output publication.")
    def test_export_approval_cannot_overwrite_or_publish_invalid_output(self):
        for artifact, decision, conflict, phase in (
            (b"{}", False, False, "declined"),
            (b"{}", True, True, "failed"),
            (None, True, False, "failed"),
            (b"x" * (EXPORT_LIMIT + 1), True, False, "failed"),
            (b"not JSON", True, False, "failed"),
        ):
            with self.subTest(artifact=artifact[:16] if artifact else artifact, phase=phase), TemporaryDirectory() as name:
                root = Path(name)
                workspace = (root / "project")
                workspace.mkdir()
                destination = workspace / "report.json"
                info = workspace.stat()
                sandbox = WindowsSandbox(workspace, (info.st_dev, info.st_ino), Path("unused"))
                state = State(root / "state")
                try:
                    run = state.start(workspace)
                    prompts = []

                    def approve(prompt):
                        prompts.append(prompt)
                        if len(prompts) == 1:
                            return True
                        if conflict:
                            destination.write_text("existing", encoding="utf-8")
                        return decision

                    with patch("shell_agent.tasks.execute", return_value=(ProcessResult(0, b"", b"", 0.1, False, artifact), "exited")):
                        code = run_command(run, ["powershell", "-NoProfile"], approve, lambda _: None,
                                           lambda *_: None, sandbox=sandbox, export_name=destination.name)
                    self.assertEqual(code, 1)
                    self.assertEqual(state.history(run.session)[0]["phase"], phase)
                    self.assertEqual(len(prompts), 2 if artifact == b"{}" else 1)
                    if conflict:
                        self.assertEqual(destination.read_text(encoding="utf-8"), "existing")
                    else:
                        self.assertFalse(destination.exists())
                    self.assertEqual(list(workspace.glob(".shell-agent-*")), [])
                finally:
                    state.db.close()

    @unittest.skipUnless(os.name == "nt" and os.getenv("SHELL_AGENT_TEST_WINDOWS_SANDBOX") == "1",
                         "Requires Windows Sandbox and wsb.exe.")
    def test_real_sandbox_read_only_network_isolation_and_cancellation(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as name, socket.socket() as endpoint:
            root = Path(name)
            outside = root / "outside.txt"
            outside.write_text("private")
            workspace = root / "project"
            workspace.mkdir()
            (workspace / "inside.txt").write_text("project")
            endpoint.bind(("", 0))
            endpoint.listen()
            endpoint.settimeout(0.1)
            port = endpoint.getsockname()[1]
            host = socket.gethostbyname(socket.gethostname())
            state = State(root / "state")
            self.addCleanup(state.db.close)
            run = state.start(workspace)
            script = (
                "$ErrorActionPreference='Stop'; "
                "if ((Get-Content -LiteralPath inside.txt) -ne 'project') { exit 11 }; "
                "$scratch=Join-Path $env:TEMP 'sa-probe.txt'; "
                "[IO.File]::WriteAllText($scratch,'guest'); "
                "if ([IO.File]::ReadAllText($scratch) -ne 'guest') { exit 12 }; "
                "try { [IO.File]::WriteAllText((Join-Path $PWD 'inside.txt'),'changed'); exit 13 } catch {}; "
                f"if ([IO.File]::Exists('{outside}')) {{ exit 14 }}; "
                "if ([Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()) { exit 15 }; "
                "$client=New-Object Net.Sockets.TcpClient; "
                f"try {{ $attempt=$client.ConnectAsync('{host}',{port}); "
                "if ($attempt.Wait(1000) -and $client.Connected) { exit 16 } } catch {} finally {$client.Dispose()}; "
                "[Console]::WriteLine('windows-isolation-verified'); "
                "[Console]::Error.WriteLine('stderr-verified'); exit 7"
            )
            argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
            output = []
            self.assertEqual(run_command(run, argv, lambda _: True, output.append,
                                         lambda stdout, stderr: output.extend([stdout, stderr]), require_isolation=True),
                             7, output)
            self.assertIn('"policy": "isolated"', output[0])
            self.assertIn(b"windows-isolation-verified\r\n", output)
            self.assertIn(b"stderr-verified\r\n", output)
            with self.assertRaises(TimeoutError):
                endpoint.accept()
            self.assertEqual(outside.read_text(), "private")
            self.assertEqual((workspace / "inside.txt").read_text(), "project")

            run = state.start(workspace)
            sandbox = WindowsSandbox.prepare(run.workspace)
            exchange = None

            def track_exchange(**kwargs):
                nonlocal exchange
                exchange = Path(mkdtemp(**kwargs))
                return str(exchange)

            def cancel_when_child_starts():
                return exchange is not None and (exchange / "result" / "child-running").is_file()

            command = (
                "[IO.File]::WriteAllText('C:\\ShellAgent\\result\\child-running', 'ready'); "
                "Start-Sleep -Seconds 30"
            )
            with patch("shell_agent.windows_sandbox.mkdtemp", side_effect=track_exchange):
                code = run_command(run, ["powershell", "-NoProfile", "-Command", command],
                                   lambda _: True, output.append, lambda *_: None,
                                   sandbox=sandbox, cancelled=cancel_when_child_starts)
                self.assertEqual(code, 130, output)
                self.assertEqual(state.history(run.session)[-1]["phase"], "cancelled")
                self.assertFalse(exchange.exists())

    @unittest.skipUnless(os.name == "nt" and os.getenv("SHELL_AGENT_TEST_WINDOWS_SANDBOX") == "1",
                         "Requires Windows Sandbox and wsb.exe.")
    def test_real_sandbox_output_requires_publication_approval(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            workspace = root / "project"
            workspace.mkdir()
            destination = workspace / "report.txt"
            state = State(root / "state")
            try:
                run = state.start(workspace)
                messages = []
                approvals = []

                def approve(prompt):
                    self.assertFalse(destination.exists())
                    self.assertIn(prompt, {"Run once? [y/N] ", "Publish sandbox output? [y/N] "})
                    approvals.append(prompt)
                    if len(approvals) == 2:
                        self.assertIn('"preview": "sandbox report"', messages[-1])
                    return True

                command = r"[IO.File]::WriteAllText('C:\ShellAgent\result\export\report.txt', 'sandbox report')"
                code = run_command(run, ["powershell", "-NoProfile", "-Command", command], approve,
                                   messages.append, lambda *_: None, export_name="report.txt")
                self.assertEqual(code, 0, messages)
                self.assertEqual(len(approvals), 2)
                self.assertEqual(destination.read_bytes(), b"sandbox report")
                self.assertNotIn("sandbox report", str(state.history(run.session)))
            finally:
                state.db.close()

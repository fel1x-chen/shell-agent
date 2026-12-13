from dataclasses import replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shell_agent.execution import execute, propose
from shell_agent.sandbox import IsolationUnavailable
from shell_agent.state import State
from shell_agent.tasks import sandbox_backend
from shell_agent.workspace_changes import snapshot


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

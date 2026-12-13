import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from shell_agent.execution import execute
from shell_agent.state import State
from shell_agent.tasks import listeners, run_command


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "workspace"
        self.folder.mkdir()
        self.state = State(self.root / "state")
        self.addCleanup(self.state.db.close)

    def test_credentials_stay_out_of_pending_and_decided_records(self):
        secret = "dummy-audit-credential"
        cmd = [sys.executable, "-c", "import sys;print(sys.argv[1])", secret]
        for answer, phase in [(True, "completed"), (False, "declined"), (None, "cancelled")]:
            run = self.state.start(self.folder)
            def confirm(_):
                pending = self.state.history(run.session)[-1]["pending"]
                self.assertIn("digest", pending)
                self.assertNotIn(secret, json.dumps(pending))
                return answer
            output = Mock()
            observed = []
            with patch("shell_agent.tasks.execute", wraps=execute) as launch:
                run_command(run, cmd, confirm, Mock(), output, host=True, observed=observed)
                self.assertEqual(launch.call_count, int(bool(answer)))
            if answer:
                self.assertIn(secret, observed[0]["stdout"])
                self.assertIn(secret.encode(), output.call_args.args[0])
            history = self.state.history(run.session)[-1]
            self.assertEqual(history["phase"], phase)
            self.assertEqual(history["step"], 1)
            self.assertEqual(history["id"], run.id)
            self.assertEqual(json.loads(history["events"][0]["details"])["reason"], "host_command")
            self.assertNotIn(secret, "\n".join(self.state.db.iterdump()))

    def test_ordinary_supported_operations(self):
        subprocess.run(["git", "init", "-q"], cwd=self.folder, check=True)
        cases = [(["git", "--version"], False), (["git", "status", "--short"], False),
                 ([sys.executable, "-c", "print(6 * 7)"], True)]
        for command, host in cases:
            with self.subTest(command=command):
                self.assertEqual(run_command(self.state.start(self.folder), command, lambda _: True,
                                             Mock(), Mock(), host=host), 0)

    def test_stale_and_invalid_reviews_never_launch(self):
        run = self.state.start(self.folder)
        def edit_before_confirmation(_):
            run.review("git_status", {"arguments": ["status", "--short"]})
            return True
        with patch("shell_agent.tasks.execute") as launch:
            with self.assertRaisesRegex(ValueError, "pending approval"):
                run_command(run, ["git", "--version"], edit_before_confirmation, Mock(), Mock())
            invalid = self.state.start(self.folder)
            self.assertEqual(run_command(invalid, [], Mock(), Mock(), Mock()), 2)
            launch.assert_not_called()
        self.assertEqual(self.state.history(invalid.session)[-1]["phase"], "invalid")

    def test_unavailable_isolation_starts_no_child_or_connection(self):
        outside = self.root / "outside.txt"
        outside.write_text("original")
        with socket.socket() as endpoint:
            endpoint.bind(("127.0.0.1", 0))
            endpoint.listen()
            endpoint.settimeout(0.1)
            script = ("from pathlib import Path;import socket;"
                      f"Path({str(outside)!r}).write_text('changed');"
                      f"socket.create_connection({endpoint.getsockname()!r})")
            env = {**os.environ, "LOCALAPPDATA": str(self.root), "XDG_STATE_HOME": str(self.root)}
            unavailable = (
                "from unittest.mock import patch; from shell_agent.__main__ import main;"
                "from shell_agent.sandbox import IsolationUnavailable;"
                "patch('shell_agent.tasks.sandbox_backend').start().return_value.prepare.side_effect=IsolationUnavailable('fixture');"
                "raise SystemExit(main())"
            )
            result = subprocess.run([sys.executable, "-c", unavailable, "run", "--require-isolation",
                                     sys.executable, "-c", script], input="y\n", capture_output=True,
                                    text=True, cwd=self.folder, env=env, timeout=15)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("Run once?", result.stdout)
            self.assertEqual(outside.read_text(), "original")
            with self.assertRaises(socket.timeout):
                endpoint.accept()

    def test_replaced_host_workspace_blocks_launch(self):
        run = self.state.start(self.folder)

        def approve(_):
            self.folder.rename(self.root / "original")
            self.folder.mkdir()
            return True

        with patch("shell_agent.execution.subprocess.Popen") as launch:
            code = run_command(run, [sys.executable, "-V"], approve, Mock(), Mock(), host=True)
            self.assertEqual(code, 1)
            launch.assert_not_called()

    def test_changed_export_target_or_workspace_is_not_used(self):
        out = self.root / "outside.json"
        out.write_text("original")
        for mode in ("traversal", "collision", "replacement"):
            folder = self.folder / mode
            folder.mkdir()
            run = self.state.start(folder)
            def confirm(prompt):
                if prompt.startswith("Export"):
                    if mode == "collision":
                        os.link(out, folder / "report.json")
                    if mode == "replacement":
                        folder.rename(self.folder / "moved")
                        folder.mkdir()
                return True
            filename = "../outside.json" if mode == "traversal" else "report.json"
            with patch("shell_agent.tasks.snapshot", return_value={"listeners": []}):
                self.assertNotEqual(listeners(run, filename, confirm, Mock()), 0)
            self.assertEqual(out.read_text(), "original")
            if mode == "replacement":
                self.assertFalse((folder / filename).exists())
                self.assertFalse((self.folder / "moved" / filename).exists())

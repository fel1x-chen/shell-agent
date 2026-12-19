from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import psutil
from shell_agent.listeners import export_report, snapshot


class ListenerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.destination = self.folder / "report.json"

    def cli(self, answers, *, command=None, arguments=("listeners", "--export", "report.json")):
        path = str(self.folder)
        return subprocess.run(
            [sys.executable, *(command or ("-m", "shell_agent")), *arguments],
            cwd=path, input=answers, capture_output=True, encoding="utf-8",
            env=dict(os.environ, LOCALAPPDATA=path, HOME=path, XDG_STATE_HOME=path,
                     PYTHONIOENCODING="utf-8"), timeout=30,
        )

    def test_real_listener_reaches_verified_report(self):
        with socket.socket(socket.AF_INET) as ipv4, socket.socket(socket.AF_INET6) as ipv6:
            ipv4.bind(("127.0.0.1", 0))
            ipv6.bind(("::1", 0))
            ipv4.listen()
            ipv6.listen()
            ports = {"IPv4": ipv4.getsockname()[1], "IPv6": ipv6.getsockname()[1]}
            result = self.cli("y\ny\n")
            records = [
                conn for conn in psutil.net_connections(kind="tcp")
                if conn.status == psutil.CONN_LISTEN and conn.pid == os.getpid()
                and (conn.family, conn.laddr.port) in {(socket.AF_INET, ports["IPv4"]),
                                                       (socket.AF_INET6, ports["IPv6"])}
            ]
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(self.destination.read_text(encoding="utf-8"))
        self.assertEqual(datetime.fromisoformat(report["observed_at"]).utcoffset(), timedelta(0))
        for family, address in (("IPv4", "127.0.0.1"), ("IPv6", "::1")):
            self.assertIn({"family": family, "address": address, "port": ports[family],
                           "pid": os.getpid(), "process": psutil.Process().name()}, report["listeners"])
        shown = json.loads(result.stdout[result.stdout.index('{\n  "observed_at"'):result.stdout.index("\nCreate a new report")])
        self.assertEqual(report, shown)
        self.assertFalse(list(self.folder.glob(".shell-agent-*")))

        # Keep the actual endpoints and simulate the privileges that hide process metadata.
        self.assertEqual(len(records), 2)
        partial_records = [record._replace(pid=None) if record.family == socket.AF_INET6 else record
                           for record in records]
        with patch("psutil.net_connections", return_value=partial_records), \
             patch("psutil.Process.name", side_effect=psutil.AccessDenied(os.getpid())):
            partial = snapshot()
        self.assertTrue(partial["partial"])
        self.assertEqual(partial["listeners"], [
            {"family": "IPv4", "address": "127.0.0.1", "port": ports["IPv4"],
             "pid": os.getpid(), "process": None},
            {"family": "IPv6", "address": "::1", "port": ports["IPv6"], "pid": None, "process": None},
        ])

    def test_ctrl_c_before_publication_cleans_staged_file(self):
        script = """
import json
import signal
from pathlib import Path
from unittest.mock import patch
from shell_agent.__main__ import main

def interrupt(source, destination):
    assert not Path(destination).exists()
    assert "listeners" in json.loads(Path(source).read_text(encoding="utf-8"))
    signal.raise_signal(signal.SIGINT)

with patch("shell_agent.listeners.os.link", side_effect=interrupt):
    raise SystemExit(main())
"""
        result = self.cli("y\ny\n", command=("-c", script))
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertIn("Export cancelled before publication.", result.stdout)
        self.assertFalse(self.destination.exists())
        self.assertFalse(list(self.folder.glob(".shell-agent-*")))
        history = self.cli("", arguments=("session", "history"))
        run, = json.loads(history.stdout)
        self.assertEqual(run["phase"], "cancelled")
        self.assertEqual(run["events"][-1]["operation"], "export")
        self.assertEqual(run["events"][-1]["result"], 130)

    def test_ctrl_c_after_link_preserves_published_report(self):
        link = os.link

        def interrupt(source, destination):
            link(source, destination)
            raise KeyboardInterrupt

        report = {"listeners": []}
        with patch("shell_agent.listeners.os.link", side_effect=interrupt):
            export_report(report, self.destination)
        self.assertEqual(json.loads(self.destination.read_text(encoding="utf-8")), report)
        self.assertFalse(list(self.folder.glob(".shell-agent-*")))

    def test_decline_export(self):
        result = self.cli("y\nn\n")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(self.destination.exists())

    def test_collision_preserves_contents(self):
        self.destination.write_bytes(b"original")
        result = self.cli("y\ny\n")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.destination.read_bytes(), b"original")
        self.assertFalse(list(self.folder.glob(".shell-agent-*")))

    def test_empty_snapshot_and_collection_error(self):
        with patch("shell_agent.listeners.sys.platform", "win32"):
            with patch("psutil.net_connections", return_value=[]):
                self.assertEqual(snapshot()["listeners"], [])
            with patch("psutil.net_connections", side_effect=psutil.AccessDenied()):
                with self.assertRaises(psutil.AccessDenied):
                    snapshot()

    def test_windows_table_lookup_failure_ends_the_run_without_export(self):
        script = """
from unittest.mock import patch
from shell_agent.__main__ import main
with patch("psutil.net_connections", side_effect=RuntimeError("GetExtendedTcpTable failed")):
    raise SystemExit(main())
"""
        result = self.cli("y\ny\n", command=("-c", script))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Cannot read the local TCP table", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.destination.exists())

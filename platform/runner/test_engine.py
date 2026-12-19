"""Run as an ordinary user on the Linux runner with PYTHONPATH=src:platform/runner."""
from base64 import b64decode
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import ANY, Mock, patch

import engine
import review


TASK = json.loads(engine.LOG_COUNT.read_text(encoding="utf-8"))
GUEST = """
import errno, os, resource, socket
from pathlib import Path

assert Path.cwd() == Path('/workspace')
assert os.listdir() == ['app.log']
assert 'RUNNER_SECRET' not in os.environ
for key, value in [('CPU', 5), ('AS', 128 * 1024**2), ('NPROC', 32),
                   ('FSIZE', 1024**2), ('CORE', 0)]:
    assert resource.getrlimit(getattr(resource, 'RLIMIT_' + key)) == (value, value)
try:
    Path('app.log').write_bytes(b'changed')
except OSError as error:
    assert error.errno == errno.EROFS
else:
    raise AssertionError('writable workspace')
try:
    socket.socket()
except PermissionError:
    pass
else:
    raise AssertionError('socket allowed')
print('isolated')
"""


@unittest.skipUnless(sys.platform == "linux", "native Linux runner")
class TestEngine(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory(dir="/tmp")
        self.addCleanup(root.cleanup)
        self.snapshot = Path(root.name) / "logs"
        self.snapshot.mkdir()
        self.log = self.snapshot / "app.log"
        self.log.write_bytes(TASK["cases"][0]["input"].encode())

    def prepare(self, *argv):
        job = {
            "project_id": "support", "runner_id": "linux-01", "run_id": "run", "revision": 1,
            "snapshot_id": sha256(self.log.read_bytes()).hexdigest(),
            "policy_version": "p2", "timeout_seconds": 10, "argv": list(argv),
        }
        raw = engine.prepare(job, self.snapshot)
        return review.verify(raw, sha256(raw).hexdigest())

    def execute(self, *argv):
        with engine.ready(self.prepare(*argv), self.snapshot) as execute:
            return execute(lambda: False)

    def test_resolved_executable_and_frozen_counts(self):
        program = Path(TASK["argv"][0]).resolve()
        for case in TASK["cases"]:
            with self.subTest(case=case["id"]):
                self.log.write_bytes(case["input"].encode())
                spec = self.prepare(*TASK["argv"])
                self.assertEqual(spec["executable"], str(program))
                self.assertEqual(spec["executable_sha256"], sha256(program.read_bytes()).hexdigest())
                with engine.ready(spec, self.snapshot) as execute:
                    self.log.write_bytes(b"ERROR changed after check\n")
                    report = execute(lambda: False)
                self.assertEqual(report["verification"], "passed", report)
                self.assertEqual(b64decode(report["stdout_base64"]), f"{case['expected_count']}\n".encode())

    def test_reject_changed_review_or_snapshot_before_claim(self):
        spec = self.prepare(*TASK["argv"])
        for key, value in (("executable_sha256", "0" * 64), ("runner_id", "other"),
                           ("project_id", "other"), ("policy_version", "p0"),
                           ("timeout_seconds", 11), ("network", "host")):
            with self.subTest(field=key), self.assertRaises(ValueError):
                with engine.ready({**spec, key: value}, self.snapshot):
                    self.fail("unexpected claim")
        self.log.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Snapshot digest"):
            with engine.ready(spec, self.snapshot):
                self.fail("unexpected claim")
        self.log.write_bytes(b"x" * (1024**2 + 1))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.prepare(*TASK["argv"])

    def test_reject_links_and_other_entries(self):
        spec = self.prepare(*TASK["argv"])
        other = self.snapshot.parent / "other"
        other.symlink_to(self.snapshot)
        with self.assertRaises(ValueError):
            with engine.ready(spec, other):
                self.fail("unexpected claim")
        other.unlink()
        other.write_bytes(self.log.read_bytes())
        extra = self.snapshot / "extra"
        extra.touch()
        with self.assertRaises(ValueError):
            self.prepare(*TASK["argv"])
        extra.unlink()
        self.log.unlink()
        self.log.symlink_to(other)
        with self.assertRaises(OSError):
            self.prepare(*TASK["argv"])
        self.log.unlink()
        self.log.hardlink_to(other)
        with self.assertRaises(ValueError):
            self.prepare(*TASK["argv"])

    def test_guest_limits_and_isolation(self):
        with patch.dict(os.environ, RUNNER_SECRET="test"):
            report = self.execute("/usr/bin/python3", "-I", "-c", GUEST)
        self.assertEqual(report["exit_code"], 0, b64decode(report["stderr_base64"]))
        self.assertEqual(b64decode(report["stdout_base64"]), b"isolated\n")

    def test_script_and_verification(self):
        script = 'printf "4\\n"'
        spec = self.prepare("/usr/bin/bash", "-c", script)
        self.assertEqual(spec["args"], ["-c"])
        self.assertEqual(spec["script"], script)
        with engine.ready(spec, self.snapshot) as execute:
            report = execute(lambda: False)
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["verification"], "failed")
        report = self.execute("/usr/bin/bash", "-c", "echo 3; exit 7")
        self.assertEqual(report["exit_code"], 7)
        self.assertEqual(report["verification"], "failed")
        self.log.write_bytes(b"unrelated")
        self.assertEqual(self.execute("/usr/bin/echo", "3")["verification"], "unmeasured")

    def test_capture_binary_and_truncation_on_each_stream(self):
        for fd in (1, 2):
            command = f"import os; os.write(1, b'3\\n'); os.write({fd}, b'\\xff' * 131072)"
            report = self.execute("/usr/bin/python3", "-I", "-c", command)
            self.assertEqual(report["exit_code"], 0)
            self.assertTrue(report["truncated"])
            self.assertEqual(report["verification"], "failed")
            self.assertEqual(b64decode(report["stdout_base64"]), b"3\n" + b"\xff" * (8190 if fd == 1 else 0))
            self.assertEqual(b64decode(report["stderr_base64"]), b"\xff" * (8192 if fd == 2 else 0))

    def test_cancel_before_start_and_launch_error(self):
        spec = self.prepare("/usr/bin/sleep", "60")
        with engine.ready(spec, self.snapshot) as execute, patch("subprocess.Popen") as launch:
            self.assertEqual(execute(lambda: True)["outcome"], "cancelled")
            with self.assertRaisesRegex(RuntimeError, "consumed"):
                execute(lambda: False)
            launch.assert_not_called()
        with engine.ready(spec, self.snapshot) as execute, patch("subprocess.Popen", side_effect=OSError):
            self.assertEqual(execute(lambda: False)["outcome"], "launch_failed")

    def test_cleanup_after_timeout_cancellation_and_poll_error(self):
        spec = self.prepare("/usr/bin/bash", "-c", "sleep 60 & echo started; wait")
        for outcome, poll in (("timed_out", lambda: False),
                              ("cancelled", Mock(side_effect=[False, False, True])),
                              ("exception", Mock(side_effect=[False, False, RuntimeError("poll failure")]))):
            with self.subTest(outcome=outcome), engine.ready(spec, self.snapshot) as execute:
                with patch("os.killpg", wraps=os.killpg) as kill:
                    if outcome == "exception":
                        with self.assertRaisesRegex(RuntimeError, "poll failure"):
                            execute(poll)
                    else:
                        report = execute(poll)
                        self.assertEqual(report["outcome"], outcome)
                        self.assertIsNone(report["exit_code"])
                        self.assertEqual(report["verification"], "unmeasured")
                        if outcome == "timed_out":
                            self.assertEqual(b64decode(report["stdout_base64"]), b"started\n")
                    kill.assert_called_once_with(ANY, signal.SIGKILL)
                # PID 1 reaps orphaned descendants asynchronously.
                deadline = monotonic() + 2
                with self.assertRaises(ProcessLookupError):
                    while monotonic() < deadline:
                        os.killpg(kill.call_args.args[0], 0)
                        sleep(0.01)

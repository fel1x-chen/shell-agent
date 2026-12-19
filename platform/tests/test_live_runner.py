"""Exercise a live loopback API and ordinary-user Linux worker with synthetic data."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_team import SUBMIT, TASK, TeamAPI, decision, review


@unittest.skipUnless(sys.platform == "linux" and os.getenv("SHELL_TEAM_LIVE") == "1",
                     "Set SHELL_TEAM_LIVE=1 on the disposable Linux worker.")
class LiveRunner(TeamAPI):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import worker
        cls.worker = worker
        cls.token = (Path(os.environ["SHELL_TEAM_TOKENS"]) / "linux-01.jwt").read_text().strip()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.snapshot = Path(tmp.name)
        self.log = self.snapshot / "app.log"
        self.log.write_bytes(TASK["cases"][0]["input"].encode())

    def prepare(self, argv):
        request = {"workspace_id": "count", "argv": argv}
        run = self.call("alice", SUBMIT, request, key=uuid4().hex, status=201)
        self.run_id = run["run_id"]
        self.path = "/runs/" + self.run_id
        self.assertEqual(run["state"], "preparing")
        self.poll()
        current = self.call("bob", self.path)
        self.assertEqual(current["state"], "pending_review")
        raw = b64decode(current["review_base64"], validate=True)
        spec = review.verify(raw, current["review_sha256"])
        self.assertEqual(review.argv(spec), [str(Path(argv[0]).resolve()), *argv[1:]])
        self.assertEqual(self.worker.jobs(self.token, self.run_id), [])
        self.call("bob", self.path + "/decisions", decision(current))

    def poll(self):
        return self.worker.poll(self.token, self.snapshot, self.run_id)

    def result(self):
        return self.call("alice", self.path)

    def test_verified_output_and_wrong_zero_exit(self):
        for argv, output, expected in ((TASK["argv"], b"3\n", "passed"),
                                       (["/usr/bin/printf", "4\n"], b"4\n", "failed")):
            with self.subTest(expected=expected):
                self.prepare(argv)
                self.poll()
                result = self.result()["result"]
                self.assertEqual(result["exit_code"], 0)
                self.assertEqual(b64decode(result["stdout_base64"]), output)
                self.assertEqual(result["verification"], expected)
                self.assertIsNone(self.poll())
                self.assertEqual(self.log.read_bytes(), TASK["cases"][0]["input"].encode())

    def test_changed_snapshot_cannot_launch(self):
        self.prepare(TASK["argv"])
        self.log.write_bytes(b"ERROR modified\n")
        self.poll()
        self.assertEqual(self.result()["state"], "preflight_failed")
        events = self.call("auditor", self.path + "/events")["events"]
        self.assertNotIn("launch_intent", [event["event"] for event in events])

    def test_unreviewable_preparations_do_not_block_the_next_job(self):
        def submit(argv):
            item = self.call("alice", SUBMIT, {"workspace_id": "count", "argv": argv},
                             key=uuid4().hex, status=201)
            return item["run_id"]

        # The fixture registers awk -> mawk, not general interpreter aliases.
        alias = next(name for name in ("/usr/bin/python3", "/usr/bin/sh") if Path(name).is_symlink())
        pending = [submit([alias, "--version"]), submit(["/usr/bin/printf", "a" * 50000]),
                   submit(TASK["argv"])]
        jobs = self.worker.jobs

        def test_queue(token, run_id=None):
            return [job for job in jobs(token, run_id) if job["run_id"] in pending]

        for rid, expected in zip(pending, ("preparation_failed", "preparation_failed", "pending_review")):
            with patch.object(self.worker, "jobs", test_queue):
                self.worker.poll(self.token, self.snapshot, action="prepare")
            path = "/runs/" + rid
            self.assertEqual(self.call("alice", path)["state"], expected)
            self.assertEqual(self.worker.jobs(self.token, rid), [])
            events = self.call("auditor", path + "/events")["events"]
            self.assertNotIn("launch_intent", [e["event"] for e in events])

    def test_cancel_running_process(self):
        self.prepare(["/usr/bin/sleep", "20"])
        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(self.poll)
            deadline = monotonic() + 5
            while self.result()["state"] != "running":
                if monotonic() >= deadline:
                    self.fail("No running attempt observed")
                sleep(0.05)
            cancelled = self.call("alice", self.path + "/cancel", {"revision": 1})
            self.assertEqual(cancelled["state"], "cancelling")
            job.result(timeout=5)
        self.assertEqual(self.result()["result"]["outcome"], "cancelled")

    def test_lost_report_is_not_replayed_and_late_evidence_is_reconciled(self):
        self.prepare(TASK["argv"])
        send = self.worker.send
        lost = []

        def disconnect(token, path, body=None, **kwargs):
            if path.endswith("/report"):
                lost.append((token, path, body))
                raise ConnectionError("lost report")
            return send(token, path, body, **kwargs)

        with patch.object(self.worker, "send", side_effect=disconnect):
            with self.assertRaisesRegex(ConnectionError, "lost report"):
                self.poll()
        self.assertEqual(len(lost), 1)
        self.assertIsNone(self.poll())
        deadline = monotonic() + 36
        while self.result()["state"] != "outcome_unknown":
            if monotonic() >= deadline:
                self.fail("Missing report did not reach outcome_unknown")
            sleep(1)
        self.assertIsNone(self.poll())
        send(*lost[0])
        self.assertEqual(self.result()["result"]["verification"], "passed")
        events = self.call("auditor", self.path + "/events")["events"]
        self.assertEqual(sum(item["event"] == "launch_intent" for item in events), 1)


if __name__ == "__main__":
    unittest.main()

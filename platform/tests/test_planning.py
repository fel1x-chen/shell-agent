"""Run the offline planner fixture through the local API and native Linux worker."""
from base64 import b64decode
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from test_team import PLATFORM, SUBMIT, TASK, TeamAPI, decision, review


@unittest.skipUnless(
    sys.platform == "linux" and os.getenv("SHELL_TEAM_LIVE") == os.getenv("SHELL_TEAM_PLAN_TEST") == "1",
    "Set SHELL_TEAM_LIVE=1 and SHELL_TEAM_PLAN_TEST=1 on Linux with the offline planner fixture.",
)
class Planning(TeamAPI):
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
        (self.snapshot / "app.log").write_bytes(TASK["cases"][0]["input"].encode())

    def alice_cli(self, *args):
        result = subprocess.run(
            [sys.executable, str(PLATFORM / "client/client.py"), *args],
            env={**os.environ, "SHELL_TEAM_TOKEN": self.tokens["alice"]},
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def prepare(self, run, argv):
        self.assertEqual(run["state"], "preparing")
        run_id = run["run_id"]
        self.worker.poll(self.token, self.snapshot, run_id)
        shown = self.call("bob", f"/runs/{run_id}")
        self.assertEqual(shown["state"], "pending_review")
        spec = review.verify(b64decode(shown["review_base64"], validate=True), shown["review_sha256"])
        self.assertEqual((spec["run_id"], spec["revision"]), (run_id, run["revision"]))
        self.assertEqual(review.argv(spec), [str(Path(argv[0]).resolve()), *argv[1:]])
        self.assertEqual(self.worker.jobs(self.token, run_id), [])
        return shown

    def approve_and_verify(self, shown, *changes):
        run_id, revision = shown["run_id"], shown["revision"]
        path = f"/runs/{run_id}"
        self.call("bob", path + "/decisions", decision(shown))
        self.worker.poll(self.token, self.snapshot, run_id)
        result = self.call("alice", path)["result"]
        self.assertEqual((result["outcome"], result["exit_code"], result["verification"]),
                         ("exited", 0, "passed"))
        self.assertEqual(b64decode(result["stdout_base64"], validate=True), b"3\n")
        self.assertEqual((self.snapshot / "app.log").read_bytes(), TASK["cases"][0]["input"].encode())
        events = self.call("auditor", path + "/events")["events"]
        self.assertEqual([(e["event"], e["actor_id"], e["revision"]) for e in events], [
            ("submitted", "alice", 1), ("prepared", "linux-01", 1), *changes,
            ("approved", "bob", revision), ("launch_intent", "linux-01", revision),
            ("reported", "linux-01", revision),
        ])
        self.assertEqual(events[-1]["verification"], "passed")
        self.assertEqual(events[-1]["review_sha256"], shown["review_sha256"])
        audit = json.dumps(events, ensure_ascii=False)
        for marker in ("app.log", "argv", "review_base64", "stdout", "stderr",
                       shown["review_base64"], result["stdout_base64"]):
            self.assertNotIn(marker, audit)

    def test_bilingual_count(self):
        for language, text in TASK["prompts"].items():
            with self.subTest(language=language):
                request = {"workspace_id": "count", "text": text}
                run = self.call("alice", SUBMIT, request, key=uuid4().hex, status=201)
                self.approve_and_verify(self.prepare(run, TASK["argv"]))

    def test_clarification_without_a_run(self):
        request = {"workspace_id": "count", "text": "Count matching lines in app.log."}
        reply = self.call("alice", SUBMIT, request, key=uuid4().hex)
        self.assertEqual(reply, {"operation": "clarify", "message": "Which lines should match?"})

    def test_decline_bash_and_review_direct_revision(self):
        run = self.alice_cli("ask", "--project", "support", "--workspace", "count", "--key", uuid4().hex,
                             "Count the same ERROR records in app.log using Bash.")
        first = self.prepare(run, ["/usr/bin/bash", "-c", shlex.join(TASK["argv"])])
        run_id = run["run_id"]
        decisions = f"/runs/{run_id}/decisions"
        declined = self.call("bob", decisions, decision(first, "decline"))
        self.assertEqual(declined["state"], "declined")
        self.assertEqual(self.worker.jobs(self.token, run_id), [])
        revised = self.alice_cli("revise", run_id, "--revision", "1", "--workspace", "count",
                                 "--", *TASK["argv"])
        self.assertEqual((revised["run_id"], revised["revision"]), (run_id, 2))
        second = self.prepare(revised, TASK["argv"])
        self.assertNotEqual(first["review_sha256"], second["review_sha256"])
        self.call("bob", decisions, decision(first), status=409)
        self.approve_and_verify(second, ("declined", "bob", 1), ("revised", "alice", 2),
                                ("prepared", "linux-01", 2))


if __name__ == "__main__":
    unittest.main()

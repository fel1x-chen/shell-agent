"""Expire only these synthetic runs by advancing one MySQL session's clock."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

from test_runner_api import COUNT, RESULT, RUNNER, preparation
from test_team import PLATFORM, SUBMIT, TeamAPI, decision


@unittest.skipUnless(os.getenv("SHELL_TEAM_PROJECT"), "requires a local Compose test project")
class Retention(TeamAPI):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tokens[RUNNER] = (Path(os.environ["SHELL_TEAM_TOKENS"]) / f"{RUNNER}.jwt").read_text().strip()

    def setUp(self):
        self.key = uuid4().hex
        run = self.call("alice", SUBMIT, COUNT, key=self.key, status=201)
        self.run_id = run["run_id"]
        self.assertRegex(self.run_id, r"^[0-9a-f]{32}$")
        self.path = f"/runs/{self.run_id}"
        self.runner = "/runner" + self.path

    def approve(self, revision=1):
        prepared = preparation(self.run_id, revision)
        self.call(RUNNER, self.runner + "/prepare", prepared)
        self.call("bob", self.path + "/decisions", decision(prepared))
        return {"revision": revision, "review_sha256": prepared["review_sha256"]}

    def sweep(self, hours):
        sql = (PLATFORM / "api/retention.sql").read_text(encoding="utf-8")
        result = subprocess.run([
            "docker", "compose", "-p", os.environ["SHELL_TEAM_PROJECT"],
            "--env-file", "deploy/.local/database.env", "-f", "deploy/compose.yaml",
            "exec", "-T", "mysql", "sh", "-c",
            'MYSQL_PWD="$MYSQL_PASSWORD" mysql -N -B -h 127.0.0.1 -u shell_team shell_team',
        ], cwd=PLATFORM.parent, text=True, check=True, stdout=subprocess.PIPE, timeout=30, input=f"""
            SET @retention_run='{self.run_id}';
            SET TIMESTAMP=UNIX_TIMESTAMP()+{hours}*3600;
            {sql}
            SELECT v.candidate_argv IS NOT NULL, v.review_bytes IS NOT NULL, a.result_json IS NOT NULL
            FROM run_revisions v LEFT JOIN attempts a USING(run_id, revision)
            WHERE v.run_id=@retention_run ORDER BY v.revision;
        """)
        return [tuple(map(int, line.split())) for line in result.stdout.splitlines()]

    def test_expired_report_cannot_be_restored(self):
        claim = self.approve()
        attempt = self.call(RUNNER, self.runner + "/claim", claim)
        report = {**claim, "attempt_id": attempt["attempt_id"], **RESULT}
        self.call(RUNNER, self.runner + "/report", report)
        events = self.call("auditor", self.path + "/events")["events"]
        self.assertEqual(events[2]["event"], "approved")
        self.assertEqual(events[-1]["verification"], "passed")
        for field in ("stdout", "stderr", "review_base64", RESULT["stderr_base64"]):
            self.assertNotIn(field, json.dumps(events))

        self.assertEqual(self.sweep(23), [(1, 1, 1)])
        self.assertEqual(self.call("alice", self.path)["result"], RESULT)
        self.assertEqual(self.sweep(25), [(0, 0, 0)])
        self.call(RUNNER, self.runner + "/report", report, status=409)
        self.call(RUNNER, self.runner + "/claim", claim, status=409)
        self.assertEqual(self.call("auditor", self.path + "/events")["events"], events)
        current = self.call("alice", self.path)
        self.assertEqual(self.call("alice", SUBMIT, COUNT, key=self.key), current)
        self.assertEqual(self.call("bob", self.path), current)
        self.assertTrue(current["payload_expired"])
        for field in ("review_base64", "review_sha256", "result"):
            self.assertNotIn(field, current)
        shown = subprocess.check_output(
            [sys.executable, str(PLATFORM / "client/client.py"), "show", self.run_id],
            env={**os.environ, "SHELL_TEAM_TOKEN": self.tokens["alice"]}, timeout=15,
        )
        self.assertEqual(json.loads(shown), {
            "run_id": self.run_id, "revision": 1, "state": "exited", "payload_expired": True,
        })

    def test_expired_approval_and_superseded_revision(self):
        self.approve()
        self.call("alice", self.path + "/revisions", {**COUNT, "revision": 1})
        self.assertEqual(self.sweep(25), [(0, 0, 0), (1, 0, 0)])
        claim = self.approve(2)
        self.assertEqual(self.sweep(25), [(0, 0, 0), (0, 0, 0)])
        self.call(RUNNER, self.runner + "/claim", claim, status=409)
        self.assertEqual(self.call(RUNNER, f"/runner/jobs?run_id={self.run_id}")["jobs"], [])
        revised = self.call("alice", self.path + "/revisions", {**COUNT, "revision": 2})
        self.assertNotIn("payload_expired", revised)
        self.assertEqual((revised["revision"], revised["state"]), (3, "preparing"))
        self.call("alice", self.path + "/cancel", {"revision": 3})


if __name__ == "__main__":
    unittest.main()

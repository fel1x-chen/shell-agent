"""Exercise the local runner protocol with synthetic reviews and process results."""
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Barrier
import unittest
from uuid import uuid4

from test_team import PROPOSAL, SUBMIT, TASK, TeamAPI, decision, review


RUNNER = "linux-01"
COUNT = {**PROPOSAL, "workspace_id": "count"}
ASSIGNMENT = {
    "project_id": "support", "runner_id": RUNNER,
    "snapshot_id": sha256(TASK["cases"][0]["input"].encode()).hexdigest(),
    "policy_version": "p2", "timeout_seconds": 10,
}
RESULT = {
    "outcome": "exited", "exit_code": 0, "verification": "passed", "truncated": False,
    "stdout_base64": b64encode(b"3\n").decode(),
    "stderr_base64": b64encode(b"private diagnostic").decode(),
}


def preparation(run_id, revision=1, **changes):
    raw = review.encode({
        **ASSIGNMENT, "run_id": run_id, "revision": revision, "version": 1,
        "executable": "/usr/bin/mawk", "executable_sha256": sha256(b"synthetic mawk").hexdigest(),
        "args": TASK["argv"][1:], "script": None, "cwd": "/workspace", "access": "read-only",
        "network": "none", **changes,
    })
    return {"revision": revision, "review_base64": b64encode(raw).decode(),
            "review_sha256": sha256(raw).hexdigest()}


class RunnerAPI(TeamAPI):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tokens[RUNNER] = (Path(os.environ["SHELL_TEAM_TOKENS"]) / f"{RUNNER}.jwt").read_text().strip()

    def submit(self):
        run = self.call("alice", SUBMIT, COUNT, key=uuid4().hex, status=201)
        self.assertEqual(run["state"], "preparing")
        return run["run_id"]

    def jobs(self, run_id):
        return self.call(RUNNER, f"/runner/jobs?run_id={run_id}")["jobs"]

    def runner(self, run_id, action, body, status=200):
        return self.call(RUNNER, f"/runner/runs/{run_id}/{action}", body, status=status)

    def approve(self, run_id, revision=1):
        prepared = preparation(run_id, revision)
        self.runner(run_id, "prepare", prepared)
        shown = self.call("bob", f"/runs/{run_id}")
        self.assertEqual(shown["state"], "pending_review")
        self.assertEqual({k: shown[k] for k in prepared}, prepared)
        self.call("bob", f"/runs/{run_id}/decisions", decision(shown))
        return {"revision": revision, "review_sha256": shown["review_sha256"]}

    def test_separate_identities_and_review_only_workspace(self):
        run = self.call("alice", SUBMIT, PROPOSAL, key=uuid4().hex, status=201)
        run_id = run["run_id"]
        path = f"/runs/{run_id}"
        self.call(RUNNER, path, status=401)
        self.call("alice", "/runner/jobs", status=401)
        shown = self.call("bob", path)
        self.call("bob", path + "/decisions", decision(shown))
        claim = {"revision": 1, "review_sha256": shown["review_sha256"]}
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "prepare", {**claim, "review_base64": shown["review_base64"]}, 404)
        self.runner(run_id, "claim", claim, 404)

    def test_preparation_must_match_the_assignment_and_command(self):
        run_id = self.submit()
        job, = self.jobs(run_id)
        expected = {**ASSIGNMENT, "action": "prepare", "run_id": run_id, "revision": 1, "argv": TASK["argv"]}
        self.assertEqual({k: job[k] for k in expected}, expected)
        valid = preparation(run_id)
        self.call("alice", f"/runner/runs/{run_id}/prepare", valid, status=401)
        self.runner(run_id, "prepare", {**valid, "review_sha256": "0" * 64}, 400)
        noncanonical = b64decode(valid["review_base64"]) + b"\n"
        self.runner(run_id, "prepare", {
            "revision": 1, "review_base64": b64encode(noncanonical).decode(),
            "review_sha256": sha256(noncanonical).hexdigest(),
        }, 400)
        for field, value in (
            ("project_id", "research"), ("runner_id", "linux-02"), ("snapshot_id", "0" * 64),
            ("policy_version", "p0"), ("timeout_seconds", 60), ("executable", "/usr/bin/printf"),
            ("args", [TASK["argv"][1], "other.log"]),
        ):
            with self.subTest(field=field):
                self.runner(run_id, "prepare", preparation(run_id, **{field: value}), 409)
        self.runner(run_id, "prepare", preparation(uuid4().hex), 409)
        self.runner(run_id, "prepare", {"revision": 1, "error": "preparation_failed"})
        self.assertEqual(self.call("alice", f"/runs/{run_id}")["state"], "preparation_failed")
        self.assertEqual(self.jobs(run_id), [])

    def test_pending_and_declined_reviews_cannot_launch(self):
        run_id = self.submit()
        prepared = preparation(run_id)
        self.runner(run_id, "prepare", prepared)
        claim = {"revision": 1, "review_sha256": prepared["review_sha256"]}
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "claim", claim, 409)
        self.call("bob", f"/runs/{run_id}/decisions", decision(prepared, "decline"))
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "claim", claim, 409)

    def test_stale_claim_and_failed_preflight(self):
        run_id = self.submit()
        old = self.approve(run_id)
        self.call("alice", f"/runs/{run_id}/revisions", {**COUNT, "revision": 1})
        self.runner(run_id, "prepare", preparation(run_id), 409)
        self.runner(run_id, "claim", old, 409)
        new = self.approve(run_id, 2)
        self.runner(run_id, "claim", {**old, "revision": 2}, 409)
        self.runner(run_id, "claim", {**new, "revision": 1}, 409)
        self.runner(run_id, "claim", {**new, "error": "preflight_failed"})
        self.assertEqual(self.call("alice", f"/runs/{run_id}")["state"], "preflight_failed")
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "claim", new, 409)

    def test_cancel_before_claim(self):
        run_id = self.submit()
        claim = self.approve(run_id)
        cancelled = self.call("alice", f"/runs/{run_id}/cancel", {"revision": 1})
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "claim", claim, 409)

    def test_cancel_requires_observed_termination(self):
        run_id = self.submit()
        claim = self.approve(run_id)
        attempt = self.runner(run_id, "claim", claim)["attempt_id"]
        self.call("alice", f"/runs/{run_id}/cancel", {"revision": 1})
        self.assertEqual(self.call("alice", f"/runs/{run_id}")["state"], "cancelling")
        job, = self.jobs(run_id)
        self.assertEqual((job["action"], job["attempt_id"]), ("cancel", attempt))
        self.runner(run_id, "report", {
            **claim, "attempt_id": attempt, "outcome": "cancelled", "exit_code": None,
            "stdout_base64": "", "stderr_base64": "", "truncated": False, "verification": "unmeasured",
        })
        self.assertEqual(self.call("alice", f"/runs/{run_id}")["state"], "cancelled")
        self.assertEqual(self.jobs(run_id), [])

    def test_claim_race_and_report_retry(self):
        run_id = self.submit()
        claim = self.approve(run_id)
        job, = self.jobs(run_id)
        expected = {"action": "claim", "run_id": run_id, **preparation(run_id)}
        self.assertEqual({k: job[k] for k in expected}, expected)
        path = f"/runs/{run_id}"
        self.call("alice", "/runner" + path + "/claim", claim, status=401)
        ready = Barrier(2, timeout=5)

        def race():
            ready.wait()
            return self.http(RUNNER, "/runner" + path + "/claim", claim)

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(race) for _ in range(2)]
            responses = [request.result() for request in requests]
        self.assertCountEqual([code for code, _ in responses], [200, 409])
        winner = json.loads(dict(responses)[200])
        self.assertEqual(winner["state"], "running")
        self.assertNotIn(b"attempt_id", dict(responses)[409])
        self.assertEqual(self.jobs(run_id), [])
        self.runner(run_id, "claim", claim, 409)
        report = {**claim, "attempt_id": winner["attempt_id"], **RESULT}
        self.call("alice", "/runner" + path + "/report", report, status=401)
        for wrong in ({"attempt_id": uuid4().hex}, {"revision": 2}, {"review_sha256": "0" * 64}):
            self.runner(run_id, "report", {**report, **wrong}, 409)
        self.runner(run_id, "report", report)
        self.runner(run_id, "report", report)
        self.runner(run_id, "report", {**report, "stderr_base64": ""}, 409)
        self.runner(run_id, "claim", claim, 409)
        self.assertEqual(self.call("alice", path)["result"], RESULT)
        reviewer = self.call("bob", path)
        self.assertNotIn("result", reviewer)
        events = self.call("auditor", path + "/events")["events"]
        self.assertEqual([event["event"] for event in events],
                         ["submitted", "prepared", "approved", "launch_intent", "reported"])
        self.assertEqual([event["actor_id"] for event in events[-2:]], [RUNNER, RUNNER])
        self.assertNotIn(job["review_base64"], json.dumps(events))
        for marker in ("stdout", "stderr", "private diagnostic", RESULT["stderr_base64"]):
            self.assertNotIn(marker, json.dumps([reviewer, events]))

    def test_output_limits_and_independent_verification(self):
        run_id = self.submit()
        claim = self.approve(run_id)
        attempt = self.runner(run_id, "claim", claim)["attempt_id"]
        report = {**claim, "attempt_id": attempt, **RESULT}
        oversized = b64encode(b"x" * 8193).decode()
        wrong = b64encode(b"3").decode()
        for change in ({"stdout_base64": wrong}, {"exit_code": 1}, {"truncated": True},
                       {"stdout_base64": oversized, "verification": "failed"}, {"stderr_base64": oversized}):
            with self.subTest(field=next(iter(change))):
                self.runner(run_id, "report", {**report, **change}, 400)
        result = {**RESULT, "stdout_base64": wrong, "verification": "failed",
                  "stderr_base64": b64encode(b"x" * 8192).decode()}
        self.runner(run_id, "report", {**report, **result})
        shown = self.call("alice", f"/runs/{run_id}")
        self.assertEqual(shown["state"], "exited")
        self.assertEqual(shown["result"], result)


if __name__ == "__main__":
    unittest.main()

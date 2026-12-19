"""Exercise the local team API with the seeded projects and synthetic JWTs."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
import unittest
from urllib.parse import urlsplit
from uuid import uuid4


PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "runner"))
import review


TASK = json.loads((PLATFORM / "contracts/log-count.json").read_text(encoding="utf-8"))
SUBMIT = "/projects/support/runs"
PROPOSAL = {"workspace_id": "logs", "argv": TASK["argv"]}


def decision(run, choice="approve"):
    return {"revision": run["revision"], "review_sha256": run["review_sha256"], "decision": choice}


class TeamAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = urlsplit(os.environ.get("SHELL_TEAM_URL", "http://127.0.0.1:8080"))
        if cls.url.scheme != "http" or cls.url.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Use a loopback HTTP address for the test API")
        directory = Path(os.environ["SHELL_TEAM_TOKENS"])
        users = ("alice", "bob", "carol", "admin", "auditor", "mallory", "expired")
        cls.tokens = {user: (directory / f"{user}.jwt").read_text().strip() for user in users}
        prefix, signature = cls.tokens["alice"].rsplit(".", 1)
        first = "B" if signature[0] == "A" else "A"
        cls.tokens["tampered"] = f"{prefix}.{first}{signature[1:]}"

    def http(self, actor, path, body=None, key=None):
        headers = {"Content-Type": "application/json"}
        if actor:
            headers["Authorization"] = f"Bearer {self.tokens[actor]}"
        if key:
            headers["Idempotency-Key"] = key
        data = json.dumps(body).encode() if body is not None else None
        with closing(HTTPConnection(self.url.hostname, self.url.port, timeout=10)) as conn:
            conn.request("GET" if body is None else "POST", "/v1" + path, data, headers)
            with conn.getresponse() as response:
                return response.status, response.read()

    def call(self, actor, path, body=None, *, key=None, status=200):
        code, data = self.http(actor, path, body, key)
        self.assertEqual(code, status, f"{actor} {path}")
        if code < 400:
            return json.loads(data)


class TeamReview(TeamAPI):
    def test_inbox_requires_project_review_and_excludes_self(self):
        path = self.submit()
        inbox = "/projects/support/inbox"
        for actor in ("mallory", "auditor", "admin"):
            self.call(actor, inbox, status=403)
        item = {"run_id": path.split("/")[-1], "revision": 1, "requester_id": "alice"}
        self.assertNotIn(item, self.call("alice", inbox)["runs"])
        self.assertEqual(self.call("bob", inbox)["runs"][0], item)
        self.call("bob", path + "/decisions", decision(self.inspect_run(path), "decline"))
        self.assertNotIn(item, self.call("bob", inbox)["runs"])

    def submit(self, key=None):
        run = self.call("alice", SUBMIT, PROPOSAL, key=key or uuid4().hex, status=201)
        self.assertEqual((run["revision"], run["state"]), (1, "pending_review"))
        return f"/runs/{run['run_id']}"

    def inspect_run(self, path, actor="bob"):
        run = self.call(actor, path)
        self.assertEqual(f"/runs/{run['run_id']}", path)
        self.assertEqual((run["requester_id"], run["project_id"]), ("alice", "support"))
        raw = b64decode(run["review_base64"], validate=True)
        spec = review.verify(raw, run["review_sha256"])
        self.assertEqual(review.argv(spec), TASK["argv"])
        for field in ("run_id", "project_id", "revision"):
            self.assertEqual(spec[field], run[field])
        return run

    def check_events(self, path, *expected):
        audit = self.call("auditor", path + "/events")
        events = audit["events"]
        self.assertEqual(
            [(e["event"], e["actor_id"], e["revision"], e["review_sha256"]) for e in events],
            [(event, actor, run["revision"], run["review_sha256"]) for event, actor, run in expected],
        )
        text = json.dumps(audit)
        for marker in ("argv", "review_base64", "stdout", "stderr", "app.log", "print n+0"):
            self.assertNotIn(marker, text)
        for _, _, run in expected:
            self.assertNotIn(run["review_base64"], text)

    def test_authentication(self):
        for actor in (None, "expired", "tampered"):
            with self.subTest(actor=actor):
                self.call(actor, SUBMIT, PROPOSAL, key=uuid4().hex, status=401)

    def test_cli_round_trip(self):
        def cli(actor, *args):
            result = subprocess.run(
                [sys.executable, str(PLATFORM / "client/client.py"), *args],
                env={**os.environ, "SHELL_TEAM_TOKEN": self.tokens[actor]},
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        args = ["submit", "--project", "support", "--workspace", "logs", "--key", uuid4().hex, "--", *TASK["argv"]]
        submitted = cli("alice", *args)
        self.assertEqual(cli("alice", *args), submitted)
        run_id = submitted["run_id"]
        shown = cli("bob", "show", run_id)
        self.assertEqual(shown["argv"], TASK["argv"])
        result = cli("bob", "decide", run_id, "--revision", str(shown["revision"]),
                     "--digest", shown["review_sha256"], "--decision", "approve")
        self.assertEqual(result["state"], "approved")
        events = cli("auditor", "events", run_id)["events"]
        self.assertEqual([e["event"] for e in events], ["submitted", "approved"])

    def test_retry_and_conflicting_input(self):
        key = uuid4().hex
        self.call("alice", SUBMIT, PROPOSAL, status=400)
        self.call("alice", SUBMIT, {**PROPOSAL, "text": TASK["prompts"]["en"]}, key=key, status=400)
        path = self.submit(key)
        retry = self.call("alice", SUBMIT, PROPOSAL, key=key)
        self.assertEqual(f"/runs/{retry['run_id']}", path)
        changed = {**PROPOSAL, "argv": [*TASK["argv"][:-1], "other.log"]}
        self.call("alice", SUBMIT, changed, key=key, status=409)
        self.call("alice", SUBMIT, changed, key=uuid4().hex, status=400)
        run = self.inspect_run(path, "alice")
        self.check_events(path, ("submitted", "alice", run))

    def test_project_and_role_checks(self):
        for actor in ("mallory", "bob"):
            self.call(actor, SUBMIT, PROPOSAL, key=uuid4().hex, status=403)
        path = self.submit()
        run = self.inspect_run(path)
        self.call("mallory", path, status=404)
        self.call("mallory", path + "/events", status=404)
        self.call("mallory", path + "/decisions", decision(run), status=404)
        self.call("mallory", path + "/revisions", {**PROPOSAL, "revision": 1}, status=404)
        self.call("mallory", path + "/cancel", {"revision": 1}, status=404)
        self.call("auditor", path, status=404)
        self.call("alice", path + "/events", status=403)
        self.call("bob", path + "/revisions", {**PROPOSAL, "revision": 1}, status=403)
        self.call("bob", path + "/cancel", {"revision": 1}, status=403)
        for actor in ("alice", "admin"):
            self.call(actor, path + "/decisions", decision(run), status=403)
        self.assertEqual(self.call("alice", path)["state"], "pending_review")
        self.check_events(path, ("submitted", "alice", run))

    def test_revise_and_reject_stale_approval(self):
        path = self.submit()
        old = self.inspect_run(path)
        approved = self.call("bob", path + "/decisions", decision(old))
        self.assertEqual(approved["state"], "approved")
        replacement = {**PROPOSAL, "revision": 1}
        self.call("alice", path + "/revisions", replacement)
        new = self.inspect_run(path)
        self.assertEqual((new["revision"], new["state"]), (2, "pending_review"))
        self.assertNotEqual(old["review_sha256"], new["review_sha256"])
        self.call("alice", path + "/revisions", replacement, status=409)
        self.call("alice", path + "/cancel", {"revision": 1}, status=409)
        self.call("bob", path + "/decisions", decision(old), status=409)
        self.call("bob", path + "/decisions", {**decision(new), "revision": 1}, status=409)
        self.call("bob", path + "/decisions", {**decision(old), "revision": 2}, status=409)
        self.call("carol", path + "/decisions", decision(new, "decline"))
        self.assertEqual(self.call("alice", path)["state"], "declined")
        self.check_events(path, ("submitted", "alice", old), ("approved", "bob", old),
                          ("revised", "alice", new), ("declined", "carol", new))

    def test_cancel_before_decision(self):
        path = self.submit()
        run = self.inspect_run(path)
        self.call("alice", path + "/cancel", {"revision": 1})
        self.call("bob", path + "/decisions", decision(run), status=409)
        self.assertEqual(self.call("alice", path)["state"], "cancelled")
        self.check_events(path, ("submitted", "alice", run), ("cancelled", "alice", run))

    def test_concurrent_decisions(self):
        path = self.submit()
        run = self.inspect_run(path)
        ready = Barrier(2, timeout=5)

        def decide(actor, choice):
            ready.wait()
            return self.http(actor, path + "/decisions", decision(run, choice))

        with ThreadPoolExecutor(max_workers=2) as pool:
            bob = pool.submit(decide, "bob", "approve")
            carol = pool.submit(decide, "carol", "decline")
            results = [bob.result(), carol.result()]
        codes = [status for status, _ in results]
        self.assertCountEqual(codes, [200, 409])
        winner = codes.index(200)
        actor, state = [("bob", "approved"), ("carol", "declined")][winner]
        self.assertEqual(json.loads(results[winner][1])["state"], state)
        self.assertEqual(self.call("alice", path)["state"], state)
        self.check_events(path, ("submitted", "alice", run), (state, actor, run))


if __name__ == "__main__":
    unittest.main()

from base64 import b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest


CLI = Path(__file__).with_name("client.py")
FIXTURES = CLI.parents[1] / "contracts" / "review.json"
REVIEWS = json.loads(FIXTURES.read_text(encoding="utf-8"))["valid"]
TASK = json.loads(FIXTURES.with_name("log-count.json").read_text(encoding="utf-8"))
TOKEN = "synthetic-client-token"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.requests.append((self.command, self.path, self.headers, json.loads(raw) if raw else None))
        self.send_response(self.server.status)
        if self.server.status == 302 and self.path != "/redirected":
            self.send_header("Location", "/redirected")
        self.end_headers()
        self.wfile.write(json.dumps(self.server.reply).encode())

    do_POST = do_GET

    def log_message(self, *args):
        pass


class TestClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = HTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(cls.api.server_close)
        thread = threading.Thread(target=cls.api.serve_forever, args=(0.05,))
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.api.shutdown)

    def setUp(self):
        self.api.requests = []
        self.api.status = 200
        self.api.reply = {"run_id": "run-1", "revision": 1, "state": "pending_review"}

    def call(self, *args, error=None, url=None, token=TOKEN):
        env = dict(os.environ, SHELL_TEAM_TOKEN=token,
                   SHELL_TEAM_URL=url or f"http://127.0.0.1:{self.api.server_port}")
        result = subprocess.run([sys.executable, "-B", CLI, *args], env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertEqual(result.stdout, "")
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.isascii())
        return json.loads(result.stdout)

    def test_submit_preserves_arguments_and_idempotency_key(self):
        argv = [*REVIEWS[4]["argv"], "--", "-n"]
        self.api.status = 201
        reply = self.call("submit", "--project", "support", "--workspace", "logs",
                          "--key", "k1", "--", *argv)
        self.assertEqual(reply, self.api.reply)
        (method, path, headers, body), = self.api.requests
        self.assertEqual((method, path), ("POST", "/v1/projects/support/runs"))
        self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
        self.assertEqual(headers["Idempotency-Key"], "k1")
        self.assertEqual(body, {"workspace_id": "logs", "argv": argv})

    def test_ask_sends_only_text_and_workspace(self):
        self.api.status = 201
        self.api.reply["state"] = "preparing"
        for language, text in TASK["prompts"].items():
            result = self.call("ask", "--project", "support", "--workspace", "count",
                               "--key", language, text)
            self.assertEqual(result, self.api.reply)
            method, path, headers, body = self.api.requests[-1]
            self.assertEqual((method, path), ("POST", "/v1/projects/support/runs"))
            self.assertEqual(headers["Idempotency-Key"], language)
            self.assertEqual(body, {"workspace_id": "count", "text": text})

    def test_ask_returns_messages_without_fabricating_a_run(self):
        args = ("ask", "--project", "support", "--workspace", "count", "--key", "k1", "Count lines")
        for operation, message in (("clarify", "请指定文件。"), ("unsupported", "Outside this workspace.")):
            self.api.reply = {"operation": operation, "message": message}
            self.assertEqual(self.call(*args), self.api.reply)
        self.api.reply = {"operation": "command", "argv": TASK["argv"]}
        self.call(*args, error="Invalid planner response")
        self.api.reply = {"run_id": "run-1", "revision": 1, "state": "unexpected"}
        self.call(*args, error="Invalid run status")
        self.assertEqual(len(self.api.requests), 4)

    def test_revise_sends_literal_correction_at_explicit_revision(self):
        args = ("revise", "run-1", "--workspace", "count")
        self.call(*args, "--", *TASK["argv"], error="--revision")
        self.api.reply.update(revision=2, state="preparing")
        result = self.call(*args, "--revision", "1", "--", *TASK["argv"])
        self.assertEqual(result, self.api.reply)
        (method, path, headers, body), = self.api.requests
        self.assertEqual((method, path), ("POST", "/v1/runs/run-1/revisions"))
        self.assertNotIn("Idempotency-Key", headers)
        self.assertEqual(body, {"revision": 1, "workspace_id": "count", "argv": TASK["argv"]})

    def set_review(self, case):
        spec = json.loads(case["review"])
        self.api.reply.update(run_id=spec["run_id"], revision=spec["revision"],
                              project_id=spec["project_id"], requester_id="alice",
                              review_base64=b64encode(case["review"].encode()).decode(),
                              review_sha256=case["review_sha256"])
        return spec

    def test_show_verifies_then_displays_direct_and_script_argv(self):
        for case in REVIEWS:
            spec = self.set_review(case)
            reply = self.call("show", spec["run_id"])
            self.assertEqual(reply["argv"], case["argv"])
            self.assertEqual(reply["review_sha256"], case["review_sha256"])
            for key in ("project_id", "run_id", "revision", "runner_id", "snapshot_id", "cwd",
                        "access", "network", "timeout_seconds", "executable_sha256", "policy_version"):
                self.assertEqual(reply[key], spec[key])

    def test_show_rejects_invalid_bytes_and_mismatched_identity(self):
        raw = REVIEWS[0]["review"].encode()
        self.set_review(REVIEWS[0])
        original = self.api.reply
        for change in ({"review_base64": "!" + original["review_base64"]},
                       {"review_sha256": REVIEWS[1]["review_sha256"]},
                       {"review_base64": b64encode(raw + b"\n").decode(),
                        "review_sha256": sha256(raw + b"\n").hexdigest()}):
            self.api.reply = original | change
            self.call("show", "run-1", error="Review verification failed")
        for change in ({"revision": True}, {"revision": 2}, {"run_id": "other"},
                       {"project_id": "other"}, {"state": "unexpected"}):
            self.api.reply = original | change
            self.call("show", "run-1", error="do not match")
        self.api.reply = original
        self.call("show", "other", error="do not match")

    def test_show_distinguishes_verification_from_zero_exit(self):
        self.set_review(REVIEWS[0])
        self.api.reply["state"] = "outcome_unknown"
        self.assertNotIn("result", self.call("show", "run-1"))
        self.api.reply["state"] = "exited"
        for output, verification in (("3\n", "passed"), ("4\n", "failed")):
            self.api.reply["result"] = {
                "outcome": "exited", "exit_code": 0, "verification": verification,
                "truncated": False, "stdout_base64": b64encode(output.encode()).decode(),
                "stderr_base64": "", "extra": TOKEN,
            }
            self.assertEqual(self.call("show", "run-1")["result"], {
                "outcome": "exited", "exit_code": 0, "verification": verification,
                "truncated": False, "stdout": output, "stderr": "",
            })
        self.api.reply["result"]["verification"] = "unexpected"
        self.call("show", "run-1", error="Invalid run evidence")

    def test_cancel_uses_current_revision_before_or_after_claim(self):
        self.api.reply["state"] = "preparing"
        self.assertEqual(self.call("show", "run-1"), self.api.reply)
        for state in ("cancelled", "cancelling"):
            self.api.reply["state"] = state
            result = self.call("cancel", "run-1", "--revision", "1")
            self.assertEqual(result, self.api.reply)
            method, path, _, body = self.api.requests[-1]
            self.assertEqual((method, path, body), ("POST", "/v1/runs/run-1/cancel", {"revision": 1}))

    def test_decide_requires_explicit_review_and_never_fetches_latest(self):
        digest = REVIEWS[1]["review_sha256"]
        args = ("decide", "run-1", "--decision", "approve")
        self.call(*args, "--digest", digest, error="--revision")
        self.call(*args, "--revision", "2", error="--digest")
        self.call(*args, "--revision", "2", "--digest", "bad", error="SHA-256")
        self.assertFalse(self.api.requests)
        for decision in ("approve", "decline"):
            self.api.requests.clear()
            self.api.reply.update(revision=2, state=decision + "d")
            result = self.call("decide", "run-1", "--decision", decision, "--revision", "2",
                               "--digest", digest)
            self.assertEqual(result, self.api.reply)
            (method, path, _, body), = self.api.requests
            self.assertEqual((method, path), ("POST", "/v1/runs/run-1/decisions"))
            self.assertEqual(body, {"revision": 2, "decision": decision, "review_sha256": digest})

    def test_events_show_only_audit_fields(self):
        event = {"sequence": 1, "actor_id": "linux-01", "event": "reported", "revision": 2,
                 "outcome": "exited", "verification": "passed", "review_sha256": REVIEWS[1]["review_sha256"]}
        self.api.reply = {"events": [{**event, "text": TOKEN, "argv": TASK["argv"], "stdout": "3\n"}]}
        self.assertEqual(self.call("events", "run-1"), {"events": [event]})
        self.assertEqual(self.api.requests[0][:2], ("GET", "/v1/runs/run-1/events"))

    def test_no_token_disclosure_or_redirects(self):
        self.call("events", "run-1", token="", error="SHELL_TEAM_TOKEN")
        self.call("events", "run-1", url="http://example.invalid", error="HTTPS")
        self.assertFalse(self.api.requests)
        self.api.reply = {"error": TOKEN}
        for status in (302, 409):
            self.api.status = status
            self.call("events", "run-1", error=f"HTTP {status}")
        self.assertEqual(len(self.api.requests), 2)
        self.api.status = 200
        self.call("submit", "--project", "support", "--workspace", "logs", "--key", "k2",
                  "--", *REVIEWS[0]["argv"], error="response")

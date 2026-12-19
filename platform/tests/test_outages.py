"""Stop individual dependencies in a disposable Compose project with the fixture planner."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
from time import monotonic, sleep
import unittest
from uuid import uuid4

from test_runner_api import COUNT, RUNNER, preparation
from test_team import SUBMIT, TASK, TeamAPI, decision


@unittest.skipUnless(os.getenv("SHELL_TEAM_OUTAGE_TEST") == "1", "Stops local demo services.")
class Outages(TeamAPI):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = os.environ["SHELL_TEAM_PROJECT"]
        cls.tokens[RUNNER] = (Path(os.environ["SHELL_TEAM_TOKENS"]) / "linux-01.jwt").read_text().strip()

    def service(self, name, action):
        container = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + self.project,
             "--filter", "label=com.docker.compose.service=" + name], text=True)
        target, = container.splitlines()
        subprocess.run(["docker", action, target], check=True, stdout=subprocess.DEVNULL)
        if action != "stop":
            deadline = monotonic() + 75
            while subprocess.check_output(["docker", "inspect", "--format", "{{.State.Health.Status}}",
                                           target], text=True).strip() != "healthy":
                if monotonic() >= deadline:
                    self.fail(f"{name} did not recover")
                sleep(1)

    def test_relay_recovers_committed_approval(self):
        run = self.call("alice", SUBMIT, COUNT, key=uuid4().hex, status=201)
        rid = run["run_id"]
        path = "/runs/" + rid
        self.call(RUNNER, "/runner" + path + "/prepare", preparation(rid))
        shown = self.call("bob", path)

        def published():
            result = subprocess.run([
                "docker", "compose", "-p", self.project, "--env-file", "deploy/.local/database.env",
                "-f", "deploy/compose.yaml", "exec", "-T", "mysql", "sh", "-c",
                'MYSQL_PWD="$MYSQL_PASSWORD" mysql -N -h 127.0.0.1 -u shell_team shell_team'],
                input=f"SELECT published_at IS NOT NULL FROM outbox WHERE run_id='{rid}';\n",
                text=True, capture_output=True, check=True)
            return result.stdout.strip()

        self.service("rabbitmq", "stop")
        try:
            self.call("bob", path + "/decisions", decision(shown))
            self.assertEqual(published(), "0")
        finally:
            self.service("rabbitmq", "start")
        deadline = monotonic() + 75
        while published() != "1":
            if monotonic() > deadline:
                self.fail("Publisher did not recover the committed decision")
            sleep(1)
        self.assertEqual(self.call("alice", path)["state"], "approved")
        self.call("alice", path + "/cancel", {"revision": 1})

    def test_quota_and_redis_loss(self):
        # This demo has volatile counters. Start from a fresh window.
        self.service("redis", "restart")
        text = {"workspace_id": "count", "text": next(iter(TASK["prompts"].values()))}
        key = uuid4().hex
        run = self.call("alice", SUBMIT, text, key=key, status=201)
        prompt = {"workspace_id": "count", "text": "Count matching lines in app.log."}
        with ThreadPoolExecutor(max_workers=12) as pool:
            responses = list(pool.map(lambda _: self.http("alice", SUBMIT, prompt, uuid4().hex)[0], range(32)))
        self.assertEqual(sorted(responses), [200] * 19 + [429] * 13)
        self.assertEqual(self.call("alice", SUBMIT, text, key=key)["run_id"], run["run_id"])
        self.service("redis", "stop")
        try:
            self.call("alice", SUBMIT, text, key=uuid4().hex, status=503)
            for item in (run, self.call("alice", SUBMIT, COUNT, key=uuid4().hex, status=201)):
                path = "/runs/" + item["run_id"]
                self.call("alice", path + "/cancel", {"revision": 1})
                self.assertEqual(self.call("alice", path)["state"], "cancelled")
        finally:
            self.service("redis", "start")


if __name__ == "__main__":
    unittest.main()

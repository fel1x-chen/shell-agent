"""Exercise a disposable fixture deployment with no running worker."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from time import monotonic, sleep
import unittest
from urllib.parse import urlencode
from uuid import uuid4

from test_runner_api import COUNT, RESULT, RUNNER, preparation
from test_team import SUBMIT, TeamAPI, decision


def get(port, path):
    with closing(HTTPConnection("127.0.0.1", port, timeout=4)) as conn:
        conn.request("GET", path)
        with conn.getresponse() as response:
            if response.status != 200:
                raise AssertionError(f"HTTP {response.status} on {path}")
            return json.loads(response.read())


def alerts():
    return {item["labels"]["alertname"] for item in get(19090, "/api/v1/alerts")["data"]["alerts"]
            if item["state"] == "firing"}


def wait_for(condition, seconds):
    deadline = monotonic() + seconds
    while not condition():
        if monotonic() >= deadline:
            raise AssertionError(f"Alert transition timed out. Active alerts: {alerts()}")
        sleep(2)


@unittest.skipUnless(os.getenv("SHELL_TEAM_MONITOR_TEST") == "1", "Requires the local monitoring overlay.")
class Monitoring(TeamAPI):
    def approved(self):
        rid = self.call("alice", SUBMIT, COUNT, key=uuid4().hex, status=201)["run_id"]
        path = "/runs/" + rid
        prepared = preparation(rid)
        self.call(RUNNER, "/runner" + path + "/prepare", prepared)
        self.call("bob", path + "/decisions", decision(self.call("bob", path)))
        return path, {"revision": 1, "review_sha256": prepared["review_sha256"]}

    def test_trigger_and_recover(self):
        self.tokens[RUNNER] = (Path(os.environ["SHELL_TEAM_TOKENS"]) / "linux-01.jwt").read_text().strip()
        dashboard = get(13000, "/api/dashboards/uid/shell-team")
        self.assertFalse(dashboard["meta"]["canEdit"])
        self.assertGreaterEqual(len(dashboard["dashboard"]["panels"]), 3)
        query = urlencode({"query": 'count_over_time(shell_team_planner_requests_total{outcome="failure"}[1m])'})
        def ready():
            samples = get(19090, "/api/v1/query?" + query)["data"]["result"]
            return samples and float(samples[0]["value"][1]) >= 2

        wait_for(ready, 30)
        self.assertEqual(alerts(), set())
        queued, _ = self.approved()
        running, claim = self.approved()
        attempt = self.call(RUNNER, "/runner" + running + "/claim", claim)
        self.call("alice", SUBMIT, {"workspace_id": "count", "text": "Simulate a provider timeout."},
                  status=502, key=uuid4().hex)
        expected = {"ShellTeamWorkerDelayed", "ShellTeamOutcomeUnknown", "ShellTeamPlannerFailure"}
        wait_for(lambda: expected.issubset(alerts()), 55)
        self.assertEqual(self.call("alice", running)["state"], "outcome_unknown")
        self.call("alice", queued + "/cancel", {"revision": 1})
        self.call(RUNNER, "/runner" + running + "/report",
                  {**claim, **RESULT, "attempt_id": attempt["attempt_id"]})
        wait_for(lambda: not alerts(), 65)
        self.assertTrue(ready())


if __name__ == "__main__":
    unittest.main()

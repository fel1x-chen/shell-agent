"""Offline ASGI fixture for the team walkthrough. Excluded from the service image."""
import json
import os
from pathlib import Path
import shlex

import httpx

from service import create_app


TASK = json.loads((Path(__file__).parents[1] / "contracts/log-count.json").read_text(encoding="utf-8"))
ANSWERS = {
    **{text: {"operation": "command", "argv": TASK["argv"]} for text in TASK["prompts"].values()},
    "Count matching lines in app.log.": {"operation": "clarify", "message": "Which lines should match?"},
    "Count the same ERROR records in app.log using Bash.": {
        "operation": "command", "argv": ["/usr/bin/bash", "-c", shlex.join(TASK["argv"])],
    },
}


def reply(request):
    task = json.loads(json.loads(request.content)["messages"][-1]["content"])
    if task["text"] == "Simulate a provider timeout.":
        raise httpx.ReadTimeout("Fixture timeout", request=request)
    answer = ANSWERS.get(task["text"], {"operation": "unsupported", "message": "Outside the test fixture."})
    message = {"role": "assistant", "content": json.dumps(answer)}
    return httpx.Response(200, json={"choices": [{"message": message}]})


app = create_app({"TEAM_PLANNER_TOKEN": os.environ["TEAM_PLANNER_TOKEN"], "TEAM_PLANNER_API_KEY": "synthetic"},
                 httpx.MockTransport(reply))

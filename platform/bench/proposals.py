"""Collect one first proposal per frozen prompt. Never execute a reply."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sys
from time import perf_counter

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "planner"))
from service import AWK, create_app


async def collect():
    token = secrets.token_urlsafe()
    model = "deepseek-flash"
    config = {"TEAM_PLANNER_PROVIDER": "deepseek", "TEAM_PLANNER_MODEL": model,
              "TEAM_PLANNER_TOKEN": token, "TEAM_PLANNER_API_KEY": os.environ["DEEPSEEK_API_KEY"]}
    transport = httpx.ASGITransport(app=create_app(config))
    corpus = json.dumps(AWK, ensure_ascii=False, sort_keys=True).encode()
    print(json.dumps({"model": model, "reference_sha256": sha256(corpus).hexdigest(),
                      "prompts_sha256": sha256((HERE / "prompts.json").read_bytes()).hexdigest(),
                      "fixture_sha256": sha256((HERE.parent / "contracts/log-count.json").read_bytes()).hexdigest()}))
    async with httpx.AsyncClient(transport=transport, base_url="http://fixture") as client:
        for case in json.loads((HERE / "prompts.json").read_text(encoding="utf-8")):
            payload = {"project_id": "support", "workspace_id": "count", "text": case["text"],
                       "files": ["app.log"], "executables": ["/usr/bin/awk", "/usr/bin/bash",
                                                           "/usr/bin/grep", "/usr/bin/wc"]}
            start = perf_counter()
            response = await client.post("/plan", json=payload, headers={"Authorization": "Bearer " + token})
            elapsed = round((perf_counter() - start) * 1000)
            result = {"id": case["id"], "http": response.status_code, "elapsed_ms": elapsed}
            if response.status_code == 200:
                answer = response.json()
                result["operation"] = answer["operation"]
                if "argv" in answer:
                    result["argv"] = answer["argv"]
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    asyncio.run(collect())

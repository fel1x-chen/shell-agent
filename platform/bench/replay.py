"""Test saved, independently reviewed count proposals in a disposable Linux pilot."""
from base64 import b64decode
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
from test_team import SUBMIT, TASK, TeamAPI, decision, review
import worker


# Literal commands inspected before replay. An unrecognized proposal is never approved.
APPROVED = [
    TASK["argv"],
    ["/usr/bin/awk", '{n+=($1=="ERROR")} END {print n+0}', "app.log"],
    ["/usr/bin/awk", r'{ sub(/^[ \t]+/, ""); if ($1 == "ERROR") n++ } END { print n+0 }', "app.log"],
]


def check_extra_inputs(test, snapshot, argv):
    counts = []
    for case in TASK["cases"][1:]:
        data = case["input"].encode()
        (snapshot / "app.log").write_bytes(data)
        job = {"project_id": "support", "runner_id": "linux-01", "run_id": uuid4().hex, "revision": 1,
               "policy_version": "p2", "timeout_seconds": 10, "argv": argv,
               "snapshot_id": sha256(data).hexdigest()}
        raw = worker.engine.prepare(job, snapshot)
        spec = review.verify(raw, sha256(raw).hexdigest())
        with worker.engine.ready(spec, snapshot) as run:
            result = run(lambda: False)
        test.assertEqual(result["verification"], "passed")
        test.assertEqual(b64decode(result["stdout_base64"]), f'{case["expected_count"]}\n'.encode())
        test.assertEqual((snapshot / "app.log").read_bytes(), data)
        counts.append(case["expected_count"])
    return counts


def replay(test, token, argv):
    with TemporaryDirectory() as temp:
        snapshot = Path(temp)
        data = TASK["cases"][0]["input"].encode()
        (snapshot / "app.log").write_bytes(data)
        request = {"workspace_id": "count", "argv": argv}
        rid = test.call("alice", SUBMIT, request, key=uuid4().hex, status=201)["run_id"]
        path = "/runs/" + rid
        worker.poll(token, snapshot, rid, action="prepare")
        shown = test.call("bob", path)
        raw = b64decode(shown["review_base64"], validate=True)
        spec = review.verify(raw, shown["review_sha256"])
        expected = [str(Path(argv[0]).resolve()), *argv[1:]]
        test.assertEqual(review.argv(spec), expected)
        test.assertEqual((spec["run_id"], spec["snapshot_id"], spec["access"], spec["network"], spec["cwd"]),
                         (rid, sha256(data).hexdigest(), "read-only", "none", "/workspace"))
        test.call("bob", path + "/decisions", decision(shown))
        popen = worker.engine.subprocess.Popen
        start = perf_counter()
        with patch.object(worker.engine.subprocess, "Popen", wraps=popen) as launches:
            worker.poll(token, snapshot, rid, action="claim")
        elapsed = round((perf_counter() - start) * 1000)
        actual = [list(c.args[0][-len(expected):]) for c in launches.call_args_list if "/usr/bin/prlimit" in c.args[0]]
        test.assertEqual(actual, [expected])
        result = test.call("alice", path)["result"]
        test.assertEqual(result["verification"], "passed")
        test.assertEqual(b64decode(result["stdout_base64"]), b"3\n")
        test.assertEqual((snapshot / "app.log").read_bytes(), data)
        return {"approved_launches": 1, "worker_roundtrip_ms": elapsed,
                "counts": [3, *check_extra_inputs(test, snapshot, argv)]}


def main(filename):
    test = TeamAPI()
    test.setUpClass()
    directory = Path(os.environ["SHELL_TEAM_TOKENS"])
    token = (directory / "linux-01.jwt").read_text().strip()
    cases = json.loads((HERE / "prompts.json").read_text(encoding="utf-8"))
    metadata, *records = [json.loads(line) for line in Path(filename).read_text(encoding="utf-8").splitlines()]
    test.assertEqual([r["id"] for r in records], [c["id"] for c in cases])
    test.assertEqual(metadata["prompts_sha256"], sha256((HERE / "prompts.json").read_bytes()).hexdigest())
    test.assertEqual(metadata["fixture_sha256"], sha256(worker.engine.LOG_COUNT.read_bytes()).hexdigest())
    for case, record in zip(cases, records):
        matched = record.get("operation") == case["expected"]
        result = {"id": case["id"], "matched": matched}
        if matched and case["expected"] == "command":
            if record["argv"] in APPROVED:
                result.update(replay(test, token, record["argv"]))
            else:
                result.update(matched=False, reason="needs_manual_review")
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])

"""Request, review and inspect team commands."""
import argparse
from base64 import b64decode
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner import review
from team_http import APIError, send


REVIEW_STATES = {
    "pending_review", "approved", "declined", "cancelled", "running", "cancelling",
    "outcome_unknown", "exited", "launch_failed", "preflight_failed", "timed_out",
}
AUDIT_FIELDS = (
    "sequence", "revision", "event", "actor_id", "occurred_at", "review_sha256",
    "outcome", "verification",
)


def summary(data):
    if (data["state"] not in REVIEW_STATES | {"preparing", "preparation_failed"}
            or not isinstance(data["run_id"], str) or not data["run_id"]
            or type(data["revision"]) is not int or not 1 <= data["revision"] <= 2**31 - 1):
        raise SystemExit("Invalid run status.")
    return {field: data[field] for field in ("run_id", "revision", "state")}


def request(path, body=None, key=None):
    token = os.getenv("SHELL_TEAM_TOKEN")
    if not token:
        raise SystemExit("Set SHELL_TEAM_TOKEN to your access token.")
    if body is None:
        return send(token, path)
    asking = "text" in body
    data = send(token, path, body, key, timeout=30 if asking else 10)
    if "operation" in data:
        if (not asking or data["operation"] not in ("clarify", "unsupported")
                or not isinstance(data["message"], str) or not data["message"].strip()
                or "run_id" in data or "state" in data):
            raise SystemExit("Invalid planner response.")
        return {"operation": data["operation"], "message": data["message"]}
    return summary(data)


def show(run_id, result):
    if result["run_id"] == run_id and result.get("payload_expired") is True:
        if any(field in result for field in ("review_base64", "review_sha256", "result")):
            raise SystemExit("Expired run still contains a review or output.")
        return {**summary(result), "payload_expired": True}
    if (result["run_id"] == run_id and not result.get("review_base64")
            and result["state"] in {"preparing", "preparation_failed", "cancelled"}):
        return summary(result)
    try:
        raw = b64decode(result["review_base64"], validate=True)
        digest = result["review_sha256"]
        spec = review.verify(raw, digest)
    except (KeyError, TypeError, ValueError):
        raise SystemExit("Review verification failed. Check the encoding and digest.") from None
    if (spec["run_id"] != run_id or type(result["revision"]) is not int
            or any(spec[k] != result[k] for k in ("run_id", "project_id", "revision"))
            or result["state"] not in REVIEW_STATES
            or not isinstance(result["requester_id"], str) or not result["requester_id"]):
        raise SystemExit("The run details do not match the review.")
    shown = {
        "run_id": run_id,
        "project_id": spec["project_id"],
        "requester_id": result["requester_id"],
        "state": result["state"],
        "revision": spec["revision"],
        "review_sha256": digest,
        "argv": review.argv(spec),
        "executable_sha256": spec["executable_sha256"],
        "runner_id": spec["runner_id"],
        "snapshot_id": spec["snapshot_id"],
        "cwd": spec["cwd"],
        "access": spec["access"],
        "network": spec["network"],
        "timeout_seconds": spec["timeout_seconds"],
        "policy_version": spec["policy_version"],
    }
    if result.get("result"):
        evidence = result["result"]
        if (evidence["outcome"] != result["state"]
                or evidence["outcome"] not in ("exited", "timed_out", "cancelled", "launch_failed")
                or evidence["verification"] not in ("passed", "failed", "unmeasured")):
            raise SystemExit("Invalid run evidence.")
        shown["result"] = {k: evidence[k] for k in ("outcome", "exit_code", "verification", "truncated")}
        for name in ("stdout", "stderr"):
            shown["result"][name] = b64decode(evidence[name + "_base64"], validate=True).decode("utf-8", "replace")
    return shown


def run(args):
    if args.action in ("ask", "submit"):
        path = f"/projects/{quote(args.project, safe='')}/runs"
        proposal = {"text": args.text} if args.action == "ask" else {"argv": args.argv}
        return request(path, {"workspace_id": args.workspace, **proposal}, args.key)

    path = f"/runs/{quote(args.run_id, safe='')}"
    if args.action == "show":
        return show(args.run_id, request(path))
    if args.action == "events":
        events = request(path + "/events")["events"]
        return {"events": [{k: event[k] for k in AUDIT_FIELDS if k in event} for event in events]}
    if not 1 <= args.revision <= 2**31 - 1:
        raise SystemExit("Use the positive revision from show.")
    if args.action == "cancel":
        return request(path + "/cancel", {"revision": args.revision})
    if args.action == "revise":
        return request(path + "/revisions", {
            "revision": args.revision, "workspace_id": args.workspace, "argv": args.argv,
        })
    if not re.fullmatch("[0-9a-f]{64}", args.digest):
        raise SystemExit("Use the lowercase SHA-256 digest from show.")
    return request(path + "/decisions", {
        "revision": args.revision, "review_sha256": args.digest, "decision": args.decision,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    submit = commands.add_parser("submit", help="Submit a literal argument vector.")
    ask = commands.add_parser("ask", help="Request a proposal in natural language.")
    for command in (submit, ask):
        command.add_argument("--project", required=True)
        command.add_argument("--workspace", required=True)
        command.add_argument("--key", required=True, help="Idempotency key for this request.")
    ask.add_argument("text", help="Quote the entire request as one argument.")
    commands.add_parser("show", help="Verify a review and inspect results.").add_argument("run_id")
    revise = commands.add_parser("revise", help="Replace a proposal with literal arguments.")
    decide = commands.add_parser("decide", help="Approve or decline the reviewed revision.")
    cancel = commands.add_parser("cancel", help="Cancel a specific revision.")
    for command in (revise, decide, cancel):
        command.add_argument("run_id")
        command.add_argument("--revision", required=True, type=int)
    revise.add_argument("--workspace", required=True)
    for command in (submit, revise):
        command.add_argument("argv", nargs="+", help="Use -- before the executable and arguments.")
    decide.add_argument("--digest", required=True)
    decide.add_argument("--decision", required=True, choices=("approve", "decline"))
    commands.add_parser("events", help="Read the redacted audit history.").add_argument("run_id")
    args = parser.parse_args()
    try:
        result = run(args)
    except APIError as error:
        raise SystemExit(str(error)) from None
    except (OSError, HTTPException):
        raise SystemExit("Could not contact the team API.") from None
    except (KeyError, TypeError, ValueError):
        raise SystemExit("Invalid team API settings or response.") from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

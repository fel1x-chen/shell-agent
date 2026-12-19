"""Submit and review team proposals without executing commands."""
import argparse
from base64 import b64decode
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import review


def request(path, body=None, key=None):
    token = os.getenv("SHELL_TEAM_TOKEN")
    if not token:
        raise SystemExit("Set SHELL_TEAM_TOKEN to your access token.")
    headers = {"Authorization": f"Bearer {token}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()

    url = urlsplit(os.getenv("SHELL_TEAM_URL", "http://127.0.0.1:8080"))
    if (not url.hostname or url.username is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise SystemExit("SHELL_TEAM_URL must be an origin without credentials or a path.")
    if url.scheme == "https":
        transport = HTTPSConnection
    elif url.scheme == "http" and url.hostname in ("127.0.0.1", "::1", "localhost"):
        transport = HTTPConnection
    else:
        raise SystemExit("SHELL_TEAM_URL requires HTTPS outside loopback.")

    port = url.port if url.port is not None else transport.default_port
    with closing(transport(url.hostname, port, timeout=10)) as conn:
        conn.request("GET" if body is None else "POST", "/v1" + path, body, headers)
        with conn.getresponse() as response:
            if not 200 <= response.status < 300:
                raise SystemExit(f"Team API returned HTTP {response.status}.")
            data = json.load(response)
            if body is not None:
                return {field: data[field] for field in ("run_id", "revision", "state")}
            return data


def show(run_id, result):
    try:
        raw = b64decode(result["review_base64"], validate=True)
        digest = result["review_sha256"]
        spec = review.verify(raw, digest)
    except (KeyError, TypeError, ValueError):
        raise SystemExit("Review verification failed. Check the encoding and digest.") from None
    if (spec["run_id"] != run_id or type(result["revision"]) is not int
            or any(spec[k] != result[k] for k in ("run_id", "project_id", "revision"))
            or result["state"] not in ("pending_review", "approved", "declined", "cancelled")
            or not isinstance(result["requester_id"], str) or not result["requester_id"]):
        raise SystemExit("The run details do not match the review.")
    return {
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


def run(args):
    if args.action == "submit":
        path = f"/projects/{quote(args.project, safe='')}/runs"
        return request(path, {"workspace_id": args.workspace, "argv": args.argv}, args.key)

    path = f"/runs/{quote(args.run_id, safe='')}"
    if args.action == "show":
        return show(args.run_id, request(path))
    if args.action == "events":
        return {"events": request(path + "/events")["events"]}
    if not 1 <= args.revision <= 2**31 - 1 or not re.fullmatch("[0-9a-f]{64}", args.digest):
        raise SystemExit("Use the positive revision and lowercase SHA-256 digest from show.")
    return request(path + "/decisions", {
        "revision": args.revision, "review_sha256": args.digest, "decision": args.decision,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    submit = commands.add_parser("submit", help="Submit a literal argument vector.")
    submit.add_argument("--project", required=True)
    submit.add_argument("--workspace", required=True)
    submit.add_argument("--key", required=True, help="Idempotency key for this request.")
    submit.add_argument("argv", nargs="+", help="Use -- before the executable and arguments.")
    commands.add_parser("show", help="Verify and display a review.").add_argument("run_id")
    decide = commands.add_parser("decide", help="Approve or decline the reviewed revision.")
    decide.add_argument("run_id")
    decide.add_argument("--revision", required=True, type=int)
    decide.add_argument("--digest", required=True)
    decide.add_argument("--decision", required=True, choices=("approve", "decline"))
    commands.add_parser("events", help="Read the audit history.").add_argument("run_id")
    args = parser.parse_args()
    try:
        result = run(args)
    except (OSError, HTTPException):
        raise SystemExit("Could not contact the team API.") from None
    except (KeyError, TypeError, ValueError):
        raise SystemExit("Invalid team API settings or response.") from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

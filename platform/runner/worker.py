"""Run the Linux worker. Set SHELL_TEAM_AMQP_URL for RabbitMQ notifications."""
import argparse
from base64 import b64decode, b64encode
from contextlib import ExitStack
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
from time import sleep
from urllib.parse import urlencode

import engine
import review

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from team_http import APIError, send


def jobs(token, run_id=None):
    query = "?" + urlencode({"run_id": run_id}) if run_id else ""
    return send(token, "/runner/jobs" + query, timeout=2)["jobs"]


def run_claim(token, job, path, snapshot):
    binding = {"revision": job["revision"], "review_sha256": job["review_sha256"]}
    with ExitStack() as stack:
        try:
            spec = review.verify(b64decode(job["review_base64"], validate=True), binding["review_sha256"])
            if any(job[key] != spec[key] for key in ("run_id", "revision", "project_id", "runner_id", "snapshot_id")):
                raise ValueError("Review does not match assignment")
            execute = stack.enter_context(engine.ready(spec, snapshot))
        except (ValueError, OSError):
            return send(token, path + "/claim", {**binding, "error": "preflight_failed"})

        # A lost claim response leaves an unknown attempt. Never request a second launch.
        attempt = send(token, path + "/claim", binding)["attempt_id"]
        done, cancelled = Event(), Event()

        def monitor():
            while not done.wait(0.2):
                try:
                    pending = jobs(token, job["run_id"])
                except (APIError, OSError, HTTPException, ValueError):
                    cancelled.set()
                    return
                if any(j["action"] == "cancel" and j["attempt_id"] == attempt for j in pending):
                    cancelled.set()
                    return

        watcher = Thread(target=monitor)
        watcher.start()
        try:
            result = execute(cancelled.is_set)
        finally:
            done.set()
            watcher.join()
    return send(token, path + "/report", {**binding, "attempt_id": attempt, **result})


def prepare(token, job, path, snapshot):
    failure = {"revision": job["revision"], "error": "preparation_failed"}
    try:
        raw = engine.prepare(job, snapshot)
    except (ValueError, OSError):
        return send(token, path, failure)
    payload = {"revision": job["revision"], "review_base64": b64encode(raw).decode("ascii"),
               "review_sha256": sha256(raw).hexdigest()}
    if len(json.dumps(payload)) > 64 << 10:
        return send(token, path, failure)
    try:
        return send(token, path, payload)
    except APIError as error:
        if error.status != 409:
            raise
        # A resolved alias may conflict with the registration. Only a still
        # preparing job at this same revision can accept the failure.
        return send(token, path, failure)


def process(token, job, snapshot):
    path = f"/runner/runs/{job['run_id']}"
    if job["action"] == "prepare":
        return prepare(token, job, path + "/prepare", snapshot)
    if job["action"] == "claim":
        return run_claim(token, job, path, snapshot)
    raise ValueError("Expected preparation or claim")


def poll(token, snapshot, run_id=None, *, action=None, revision=None):
    for job in jobs(token, run_id):
        if action is not None and job["action"] != action:
            continue
        if revision is not None and (job["run_id"], job["revision"]) != (run_id, revision):
            continue
        if job["action"] == "cancel":
            continue  # Only the process holding the attempt can confirm termination.
        try:
            return process(token, job, snapshot)
        except APIError as error:
            if error.status != 409:
                raise
            return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--once", action="store_true", help="Process at most one available job.")
    parser.add_argument("--run-id", help="Limit HTTP polling to one run without RabbitMQ.")
    args = parser.parse_args()
    token = os.environ.get("SHELL_RUNNER_TOKEN")
    if not token:
        parser.error("Set SHELL_RUNNER_TOKEN to the runner credential.")
    if sys.platform != "linux" or os.geteuid() == 0:
        parser.error("Run as an ordinary Linux user.")
    broker = os.environ.get("SHELL_TEAM_AMQP_URL")
    try:
        if broker is not None:
            if args.run_id is not None:
                parser.error("--run-id is only available in HTTP polling mode.")
            import delivery
            return delivery.run(broker, token, args.snapshot, args.once)
        while True:
            result = poll(token, args.snapshot, args.run_id)
            if args.once:
                return
            if result is None:
                sleep(1)
    except (APIError, OSError, HTTPException) as error:
        raise SystemExit(f"Runner stopped ({type(error).__name__}). Check the API and attempt status.") from None


if __name__ == "__main__":
    main()

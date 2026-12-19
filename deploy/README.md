# Local team review

Use synthetic data on a development machine. The standalone desktop and CLI need none of these services. This demo uses a local issuer and plain HTTP on loopback. It does not configure production identity or TLS.

From the repository root, use Go 1.25+, Python 3.10+ and Docker Compose with Linux containers.

```sh
go -C platform/api run ./cmd/devtokens ../../deploy/.local
docker compose --env-file deploy/.local/database.env -f deploy/compose.yaml up --build --wait -d
```

MySQL initializes an empty volume with the [schema](../platform/api/migrations/001_review.sql) and [seed](../platform/api/fixtures/seed.sql). Only the API publishes a port, on `127.0.0.1:8080`. For a different port set `SHELL_TEAM_PORT` before starting Compose and set `SHELL_TEAM_URL` on the client. The API's health check is `GET /health`.

The generator keeps database passwords across runs. It creates fresh one-hour tokens and discards the private signing key. After regenerating, recreate the API container with `up -d --force-recreate api` to use the new public key. Keep `deploy/.local/` private. The API receives only the issuer's public key and its own database credentials.

## Try it

The [client walkthrough](../platform/client/README.md) submits a log count as Alice, shows the exact review to Bob and reads the event history as the auditor. The `support/logs` example accepts only the [fixed argument vector](../platform/contracts/log-count.json). Its synthetic review cannot launch.

```sh
export SHELL_TEAM_TOKENS="$PWD/deploy/.local"
python platform/tests/test_team.py -v
```

In PowerShell set `$env:SHELL_TEAM_TOKENS = "$PWD/deploy/.local"` before running the same test command. Seven tests passed locally on December 20, 2026 with MySQL 8.4. The suite checks JWT rejection, roles, retry conflicts, CLI review, revision changes, cancellation and simultaneous decisions. It uses unique request keys on each run.

Stop containers and keep data with `docker compose --env-file deploy/.local/database.env -f deploy/compose.yaml down`. Protect the database passwords as long as the volume exists.

## Linux worker

Use a disposable Linux VM with the [P0 prerequisites](../platform/contracts/README.md#reproduce-p0). Run the worker as an ordinary user on the same machine as the loopback API for this demo. Give it only the runner credential. The separate user tokens below are for the integration tests.

```sh
export PYTHONPATH=src:platform/runner
export SHELL_RUNNER_TOKEN="$(cat deploy/.local/linux-01.jwt)"
snapshot="$(mktemp -d)"
python3 -c 'import json, sys, pathlib; pathlib.Path(sys.argv[1], "app.log").write_bytes(json.load(open("platform/contracts/log-count.json", encoding="utf-8"))["cases"][0]["input"].encode())' "$snapshot"
python3 platform/runner/worker.py --snapshot "$snapshot"
```

In another terminal, follow the [client walkthrough](../platform/client/README.md) with `--workspace count` and a fresh key. The runner prepares the review. Nothing runs until an independent reviewer approves. A held claim expires into an unknown outcome after 30 seconds without a report, on the next status check or poll.

The registered snapshot consists of one `app.log` with a pinned hash. The runner stages a private read-only copy with no network. It checks the resolved system binary, working directory and limits before claiming. Policy `p2` allows 10 seconds elapsed, 5 seconds CPU per process, 128 MiB virtual memory per process, 32 processes per worker UID, 1 MiB per written file and 8192 captured bytes per stream. The fixture checks only the expected count. A passing count does not establish how the command obtained that number.

To run the native tests, stop the polling worker first. These tests use temporary snapshots and target only their own run IDs.

```sh
export SHELL_TEAM_TOKENS="$PWD/deploy/.local"
PYTHONPATH=src:platform/runner python3 -m unittest discover -s platform/runner -v
SHELL_TEAM_LIVE=1 PYTHONPATH=src:platform/runner python3 -m unittest discover -s platform/tests -v
```

The SQL files in Compose initialize a fresh volume in order. For an existing P1 demo, apply [002_runner.sql](../platform/api/migrations/002_runner.sql) once after the seed and reissue the demo tokens before starting the new API.

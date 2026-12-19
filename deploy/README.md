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

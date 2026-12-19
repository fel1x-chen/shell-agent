# Team review CLI

Use Python 3.10+ from the repository root. The `logs` workspace accepts the [fixed log-count proposal](../contracts/log-count.json) and records decisions without launching commands. The `count` workspace uses the [Linux worker](../../deploy/README.md#linux-worker) to prepare a real review. After approval, use `show RUN_ID` to inspect exit status, output and verification. The requester can use `cancel RUN_ID --revision 1` to stop a pending or running revision.

Set `SHELL_TEAM_TOKEN` to the current user's access token. `SHELL_TEAM_URL` defaults to `http://127.0.0.1:8080`. Use an HTTPS origin without `/v1` for a remote API. The client refuses redirects.

These Bash examples use the seeded accounts and a local token directory in `SHELL_TEAM_TOKENS`. Replace `RUN_ID` with the ID returned by `submit`. Repeat the same key and arguments to retrieve the same run.

```bash
export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/alice.jwt")"
python platform/client/client.py submit --project support --workspace logs --key log-count-1 -- \
  /usr/bin/awk '$1 == "ERROR" {n++} END {print n+0}' app.log

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/bob.jwt")"
python platform/client/client.py show RUN_ID
```

`show` checks the original [review bytes](../contracts/review.md) and displays the exact argument vector as JSON. Check the requester, arguments, snapshot and limits. Use the displayed `revision` and `review_sha256` for your decision. Replace `approve` with `decline` to refuse.

```bash
python platform/client/client.py decide RUN_ID --revision 1 --digest REVIEW_SHA256 --decision approve

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/auditor.jwt")"
python platform/client/client.py events RUN_ID
unset SHELL_TEAM_TOKEN
```

Run the loopback tests with `python -m unittest discover -s platform/client`.

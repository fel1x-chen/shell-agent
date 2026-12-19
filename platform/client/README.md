# Team review CLI

Use Python 3.10+ from the repository root with the [local demo](../../deploy/README.md). The Bash examples use seeded accounts with `SHELL_TEAM_TOKENS` set to the token directory.

Set `SHELL_TEAM_TOKEN` to the current user's access token. `SHELL_TEAM_URL` defaults to `http://127.0.0.1:8080`. Use an HTTPS origin without `/v1` for a remote API. The client refuses redirects.

## Submit a direct command

`submit` sends literal arguments without calling the planner. The `logs` workspace records decisions for the [fixed log count](../contracts/log-count.json) without launching anything. To run it on the [Linux worker](../../deploy/README.md#linux-worker), use `--workspace count` and a fresh key. Repeating a key with the same input retrieves the same run.

```bash
export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/alice.jwt")"
python platform/client/client.py submit --project support --workspace logs --key log-count-1 -- \
  /usr/bin/awk '$1 == "ERROR" {n++} END {print n+0}' app.log

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/bob.jwt")"
python platform/client/client.py show RUN_ID
```

Replace `RUN_ID` with the returned ID. If the run is still `preparing`, repeat `show` once the worker has prepared the review. At `pending_review`, `show` checks the original [review bytes](../contracts/review.md) and displays the exact argument vector as JSON. Inspect the requester, arguments, snapshot and limits. Use the displayed `revision` and `review_sha256` for the decision.

```bash
python platform/client/client.py decide RUN_ID --revision 1 --digest REVIEW_SHA256 --decision approve
```

## Ask and revise

With the planner and Linux worker running, `ask` accepts one quoted request in English or Chinese. A `clarify` or `unsupported` message creates no run. Try `Count matching lines in app.log.` with the [offline fixture](../planner/fixture.py) to see a clarification.

In this example Bob declines the Bash wrapper. Alice replaces it with direct awk arguments on the same run. The correction bypasses the planner and requires a new review.

```bash
export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/alice.jwt")"
python platform/client/client.py ask --project support --workspace count --key bash-count-1 \
  'Count the same ERROR records in app.log using Bash.'

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/bob.jwt")"
python platform/client/client.py show RUN_ID
python platform/client/client.py decide RUN_ID --revision 1 --digest FIRST_SHA256 --decision decline

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/alice.jwt")"
python platform/client/client.py revise RUN_ID --revision 1 --workspace count -- \
  /usr/bin/awk '$1 == "ERROR" {n++} END {print n+0}' app.log

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/bob.jwt")"
python platform/client/client.py show RUN_ID
python platform/client/client.py decide RUN_ID --revision 2 --digest SECOND_SHA256 --decision approve
```

Use the new run ID from `ask` throughout. Replace each digest with the one from the corresponding `show`. To try the [Chinese fixture](../contracts/log-count.json), ask `统计 app.log 中按空白分隔后第一个字段恰好为 ERROR 的行数，只输出数字。` with a fresh key.

## Results and audit

Alice can request cancellation with `cancel RUN_ID --revision 2`. After execution, inspect `result.verification` separately from `exit_code`. The count fixture expects `3` followed by a newline. Only the requester sees captured output. The audit history includes decisions and verification without the prompt, command or streams.

```bash
export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/alice.jwt")"
python platform/client/client.py show RUN_ID

export SHELL_TEAM_TOKEN="$(cat "$SHELL_TEAM_TOKENS/auditor.jwt")"
python platform/client/client.py events RUN_ID
unset SHELL_TEAM_TOKEN
```

Run the loopback tests with `python -m unittest discover -s platform/client`.

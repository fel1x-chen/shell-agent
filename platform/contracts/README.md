# Team command contract

The [local team demo](../../deploy/README.md) implements fixed reviews, a read-only Linux worker and an optional planner. Text submissions can also return 200 with `operation` set to `clarify` or `unsupported` and a `message`. Neither response creates a run.

## Request and review

All paths start with `/v1`. Send JSON over authenticated HTTPS. Resolve user identity from the verified token and check project membership on each request. A runner authenticates separately and can only access assigned work. The API assigns IDs, timestamps, revisions and state.

| Method and path | Input | Result |
| --- | --- | --- |
| `GET /projects/{project}/inbox` | Project reviewer | Latest 25 unexpired pending reviews, excluding the reviewer's own requests. Only run ID, revision and requester ID are included. |
| `POST /projects/{project}/runs` | `Idempotency-Key` header, `workspace_id` and exactly one of `argv` or `text` | 201 with `run_id`, `revision` and `state`. An identical retry by the same user in the same project returns the original run. Reusing the key with different input returns 409. |
| `GET /runs/{run}` | Requester or project reviewer | Run identity and state. Include the [review fields](review.md) as `review_base64` and `review_sha256` when ready. Only the requester receives captured output. |
| `POST /runs/{run}/revisions` | Requester, current `revision` and replacement input before claim | Increment the revision, invalidate any prior decision and prepare fresh review bytes. Preserve the previous audit history. |
| `POST /runs/{run}/decisions` | Reviewer other than the requester, `revision`, `review_sha256`, `decision` of `approve` or `decline` | Record one decision per revision and its event atomically. Return `approved` or `declined`. |
| `POST /runs/{run}/cancel` | Requester, current `revision` | Return `cancelled` before claim or `cancelling` while waiting for observed termination. |
| `GET /runs/{run}/events` | Project auditor | Ordered event sequence, actor, time, revision, digest and outcome. Omit command text and streams. |

Reject malformed input with 400, unauthenticated calls with 401, forbidden actions with 403 and stale, expired or conflicting transitions with 409. A missing or inaccessible run returns 404. Never accept client-supplied decisions, paths or executable identities as evidence that preparation succeeded.

The [bilingual example](log-count.json) fixes a request and its equivalent direct command. The `logs` workspace below has a synthetic identity for review only. Use `count` for the live Linux worker. Text goes through planning first. A direct request makes zero provider calls. Planning can return 429 at the limit or 503 during an outage. After [payload cleanup](../../deploy/README.md#retention), status includes `payload_expired: true` and omits the private review and output.

```json
{"workspace_id":"logs","argv":["/usr/bin/awk","$1 == \"ERROR\" {n++} END {print n+0}","app.log"]}
```

## Runner

The API assigns a snapshot, policy, runner and revision before preparation. The runner polls `GET /runner/jobs` for its own pending work. Jobs contain `run_id`, `revision` and `action` (`prepare`, `claim` or `cancel`). Preparation includes the assigned IDs, candidate command and policy. Cancellation includes the attempt ID. A job notification never authorizes a launch.

| POST under `/runner/runs/{run}` | Message | Required check |
| --- | --- | --- |
| `/prepare` | `revision`, `review_base64`, `review_sha256` or a preparation error code with the revision | Check assignment, policy, resolved target and exact bytes. Store the immutable review or stop before approval. |
| `/claim` | `revision`, `review_sha256` | Recheck the executable, snapshot and isolation locally. The API rechecks assignment, roles, approval, expiry, policy and cancellation in one transaction. Only the first successful response gives the runner an `attempt_id` and permission to launch once. |
| `/report` | `attempt_id`, `revision`, `review_sha256`, `outcome`, nullable `exit_code`, bounded `stdout_base64` and `stderr_base64`, `truncated` and `verification` | Require the assigned runner and attempt. Accept identical retries. Reject conflicting reports. Store evidence separately from the audit event. |

Record launch intent with the claim. A lost response or a missing report leaves an unresolved attempt. Reconcile it as `outcome_unknown` without replay. A stale claim or a second claimant gets 409 and no launch permission.

Preparation requires the resolved executable to match the requested path. The demo permits `/usr/bin/awk` to resolve to `/usr/bin/mawk`. Use the resolved path for other system aliases. If the target is unregistered or the encoded review request exceeds 64 KiB, the worker reports `preparation_failed` and moves on to the next job. Submit a new revision to correct the command.

Report process outcome (`exited`, `timed_out`, `cancelled` or `launch_failed`) separately from verification (`passed`, `failed` or `unmeasured`). A zero exit alone earns **Executed**. For the fixture, **Verified** requires exit zero and complete stdout equal to the expected decimal count plus a newline. A mismatch fails verification.

## Reproduce P0

Run the [Go and Python checks](review.md#frozen-checks) on either development OS. Run the separate probe as an ordinary user in a disposable Linux VM with Python 3.10+, `/usr/bin/python3`, awk, Bubblewrap, libseccomp and unprivileged user namespaces.

```sh
PYTHONPATH=src python3 platform/runner/probe.py -v
```

On December 20, 2026, Debian 12 under WSL2 (UID 65534, kernel 6.18.58.1, Python 3.11.18, Bubblewrap 0.8.0) returned **3, 0, 0** for mixed, nonmatching and empty data. The probe read both project files, rejected a write with `EROFS`, hid a sibling marker and allowed private temporary writes. A host connection to the test listener succeeded. The isolated process received a permission error and the listener saw no second connection. A missing launcher stopped preparation.

The probe uses the existing [Linux backend](../../src/shell_agent/sandbox.py) with synthetic data and a read-only system runtime. On this VM `/usr/bin/awk` resolves to `/usr/bin/mawk`. P2 must review the resolved binary and its real hash. The cross-language fixtures use synthetic hashes and grant no execution rights.

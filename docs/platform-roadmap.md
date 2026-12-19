# Shell Agent · Secure AI Agent Platform

**Proposed team edition.** [V2](project-overview.md) remains a standalone Windows and Linux shell assistant. The platform would let a small engineering or security team request a command against a shared dataset, obtain independent review and inspect evidence of the result. The [checklist](../CHECKLIST.md#platform-roadmap) tracks implementation.

The [local team demo](../deploy/README.md) supports fixed-command review through the API and MySQL. See the [API and runner contract](../platform/contracts/README.md), [shared review examples](../platform/contracts/review.md) and [Linux process probe](../platform/runner/probe.py).

## First demonstration

An analyst needs a count from a shared log snapshot without receiving a shell account on the server. They ask in Chinese or English how many records in `app.log` start with the field `ERROR`. A reviewer sees the exact Linux command, dataset revision, working directory, effective read access, network policy and time limit. After one approval, the analyst gets the count. An auditor can reconstruct who requested, approved and ran that revision.

| Example review | Value |
| --- | --- |
| Program and arguments | `/usr/bin/awk` with two arguments, `$1 == "ERROR" {n++} END {print n+0}` and `app.log` |
| Target | Runner `linux-01`, project `support`, snapshot `logs-17`, directory `/workspace` |
| Limits | Read the snapshot, write only private temporary data, no network, ten seconds |
| Evidence | Expected count 3 from the test fixture. Check the observed output independently of the model. |

Use a fixed input with three matching records, one `INFO` record containing the word `ERROR` and an instruction-like line. Compare with a separately recorded count. Repeat with zero matches. Enter the same command directly with the planner offline. Change one argument after review and confirm the old approval cannot launch it.

**First release boundary.** One self-hosted team, multiple projects, one Linux runner, read-only snapshots, one command per request and a CLI client. The operator provisions each snapshot. Show that the command can read the entire authorized snapshot, even if it mentions one file. Users may submit scripts through an explicit interpreter. No remote Host mode, personal laptop control, arbitrary host paths, network egress from commands or writes back to the source. Keep Windows desktop and CLI operation independent of all services.

## Architecture

```mermaid
flowchart LR
    Client["CLI · later Qt"] -->|request, review, result| API["Go + Gin"]
    API -->|natural language only| Planner["Python + FastAPI"]
    Planner -->|approved endpoint| Model["Model provider"]
    API --> DB["MySQL · runs, decisions, events"]
    API --> Redis["Redis · request limits"]
    API -->|outbox relay| Queue["RabbitMQ · job IDs"]
    Queue -->|wake up| Runner["Python runner on Linux"]
    Runner -->|prepare, claim, report| API
    Runner -->|one approved operation| Guest["Bubblewrap · read-only snapshot"]
    Metrics["Prometheus"] -->|scrape| API
    Metrics -->|scrape| Planner
    Dashboard["Grafana"] --> Metrics
```

The diagram shows the target deployment. Start with Gin, MySQL and a runner that polls an authenticated API. Add the planner, queue and operational tooling in separate increments.

| Component | Responsibility and existing code |
| --- | --- |
| Go + Gin | Own project membership, API authorization, revisions, reviews, dispatch, cancellation and audit. Keep these in one Go service. |
| Python + FastAPI | Reuse [providers](../src/shell_agent/providers.py), [retrieval](../src/shell_agent/retrieval.py) and [plan validation](../src/shell_agent/planner.py). Accept runner capabilities explicitly. Return a proposal or clarification. Keep provider keys here. |
| Python runner | Reuse [policy and launch checks](../src/shell_agent/execution.py), [Linux isolation](../src/shell_agent/sandbox.py) and [result checks](../src/shell_agent/output_files.py). Prepare the resolved command before review. Recheck it at launch. |
| MySQL | Own shared state. Keep [SQLite](../src/shell_agent/state.py) for local sessions. Never import a desktop user's active session or approvals into a project. |
| Docker Compose | Start the API, planner, database and optional infrastructure. Run the isolated worker as an unprivileged service on a dedicated Linux VM. Keep the [Docker daemon](https://docs.docker.com/engine/security/) and host credentials inaccessible to commands. |

### Proposed repository layout

Keep reusable Python code in `src/shell_agent/`. Add `platform/api/` for Go and migrations, `platform/planner/` and `platform/runner/` for thin Python entry points, `platform/contracts/` for API schemas and cross-language fixtures, and `deploy/` for Compose and monitoring. Create paths as each component ships. A local install should still work without Go, FastAPI or Docker.

## One approval, one launch opportunity

1. **Submit.** `POST /v1/projects/{project}/runs` accepts either text or a direct command, a registered workspace ID and an idempotency key. Bind retries to the same requester, project and payload. Return the same run for identical retries and reject a changed payload under the same key.
2. **Prepare.** The runner resolves the program on the target machine and validates the isolation profile. Store one immutable specification per revision. Include project, run, revision, runner identity, snapshot identity, executable identity, ordered arguments or literal script, working directory, limits, access and policy version. Render and check the same original bytes across Go and Python. Test Unicode, quotes and empty arguments.
3. **Review.** `GET /v1/runs/{id}` returns the authorized view. `POST /v1/runs/{id}/decisions` accepts a revision, digest and decision. Reject self-approval, stale revisions, expired reviews and repeated decisions. Editing always creates a fresh revision, even when the original text is restored.
4. **Claim.** Before launch, the assigned runner rechecks the target, then requests a one-use claim. Gin rechecks project access for requester and reviewer, checks expiry, cancellation and policy, and atomically consumes the approved revision with a launch-intent event. A mismatch stops the run. Only the winning claim can launch.
5. **Report.** Accept a bounded result only from the assigned runner for that attempt. A repeated identical report is safe. Keep exit status, verification evidence and failure reason distinct. Show **Executed** when the goal has no independent check. Show **Verified** only for a passed check.

### Identity and data

Use an existing identity provider for short-lived JWT access tokens. Verify the allowed algorithm, signature, issuer, audience and lifetime using a maintained library following [RFC 8725](https://www.rfc-editor.org/rfc/rfc8725.html). Enforce project-scoped role-based access control (RBAC) with [resource-level permission checks](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) on every read and mutation. Use authenticated TLS between hosts and a separate service identity for each runner, scoped to assigned projects and jobs.

| Project role | Allowed actions |
| --- | --- |
| Requester | Submit, view and cancel own runs. Read own results. |
| Reviewer | Inspect pending specifications and approve or decline another member's request. |
| Auditor | Read redacted event history and verification status. |
| Administrator | Manage membership, registered workspaces and policy. Log each change. Approval requires a separate reviewer grant. |

Treat the API, database operator and runner as trusted. Treat model replies, the queue, filenames, logs and command output as untrusted inputs. Keep credential-bearing commands out of the team workflow. Limit planning to the request, permitted metadata and matching references. Disable forwarding raw logs or results by default. Direct input skips the provider. Protect full specifications and bounded output separately from the audit trail. Define expiry and test deletion before using real data.

Only admit snapshots the requester may read in full. A script can print any readable data through standard output. Keep service tokens outside the child environment and mounts. Bound CPU, memory, process count, elapsed time and output size per attempt. Refuse launch if the selected restrictions cannot be enforced.

### Storage and delivery

- Use `project_members`, `workspaces`, `runs`, `run_revisions`, `decisions`, `attempts` and `audit_events`. Enforce one decision and one launch claim per run revision with unique constraints. Index the review inbox by `(project_id, status, created_at, id)` and the timeline by `(run_id, sequence)`. Check query plans on seeded data.
- When adding RabbitMQ, commit the review decision, audit event, queued state and an `outbox` row in one MySQL transaction. Publish identifiers only, confirm delivery and tolerate [redelivery](https://www.rabbitmq.com/docs/reliability). A message only prompts a claim check. Acknowledge after the claim or a definitive stale-job decision. Retry delivery failures before claim with a bound.
- Cancel queued work before claim. After claim, show cancellation as pending until termination is observed. If the worker disappears after launch intent, record **Outcome unknown** and reconcile by attempt ID. Never automatically replay a possibly started command. A database transaction cannot guarantee that an external process ran exactly once.
- Use Redis to limit planning requests per project and user. On Redis failure, pause new paid planning calls while preserving status, cancellation and direct review. Cache versioned public reference lookups only if measurements justify it. Never cache approvals or authorization decisions.

## Delivery and evidence

Planning estimate for one developer working 10–15 hours per week. Re-estimate after the first real isolated launch. The estimates exclude V2 acceptance, signing and public hosting.

| Stage | Estimate | Demonstrable exit |
| --- | --- | --- |
| P0 · Contract | 1 week | Frozen examples and a working Linux isolation probe |
| P1 · Team review | 2 weeks | Two accounts review a fixed proposal through Gin and MySQL with an audit trail |
| P2 · Execution | 2 weeks | A direct command runs once on the assigned worker. Rejected or changed requests never start |
| P3 · AI planning | 1–2 weeks | Chinese and English prompts produce reviewable commands. The direct path works during a provider outage |
| P4 · Reliability | 2 weeks | RabbitMQ redelivery, worker loss, Redis limits and cancellation have reproducible outcomes |
| P5 · Release | 1–2 weeks | Clean deployment, measured load, failure drills and a short recorded demo |

**Useful stopping point.** P3 is a private demonstration with synthetic data. P5 is the proposed team pilot. Consider Qt access, Windows runners and reviewed writes after the pilot. Remote writes need durable staged bytes, baseline checks, separate publication and removal approvals, and per-path recovery. Reuse the [workspace change tests](../tests/test_workspace_changes.py).

### Evaluation plan

| Question | Experiment and decision |
| --- | --- |
| Can the wrong command start? | Compare the observed executable, arguments, workspace and policy with each approved revision. Race 100 approval requests and duplicate deliveries for one revision. Require one launch in the healthy case and zero launches for revoked, declined, expired or altered requests. |
| Can another project access data? | Use two projects with distinct marker files. Try every read, decision, cancellation and result endpoint across projects. Any disclosure or unauthorized effect blocks the pilot. |
| Does the model help? | Run fixed direct proposals separately from held-out bilingual requests. Record the first valid proposal, verified outcomes, benign denials and failures by stage. Keep model, corpus, revision and fixture hashes with results. |
| Where does time go? | Seed 100,000 runs. Load the review inbox and status API at 10, 50 and 100 concurrent clients for five minutes each. Report throughput, p50/p95/p99 latency and errors. Measure model latency, human waiting, queue delay and process duration separately. |
| Can an operator diagnose failure? | Stop the worker and simulate a provider timeout. Verify Prometheus metrics, Grafana panels and alerts for oldest queued work, unknown outcomes and planner errors. Use [bounded labels](https://prometheus.io/docs/practices/naming/) and keep identifiers and command text out of metrics. |

Report actual measurements with hardware, commit, scripts and denominators. Existing [V2 scores](field-evaluation.md) describe the local client only.

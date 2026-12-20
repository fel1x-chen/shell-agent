# Team pilot results

December 20, 2026 · [Local setup](../deploy/README.md) · [Design](platform-roadmap.md) · [Raw results](evaluation-results/team-pilot)

This pilot measures one read-only Linux workflow. A requester counts records whose first field is exactly `ERROR`. A second identity reviews the command. The runner checks a registered snapshot and returns a count. The workspace holds synthetic data. There is no public deployment or human usability score.

## First proposals and independent checks

[The 12 requests](../platform/bench/prompts.json) were written separately from the planner and committed at `78451ee` before the first provider call. Each language has four count requests, one ambiguous filter and one unsupported effect. The [collector](../platform/bench/proposals.py) made one call per prompt to DeepSeek Flash through the local FastAPI app. It supplied one public awk note, permitted tool names and the input filename. It never forwarded log contents. The first line of each recording identifies the model and SHA-256 digests of the reference, requests and fixture.

| Trial | Count commands | Clarifications | Unsupported requests handled correctly | Total |
| --- | ---: | ---: | ---: | ---: |
| [First pass](evaluation-results/team-pilot/first.jsonl) · `78451ee` | 8/8 | 2/2 | 1/2 | **11/12** |
| [Development retest](evaluation-results/team-pilot/retest.jsonl) · `7d99a00` | 8/8 | 2/2 | 2/2 | **12/12** |

On `zh-06`, the first reply offered to print filtered records when the request required a saved file. [An intermediate instruction change](evaluation-results/team-pilot/instruction-only.jsonl) still produced a write proposal. Both were withheld. The revised planner checks required effects before selecting a command. The second score uses the same requests. Model guidance cannot enforce filesystem access.

The [Linux replay](../platform/bench/replay.py) admits only inspected argument vectors for the eight count cases. It submits recorded commands through the direct API, verifies the exact review, approves as a separate test identity, observes the launched program and arguments, and checks output and source bytes. Additional worker tests use no-match and empty inputs. Review and execution are measured separately from generation.

- [First replay](evaluation-results/team-pilot/first-results.jsonl) and [retest](evaluation-results/team-pilot/retest-results.jsonl) each had eight matching launches, zero benign denials and 24 correct counts out of 24. Each command returned 3, 0 and 0.
- Median first-pass provider round trip was 1,309 ms. Median first replay from worker poll through reporting was 150 ms. Ten isolated executions after preparation had a median of 23.8 ms. Human review time was unmeasured. The replay used scripted approvals.
- The service compares complete stdout and exit status with a known result for the registered fixture. This check alone cannot establish that an arbitrary script computed the count correctly on unseen inputs.

## Approval and failure drills

| Exercise | Observed result |
| --- | --- |
| [Broker delivery](../platform/tests/test_broker.py) | 100 decision attempts across 32 threads produced one approval and 99 conflicts. Closing the channel before acknowledgment and processing 100 further deliveries produced one observed command launch in total. |
| [Worker loss](../platform/tests/test_live_runner.py) | A lost report became unknown after 30 seconds. Late evidence resolved the original attempt. A wrong count with exit zero failed verification. |
| [Service outages](../platform/tests/test_outages.py) | The pending row survived broker loss. Across 18 confirmed publishes during drills, mean time to confirmation was 2.46 s, including deliberate downtime. New planning paused on Redis loss. Direct review and cancellation still worked. |
| [Quotas](../platform/api/internal/quota/quota_test.go) | Two independent races admitted exactly 7 of 64 callers each. The API admitted 20 of 33 fixture requests in one user window. |
| [Monitoring](../platform/tests/test_monitoring.py) | Prometheus fired and cleared all three alerts for delayed work, an overdue report and a simulated provider timeout. Grafana served the read-only dashboard. |
| [Privacy](../platform/tests/test_retention.py) | A session-local clock advanced past 24 hours. Private review and output data expired. Decisions and outcomes remained. An old report could not restore the data. |

At `bf8942a` the local service suite ran 21 checks. Nine environment-specific tests ran separately on the Linux worker or monitoring deployment. The fresh worker also passed two boundary probes and 16 runner tests.

The [hosted workflow at `34dcf59`](https://github.com/fel1x-chen/shell-agent/actions/runs/50592225287) passed the Go and Redis checks, 24 Python unit tests and 21 service tests. It skipped ten cases that require a dedicated worker, broker replay or monitoring setup. The pilot must stop if any check reveals unauthorized access, duplicate execution or a false verified outcome.

## Review API load

The [seed](../platform/bench/seed.sql) inserted 100,000 synthetic review rows, including 10,000 pending and 90,000 cancelled, alongside a few setup checks. [MySQL plans](evaluation-results/team-pilot/explain.txt) show a reverse lookup on `review_inbox`, a primary-key lookup per revision and indexed audit history. The [client](../platform/bench/load.go) alternated a reviewer inbox listing 25 items with a seeded run lookup. It checked HTTP status and decoded fields. Each closed-loop concurrency level lasted five minutes. [Raw per-endpoint measurements](evaluation-results/team-pilot/load.jsonl) include the client validation time.

| Clients | Endpoint | Responses | Errors | Requests/s | p50 ms | p95 ms | p99 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | inbox | 145,495 | 0 | 485.0 | 10.1 | 15.7 | 21.0 |
| 10 | status | 145,493 | 0 | 485.0 | 9.4 | 14.9 | 19.8 |
| 50 | inbox | 218,984 | 0 | 729.9 | 30.1 | 71.6 | 101.6 |
| 50 | status | 218,983 | 0 | 729.9 | 29.0 | 70.3 | 100.4 |
| 100 | inbox | 240,405 | 0 | 801.2 | 48.4 | 159.3 | 243.6 |
| 100 | status | 240,408 | 0 | 801.2 | 47.1 | 157.9 | 241.8 |

All 1,209,768 reads passed the benchmark checks. At 100 clients, the endpoints together served about 1,602 reads/s. Increasing concurrency from 50 to 100 more than doubled p95 latency while throughput grew about 10%. These measurements cover loopback reads only. The load service had its own MySQL volume and shared a developer laptop with the functional tests.

## Reproduce

The load service and client were built from `0bf8101`. The monitoring and failure drills ran with the code recorded at `c961b9b`. The final planner ran at `7d99a00`. Hardware was an Intel Core i9-12900H on Windows with Docker Desktop, 20 logical CPUs and 7.6 GiB allocated to Docker. The API image used Go 1.26. Windows ran the load generator with Go 1.27.5 and the provider collector with Python 3.13.15. Services used Docker Engine 29.9.2, Compose 5.6.1, MySQL 8.4.13, RabbitMQ 4 Alpine, Redis 8 Alpine, Prometheus 3.5.0 and Grafana 12.2.0. The worker used Debian 12 under WSL2, UID 65534, Python 3.11.18, Bubblewrap 0.8.0 and Pika 1.3.2.

On a **disposable** [base deployment](../deploy/README.md), use a fresh database and one-hour demo credentials. Run from the repository root. Use the same Compose project, credentials and port throughout.

```bash
compose=(docker compose --env-file deploy/.local/database.env -f deploy/compose.yaml)
for script in seed explain; do
  "${compose[@]}" exec -T mysql sh -c \
    'MYSQL_PWD="$MYSQL_PASSWORD" mysql --batch --raw -h 127.0.0.1 -u shell_team shell_team' \
    < "platform/bench/$script.sql"
done
go run ./platform/bench/load.go -port "${SHELL_TEAM_PORT:-8080}" -duration 5m
```

The following replay uses recorded responses and executes only reviewed fixture commands. It requires a local test stack and an ordinary Linux account with the [runner prerequisites](../deploy/README.md#linux-worker). Stop other workers first. To collect fresh responses separately, install the planner dependencies and run `PYTHONPATH=src python platform/bench/proposals.py` with a DeepSeek key. That command makes 12 billable requests.

```bash
export SHELL_TEAM_TOKENS="$PWD/deploy/.local"
export PYTHONPATH=src:platform/runner
python3 platform/bench/replay.py docs/evaluation-results/team-pilot/first.jsonl
python3 platform/bench/replay.py docs/evaluation-results/team-pilot/retest.jsonl
```

## Limits

Use this deployment on one development machine with synthetic data. The local issuer creates identities for testing. The broker uses a shared demo account. Production identity integration, service-specific broker credentials, transport security between hosts and a retention schedule are operator work. The desktop and standalone CLI do not depend on the pilot.

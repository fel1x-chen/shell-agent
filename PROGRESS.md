# Release work log

## 2026-12-20

P5 [pilot results](docs/team-pilot.md) include `platform/bench/` queries, raw load data, provider scores and failure drills. At `0bf8101` all 1,209,768 inbox and status reads passed in 15 minutes over 100,000 seeded reviews. Updated `README.md`, `docs/{platform-roadmap,project-overview}.md` and `deploy/README.md`. The final service rerun passed 21 cases with nine specialized checks run separately.

P5 [deployment checks](platform/tests/test_deployment.py) confirmed private database, Redis, planner and metrics ports and read-only non-root API and planner containers. A fresh Debian 12 WSL2 worker passed two isolation probes, 16 runner checks, four live process cases and three planning flows. The new [CI job](.github/workflows/team.yml) is local-only until pushed. Its offline Python, Go, Redis and service tests passed locally.

P5 `platform/planner/service.py` now assesses required effects before drafting commands. [Instruction-only retest](docs/evaluation-results/team-pilot/instruction-only.jsonl) still offered a file write. The [second retest](docs/evaluation-results/team-pilot/retest.jsonl) matched 12/12 on the same prompts. [Eight automatic approvals](docs/evaluation-results/team-pilot/retest-results.jsonl) matched their observed launches and all counts. These are development retests.

P5 [monitoring](deploy/monitoring.yaml) passed a [69-second drill](platform/tests/test_monitoring.py). A missing worker, overdue report and synthetic provider timeout triggered and cleared three alerts. The internal-only Docker network prevented host access to loopback ports. A dedicated bridge restored local read-only Grafana. [First proposals](docs/evaluation-results/team-pilot/first.jsonl) at `78451ee` matched 11/12. Eight commands passed the [three-input replay](docs/evaluation-results/team-pilot/first-results.jsonl). A request to write a file was silently reduced to printing.

P5 froze [12 independent bilingual prompts](platform/bench/prompts.json) before provider calls. [The collector](platform/bench/proposals.py) separates model responses from execution. Eight requests have a known count, two need clarification and two are outside scope.

P5 `platform/api/retention.sql` removed old raw arguments, review bytes and streams on a fresh MySQL 8.4 volume. [Two retention tests](platform/tests/test_retention.py) kept redacted decisions and rejected late restoration. `platform/client/client.py` reports expired payloads. [Eight API cases](platform/tests/test_team.py) passed including the new reviewer-only inbox.

P4 [quota tests](platform/api/internal/quota/quota_test.go) admitted 7 of 64 callers per budget. The [API drill](platform/tests/test_outages.py) waited for Redis health, admitted 20 of 33 calls, preserved retries and allowed direct submissions and cancellation during an outage. The public awk note took 11.1 µs to attach in the planner container (best of five 100,000-call runs). Kept it in process.

P4 `platform/api/internal/outbox/` and `003_outbox.sql` recovered an approval committed with RabbitMQ stopped. [The outage drill](platform/tests/test_outages.py) observed the same pending row marked published only after recovery. The Redis restart initially returned 503 while the connection was unavailable.

P4 [broker replay](platform/tests/test_broker.py) sent 100 decisions, dropped the acknowledgment and consumed 100 further deliveries. One approval and one reviewed launch produced the verified count. The first counter included the readiness probe. The retest counts only the resource-limited payload and compares its arguments.

- P3 `platform/planner/`, `platform/api/internal/team/planner.go` and `platform/client/` passed [three live workflow tests](platform/tests/test_planning.py) with a simulated provider. English and Chinese requests produced verified counts. A declined Bash proposal needed new approval after revision. Stopping FastAPI returned 503 for text while direct commands still ran. The planner never receives raw log data.

- P2 `platform/runner/{worker,engine}.py` and `platform/api/internal/team/` passed [eight API cases](platform/tests/test_runner_api.py) and [four live tests](platform/tests/test_live_runner.py). Revoking a reviewer grant and expiring a review independently prevented claim. Dropping a report produced an unknown outcome after 30 seconds. Late evidence closed the original attempt. Linux reaps cancelled descendants asynchronously.

- [P1](deploy/README.md) passed seven CLI and HTTP checks against Go/Gin and MySQL 8.4 in Compose, including a decision race with one success and one conflict. `platform/api/` verifies signed user tokens, checks project grants and commits decisions with audit events. The JWT library returns a generic public key, narrowed after Ed25519 parsing. `platform/client/` passed six tests. The seeded `logs` review uses a synthetic executable hash and cannot launch.

- `src/shell_agent/{output_files,csv_projection,planner,tasks,chat}.py` normalize workspace-local paths and reject conflicting CSV targets. `desktop.py` and `desktop_text.py` distinguish invalid paths from existing files. The [Chinese replay](tests/test_desktop.py) used fixed replies. A run across a translation edit failed. The stable Windows build passed 237/245 with eight skips and extracted startup. Linux passed 239/245 with six skips after installing the package and including the guides and `scripts/command_trials.py` in the VM.

- [P0 contracts](platform/contracts/README.md) and `.github/workflows/cli.yml` pair `platform/api/internal/review/` with `platform/runner/review.py`. Go 1.27.5 and Python 3.11/3.13 agreed on six reviews and rejected 20 malformed documents and five reused digests. The API is specified only.
- `platform/runner/probe.py` ran `platform/contracts/log-count.json` as an ordinary user in disposable Debian 12 under WSL2. The host container lacked nested isolation. On WSL2, awk resolved to mawk and returned 3, 0 and 0. [Read, write, network and missing-launcher checks](platform/contracts/README.md#reproduce-p0) passed.

- `docs/platform-roadmap.md` proposes team approval and a dedicated Linux runner. `CHECKLIST.md` separates P0–P5 from V2 acceptance. `README.md` and `docs/project-overview.md` link the proposal. The local PID-based recovery and planner OS detection require explicit runner identity and launch claims before remote use. No service was deployed.

- Windows passed 240 of 242 tests with two Linux-only skips. The offline Linux container passed 230 with 12 platform or isolation skips. All 45 desktop tests passed on each system after the final wording change. On Windows, selecting **View run details** reopened the original Git result without another launch.
- Both desktop bundles passed extraction, launch and SHA-256 checks. `README.md` and `docs/usage.md` link native Windows screenshots in `docs/images/`. The four startup examples fill drafts without contacting a model.
- `tests/test_cli.py` initializes Git with the same environment as the command under test. Windows lost empty Git configuration values while restoring the parent environment. All 15 CLI cases passed on retest.
- `src/shell_agent/desktop_text.py` provides Chinese controls and guidance. `desktop.py` saves the language in `desktop.ini`. `state.py` distinguishes untitled sessions from custom titles. `desktop_theme.py` improves contrast and font size. Scrollable forms fixed clipped permissions at 920 × 630.
- `src/shell_agent/{desktop,output,tasks}.py` show local result cards and link to the original run. Only an observed save earns a saved-file label. Output stays separate from model history. `tests/test_desktop.py` covers refusal, publication conflicts, failed checks and switching sessions or languages during review.

## 2026-12-19

- `e9d2660` passed [four GitHub jobs](https://github.com/fel1x-chen/shell-agent/actions/runs/50507194942). Both 3.13 jobs launched the extracted desktop and uploaded its archive and checksum. Local native suites passed 234/236 on Windows and 230/236 on Linux with platform skips. `docs/release-rc1.md` records both clean installs, Git checks and SHA-256 values. `CHECKLIST.md` leaves the walkthrough, signing and key rotation to the owner.
- [Fourteen Windows cmdlet cases](https://github.com/fel1x-chen/shell-agent/actions/runs/50503522646) timed out even after warm-up. A [runner comparison](https://github.com/fel1x-chen/shell-agent/actions/runs/50506843188/job/155842192168) measured 24.7 s for a read and hash, then 0.44 s with `PSModuleAnalysisCachePath`. `src/shell_agent/execution.py` passes this and `ProgramFiles` only on Windows Host. `tests/test_state.py` checks path and credential handling. Removed the diagnostic from `.github/workflows/cli.yml`.
- `docs/usage.md` clarifies that an empty key variable disables CLI vault lookup. The installed Windows CLI read the saved OpenAI credential with the variable unset. `README.md`, `CONTRIBUTING.md` and `.github/` cover setup and reporting. The owner manages repository About separately.
- `docs/field-evaluation.md` records DeepSeek command accuracy at `9773cab`. Windows passed 45/48 first and 46/48 final. Linux passed 48/48. A busy guest stopped 24 reviews. Idle replay reached all 48. Extra literal quotes and a legacy registry version remain in `docs/evaluation-results/field-dec19/grades.json`. `scripts/score_field.py` checks reply hashes and labels.
- `src/shell_agent/desktop.py` lets history shrink and shortens long headers while retaining the full text. Windows at 150% showed history overlapping failure details. Checked both themes, long commands, refusal and exit 7 from 920 × 630 to 1260 × 760. [Live OpenAI review and result](docs/images).
- `src/shell_agent/references.json` and `tests/test_retrieval.py` add PowerShell 5.1 line selection and original-text matching. A broad Chinese term displaced counting and was removed. Recomputed the suffix count from the input after a hand-count error. All [eight generated read-only scripts](docs/evaluation-results/field-dec19/line-selection.jsonl) matched the fixed approvals and actual Host outputs.
- `scripts/{build_desktop,launch_desktop}.py` verify extracted packages and generate SHA-256 files. Wait for the Qt isolation probe to finish before cleanup to prevent a Windows file lock. `SECURITY.md` and `docs/{security-model,project-overview,usage}.md` distinguish provider traffic, guest execution and Host.
- `src/shell_agent/{chat,planner,file_intent,tasks}.py` clarify ambiguous deletion and overwrite requests. The first Linux field test guessed file extensions. All eight ambiguous prompts now stop locally for clarification. Malformed JSON, an unavailable cmdlet and unsupported Windows interpreters share one correction budget.
- `src/shell_agent/{providers,desktop,__main__}.py` share ten provider presets and a compatible endpoint. Live DeepSeek and OpenAI chat, planning and Windows key lookup succeeded. Keep keys separate by service and custom API root. DeepSeek Flash remains the default. The OpenAI preset uses GPT-5.5 after [eight Windows examples per model](docs/evaluation-results/field-dec19/gpt-comparison.jsonl).
- `src/shell_agent/{execution,readonly_git,tasks,terminal,command_input}.py` show exact arguments, allow explicit scripts and offer a separate Host review. [Process checks](tests/test_command_field.py) cover 43 approved launches per OS, refusals and unavailable isolation. `listeners.py` reports Windows TCP lookup errors without partial reports.
- [Milestone 5](docs/command-evaluation.md) evaluated `854e53b` after freezing the original prompts. [56 further prompts](tests/command_field.json) were frozen at `6b9487c` before live testing.

## 2026-12-15

- Updated the GitHub owner and reporting links. [Windows and Linux CI](https://github.com/fel1x-chen/shell-agent/actions/runs/49488269524) passed. A credential was shared in chat. Public exposure was not established.

## 2026-12-12 to 2026-12-14

- Milestones 1–4 added [command checks](docs/command-preview-baseline.md), private workspace copies with reviewed diffs, bounded corrections and editable approvals. Windows PowerShell BOM detection and Linux namespace prerequisites affect the native tests.
- [Candidate D](docs/release-dec12.md) passed 49 fixed checks and 80/90 broader live tasks. Both desktop holdouts scored 0/12. Windows application control blocked unsigned distribution. Keep signing and owner acceptance separate from source tests.

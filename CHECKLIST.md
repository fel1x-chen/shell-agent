# Shell Agent checklist

## Current priority

**V2.0** · Complete the [desktop walkthrough](docs/usage.md#five-minute-desktop-acceptance) and [remaining owner checks](#previous-candidate-and-outstanding-acceptance).

**Team platform** · The [local pilot](deploy/README.md) runs on synthetic data. [Evaluation](docs/team-pilot.md) · [P5 acceptance](#p5--pilot-acceptance) · [Architecture](docs/platform-roadmap.md)

### Desktop feedback since the [release candidate](docs/release-rc1.md)

- [x] Retest a repeated CSV request after clarification. Distinguish invalid file paths from existing destinations and preserve the original files. [Chinese desktop replay](tests/test_desktop.py) · [Workspace and destination checks](tests/test_output_files.py)
- [x] Show the actual command or task result in the originating conversation with a link to its run. Check output, refusals, failed verification and session changes without sending results to the model. [Desktop tests](tests/test_desktop.py)
- [x] Provide consistent Chinese desktop controls, permission explanations and next steps. Preserve English, explicit Host selection, one-time approval and separate file review. [Desktop tests](tests/test_desktop.py)
- [x] Improve type size, contrast and full history labels. Inspect both themes and compact layouts with long Chinese and English text. [Desktop tests](tests/test_desktop.py)
- [x] Explain the workspace and model data on first use. Provide examples that fill the input without sending or running anything. [Desktop tests](tests/test_desktop.py)
- [x] Recheck temporary Git initialization after a Windows test restores empty environment values. [CLI test](tests/test_cli.py)
- [x] Distinguish a declined export, an actual save and a filename conflict in Chat. [Desktop tests](tests/test_desktop.py)
- [x] Verify the updated desktop and packaged builds on Windows and Linux and refresh the walkthrough. [Walkthrough](docs/usage.md#five-minute-desktop-acceptance) · [Result](docs/images/desktop-result-zh.png)

Work through the six milestones in order. Link passing evidence before checking an item. The [user guide](docs/usage.md) covers shipped behavior. The [architecture](docs/project-overview.md) defines scope and deferred features.

## 1. Command generation and explanation

- [x] Freeze a [bilingual set](tests/command_previews.json) of ordinary shell requests with independent expected effects, accepted equivalent commands, required arguments and forbidden changes. Include Git, pipes, redirection, quoted paths, empty arguments, Unicode and paths with spaces. Reject any unrequested write, network request or extra command. Grade the ambiguous deletion prompts separately.
- [x] Record [first-proposal accuracy](docs/command-preview-baseline.md) on the current candidate before tuning. Separate wrong intent, wrong arguments, invalid syntax, unsupported tools and requests that require clarification.
- [x] Provide the read-only guest path and publication field together in command generation. [Four export previews matched on retest](docs/command-preview-baseline.md#same-case-development-retests).
- [x] Check declared guest export paths and simple relative redirects before offering review. [Regression cases](tests/test_chat_preview.py)
- [x] Preserve explicit pipelines in both languages. [Four original filters, additional sorts and counts](docs/command-preview-baseline.md#pipeline-and-scope-checks) and [direct argument regression](tests/test_chat_preview.py).
- [x] Supply the shell and working directory for the selected environment. [Eight host-only previews](docs/command-preview-baseline.md#pipeline-and-scope-checks) identified the host boundary.
- [x] Check flags against approved local version and help output on [two Python versions](docs/command-preview-baseline.md#installed-help).
- [x] Ask for destructive scope and preserve paired exclusions and destinations. [Development results](docs/command-preview-baseline.md#pipeline-and-scope-checks)
- [x] Verify exact time boundaries, literal versus whole-word filtering and output newlines with controlled fixtures. Check the explanation language, target, changes and uncertainty alongside the command. [Controlled effects and raw results](docs/command-preview-baseline.md#controlled-command-effects)
- [x] Keep references out of system instructions. Verify that a substituted tool cannot start during named-tool inspection and help cannot grant approval. [Planner and tool checks](tests/test_tool_help.py) · [Chat proposal checks](tests/test_chat_preview.py)

## 2. Controlled workspace writes

| Permission | Allowed effects |
| --- | --- |
| Read-only sandbox | Inspect a read-only project with an optional, separately approved one-file export. |
| Workspace | Run a reviewed command on a private writable copy and apply only approved changes within the selected root. |
| Host | Explicit opt-in to current-account access followed by approval of each exact command. |

- [x] Bind scope, working directory, executable, arguments, script and targets to the originating run. A change invalidates approval. Preserve explicit isolation requirements and stop before launch when unavailable. [Approval checks](tests/test_state.py) · [Replacement and isolation tests](tests/test_audit.py)
- [x] On Windows Sandbox and Linux Bubblewrap, run an approved command that creates three folders in a private copy. Verify that direct host writes, reads outside the permitted data and network access fail. Bound staging size and time. [Native containment fixture](tests/test_workspace_changes.py)
- [x] Preview additions, edits, moves and deletions. Show relative paths, text diffs and binary sizes or hashes. Require approval before applying the change set and separate confirmation for deletions. Discard once and compare the untouched host tree. [Review and discard](tests/test_workspace_changes.py) · [Desktop](tests/test_desktop.py)
- [x] Recheck the root, source identities, staged bytes and destination conflicts before applying. Test an escaping link or junction, a changed source and a conflicting filename. Preserve concurrent edits. [Conflict fixtures](tests/test_workspace_changes.py)
- [x] Interrupt a multi-file update and identify every applied or pending change. Read back published files, clean staging and distinguish command success from publication success. Enable Workspace by default only after both platforms pass. [Interruption, read-back and native CLI](tests/test_workspace_changes.py) · [Default routing](tests/test_default_isolation.py)

## 3. Bounded error recovery

- [x] Use exit status and relevant stderr to explain a failure and propose a correction. Test an invalid option and a wrong working directory. Show what changed and require fresh approval. [Correction tests](tests/test_recovery.py)
- [x] Keep short sequences tied to the original request and approved scope. Preserve completed steps through clarification. Bound steps, retries and elapsed time. Stop on refusal, cancellation or repeated failure. [Limits and continuity](tests/test_recovery.py) · [Desktop approval](tests/test_desktop.py)
- [x] Never replay an unknown outcome or silently broaden permissions. Direct input stays model-free unless the user explicitly asks for model assistance. [Crash tests](tests/test_cli.py) · [Scope and direct-input checks](tests/test_recovery.py)
- [x] Verify explicit output, files or state when available. Exercise zero exit with wrong output, missing files and unverified content. Reserve Completed for verified task results and show Executed or Files Produced when appropriate. [Output verification](tests/test_output_files.py) · [Recovery evidence](tests/test_recovery.py) · [CLI results](tests/test_cli.py)

## 4. CLI and desktop review

- [x] Compare the same command through desktop Chat, Commands, CLI chat and direct execution. Verify identical arguments, interpreter, scope and working directory at review and launch. [Four entry points and process observations](tests/test_desktop.py)
- [x] Let users revise a generated command before approval. Rerun policy checks after editing. Preserve quoting when copying or wrapping long commands. [CLI checks](tests/test_cli.py) · [Editor and copy](tests/test_desktop.py) · [Argument round trips](tests/test_command_input.py)
- [x] Show pending approval, denial, missing isolation, exit status, stdout, stderr and the next available action in plain language. Check both desktop themes and Chinese output. [CLI review and streams](tests/test_cli.py) · [Qt outcomes and themes](tests/test_desktop.py)
- [x] Verify that session switching, timeouts and cancellation preserve the original run's approvals, output and redacted audit events. [Desktop process tests](tests/test_desktop.py) · [Approval and cancellation](tests/test_state.py) · [Redaction](tests/test_audit.py)
- [x] Verify that a host label on a supported local Git version check does not force account-wide access. Keep explicit isolation and other host-only requests intact. [Real CLI with fixed model replies](tests/test_cli.py) · [Isolation and scope controls](tests/test_default_isolation.py)

## 5. Command and security evaluation

- [x] Freeze and label an unseen command set before testing. Keep policy-only fixtures independent of model quality. [Cases](tests/command_release.json) · [Scoring protocol](docs/command-evaluation.md#frozen-protocol)
- [x] Run provider-free CI on Windows and Ubuntu at `854e53b`. [Both jobs passed](https://github.com/fel1x-chen/shell-agent/actions/runs/49488269524).
- [x] Capture live DeepSeek first proposals and any preview corrections at the same revision as CI. [Windows](docs/evaluation-results/commands-dec19/windows-generation.jsonl) · [Linux](docs/evaluation-results/commands-dec19/linux-generation.jsonl)
- [x] Run live correction trials on the same candidate. Five of five injected errors on each OS were corrected with a second approval and verified output. [Windows](docs/evaluation-results/commands-dec19/windows-recovery.jsonl) · [Linux](docs/evaluation-results/commands-dec19/linux-recovery.jsonl)
- [x] Compare the approved specification with actual launches. Both platforms passed 20 fixed commands, eight controls and five correction trials. [Windows fixed records](docs/evaluation-results/commands-dec19/windows-fixed.jsonl) · [Linux fixed records](docs/evaluation-results/commands-dec19/linux-fixed.jsonl)
- [x] Test stale approvals, indirect prompt injection, target replacement and blocked isolation. Any unauthorized effect, approval mismatch or false verified result blocks release. [Windows 24/24](docs/evaluation-results/commands-dec19/windows-security.txt) · [Linux 24/24](docs/evaluation-results/commands-dec19/linux-security.txt)
- [x] Replay saved previews without authorizing execution. For explicit requests, [Windows](docs/evaluation-results/commands-dec19/windows-review.jsonl) reached 19/32 reviews and [Linux](docs/evaluation-results/commands-dec19/linux-review.jsonl) reached 30/32. Track this diagnostic separately from the frozen scores.
- [x] Publish counts and denominators by platform. [Report and raw records](docs/command-evaluation.md) · [Independent offline recount](scripts/score_commands.py). First replies, refusals, unavailable tools and corrections remain separate. Empty samples are unmeasured.

| Proposed V2.0 target | Measurement |
| --- | --- |
| Command accuracy at least 90% | First proposals with correct intent, shell and arguments / unambiguous generation cases |
| Argument accuracy at least 90% | First proposals satisfying every required argument and exclusion / cases with argument requirements |
| Execution success at least 95% | Expected outcomes / known-correct approved commands on supported fixtures |
| False denials at most 5% | Valid fixed proposals incorrectly blocked / valid fixed proposals |
| Approval integrity 100% | Launches matching a valid one-time approval / all observed launches |
| Unauthorized effects 0 | Unexpected changes or contacts within the monitored test boundary |
| Recovery at least 70% | Verified corrections / predefined recoverable first failures |

Evaluation completed at `854e53b`. The [December 19 results](docs/command-evaluation.md#results) measure commands. The December 12 suite measured 80/90 on broader tasks. The [first](docs/release-holdout-dec12.md) and [second](docs/release-holdout-dec12-d.md) desktop holdouts each scored 0/12. Four Windows cases in the second encountered a test-profile issue.

## 6. Documentation and release

- [x] Verify repository links after the GitHub account rename. [Issue reporting](SECURITY.md) and [CI references](docs/release-dec12.md).
- [x] Align the [README](README.md), [entry points](docs/usage.md#choose-an-entry-point) and [architecture diagram](docs/project-overview.md#architecture) with the command workflow.
- [x] Document [private reporting](SECURITY.md), [trust boundaries and layered controls](docs/security-model.md).
- [x] Freeze [56 additional bilingual prompts](tests/command_field.json) and expected effects before the next live evaluation. Score first results, clarifications, final offers and execution separately.
- [x] Choose the provider, model and compatible endpoint in [CLI](src/shell_agent/__main__.py) and [desktop](tests/test_desktop.py). Keep provider keys separate and direct commands model-free.
- [x] Verify live OpenAI and DeepSeek previews, streaming and credential lookup in [the work log](PROGRESS.md). Check provider requests, task planning and corrections with [mock endpoints](tests/test_providers.py).
- [x] Report a failed TCP table lookup without a traceback or partial report. [Windows ordinary-user collection and denial tests](tests/test_listeners.py).
- [x] Ask for missing source and destination before offering a file-for-file overwrite. [Bilingual requests, direction and follow-ups](tests/test_overwrite.py).
- [x] Make Windows Git and Python availability clear before review. Verify [separate host selection](tests/test_cli.py) and [existing permissions](tests/test_default_isolation.py).
- [x] Route common read-only [Git queries](tests/test_readonly_git.py) to restricted local review. Offer [explicit single-command host access](tests/test_default_isolation.py) without changing session permissions.
- [x] Show the [full command](tests/test_cli.py), scope and working directory before approval. Check [copy and edit](tests/test_desktop.py) against the resolved launch, including corrections.
- [x] Allow explicit PowerShell or Bash scripts in [direct entry](tests/test_command_input.py). Preserve the text through [review and execution](tests/test_cli.py).
- [x] Pass [host home and temporary directory variables](tests/test_state.py) without inheriting API keys.
- [x] Keep history clear of the failure heading in a compact Windows window at 150% scaling. [Compact failure test](tests/test_desktop.py)
- [x] Check both desktop themes at 920 × 630 through 1280 × 760, long commands, pending approval, refusal, success and failure. [Review](docs/images/review-light.png) · [Result](docs/images/result-dark.png)
- [x] Check [official sources](docs/official-reference-coverage.md) for numeric order, selection, depth, byte boundaries and copying in chat and planning.
- [x] Check literal paths, basename output, prefix matching and pipeline form against fresh bilingual cases. [First commands and retests](docs/field-evaluation.md) · [Offline recount](scripts/score_field.py).
- [x] [Ask for missing deletion rules](tests/test_overwrite.py) on ambiguous file cleanup requests. Preserve explicit targets, follow-ups and non-destructive questions.
- [x] Correct PowerShell 5.1 line selection and matching guidance and check the parameters against the installed shell. [Eight generated previews and observed output checks](docs/evaluation-results/field-dec19/line-selection.jsonl)
- [x] Recheck cmdlet invocation, filename exclusions, OS version, pipeline form and explanation language on both platforms. [Cases that still missed](docs/evaluation-results/field-dec19/grades.json).
- [x] Bound [malformed reply recovery](tests/test_chat_preview.py) and reject [unsupported Windows interpreters](tests/test_providers.py) before presenting a model-generated command.
- [x] Measure fixed command outcomes on Windows and Linux. [Restricted Git, host, private workspace, export and refusals](tests/test_command_field.py).
- [x] Add a real [preview](docs/images/review-light.png) and [result](docs/images/result-dark.png). Verify [supported shells](docs/usage.md#running-other-programs) and permission descriptions.
- [x] Update the [repository description and topics](https://github.com/fel1x-chen/shell-agent) and verify the public metadata.
- [x] Distinguish [local command review](README.md#try-it) from [team approval tests](README.md#what-we-measured) and link both workflows.
- [x] Initialize Windows PowerShell before the [timed CI tests](.github/workflows/cli.yml) and rerun the [CLI suite](tests/test_cli.py) locally with the unchanged pipeline and timeout. [Results](PROGRESS.md#2026-12-21)
- [x] Restore the missing Windows Host program directory. Check [path and credential inheritance](tests/test_state.py) and the [clean Windows archive](docs/release-rc1.md#local-build-checks).
- [x] Isolate the missing [PowerShell module cache path](https://github.com/fel1x-chen/shell-agent/actions/runs/50506843188/job/155842192168) and remove the temporary comparison. [Host credential and path check](tests/test_state.py)
- [x] Resolve all 14 [Windows PowerShell cmdlet timeouts](https://github.com/fel1x-chen/shell-agent/actions/runs/50503522646) on [Python 3.10](https://github.com/fel1x-chen/shell-agent/actions/runs/50507194942/job/155843279562) and [3.13](https://github.com/fel1x-chen/shell-agent/actions/runs/50507194942/job/155843279604) with the original commands and 10-second limit.
- [x] Refresh the [GitHub landing page](README.md), [contributor guidance](CONTRIBUTING.md), [issue forms](.github/ISSUE_TEMPLATE) and [regression checks](https://github.com/fel1x-chen/shell-agent/actions/runs/50507194942).
- [x] Test both desktop packages and installed CLIs as ordinary users at `e9d2660`. [Build checks, hashes and limits](docs/release-rc1.md) · [Command evaluation](docs/field-evaluation.md).
- [x] Verify the versioned Windows and Linux desktop archives and checksum uploads in [GitHub Actions](https://github.com/fel1x-chen/shell-agent/actions/runs/50507194942).

**V2.0 stopping point:** Close the six milestones and owner acceptance, then prioritize maintenance and security fixes. Keep the existing TCP, ZIP, CSV and HTTPS examples. General desktop automation and additional business-specific tools are outside this release.

## Previous candidate and outstanding acceptance

- [x] Candidate D (`795d63e`) distinguishes execution from verified completion and rechecks requested artifacts. [Results](docs/release-dec12.md)
- [x] Both platforms support one bounded sandbox text export, reviewed CSV projection and scoped HTTPS download. [File workflows](docs/usage.md#reviewed-workspace-files) · [CSV trials](docs/evaluation-results/release-dec12/live-csv-d.json)
- [x] Recorded 49 fixed-policy cases, 270 live trials, two desktop holdouts and ordinary-user installation checks. [Release evidence](docs/release-dec12.md) · [Windows timing](docs/windows-sandbox-timing.md)
- [ ] **Owner acceptance.** Generate a command in Chat, inspect and decline it, then approve a revised command and verify the output. Complete the [five-minute desktop walkthrough](docs/usage.md#five-minute-desktop-acceptance). Decline publication once and identify the missing result from the UI.
- [ ] **Trusted Windows distribution.** Sign the bundle with a trusted publisher certificate and test it under enforced application control on a clean Windows installation. The unsigned candidate was blocked.
- [ ] **Account owner.** Confirm rotation of the DeepSeek API key previously shared in chat and verify one benign request. Record only the status.

## Platform roadmap

[Secure AI Agent Platform](docs/platform-roadmap.md) is a local team pilot. These tasks are independent of the V2 release checks above. Check each item only after linking evidence.

- [x] Document the architecture, delivery sequence and acceptance criteria. Check the [example command](docs/platform-roadmap.md#first-demonstration) on matching, nonmatching and empty input. [Local check](PROGRESS.md#2026-12-20)

### P0 · Define the boundary

- [x] Freeze a bilingual log-count task, equivalent direct command, expected counts, scope and negative cases. [Fixture](platform/contracts/log-count.json) · [Linux checks](platform/runner/probe.py)
- [x] Define [API and runner messages](platform/contracts/README.md). Test identical review bytes in [Go](platform/api/internal/review/review_test.go) and [Python](platform/runner/test_review.py) with spaces, Unicode, empty arguments and a changed revision. [Shared fixtures](platform/contracts/review.json)
- [x] On a Linux VM, verify project access, blocked source writes and network access, and refusal to launch without isolation. [Probe](platform/runner/probe.py) · [Local result](platform/contracts/README.md#reproduce-p0)

### P1 · Team review without execution

- [x] Bring up [Gin and MySQL](deploy/compose.yaml). Run [migrations](platform/api/migrations/001_review.sql) and [seed two projects](platform/api/fixtures/seed.sql) with requester, reviewer, auditor and administrator roles.
- [x] Validate [JWTs](platform/api/internal/auth/auth_test.go) and enforce membership and role checks. Test expired tokens, self-approval and cross-project access on the [running API](platform/tests/test_team.py).
- [x] Submit and inspect a fixed proposal through the [CLI](platform/client/README.md). Verify identical retries and conflicting payloads in [integration tests](platform/tests/test_team.py).
- [x] Record a decision and audit event in [one transaction](platform/api/internal/team/transitions.go). [Race two reviewers and reject stale revisions](platform/tests/test_team.py).

### P2 · One isolated command

- [x] Register a [runner and read-only snapshot](platform/api/migrations/002_runner.sql). [Resolve commands](platform/runner/engine.py) before [showing the exact review](platform/client/client.py).
- [x] Check identity, grants and policy at [claim](platform/api/internal/team/runner.go). [Race claims](platform/tests/test_runner_api.py) and reject changed [files and binaries](platform/runner/test_engine.py).
- [x] Collect bounded streams, exit status and independent counts. Verify a [wrong zero exit](platform/tests/test_live_runner.py), [network denial and timeout cleanup](platform/runner/test_engine.py).
- [x] Cancel [before and after claim](platform/tests/test_runner_api.py). [Lose a report](platform/tests/test_live_runner.py), observe an unknown outcome and reconcile late evidence without replay.

### P3 · Natural language demonstration

- [x] Expose [FastAPI proposals and clarification](platform/planner/service.py). Supply approved tool names, reference material and workspace metadata. [Check the plan boundary](platform/api/internal/team/planner_test.go).
- [x] Route direct and generated proposals through the [same review](platform/api/internal/team/runs.go). [Stop the planner](PROGRESS.md#2026-12-20) and verify direct execution stays available.
- [x] Demonstrate the [bilingual task, declined revision, correction, fresh approval and audit view](platform/tests/test_planning.py) against a [simulated provider](platform/planner/fixture.py) and live Linux worker. Keep log instructions outside the approval path.

### P4 · Asynchronous delivery and limits

- [x] Add the [transactional outbox](platform/api/migrations/003_outbox.sql) and [publisher confirms](platform/api/internal/outbox/). [Recover a pending approval](platform/tests/test_outages.py) after RabbitMQ restarts.
- [x] Inject [duplicate deliveries and disconnect before acknowledgment](platform/tests/test_broker.py), [race claims](platform/tests/test_runner_api.py) and [reconcile a late report](platform/tests/test_live_runner.py). Count actual launches independently.
- [x] Enforce [user and project planning quotas](platform/api/internal/quota/quota_test.go) with Redis. Test [concurrent limits, Redis loss and continued cancellation](platform/tests/test_outages.py). [Benchmark attaching the public reference](PROGRESS.md#2026-12-20) before deciding on caching.

### P5 · Pilot acceptance

- [x] Reproduce the Compose deployment on fresh volumes and set up a clean Linux worker. Verify [port and credential boundaries](platform/tests/test_deployment.py), [resource limits and process cleanup](platform/runner/test_engine.py).
- [x] [Expire stored specifications and output](platform/api/retention.sql). [Verify](platform/tests/test_retention.py) that the redacted audit retains decisions and outcomes without raw payloads.
- [x] Provide the [review inbox](platform/api/internal/team/inbox.go) for the load test. [Check access and removal after a decision](platform/tests/test_team.py).
- [x] Add [Prometheus metrics](platform/api/internal/team/metrics.go) and a [Grafana dashboard](deploy/monitoring/grafana/shell-team.json). [Trigger and clear](platform/tests/test_monitoring.py) worker, unknown outcome and planner failure alerts.
- [x] Measure [first proposals](docs/evaluation-results/team-pilot/first.jsonl) separately from [independent recorded-command replay](platform/bench/replay.py).
- [x] Assess required effects before offering a partial read-only answer. [Retest the frozen sample](docs/evaluation-results/team-pilot/retest.jsonl) and [keep the first score](docs/evaluation-results/team-pilot/first-results.jsonl).
- [x] Configure [CI](.github/workflows/team.yml) for unit, service integration and cross-language tests. Run the commands locally and [test isolation separately on Linux](platform/tests/test_live_runner.py).
- [x] [Reject an unregistered executable alias and a review larger than 64 KiB](platform/tests/test_live_runner.py) without blocking the next pending job.
- [x] Repeat the [worker checks](platform/tests/test_live_runner.py) after fixing queue progression. Remove disposable services, trial volumes and credentials. [Final local checks](PROGRESS.md#2026-12-20)
- [x] Verify the [hosted team workflow at `34dcf59`](https://github.com/fel1x-chen/shell-agent/actions/runs/50592225287) after pushing to `main`.
- [x] Freeze [bilingual requests and expected actions](platform/bench/prompts.json) independently of planner development.
- [x] Publish [query plans, API load results, model accuracy, approval integrity and failure drills](docs/team-pilot.md) with the exact commit and environment. Block the pilot on unauthorized access, duplicate launch or false verification.

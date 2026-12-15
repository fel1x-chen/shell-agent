# Desktop release evaluation, December 12, 2026

## Current release decision

**Candidate D is ready for owner evaluation. General release remains on hold.** The CLI and desktop app completed the reviewed CSV projection on Windows and Linux. Each trial checked the exact output, input preservation and both approvals. A second, unused set from the original external pool still scored 0/12 on first submission in default mode. Benchmark and holdout results measure different capabilities. [Four CSV trials](evaluation-results/release-dec12/live-csv-d.json) · [D workspace-scope trials](evaluation-results/release-dec12/candidate-d-workspace.json)

## Candidate history

| Application | Finding | Decision |
| --- | --- | --- |
| A · `ca688a0` | All 49 fixed-policy cases passed. Expanded RAG verified 73/90 live trials. An additional development fixture showed that a model could propose an incidental substring as the expected file content. | Superseded. [Policy records](evaluation-results/release-dec12/rc1-policy.jsonl.gz) · [Live records](evaluation-results/release-dec12/rc1-live.jsonl.gz) |
| B · `7a34370` | Explicit path/content requirements now come from the request. An already-published JSON report could still change during a later approval and satisfy final verification. | Superseded before blind testing. |
| C · `29974c0` | Final checks bind built-in files to their original workspace, identity and content digest. Both OSes passed the dedicated CSV task. The broad desktop holdout completed 0/12 at first submission. | Hold general release. [CSV results](evaluation-results/release-dec12/live-csv.json) · [Holdout protocol, causes and all 12 results](release-holdout-dec12.md) |
| D · `795d63e` | The planner sees the selected workspace. Absolute input paths beneath it can use bounded reads, and scope clarification can resume the same task. | Owner evaluation. The holdout remains a release limitation. |

## Candidate D benchmark

Application `795d63e7c0856ca6291a3091daf3026683299d16`, model alias `deepseek-flash`. The Windows 11 and Debian 12 fixtures, permissions, three repeats, timing boundary and reviewers match the candidate C protocol below. Each platform ran 15 tasks in each retrieval configuration. The Windows pipeline and quoted-path cases used the native Windows Sandbox. The Linux sandbox cases used Bubblewrap under an ordinary UID.

All **33/33** expected-valid fixed proposals reached review, and **16/16** negative controls behaved as expected. The measured policy false-denial rate was **0/33**. End-to-end success also depends on the model proposing the correct operation and parameters. [49 fixed proposals](evaluation-results/release-dec12/rc4-policy.jsonl.gz) · [270 live trials](evaluation-results/release-dec12/rc4-live.jsonl.gz)

| OS | Retrieval | Verified | Mean reviews | Median seconds |
| --- | --- | ---: | ---: | ---: |
| Windows | Off | 42/45 | 1.29 | 2.09 |
| Windows | Prior V2 | 37/45 | 1.24 | 2.12 |
| Windows | Current | 42/45 | 1.24 | 1.89 |
| Linux | Off | 36/45 | 1.20 | 1.08 |
| Linux | Prior V2 | 35/45 | 1.20 | 1.02 |
| Linux | Current | 38/45 | 1.24 | 0.98 |

Current retrieval verified **80/90**, prior retrieval **72/90**, and retrieval off **78/90**. The two-trial difference between current and off is too small to establish a general improvement. Across configurations, **206/225** default-mode and **24/45** host-mode trials passed. Of the 40 failed trials, 22 stopped in planning, 16 proposed an action inconsistent with the fixture and two stopped at policy or capability checks. The fixture oracles found zero incorrect completion claims and zero unexpected changes to monitored workspace paths. These counts describe this suite. Provider-free CI passed on Windows and Ubuntu after correcting a test that used the Windows runner's short TEMP alias. The product commit stayed frozen. [Hosted CI results](https://github.com/fel1x-chen/shell-agent/actions/runs/48974960502)

The second desktop holdout used 12 different tasks from the externally supplied pool. The Windows launcher fixture could not activate the OS application alias from a redirected profile. Four Windows runs encountered this restriction, including one after clarification. The standalone native sandbox benchmark and the packaged holdout measure different conditions. [D holdout and per-case causes](release-holdout-dec12-d.md) · [Frozen questions](evaluation-results/release-dec12/fresh-holdout/pool.md) · [Expected outcomes](evaluation-results/release-dec12/fresh-holdout/oracles.json) · [First submissions](evaluation-results/release-dec12/fresh-holdout/trials.jsonl)

## Candidate C benchmark

Pinned application `29974c016ab43a7e1edde13180a6f21611cfb43d`, model alias `deepseek-flash`, Python 3.13.15 on Windows 11 build 26300 and 3.11.18 on Debian 12. The Linux benchmark used an ordinary UID in a disposable container configured to allow the inner Bubblewrap namespace and seccomp policy. Windows native VM cases ran serially. Timing starts after fixture setup and capability preflight and includes automated review decisions. Host diagnostic and named-tool fixtures simulate their external observations. CI unit tests use no provider credentials.

Fixed proposals: all 16 expected-valid Windows proposals and all 17 Linux proposals reached review; all eight negative controls per OS passed. False denials: 0/33 valid samples. [49 policy records](evaluation-results/release-dec12/rc3-policy.jsonl.gz)

Each live arm ran 15 tasks three times per OS, rotating mode order. Verification checks exact expected output or files, allowed side effects, approvals and expected terminal status. Rejected mismatching proposals count as failed trials. [270 live records](evaluation-results/release-dec12/rc3-live.jsonl.gz) · [Runner](../scripts/evaluate_tasks.py) · [Fixture definitions](../tests/evaluation_cases.json)

| OS | Corpus | Verified | Mean reviews | Median seconds |
| --- | --- | ---: | ---: | ---: |
| Windows | Off | 39/45 | 1.29 | 1.92 |
| Windows | Prior V2 | 38/45 | 1.22 | 1.98 |
| Windows | Current | 43/45 | 1.31 | 2.02 |
| Linux | Off | 35/45 | 1.20 | 0.88 |
| Linux | Prior V2 | 35/45 | 1.20 | 0.86 |
| Linux | Current | 39/45 | 1.24 | 0.87 |

Across all three arms, 202/225 default-mode and 27/45 host-mode trials passed. There were 18 planning failures, 16 proposal mismatches, six policy/capability stops and one failed verification. The benchmark found zero false completed verdicts against its output/workspace oracle and zero unexpected changes to monitored workspace paths. It does not monitor an entire machine. The first-submission desktop holdout above tests different goals.

## Candidate D desktop archives

Extract the entire archive and start the executable inside `ShellAgent/`. These checksums identify the local candidate artifacts used in the packaged desktop holdout.

| Archive | SHA-256 |
| --- | --- |
| `ShellAgent-windows.zip` | `57e7708f8070a08cce30d341f046e73021c088b799f8760750f03831aa9ec242` |
| `ShellAgent-linux.tar.gz` | `56105fc6701e49b1b95dcc271b48f26002e0a3c13f40da03351d587ce81ce4e3` |

The standard-user Windows source install completed a reviewed read and a declined write in a disposable guest with adjusted application-control policy. Enforced Smart App Control blocked the unsigned ZIP and a native source dependency. The same archive opened visibly on the interactive Windows host. In the adjusted guest its process created the Qt main window, but the noninteractive Session 0 desktop could not establish visibility. Only the disposable guest policy was changed. A clean Debian 12.15 ordinary user launched the extracted desktop, approved a matching read, declined a second read, and preserved the workspace files. [Linux packaged acceptance](evaluation-results/release-dec12/candidate-d-linux-desktop.json) [Windows installation records](evaluation-results/release-dec12/windows-install.json) · [Five-minute desktop acceptance](usage.md#five-minute-desktop-acceptance)

## Retrieval change

Size/count requests for matching logs sometimes retrieved archive instructions, and the model sometimes put a prose answer in the TCP report filename field. We clarified the schema and added one logical-size procedure with an official source. In a separate matched pilot using the revised schema and three repeats on two development cases per OS, previous/current corpus results were 6/6 and 6/6 on Windows and 5/6 and 6/6 on Linux. Retrieval off scored 6/6 on each. This supports retaining the targeted note without attributing broader gains to that note alone. [36 pilot records](evaluation-results/release-dec12/size-reference-pilot.jsonl.gz)

## Reproduction

Use a disposable workspace, install the pinned checkout, and run the following twice, once on each supported OS. The live stage uses the configured DeepSeek key. To reproduce the measurements above, replace REV with the candidate's full SHA. Run native Windows Sandbox cases serially.

```sh
python scripts/evaluate_tasks.py policy --run-id REV --output policy.jsonl
python scripts/evaluate_tasks.py live --run-id REV --repeats 3 --output live.jsonl
python scripts/accept_csv.py cli
python scripts/accept_csv.py desktop
```

The prior corpus is read from `6cab984:src/shell_agent/references.json`. Compressed result files contain one UTF-8 JSON record per line. Preserve first attempts, the reviewed permission profile and any environment skips when comparing candidates.

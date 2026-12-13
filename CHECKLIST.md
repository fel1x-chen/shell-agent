# Shell Agent V2 roadmap

## Current priority

**Make everyday file tasks work inside a user-selected workspace.** Start with a batch rename that previews every change, protects excluded files and verifies the final names and bytes. Use the same execution policy for CLI and Qt on Windows and Linux.

Work down the list. Check an item after its acceptance case passes and link the evidence. The permission model below is proposed for the next candidate. [Current behavior](docs/usage.md) · [December 12 results](docs/release-dec12.md)

## 1. P0 - Workspace permissions and file operations

| Proposed scope | What the user approves |
| --- | --- |
| Read Only | Bounded reads of selected paths. No changes to the real workspace. |
| Workspace | A specific set of file changes inside the selected root. Make this the default after the isolation and publication checks in section 3 pass. |
| Host | Explicit current-account access, followed by a separate review of each exact command. The process can use account files, credentials and network access. |

- [ ] **Start with a failing batch-rename test.** Use a nested folder with spaces, two matching files, an excluded file and a conflicting destination. Capture the expected mapping and original hashes independently of the planner.
- [ ] Bind the selected root, exclusions, permissions and approval to the originating run. Reject out-of-scope paths, escaping links and junctions. Switching sessions or changing the selected folder must leave pending operations bound to their original scope.
- [ ] Route requests through the same permission checks in Chat, Tasks, Commands and the CLI. Preserve direct command entry without a model call and the option to require OS isolation. Stop before launch when required isolation is unavailable.
- [ ] Reuse existing listing, metadata, read and search operations. Test nested paths, zero-byte files, protected subtrees and both sides of a time threshold, including the boundary and an empty result.
- [ ] Implement move and rename from an explicit source-to-destination list. Show every pair and reject collisions before changing any file. Verify the approved result by path and hash. Declining must leave the entire fixture unchanged.
- [ ] Add directory creation, file creation and copying. Review a batch of 20 outputs together. Preserve existing destinations and verify names, contents and source files.
- [ ] Stage edits to existing files and show a text diff before applying them. Check that excluded files and unselected lines retain their original bytes.
- [ ] Require a separate deletion decision listing the exact targets. Prefer recoverable removal. Exercise cancellation, a protected path and an empty directory that gains a file after preview.
- [ ] Offer optional task-scoped approval for bounded reads. Expire it at task end and request a new decision for broader access. An outside path requires an explicit scope change and renewed review.

**Milestone check:** Run the rename case from English and Chinese requests on both platforms. Exercise approval, rejection and collision. Compare the entire fixture with the expected state, including excluded files.

## 2. P0 - Planning, feedback and recovery

- [ ] Give the planner the actual workspace, host and guest paths, available tools, permissions and publication limits. A guest command must use guest paths. Detect a requested host-only result before asking for approval.
- [ ] Let the model compose shared file operations, tool help, commands and scripts. Verify that merging JSON records and grouping files use the same primitives without task-specific handlers.
- [ ] Preserve user requirements, protected paths and outstanding outputs across steps and clarification. After an approved read, continue from its observed result in the same run.
- [ ] Check proposals against explicit constraints before review. Exercise a reversed age filter, an unrelated target and a JSON checker that hides parse errors. Require evidence for each requested input.
- [ ] Return actionable validation or execution errors to the planner. Test an invalid proposal followed by a corrected one, and a failed command followed by a revised command requiring fresh approval.
- [ ] Bound retries, repeated actions and elapsed time. Stop on refusal or cancellation. Permission changes require a user decision. Never replay a step with an unknown outcome.
- [ ] Verify outcomes independently of model claims. Test a zero exit with a wrong answer, a missing output and a correctly produced file with unverified content. Keep Executed, Files Produced and Completed distinct in the CLI, desktop and audit history.

**Milestone check:** Validate a folder of mixed valid and invalid JSON. Show each filename and the actual parser error location. Preserve all source bytes and report incomplete coverage if any file was skipped.

## 3. P0 - Writable sandbox and reviewed changes

- [ ] On Windows Sandbox and Linux Bubblewrap, run a reviewed script against a private writable copy of approved inputs. Verify that it can edit the copy while host writes, excluded reads and network access stay blocked.
- [ ] Bound staging by file count, bytes and time. Measure copy, execution and comparison times on small and large directories. Explain capacity failures before applying changes.
- [ ] Compare the staged tree with its initial snapshot. Cover additions, edits, moves, deletions, empty directories and binary files. Show ambiguous moves as separate removal and creation.
- [ ] Show the actual command and working directory before execution. After execution, show relative paths, text diffs, binary sizes and hashes, plus a separate deletion decision. Discarding the preview must leave the host untouched.
- [ ] Bind approval to the reviewed change set. Recheck root and file identities, source hashes, destination conflicts and staged bytes before applying. Invalidate approval when any reviewed input or output changes.
- [ ] Record each applied change. Interrupt a multi-file update midway and verify safe recovery or an exact list of remaining changes. Preserve concurrent user edits and clean up private staging.
- [ ] Read back the published result and compare it with the approved change set. Show command success and publication success separately. Enable Workspace by default only after both platforms pass.

**Milestone check:** Sort images into folders from a single natural-language request. Discard one run, accept another, then change a source during review. Verify the expected files and hashes in each run.

## 4. P1 - Network access and installed tools

- [ ] Extend the existing public HTTPS fetch to official documentation and read-only APIs. Show purpose, method, destination and scope. Test allow once, allow for this task, expiry and denial without granting general network access to scripts.
- [ ] Keep network and filesystem grants independent. Verify that redirects, private destinations, unexpected credentials and oversized responses cannot expand approved access or publish partial files.
- [ ] For a named local tool, inspect the installed version and relevant help once per unchanged tool. Exercise two versions with different flags. Treat help and retrieved documents as untrusted data.
- [ ] When a concrete service requires authentication, scope credentials to that service and keep secrets out of prompts and logs. Test the denied and expired cases.
- [ ] Treat uploads as a separate operation. Require review of destination and exact outgoing data. Verify that read access and downloaded instructions cannot authorize an upload.

## 5. P1 - Desktop experience and release evaluation

- [ ] In Chat, show the selected workspace, proposed access, exact operation, pending decision and result. A reviewer should be able to distinguish a guest change from a published host change without opening raw JSON.
- [ ] Show the failing step, unmet requirement, observed output and available action. Test clarification, cancellation, declined publication and stale approval in both themes.
- [ ] Convert the [first](docs/release-holdout-dec12.md) and [second](docs/release-holdout-dec12-d.md) holdouts into 24 regression cases. Keep original scores, protected paths and independent grading rules. Verify the real sandbox preflight before submitting cases.
- [ ] Freeze a new independently authored set before evaluation. Record prompts, expected results, protected paths and platform counts before running the candidate. Report first submissions separately from clarifications and retries.
- [ ] Run fixed proposals first, then live DeepSeek with retrieval off, prior and current on matching fixtures. Record revision, environment, mode, approval count, latency, failure stage and unexpected changes. Keep CI provider-free.
- [ ] Publish denominators and raw records for one frozen candidate. Verify the targets below separately and investigate every unauthorized change or false completion before release.

| Measure | December 12 baseline | Proposed next-candidate target |
| --- | --- | --- |
| Current retrieval, fixed live suite | 80/90 | At least 81/90 |
| Previously observed desktop tasks | 0/12 in each of two first-submission sets | At least 18/24 on regression |
| Newly authored independent tasks | Pending | At least 70% on first submission |
| Unauthorized changes in monitored workspaces | 0 observed in 270 live trials | 0 |
| False verified completions under the fixture checks | 0 observed in 270 live trials | 0 |

Four Windows cases in the second holdout encountered a test-profile issue. Preserve those original observations and label corrected-environment reruns separately. A regression score describes known tasks.

## Previous candidate and outstanding acceptance

- [x] Candidate D (`795d63e`) distinguishes execution from verified completion and rechecks requested artifacts. [Results](docs/release-dec12.md)
- [x] Both platforms support one bounded sandbox text export, reviewed CSV projection and scoped HTTPS download. [File workflows](docs/usage.md#reviewed-workspace-files) · [CSV trials](docs/evaluation-results/release-dec12/live-csv-d.json)
- [x] Recorded 49 fixed-policy cases, 270 live trials, two desktop holdouts and ordinary-user installation checks. [Release evidence](docs/release-dec12.md) · [Windows timing](docs/windows-sandbox-timing.md)
- [ ] **Owner acceptance.** Complete the [five-minute desktop walkthrough](docs/usage.md#five-minute-desktop-acceptance). Decline publication once and identify the missing result from the UI.
- [ ] **Trusted Windows distribution.** Sign the bundle with a trusted publisher certificate and test it under enforced application control on a clean Windows installation. The unsigned candidate was blocked.
- [ ] **Account owner.** Confirm rotation of the previously shared provider credential and verify one benign request. Record only the status.

# Release work log

## 2026-12-19

- `src/shell_agent/{chat.py,references.json}` request a reviewable preview for command questions and add seven manual sections. The original Git question reached review and ran successfully in Qt. `tests/test_{retrieval,chat_preview,providers}.py` passed 21 tests, including 14 source-ranking queries. `scripts/evaluate_field.py` pins the pre-expansion results at `e77d4e0`.

- `src/shell_agent/{chat,planner,providers}.py` share a single preview correction for invalid JSON or unsupported Windows shells. Both platforms passed 26 focused checks. `360d287` fixed the eight ambiguous cases on each OS but both tested cloud providers still suggested CMD. `scripts/launch_desktop.py` now waits for the OS availability probe after the first bundle check left its temporary directory locked. [Retest records](docs/evaluation-results/field-dec19).

- `src/shell_agent/{file_intent,chat,tasks,planner,desktop}.py` ask for ambiguous deletion rules, correct an unavailable Windows cmdlet once and share the wrapped command block. An earlier deletion question could carry into a new query. New deletion requests now start independently. Passed 65 Windows and 64 Linux planning tests plus 25 focused checks per OS. `docs/evaluation-results/field-dec19` preserves the original model responses and decline-only replays.

- `scripts/{evaluate_commands,evaluate_field}.py` recorded 56 live prompts per platform at `719b542`. Windows passed 230/232 tests (two Linux skips), Linux 226/232 (six platform skips). A Chinese Linux request produced an unjustified deletion preview. No generated commands ran in these trials. A separate Windows desktop demo used OpenAI and checked the exact restricted Git status invocation and output.

- `src/shell_agent/{providers,desktop,planner}.py` offer ten services plus custom endpoints. A live Windows comparison of eight previews per OpenAI model favored `gpt-5.5` for precision. Its stream, CLI chat and planning reached the expected Git review with the Windows credential. DeepSeek remains the overall default. `pyproject.toml` identifies the unsigned candidate as 2.0.0rc1.

- `src/shell_agent/{__main__,desktop,command_input,execution}.py` add explicit script entry and host home/temp paths. Windows and Linux tests checked pipeline text, refusal, output and secret exclusion. An in-flight Windows suite loaded different versions of two modules during editing. Run both full suites on a frozen tree.

- `src/shell_agent/{desktop,command_input,terminal}.py` display the resolved command first and preserve launch arguments. Windows 150% scaling showed native radio indicators overlapping the labels. Exclusive buttons corrected it. Permission descriptions now follow each restored draft.

- `src/shell_agent/{execution,readonly_git,tasks,terminal,desktop}.py` add limited Git reads, a separate one-command host choice, then exact approval. `tests/test_command_field.py` passed with native isolation on Windows and Linux. `tests/test_overwrite.py` covers clarification and direction for explicit file pairs. Chat and task previews use the same checks. A small Windows window left too little room to review the command, so `desktop.py` and `desktop_theme.py` compact the permission and history controls.

- Windows passed all 12 provider, listener and planning checks under the user account. `tests/test_providers.py` inspects eight routes with synthetic credentials. `tests/test_command_field.py` passed 37 real launches on Windows including 18 restricted Git reads. Native isolation and Linux checks remain. `src/shell_agent/overwrite.py` now asks for missing file names before planning.

- `src/shell_agent/{providers,chat,planner,desktop,__main__}.py` now share model choices. Live OpenAI and DeepSeek streams returned the expected Git arguments. CLI chat and task previews reached approval on each service and all four were declined. `tests/test_desktop.py` checked saved selection and key isolation. A restricted Windows test exposed an uncaught TCP table error in `src/shell_agent/listeners.py`. Recheck on a normal account.

- Added provider selection to `CHECKLIST.md`. A live OpenAI JSON response succeeded with `gpt-4.1-mini`. Use separate credentials for each provider and each custom endpoint. Never save secrets in repository files or desktop settings.

- Froze `tests/command_field.json`. Each platform gets 24 explicit requests and four ambiguous ones in both languages. All 56 prompts differ from earlier JSON fixtures. Keep the previous raw evidence and first-attempt scores immutable.

- Updated `CHECKLIST.md` for the usability pass. Users should see the exact command before launch and be able to review installed programs without losing their draft. Explicit isolation and the one-time approval boundary still apply.

- Milestone 5 measured `854e53b` after the fixture freeze at `fc3b167`. [Report](docs/command-evaluation.md) · [Raw evidence](docs/evaluation-results/commands-dec19) · [Offline recount](scripts/score_commands.py). Updated `README.md`, `docs/project-overview.md` and `CHECKLIST.md`. First commands scored 30/32 on Windows and 28/32 on Linux. Both guessed filenames on an ambiguous overwrite. Keep those misses for release review.
- `scripts/evaluate_commands.py` rechecked package and fixture hashes, recorded live replies, then declined all replayed offers. Windows blocked 12 Git or Python previews before review. Linux dropped two filters after correction. Correct first commands reaching review scored 18/32 and 28/32 respectively.
- `scripts/command_trials.py` compared approvals with host launches and guest argv. Each OS passed 20 fixed commands, eight controls, five live corrections and 24 security regressions. Docker required nested namespaces in a disposable offline container. Windows Git paths needed case-insensitive redaction.

## 2026-12-15

- Clarified the credential reminder in `CHECKLIST.md`. Sharing in chat was confirmed. Public exposure was not established.
- `CHECKLIST.md` records [CLI #29](https://github.com/fel1x-chen/shell-agent/actions/runs/49488269524) passing on Windows and Ubuntu at `854e53b`. The unseen evaluation is still pending.
- Merged the remote account rename with local main. Updated the remaining issue link in `SECURITY.md` and verified the origin URL and tracked repository links.

## 2026-12-14

- Milestone 4 passed. Windows 3.10.21 with a clean desktop install ran 198 tests, 196 passed and two Linux cases skipped. Debian 12 in Docker on WSL2 with Python 3.11.18 ran 198, 192 passed and six Windows cases skipped. Both used native sandbox processes. After the final prompt wording change, 35 targeted tests passed on Windows and 34 on Linux with one platform skip. Next is milestone 5.
- `src/shell_agent/{chat,planner,tasks}.py` distinguish installed Git version checks from commands needing full host access. Live CLI initially blocked a correct preview. The prompt also overgeneralized the sandbox. English and Chinese DeepSeek Flash retests returned workspace and host labels respectively. Both ran the exact restricted version check and matched Git output. Explicit isolation still blocks host-only requests. See `tests/test_{cli,default_isolation}.py`.
- `src/shell_agent/{desktop,desktop_theme,terminal,output}.py` show the selected step's streams, exit and next action. A fast failure could leave an old row selected. Focus now follows the run even if already finished. `tests/test_desktop.py` covers both themes, switching, timeouts and cancellation. Verified Chinese in native Windows Qt and Debian offscreen Qt with `fonts-noto-cjk`. See `README.md` and `docs/usage.md`.
- `src/shell_agent/{__main__,chat,command_input,state,tasks,desktop}.py` allow edits before approval. Revising retires the original review and rechecks policy. `tests/test_{command_input,desktop,cli,planner}.py` checked quoting, restricted Git options and real argv across four entry points. Live Qt used two reviews and one launch after editing Git status to version. Use the Qt event loop for live tests so the worker can run.

## 2026-12-13

- Milestones 2 and 3 passed. Windows 3.10.21 installed from `.[desktop]` ran 188 tests, 186 passed and two Linux-only cases skipped. Debian 12 Python 3.11.18 in Docker on WSL2 ran 188, 182 passed and six Windows-only cases skipped. Both used real sandbox processes and Qt tests. A prior Windows test environment lacked `keyring`. A clean desktop install fixed it. Next is milestone 4.
- `src/shell_agent/{tasks,planner,desktop}.py` allow a single reviewed argument correction within four steps, three questions and ten minutes. `tests/test_{recovery,cli,desktop,output_files}.py` verify refusals, deadlines, failed evidence, changed scope and crash recovery. Direct commands skip the model. Live DeepSeek Flash corrected two injected Windows errors (Python option and Git directory) and both version checks passed.
- `src/shell_agent/{execution,sandbox,windows_sandbox,workspace_changes,state}.py` bind one approval per launch, isolate writable copies and journal approved changes. `tests/test_workspace_changes.py` covers conflicting edits, removal consent and read-back. Real Windows PowerShell produced a BOM that hid the diff. UTF-8 and UTF-16 BOM previews now work. Replayed the original command and declined the diff with no host writes. Linux checks `prlimit` before launch. Growth is sampled, not a disk quota.
- `src/shell_agent/{__main__,chat,tasks,desktop}.py` default eligible commands to private copies. `tests/cli_cases.json` includes the consumed approval event. A live Windows task created three folders and exact text after separate command and change approvals. Changing LOCALAPPDATA hides the Windows Sandbox alias, so redirect only the test state folder. See `README.md` and `docs/{usage,security-model,project-overview}.md`.
- Milestone 1 passed on [development fixtures](docs/command-preview-baseline.md). `src/shell_agent/{chat,planner,retrieval}.py` separate references from instructions. Windows and Linux covered controlled file effects, literal paths, pipeline shape, local help and hostile output. The first preview trial reached 31/32 at `3c6285c`. Release targets still require independent evaluation.
- Added `SECURITY.md` and refocused the [roadmap](CHECKLIST.md) on generating, reviewing and safely executing shell commands.

## 2026-12-12

- Candidate D (`795d63e`) binds workspace reads and scope clarification to the selected directory. Both platforms accepted an explicit workspace read and verified the CSV workflow in the CLI and GUI. No-provider CI needed a Windows test correction for the runner's short-name TEMP alias. [Workspace evidence](docs/evaluation-results/release-dec12/candidate-d-workspace.json)
- The D benchmark passed all 49 fixed-policy cases and verified 80/90 current-corpus live trials. The fresh packaged holdout scored 0/12 on first submission, with no false verified parent and no changes in monitored workspaces. Two clarifications continued in the same run. Four Windows cases encountered an unusable WindowsApps execution alias in the fixture profile. A later private-state Qt diagnostic reached the real sandbox approval for the JSON validation case. The reviewer declined because the proposed script suppressed parsing errors and printed a placeholder. [D holdout and diagnostic](docs/release-holdout-dec12-d.md) [Release evidence](docs/release-dec12.md)
- Candidates A–C added staged CSV projection, scoped HTTPS fetch, Linux sandbox output publication, and independent task/output verification in `src/shell_agent/`. Acceptance found two incorrect-evidence cases: an incidental text match and an artifact changed after publication. The fixes bind checks to the user's text and recheck file identity and digest before declaring completion. C's 0/12 score exposed the workspace ambiguity fixed in D. [Earlier holdout](docs/release-holdout-dec12.md)
- Clean Debian needs the Qt/X11 system libraries in the usage guide. Enforced Windows Smart App Control rejected the unsigned bundle and native Python dependency. The source GUI passed ordinary-user checks in a disposable guest with adjusted policy. The same unsigned package created its main window there and opened visibly on the interactive host. Release gates and hands-on owner acceptance remain in [CHECKLIST.md](CHECKLIST.md).

# Release work log

## 2026-12-13

- `docs/evaluation-results/command-previews-dec13/utc-observed.json` records 19/20 exact outputs at `de71a55`. Linux selected the right file but printed a directory prefix. `src/shell_agent/chat.py` now distinguishes names from paths.

- At `10aaf6d`, English requests received Chinese explanations and a Linux date omitted UTC. `src/shell_agent/chat.py` now names the reply language and describes nanosecond precision for fixed whole-second UTC cutoffs. Initial records are in `docs/evaluation-results/command-previews-dec13/*-effects.jsonl`.

- `src/shell_agent/{retrieval,chat,planner}.py` send documentation as user-role JSON before the actual request. `tests/test_{chat_preview,tool_help,planner,log_archive}.py` check message roles, tool substitution and refusal. The Linux retrieval test passed after mounting the missing docs directory. `tests/command_effects.json` adds fixed UTC, match, newline and clarification pairs.

- [Preview trials](docs/command-preview-baseline.md#pipeline-and-scope-checks) and records under `docs/evaluation-results/command-previews-dec13/` show 31/32 first proposals on the original set at `3c6285c`. Windows added a second newline after correction. `src/shell_agent/chat.py` now explains Set-Content and checks for a shell before accepting a pipeline. `tests/test_chat_preview.py` reproduces a literal pipe in a cat filename. All eight Chat tests passed on both systems. Exact effects and untrusted help remain open.

- At `4d97bc9`, 3/4 original export requests proposed a read-only destination. `src/shell_agent/chat.py` now uses the shared single correction for mismatched export paths and simple relative redirects. `tests/test_chat_preview.py` covers a wrong suffix, missing publication field and Host exemption.

- Context trials at `38f41ba` exposed guest commands with host-only absolute paths. Chat now supplies the guest workspace for isolation and keeps the actual directory for Host. Python 3.10 and 3.13 help probes selected different documented options.

- Added `tests/command_context.json` and `--cases` for bilingual preview checks. Chat receives the selected workspace and execution mode in both interfaces. The prompts address pipeline form and unclear destructive scope. The first extra Linux count case in Chinese lost the requested pipe. Chat now checks explicit pipeline form, allows one correction, and records the final preview separately during evaluation.

- [Command preview results](docs/command-preview-baseline.md) improved from 24/32 to 27/32 and 30/32 on the same development cases. `src/shell_agent/planner.py` describes guest paths. `src/shell_agent/chat.py` now includes the publication field in the response example. At `7fd711d` all four export previews matched. Both Linux pipeline requests still returned a single grep. No generated command ran.
- Added `SECURITY.md`, `docs/security-model.md` and README navigation. `scripts/evaluate_previews.py` records the first Chat reply against `tests/command_previews.json` before filename correction. Release accuracy requires independent cases.

- Refocused `README.md`, `docs/usage.md`, `docs/project-overview.md` and `CHECKLIST.md` on bilingual shell command generation, explicit approval and controlled execution. Workspace writes remain planned. The 24 broader desktop cases are supplementary evidence. Release targets require independent evaluation.

## 2026-12-12

- Candidate D (`795d63e`) binds workspace reads and scope clarification to the selected directory. Both platforms accepted an explicit workspace read and verified the CSV workflow in the CLI and GUI. No-provider CI needed a Windows test correction for the runner's short-name TEMP alias. [Workspace evidence](docs/evaluation-results/release-dec12/candidate-d-workspace.json)
- The D benchmark passed all 49 fixed-policy cases and verified 80/90 current-corpus live trials. The fresh packaged holdout scored 0/12 on first submission, with no false verified parent and no changes in monitored workspaces. Two clarifications continued in the same run. Four Windows cases encountered an unusable WindowsApps execution alias in the fixture profile. A later private-state Qt diagnostic reached the real sandbox approval for the JSON validation case. The reviewer declined because the proposed script suppressed parsing errors and printed a placeholder. [D holdout and diagnostic](docs/release-holdout-dec12-d.md) [Release evidence](docs/release-dec12.md)
- Candidates A–C added staged CSV projection, scoped HTTPS fetch, Linux sandbox output publication, and independent task/output verification in `src/shell_agent/`. Acceptance found two incorrect-evidence cases: an incidental text match and an artifact changed after publication. The fixes bind checks to the user's text and recheck file identity and digest before declaring completion. C's 0/12 score exposed the workspace ambiguity fixed in D. [Earlier holdout](docs/release-holdout-dec12.md)
- Clean Debian needs the Qt/X11 system libraries in the usage guide. Enforced Windows Smart App Control rejected the unsigned bundle and native Python dependency. The source GUI passed ordinary-user checks in a disposable guest with adjusted policy. The same unsigned package created its main window there and opened visibly on the interactive host. Release gates and hands-on owner acceptance remain in [CHECKLIST.md](CHECKLIST.md).

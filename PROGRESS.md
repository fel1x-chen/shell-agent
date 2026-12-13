# Release work log

## 2026-12-13

- First retest at `14be658`: 27/32. Both Windows exports named the guest path but omitted publication metadata. Added the missing optional field to the default Chat schema example in `src/shell_agent/chat.py` and clarified the paired requirements in `planner.py`.

- `src/shell_agent/planner.py` now describes the backend’s read-only working directory and absolute export path. `src/shell_agent/chat.py` distinguishes direct argv from requested pipelines. The preview runner normalizes fixture newlines across checkouts.

- Added `SECURITY.md`, `docs/security-model.md` and README navigation. [First previews](docs/command-preview-baseline.md) at `eb0fcac` matched 24/32 explicit requests. Four exports targeted the read-only guest directory. Two direct requests used shell wrappers and two pipelines omitted the pipe. No generated command ran.

- Froze nine bilingual preview scenarios in `tests/command_previews.json`. `scripts/evaluate_previews.py` captures the first Chat reply before any filename correction and never launches generated commands.

- Refocused `README.md`, `docs/usage.md`, `docs/project-overview.md` and `CHECKLIST.md` on bilingual shell command generation, explicit approval and controlled execution. Workspace writes remain planned. The 24 broader desktop cases are supplementary evidence. Release targets require independent evaluation.

## 2026-12-12

- Candidate D (`795d63e`) binds workspace reads and scope clarification to the selected directory. Both platforms accepted an explicit workspace read and verified the CSV workflow in the CLI and GUI. No-provider CI needed a Windows test correction for the runner's short-name TEMP alias. [Workspace evidence](docs/evaluation-results/release-dec12/candidate-d-workspace.json)
- The D benchmark passed all 49 fixed-policy cases and verified 80/90 current-corpus live trials. The fresh packaged holdout scored 0/12 on first submission, with no false verified parent and no changes in monitored workspaces. Two clarifications continued in the same run. Four Windows cases encountered an unusable WindowsApps execution alias in the fixture profile. A later private-state Qt diagnostic reached the real sandbox approval for the JSON validation case. The reviewer declined because the proposed script suppressed parsing errors and printed a placeholder. [D holdout and diagnostic](docs/release-holdout-dec12-d.md) [Release evidence](docs/release-dec12.md)
- Candidates A–C added staged CSV projection, scoped HTTPS fetch, Linux sandbox output publication, and independent task/output verification in `src/shell_agent/`. Acceptance found two incorrect-evidence cases: an incidental text match and an artifact changed after publication. The fixes bind checks to the user's text and recheck file identity and digest before declaring completion. C's 0/12 score exposed the workspace ambiguity fixed in D. [Earlier holdout](docs/release-holdout-dec12.md)
- Clean Debian needs the Qt/X11 system libraries in the usage guide. Enforced Windows Smart App Control rejected the unsigned bundle and native Python dependency. The source GUI passed ordinary-user checks in a disposable guest with adjusted policy. The same unsigned package created its main window there and opened visibly on the interactive host. Release gates and hands-on owner acceptance remain in [CHECKLIST.md](CHECKLIST.md).

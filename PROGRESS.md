# Release work log

## 2026-12-13

- Reorganized [CHECKLIST.md](CHECKLIST.md) around workspace operations, planning recovery, reviewed sandbox changes, network access and release checks. Start with a batch-rename regression. Workspace remains a proposed default pending cross-platform isolation and publication tests. The 24 observed tasks now count as regression cases.

## 2026-12-12

- Candidate D (`795d63e`) binds workspace reads and scope clarification to the selected directory. Both platforms accepted an explicit workspace read and verified the CSV workflow in the CLI and GUI. No-provider CI needed a Windows test correction for the runner's short-name TEMP alias. [Workspace evidence](docs/evaluation-results/release-dec12/candidate-d-workspace.json)
- The D benchmark passed all 49 fixed-policy cases and verified 80/90 current-corpus live trials. The fresh packaged holdout scored 0/12 on first submission, with no false verified parent and no changes in monitored workspaces. Two clarifications continued in the same run. Four Windows cases encountered an unusable WindowsApps execution alias in the fixture profile. A later private-state Qt diagnostic reached the real sandbox approval for the JSON validation case. The reviewer declined because the proposed script suppressed parsing errors and printed a placeholder. [D holdout and diagnostic](docs/release-holdout-dec12-d.md) [Release evidence](docs/release-dec12.md)
- Candidates A–C added staged CSV projection, scoped HTTPS fetch, Linux sandbox output publication, and independent task/output verification in `src/shell_agent/`. Acceptance found two incorrect-evidence cases: an incidental text match and an artifact changed after publication. The fixes bind checks to the user's text and recheck file identity and digest before declaring completion. C's 0/12 score exposed the workspace ambiguity fixed in D. [Earlier holdout](docs/release-holdout-dec12.md)
- Clean Debian needs the Qt/X11 system libraries in the usage guide. Enforced Windows Smart App Control rejected the unsigned bundle and native Python dependency. The source GUI passed ordinary-user checks in a disposable guest with adjusted policy. The same unsigned package created its main window there and opened visibly on the interactive host. Release gates and hands-on owner acceptance remain in [CHECKLIST.md](CHECKLIST.md).

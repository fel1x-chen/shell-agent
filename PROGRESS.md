# Release work log

## 2026-12-19

- [Hosted timing](https://github.com/fel1x-chen/shell-agent/actions/runs/50505776990) showed 0.3–2.4 seconds for standalone PowerShell, yet the same 14 Host cases exceeded 10 seconds. Replaced the ineffective warm-up in `.github/workflows/cli.yml` with a temporary comparison using synthetic input, reporting only timing and status.

- At `a702dea`, the full local Windows suite passed 234 checks with two Linux skips, including native isolation. The [hosted runner](https://github.com/fel1x-chen/shell-agent/actions/runs/50504774784) still timed out on 14 cmdlet checks. `.github/workflows/cli.yml` measures first and repeat Windows PowerShell module discovery before running the unmodified checks.

- A fresh Windows build from `a702dea` with `scripts/build_desktop.py` passed installation, a Git launch outside the checkout, archive integrity and desktop startup. Optional NumPy in the development environment inflated the archive to 62.9 MB. The clean build is 49.2 MB.

- Both Windows jobs in [CI 152d84e](https://github.com/fel1x-chen/shell-agent/actions/runs/50503522646) timed out on the same 14 PowerShell cmdlet cases. Both Ubuntu jobs passed. `src/shell_agent/execution.py` now passes `ProgramFiles` to Windows Host commands so PowerShell expands the module directory. `tests/test_state.py` reproduced the missing variable. The local retest passed 22 checks and skipped one native guest test. The 10-second limit is unchanged.

- `docs/usage.md` clarifies Windows credential precedence. An explicitly empty test variable prevented CLI key lookup. With the normal environment, the installed CLI matched the saved OpenAI entry without printing its value.

- `docs/field-evaluation.md` records the frozen RC1 application at `9773cab`. Windows passed 45/48 first and 46/48 final command checks. Linux passed 48/48. Concurrent VM use stopped 24 Windows reviews. An idle replay with the same response digest reached 48/48. Wrong quote characters and a legacy registry version are still recorded in `docs/evaluation-results/field-dec19/grades.json`.

- `9773cab` ran 236 tests per OS. Windows passed 234 with two Linux skips. Linux passed 230 with six Windows skips. Both desktop archives passed extraction and SHA-256 checks. Installed CLI tests ran from outside the checkout under ordinary accounts. `README.md`, `CONTRIBUTING.md`, `.github/` and `docs/release-rc1.md` cover setup, triage and build limits. Repository About edits were left unsaved for the owner.

- `src/shell_agent/desktop.py` lets history shrink and shortens long headers while retaining the full text. Windows at 150% showed history overlapping failure details. Checked both themes, long commands, refusal and exit 7 from 920 × 630 to 1260 × 760. [Live OpenAI review and result](docs/images).
- `src/shell_agent/references.json` and `tests/test_retrieval.py` add PowerShell 5.1 line selection and original-text matching. A broad Chinese term displaced counting and was removed. Recomputed the suffix count from the input after a hand-count error. All [eight generated read-only scripts](docs/evaluation-results/field-dec19/line-selection.jsonl) matched the fixed approvals and actual Host outputs.
- At `e316d1e`, Windows passed 234/236 and Linux 230/236 with platform-specific skips. [Field tests](docs/field-evaluation.md) reached all 48 reviews on each OS. Initial command quality on that retest was 45/48 and 48/48 respectively. `scripts/score_field.py` checks the fixture, reply hashes and human labels. Earlier misses stay in the report.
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

<p align="center"><img src="src/shell_agent/assets/shell-agent.png" width="88" height="88" alt="Shell Agent icon"></p>

<h1 align="center">Shell Agent</h1>
<p align="center">Turn English or Chinese requests into shell commands on Windows and Linux. Review the command and its effects before you run it.</p>
<p align="center"><a href="docs/usage.md">User guide</a> · <a href="docs/project-overview.md">Architecture</a> · <a href="docs/security-model.md">Security model</a> · <a href="SECURITY.md">Report a vulnerability</a> · <a href="CHECKLIST.md">Roadmap</a></p>

## Try it

In a Git repository, ask **“Give me a command to show changed files in short format.”**

Shell Agent can propose `git status --short` and explain the output. In desktop Chat, select **Review latest command**. In `shell-agent chat`, type `/run`. Check the executable, arguments, working directory and permissions, then approve once or decline.

Already know the command? Enter `git status --short` in **Commands** or run `shell-agent run git status --short` in a terminal. Direct input skips DeepSeek and goes through the same local review.

## Install from source

From the repository root, use Python 3.10 or later.

**Windows · PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[desktop]"
.\.venv\Scripts\shell-agent.exe desktop
```

**Linux**

```sh
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -e ".[desktop]"
shell-agent desktop
```

Choose **Change workspace** to select a folder. For chat and planning, enter your key under **DeepSeek key** or set `DEEPSEEK_API_KEY`. Planning can send relevant command output to DeepSeek. Direct commands work without a key.

## How execution works

Each step shows its operation, working directory and known targets before approval. Default mode handles bounded workspace queries and sends eligible general commands to OS isolation. Running with your account’s file and network access requires your explicit selection. A successful exit shows that the command ran. The result lists any additional checks on output or files. General workspace write access is planned for V2.0. [Permissions and platform limits](docs/usage.md#command-sandbox)

## Release status

The December 12 candidate is available for evaluation. All 33 valid fixed proposals reached review and all 16 negative controls passed. These tests measure policy behavior. The [first command preview baseline](docs/command-preview-baseline.md) measures generation separately. The two desktop holdouts each scored **0/12** on first submission in default mode. The app still struggles with unfamiliar multi-file tasks, and the Windows holdout also encountered a test-environment limitation. [Release results and raw records](docs/release-dec12.md)

To try the desktop bundle, extract the entire archive and launch `ShellAgent` from its folder. The Windows candidate is unsigned. Enforced Smart App Control blocked it on a clean Windows 11 guest. [Installation and platform requirements](docs/usage.md#desktop) · [Five-minute acceptance walkthrough](docs/usage.md#five-minute-desktop-acceptance)

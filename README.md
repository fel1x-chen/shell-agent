<p align="center"><img src="src/shell_agent/assets/shell-agent.png" width="88" height="88" alt="Shell Agent icon"></p>

<h1 align="center">Shell Agent</h1>
<p align="center">Turn English or Chinese requests into shell commands on Windows and Linux. Review the command and its effects before you run it.</p>
<p align="center"><a href="docs/usage.md">User guide</a> · <a href="docs/project-overview.md">Architecture</a> · <a href="docs/security-model.md">Security model</a> · <a href="SECURITY.md">Report a vulnerability</a> · <a href="CHECKLIST.md">Roadmap</a></p>

## Try it

In a Git repository, ask **“Give me a command to show changed files in short format.”**

Shell Agent can propose `git status --short` and explain the output. Select **Review latest command** in desktop Chat or type `/run` in CLI chat. Check the executable, arguments, working directory and permissions. Choose **Edit** or type `e` to revise the command and review it again before approving.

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

Review the exact command, arguments and working directory before launch. Eligible general commands run offline on a private workspace copy. Inspect the diff before applying changes and confirm deletions separately. Host access requires explicit selection. [Permissions and platform limits](docs/usage.md#command-sandbox)

A failed task command can receive [one proposed correction](docs/usage.md#correcting-a-failed-command). Review the revised arguments before retrying. **Completed** means the task passed an independent result check. Otherwise look for **Executed** or **Files Produced**.

## Release status

In the [December 19 command evaluation](docs/command-evaluation.md), DeepSeek's first proposal matched 30/32 requests on Windows and 28/32 on Linux. With the selected permissions, 18/32 Windows requests and 28/32 Linux requests produced a correct first command that reached review. Each platform passed 20/20 separate fixed execution checks.

The [December 12 bundles and broader desktop trials](docs/release-dec12.md) predate workspace change review, command editing and error correction. Both desktop holdouts scored **0/12** on first submission in default mode.

To try the desktop bundle, extract the entire archive and launch `ShellAgent` from its folder. The Windows candidate is unsigned. Enforced Smart App Control blocked it on a clean Windows 11 guest. [Installation and platform requirements](docs/usage.md#desktop) · [Five-minute acceptance walkthrough](docs/usage.md#five-minute-desktop-acceptance)

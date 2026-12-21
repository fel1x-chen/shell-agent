<p align="center"><img src="src/shell_agent/assets/shell-agent.png" width="76" height="76" alt=""></p>

<h1 align="center">Shell Agent</h1>

<p align="center"><strong>Describe a task in English or Chinese. Review the exact PowerShell or Bash command before it runs.</strong></p>

<p align="center">
  <a href="https://github.com/fel1x-chen/shell-agent/actions/workflows/cli.yml"><img src="https://github.com/fel1x-chen/shell-agent/actions/workflows/cli.yml/badge.svg?branch=main" alt="Windows and Linux CI"></a>
  <a href="https://github.com/fel1x-chen/shell-agent/actions/workflows/team.yml"><img src="https://github.com/fel1x-chen/shell-agent/actions/workflows/team.yml/badge.svg?branch=main" alt="Team platform CI"></a>
</p>

<p align="center"><a href="docs/usage.md">User guide</a> · <a href="docs/release-rc1.md">Desktop builds</a> · <a href="docs/security-model.md">Security</a> · <a href="docs/field-evaluation.md">Evaluation</a> · <a href="deploy/README.md">Team pilot</a></p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/review-dark.png">
  <img src="docs/images/review-light.png" width="100%" alt="Reviewing Git status with the executable, arguments, working directory and one-time approval visible.">
</picture>

## Try it

Extract an [unsigned desktop build](docs/release-rc1.md) or install from a clone with Python 3.10+. The desktop and CLI run independently of the team services.

<details>
<summary>Install from source on Windows or Linux</summary>

**Windows · PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[desktop]"
.\.venv\Scripts\shell-agent.exe desktop
```

**Linux · Bash** · [Qt dependencies](docs/usage.md#desktop)

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install ".[desktop]"
shell-agent desktop
```

For the CLI alone, install `.` in place of `".[desktop]"`.

</details>

1. **Try a command without an API key.** Open **Commands** and enter `git --version`, or use `shell-agent run git --version` in an activated environment. Check the executable, arguments and working directory. Approve once or decline.
2. **Generate a command.** Choose a [model provider](docs/usage.md#model-and-api-key) such as DeepSeek, OpenAI or Ollama. In **Chat**, ask “Which Git command shows changed and untracked files in short format?” The selected provider receives your request and relevant context.
3. **Review the suggestion.** Select **Review latest command** or type `/run` in `shell-agent chat`. You can edit `git status --short` before approval. Edits trigger a fresh review. [See the result](docs/images/result-dark.png) · [Chinese interface](docs/images/desktop-review-zh.png) · [Five-minute walkthrough](docs/usage.md#five-minute-desktop-acceptance)

## What can a command change?

| Mode | What you approve |
| --- | --- |
| **Default** | Supported local reads such as Git status run after approval. Other eligible commands use a private workspace copy. |
| **Workspace** | Run offline on a writable copy. Review the diff before applying changes to your files. Deletions require extra confirmation. |
| **Read-only** | Run offline with a read-only project. You can separately approve a named file export. |
| **Host** | Explicitly grant a command your account's file and network access. It can change real files immediately. |

If [required isolation](docs/usage.md#command-sandbox) is unavailable, the command stops before launch. Shell Agent never switches to Host automatically.

## What we measured

- **Command generation.** On [48 bilingual test cases per OS](docs/field-evaluation.md), DeepSeek Flash produced correct first commands for 45/48 on Windows and 48/48 on Linux at `9773cab`. These scores measure proposals before execution.
- **Team approvals.** The optional [local pilot](deploy/README.md) separates the requester, reviewer and Linux worker using synthetic logs. In a [delivery test](docs/team-pilot.md#approval-and-failure-drills), 100 competing decisions and 100 redeliveries resulted in one approval and one observed launch.

[Architecture](docs/project-overview.md) · [Team design](docs/platform-roadmap.md) · [Release checklist](CHECKLIST.md) · [Contribute](CONTRIBUTING.md) · [Report a vulnerability](SECURITY.md)

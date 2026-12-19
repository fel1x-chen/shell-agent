<p align="center"><img src="src/shell_agent/assets/shell-agent.png" width="76" height="76" alt=""></p>

<h1 align="center">Shell Agent</h1>

<p align="center">Describe a command in English or Chinese. Check exactly what will run on Windows or Linux, edit it and approve once.</p>

<p align="center">
  <a href="https://github.com/fel1x-chen/shell-agent/actions/workflows/cli.yml"><img src="https://github.com/fel1x-chen/shell-agent/actions/workflows/cli.yml/badge.svg?branch=main" alt="Windows and Linux CI"></a>
</p>

<p align="center"><a href="docs/usage.md">User guide</a> · <a href="docs/release-rc1.md">Desktop builds</a> · <a href="docs/security-model.md">Security</a> · <a href="docs/field-evaluation.md">Evaluation</a> · <a href="CONTRIBUTING.md">Contribute</a></p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/review-dark.png">
  <img src="docs/images/review-light.png" width="100%" alt="Shell Agent shows a Git status suggestion alongside the full executable, arguments, working directory and one-time approval.">
</picture>

Ask **“Which Git command shows changed and untracked files in short format?”** Chat suggests `git status --short`. Choose **Review latest command** or type `/run` to see the resolved program, extra Git safeguards and working directory. Edit, decline or approve once. [See the result](docs/images/result-dark.png)

## Get started

Extract a [desktop build](docs/release-rc1.md) or install from a clone with Python 3.10+. The Windows build is unsigned.

**Windows · PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[desktop]"
.\.venv\Scripts\shell-agent.exe desktop
```

**Linux · Bash**

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install ".[desktop]"
shell-agent desktop
```

Open **Model** to choose DeepSeek, OpenAI, a local server or [another provider](docs/usage.md#model-and-api-key). The selected provider receives prompts and relevant context. **Commands** and `shell-agent run` skip the model entirely.

The desktop supports English and Simplified Chinese. [Try a starter example](docs/images/desktop-start-zh.png), [review the command and permissions](docs/images/desktop-review-zh.png), then [check the result in Chat](docs/usage.md#reading-a-result).

With the virtual environment active, try these CLI examples.

```sh
shell-agent run git status --short
shell-agent chat --provider openai
shell-agent task --stepwise "Show the current Git branch"
```

## What approval allows

- **Default** handles supported local reads directly after approval. Other eligible commands run offline on an isolated project copy. Review the diff before applying changes. Deletions require another confirmation.
- **Host** gives a command your account's file and network access. Switching to Host requires an explicit choice and a separate approval. Required isolation stops if unavailable.

[Platform limits](docs/usage.md#command-sandbox) · [Architecture](docs/project-overview.md) · [Test results and open issues](CHECKLIST.md) · [Report a vulnerability privately](SECURITY.md)

[Local team pilot](deploy/README.md) · [Design](docs/platform-roadmap.md) · [Measured results](docs/team-pilot.md) · Independent review and isolated execution on a Linux log snapshot.

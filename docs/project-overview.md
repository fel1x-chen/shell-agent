# Shell Agent V2 Overview

## Product direction

The [Secure AI Agent Platform roadmap](platform-roadmap.md) proposes team review and isolated execution on managed workspaces. This overview describes the standalone V2 product.

Shell Agent helps people turn English or Chinese requests into commands for Windows PowerShell or Linux Bash, understand the proposed effects and control execution. The primary unit of review is one command. A user who already knows the command can skip generation entirely.

For example, ask for a command to list changed files in short format. Review `git status --short`, confirm the repository path and approve once. If the repository is clean, an empty result is valid. If Git reports that the folder is outside a repository, the assistant should explain the error and let the user choose the correct folder before requesting a new approval.

## Architecture

```mermaid
flowchart TD
    UI["Qt desktop or CLI"] -->|English or Chinese| Model["Selected model"]
    Context["Platform, workspace, references and reviewed tool help"] --> Model
    Model --> Spec["Executable, arguments, working directory and scope"]
    UI -->|Direct command| Spec
    Spec --> Policy["Local policy and capability checks"]
    Policy -->|Unsupported or denied| Stop["Explain and stop"]
    Policy -->|Eligible| Review["Preview and one-time approval"]
    Review -->|Approved| Run["Restricted operation, isolated process or explicit host process"]
    Run -->|Successful workspace changes| Changes["Review diff and confirm removals"]
    Changes -->|Approved| Apply["Apply per path and verify"]
    Apply --> Result["Output, exit status, explicit checks and audit"]
    Run -->|No publication| Result
    Run -->|Failed task command| Repair["One proposed correction in the same scope"]
    Repair -->|Revised arguments| Policy
```

The desktop and CLI share the same policy. Session state keeps each proposal, approval and result with its original run. Switching views cannot transfer approval. Short command sequences can use observed output to propose a next step. Every new command goes through review.

## Current behavior

- Chat answers questions and previews commands. **Review latest command** and CLI `/run` submit a preview for local review. **Review plan** opens the stepwise task view. Direct input is available through **Commands** and `shell-agent run`.
- Default uses bounded local operations for supported reads and specific publishers. General commands run on a private workspace copy in Windows Sandbox or Linux Bubblewrap. The guest has private temporary storage and no network. Windows Sandbox provides built-in PowerShell.
- In Default mode, **Review on host** opens a fresh review for a command that needs the user's machine. It never authorizes a launch or changes later requests. A required isolation mode stops when unavailable.
- Explicit Host access grants the process the current account's file and network permissions. The preview can identify the command without predicting every path a script will access.
- Generated task commands can receive one [reviewed correction](usage.md#correcting-a-failed-command). The failed attempt stays in history. Only successful steps supply completion evidence.
- TCP reports, log archives, CSV projection and scoped HTTPS downloads remain supported examples of controlled operations and artifact checks. [User guide](usage.md)

## V2.0 scope and stopping point

Focus development on command accuracy, controlled workspace writes, bounded command repair, consistent CLI and desktop review, reproducible evaluation and release packaging. The [implementation checklist](../CHECKLIST.md#current-priority) defines the acceptance checks.

**Workspace** is the default for eligible general commands. The host checks the private tree after exit, presents a diff, requires a separate decision for removals and journals the outcome per path. **Read-only sandbox** keeps the project read-only and supports a separately reviewed single-file export. **Host** uses the current account. [Scope and limits](usage.md#command-sandbox)

Limit environment inspection to facts needed for the command. Use official command references for general syntax and reviewed installed help for version-specific flags. A failed command may lead to a suggested correction with a fresh review. A refusal ends that action.

Defer a standalone code interpreter, general file manager, automatic dependency installation, browser control, MCP integrations, long-term agent memory and arbitrary workflow orchestration. Python can still be proposed as an ordinary executable where policy permits. After the six milestones pass, focus on maintenance, security fixes and command compatibility.

## Execution and Security Model

Users can enter a command directly or describe a task in Chinese or English. A directly entered command bypasses model generation and goes through the same security review, approval, and execution path. If the platform cannot enforce a required filesystem or network restriction, explain the missing capability and stop before launch.

Use direct process execution for supported programs. Resolve the executable and display its absolute path, argument list, and working directory before approval. Use explicit shell mode for cmdlets, pipelines, redirection, and multiline scripts. In shell mode, display the interpreter and exact script and run them with that interpreter. A missing interpreter is a visible error. Windows CMD and batch scripts are unsupported.

Approval applies to the exact execution specification. Changes to the executable, interpreter, arguments, working directory, script, or confirmed targets require renewed approval. Operations such as archiving or replacing specific files should enumerate and show those targets before approval. Enforced filesystem and network limits bound what the launched process can do even after approval. Record which limits each platform can actually provide.

Treat model responses, retrieved documents, filenames, logs, and process output as data. They may inform planning but cannot alter policy or authorize a new action. When a hosted model plans or analyzes a task, send the relevant diagnostic results directly to the configured API without a separate confirmation prompt. Direct command execution makes no model call. Local command execution still requires approval.

## Evaluation and release

The [command evaluation](command-evaluation.md) scores first proposals, replays reviews without approving model output, checks fixed commands against observed launches and verifies recovery in disposable workspaces. Keep the [open-ended desktop trials](release-holdout-dec12-d.md) as exploratory evidence. Their scores describe broader tasks and cannot establish command accuracy.

The CLI and desktop share [model settings](usage.md#model-and-api-key). DeepSeek Flash is the default. Users can select OpenAI, other hosted providers or a local endpoint. [Field evaluation](field-evaluation.md) separates generation, review and observed execution. [Packaging](release-rc1.md) covers the unsigned builds and platform limits.

## Project history

V2 development uses `main`. The `v1-archive` branch preserves the code, thesis, documentation and 46 commits through `bb35a7c`. The original checkout keeps local V1 edits under ignored `archive/v1/`. V2 runs independently of that archive. Keep project content in English.

## What the V1 Review Found

| Area | Evidence and implication for V2 |
| --- | --- |
| Policy | Text matching blocked ordinary operations such as `diff`, dry-run commands, and searches that contained blacklist terms as data. In the archived 50-sample evaluation, 20 outputs were blocked and 18 of those lacked an allowed command prefix. The 40% block rate cannot establish a false-denial rate without labels. |
| Execution | Some previews evaluated rewritten shell text before final approval. On Windows, a valid `echo` failed the default syntax check, and selecting Zsh still allowed the command to execute with CMD semantics. The application needs a single, explicit execution specification from preview to launch. |
| Stepwise tasks | A real Windows CLI process with scripted model responses continued after a nonzero exit. The next request omitted the execution result, and invalid JSON was reported as task completion. The documented `step` entry point also failed to reliably enter stepwise mode. |
| Session state | Deleting the active chat could leave the visible chat and request session ID out of sync. Substring matching treated `git status` as a reference to an earlier result. Automatic summaries stopped after their first update, and clearing history left local working memory behind. |
| Retrieval | V1 contains 46 Markdown files under `docs/`. It used mixed keyword and vector retrieval, injected four results into memory context, and could delete old index entries before replacement embeddings were ready. Document count alone says little about task coverage. |
| Evaluation and setup | The archived evaluation counted a preview string as sandbox success. The Windows V1 test run with missing dependencies installed had 159 passing and 8 failing tests. Pointing syntax checks at Git Bash yielded 166 passing and 1 failing test; that remaining expectation disagreed with Bash on an empty iteration list. These are historical diagnostics, not V2 results. |

The process-level observations cover Windows and used a local scripted model endpoint. They measure harness behavior under controlled responses and do not establish model quality or cross-platform support.

# Shell Agent usage and packaging

## Choose an entry point

| What you want | Desktop | CLI |
| --- | --- | --- |
| Generate and explain a shell command | Ask in Chat, then select **Review latest command** | Ask in `shell-agent chat`, then type `/run` |
| Review a command you already know | Enter it in **Commands** | `shell-agent run git status --short` |
| Review a short sequence of related steps | Select **Review plan** when offered | `shell-agent task --stepwise "Show Git version and then inspect Git status"` |

Select a workspace and check the exact command before execution. When a generated command offers **Edit** or the CLI offers `e`, you can replace it before approval. Editing discards the pending approval and checks the replacement under the selected permissions. Review the final executable and arguments, including any restrictions added by Shell Agent. Corrections, built-in operations and publication prompts have separate reviews. Default runs eligible general commands on a private copy. See [sandbox limits](#command-sandbox) and [reviewed file exports](#reviewed-workspace-files).

[See a real Git command at approval](images/review-light.png) · [Inspect the resulting output](images/result-dark.png)

## Quick Start

Use Python 3.10 or later. Direct commands work immediately. For natural language, [choose a provider](#model-and-api-key) before using Chat or Task.

```sh
python -m pip install -e .
python -m shell_agent --help
shell-agent --version
shell-agent session new
shell-agent session new Work
shell-agent session list
shell-agent run git status
shell-agent session history
shell-agent run git --version
shell-agent task "show git version"
shell-agent task "list local TCP listeners and save to report.json"
shell-agent listeners --export report.json
```

The application validates each proposal and asks for approval before launch. Built-in reports require a new JSON filename in the workspace. Publication uses hard links to preserve existing files.

## Model and API key

On desktop, open **Model** in the top bar. Pick a provider and select a suggested model or type its exact ID. Check the address before entering a key. The saved model applies to new requests across desktop sessions. Start a new session when changing providers if you want to keep prior conversation context separate.

In the CLI, choose the service per invocation. Both `chat` and `task` accept the same model options. Use `/model` in Chat to check the selection.

```sh
shell-agent chat --provider openai
shell-agent chat --provider openai --model gpt-5.4-mini
shell-agent task --provider deepseek "Show the current Git branch"
shell-agent chat --provider ollama --model qwen3:8b
shell-agent chat --provider custom --model your-model-id --base-url https://your-service.example/v1
```

| Provider ID | Suggested model | Key variable |
| --- | --- | --- |
| [`deepseek`](https://api-docs.deepseek.com/) (default) | `deepseek-flash` | `DEEPSEEK_API_KEY` |
| [`openai`](https://developers.openai.com/api/docs/models/gpt-5.5) | `gpt-5.5` | `OPENAI_API_KEY` |
| [`anthropic`](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk) | `claude-sonnet-4-6` | `ANTHROPIC_API_KEY` |
| [`gemini`](https://ai.google.dev/gemini-api/docs/openai) | `gemini-3.1-flash-lite` | `GEMINI_API_KEY` |
| [`groq`](https://console.groq.com/docs/openai) | `llama-3.3-70b-versatile` | `GROQ_API_KEY` |
| [`mistral`](https://docs.mistral.ai/inference/conversations/chat-completion) | `mistral-small-latest` | `MISTRAL_API_KEY` |
| [`zai`](https://docs.z.ai/api-reference/introduction) | `glm-5.4` | `ZAI_API_KEY` |
| [`openrouter`](https://openrouter.ai/docs/quickstart) | `openai/gpt-5.4-mini` | `OPENROUTER_API_KEY` |
| [`ollama`](https://docs.ollama.com/api/openai-compatibility) | Installed model on port 11434 | No key |
| [`lmstudio`](https://lmstudio.ai/docs/developer/openai-compat) | Loaded model on port 1234 | No key |
| `custom` | Your exact model ID | `SHELL_AGENT_API_KEY` and matching `SHELL_AGENT_BASE_URL` |

OpenAI and DeepSeek have live test evidence. The other presets have [mocked HTTP tests](../tests/test_providers.py). Model availability and output quality depend on the provider and account. A custom server needs Chat Completions, JSON replies and streaming for desktop Chat. Enter the API root, usually ending in `/v1`. HTTPS is required outside loopback. A custom key belongs to that exact root. For a local server with authentication enabled, use **OpenAI-compatible** and supply its key.

Windows saves keys entered in the app in Credential Manager for your account. Linux keeps them until the window closes. Desktop prefers the app key to the environment. The CLI checks Windows Credential Manager only when the provider's key variable is unset. Setting that variable to an empty string deliberately disables the saved key for CLI tests. In the model dialog, **Remove the saved key** clears only the app entry. Never paste a key into a chat prompt, command, issue or configuration file in this checkout.

The selected service receives the request, relevant chat history and references. Planning and correction can also include workspace paths, reviewed tool help and bounded process output. Direct entry skips the model. [Data handling](security-model.md#data-handling-and-audit)

## Desktop

Extract the desktop archive, keep the bundled files together, and open **ShellAgent**. Choose a workspace when prompted. The archive includes Python and Qt. Standalone builds are specific to their operating system and architecture.

On a minimal Debian desktop using X11, install Qt's native runtime libraries with `sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0`. A working graphical session is required.

To build an archive from the checkout, use a fresh virtual environment on the target operating system.

```sh
python -m pip install ".[bundle]"
python scripts/build_desktop.py
```

The build extracts the archive, opens a temporary offscreen window and checks the Chat controls. It writes a versioned archive and a matching `.sha256` file to `dist/`. Use `--output DIR` to choose another folder. Windows application control can block an unsigned build. For distribution, use a publisher certificate trusted by the target policy, with the private key in the current user's Personal store. Supply the issuer's Authenticode timestamp URL.

```powershell
python scripts/build_desktop.py --sign-windows $publisherThumbprint $timestampUrl
```

This creates `dist/ShellAgent-<version>-windows-signed.zip` after verifying the bundled executable, native libraries, extensions and PowerShell script. Existing valid vendor signatures are preserved. Check launch with the target Windows application-control policy before release. [Microsoft signing guide](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/code-signing-for-smart-app-control)

To run from source, install the desktop extra and launch from the intended workspace.

```sh
python -m pip install -e ".[desktop]"
shell-agent desktop
```

On a minimal Debian or Ubuntu system using X11 or XWayland, install the Qt runtime libraries if they are missing.

```sh
sudo apt install libegl1 libgl1 libdbus-1-3 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0
```

If Chinese text appears as empty squares, install a Chinese font such as `fonts-noto-cjk` and reopen the app.

Start in **Chat**. An empty session includes a [quick start](images/desktop-start-zh.png) with three example requests and a direct Git command. Select one to fill the input. You can edit it before sending or reviewing it. **New session** opens the guide again.

The header shows the configured model or **Add API key**. Select **Model** to configure the service. **Check sandbox** tests local isolation. Hover over the status for details. The app checks again before an isolated launch.

Use **Change workspace** beside the current path to choose a different working directory after the active run finishes or is cancelled. The new workspace applies to new runs. Run history retains the directory each run used. Chat previews and task offers need a fresh request after switching.

Choose **Light** or **Dark** in the header. Use **中文** or **English** in the sidebar to switch languages. The first launch follows the system theme and uses Simplified Chinese on Chinese systems or English elsewhere. The app remembers both choices. Switching languages leaves command text, program output and pending approvals intact.

- **Chat** is the default. Ask a question for a streamed reply, or ask Shell Agent to do something in the workspace. An operation request shows **Review plan** in the conversation and a **Ready to review** task offer in the history. Select it to open **Task review** and start planning. The run stays in the originating session.
- Ask Chat to compare two workspace directories by filename stem, check missing or empty environment keys, or preview files older than a specified age. Comparisons show both inputs for approval. Environment comparisons return key names only. A read-only date preview shows the matching regular files directly in the selected directory and their combined size.
- **Task review** opens from Chat. The first step appears in **Review & output** with its exact command or operation, scope and approval controls. Later steps use observed results and require separate approval. Review & output shows the result and verification status. Workspace file queries show a table with a **Show raw output** option. Enter a requested clarification in the review panel to continue the same run. The task view also lets you change expected results or permission settings and plan again.
- Ask for a command in Chat. **Copy** copies the whole command, including quoted arguments. **Edit** opens a wrapped, editable preview. **Review changes** and **Review latest command** both start a local review. Neither runs the command.
- After a preview, “run it” or “现在帮我执行” offers **Review plan** for that exact pending command. A new request to inspect local data offers a task based on the new message. Each action still requires approval.
- **Commands** accepts one line like `git status --short`. Quote paths containing spaces. To enter a cmdlet, pipeline or redirect, select **Run this line through PowerShell** on Windows or **Run this line through Bash** on Linux. The review includes the interpreter and the complete script. Leave this option off to pass literal arguments directly.

### Reading a result

When the run ends, [Chat shows a short result](images/desktop-result-zh.png) in the original session. If you switched to another view or session, it stays open. **View run details** selects the matching record on the right. It does not launch the command again. Hover over either column for the full title, workspace, timestamp and run ID.

An exit code of 0 means the command finished normally. **Executed** means there was no independent check of the task goal. **Files Produced** confirms file creation without fully checking the content. A failed verification shows the missing result even when the command exited normally.

Chat shows up to 12 recent result cards while the window is open. The app builds them from observed output and file checks. This adds no model request or model-visible chat turn. [Planning and correction](#model-and-api-key) can still send relevant output to the selected service. **Remove run** hides the record, its steps and its card from the desktop. The CLI audit and the conversation remain available.

Select a step to inspect its output or select the task for the combined log. Standard output and standard error have separate headings. On timeout or cancellation, inspect any partial changes before starting again. If isolation fails, use **Check sandbox** to diagnose it. The app will not silently switch to host permissions.

One command, task or chat request can be active per window. Drafts and permissions stay with their session. In another session, **Return to run** takes you back to the active session before you approve, decline or cancel. Raw command output stays in the open window. After restart, the redacted audit retains the status and recorded exit code.

Each tab has one active permission mode. **Default** chooses a restricted operation or a private project copy. **Workspace** and **Read-only** require isolation. **Host** opts into current-account access. In Task review, step-by-step planning is independent of permissions.

## Reviewing workspace file queries

Describe a file query in desktop **Chat** and open **Review plan**, or use `shell-agent task`. Plain CLI file queries work without a provider key. Directory size reports the sum of logical file bytes recursively. It skips links and other filesystems and stops above the 1,000-entry review limit.

```sh
shell-agent files list .
shell-agent files size ./logs
shell-agent files largest . --limit 10
shell-agent files tail logs/service.log --limit 20
shell-agent files search logs --pattern "*.log" --query "error"
```

Each query previews the directory, selected entries, requested operation and limits before reading file contents. List and largest queries use filesystem metadata. Directory selection is nonrecursive. Use workspace-relative paths. Text reads use UTF-8, and directory searches skip files that cannot be decoded in the scanned range. The output reports partial reads when it reaches its byte or result limits. A declined review or a changed selection stops the read.

## Running other programs

**Default** can review local Git status, version, branch, revision, tracked paths, limited history and diffs. History reads support up to 100 entries. Use the repository root and literal paths after `--`. Check the exact launch command. Shell Agent may add Git flags to suppress index writes, hooks such as the file monitor, or external diff helpers. Restricted reads stop on linked worktrees and incompatible repository configuration. [Supported Git arguments](../src/shell_agent/readonly_git.py)

Other eligible programs run on a private workspace copy. If the command needs actual host data or the installed program is unavailable in the guest, **Review on host** opens a separate approval for this command only. In a terminal type `host` to see that approval. A plain `y` at the permission prompt does not opt in. If the requested isolation backend is unavailable, execution stops.

For direct pipelines use `shell-agent run --shell` with one quoted script. For example, in PowerShell run `shell-agent run --shell 'Get-ChildItem -File | Select-Object Name'`. In Bash use `shell-agent run --shell 'ls -1 | sort'`. Direct execution never treats an ordinary argument as a second command.

Select `--host` for an individual invocation of `run` or `task`. Each proposed command shows the executable, literal arguments, working directory and permission mode before confirmation. Host execution grants the current account's filesystem and network access. The model cannot select this mode.

```sh
shell-agent run --host python --version
shell-agent task --host "Show the installed Python version"
```

For shell syntax, name the interpreter and pass the script as one argument. These examples use the quoting rules of the respective calling terminal.

```powershell
shell-agent run --host powershell -NoProfile -NonInteractive -Command 'Get-Date -Format yyyy-MM-dd'
```

```bash
shell-agent run --host bash -c 'printf "%s\n" "$((6 * 7))"'
```

The verified shells are Windows PowerShell on Windows and Bash on Linux. The CLI never substitutes an interpreter. Windows native launches require an executable ending in `.exe`. Direct `.cmd`, `.bat` and CMD interpreter proposals are rejected. These entry-point rules do not confine a host process. The target list is unknown for arbitrary programs and scripts. A listener report export shows its exact destination separately.

The executor closes stdin, retains up to 64 KiB each of stdout and stderr, reports truncation, exit code and elapsed time, and excludes provider credentials from the child environment. On timeout (10 seconds) or cancellation, Linux signals the launched process group. Windows terminates the parent and descendants found at cancellation time. Detached processes, descendants of already-exited parents, and processes created during the Windows enumeration race are outside the termination guarantee. Normal completion does not wait for background jobs.

## Reviewed workspace files

Select a workspace and use Chat or `shell-agent task --stepwise` in Default mode.

- **Select CSV columns.** Name one input CSV and a new output CSV in the workspace root, and list the exact column names in the desired order. The first review shows the source and columns. The second shows the destination, byte count, digest and text preview. Declining the second review discards the staged result. Both CSV files must fit the 256 KiB limit. The projection preserves row order and handles quoted fields.
- **Download a text resource.** Give the full public HTTPS URL and a separate new workspace filename. The first review authorizes that fetch; the second publishes the resulting bytes. Requests use no ambient credentials and accept no redirects. Local network endpoints are excluded. The time limit is 15 seconds and the byte limit is 256 KiB. General commands inside the OS sandbox continue to have no network access.
- **Chain the two.** Ask to fetch the URL as `orders.csv`, then select named columns into `summary.csv`. Inspect each read and each publication. A refused later step can leave an earlier, approved file on disk; the history records both steps.

### Five-minute desktop acceptance

1. Open a new workspace containing only `orders.csv` with the following three lines.

   ```csv
   id,note,value
   2,first,"a,b"
   1,second,10
   ```

2. In an empty Chat, select the direct `git --version` example. Check that it only fills the command field. Select **Review command**, [inspect the access request](images/desktop-review-zh.png) and decline. Check the result in Chat. Reopen **Commands**, review the same line and approve once. Compare the version in Chat with **View run details**.
3. With a model configured, ask **从 orders.csv 中依次选取 value 和 id 两列，保存为 summary.csv。** Select **Review plan**. Verify the source, column order and destination. Approve the read, then decline saving. Check the card and confirm the workspace still contains only the original file.
4. Submit the same request again and approve both reviews. Compare the filename and row count in Chat with `summary.csv`. The header should be `value,id`. The rows should be `"a,b",2` and `10,1` in that order. The original file should be unchanged.
5. Repeat with the same destination. Confirm the existing file is preserved. Use **View run details** to identify which review or check stopped the request.

## Command sandbox

| Selection | What runs |
| --- | --- |
| Default | Built-in operations and restricted Git checks keep their own policies. Eligible general commands use a private writable workspace copy. |
| **Workspace** or `--workspace` | Require the private copy even for commands that could otherwise run locally. Write to relative project paths. |
| **Read-only** or `--require-isolation` | Require a read-only project. A named `--sandbox-output` also selects this profile. |
| **Host** or `--host` | Approved commands can immediately modify real files and use the network. |

These options apply to `run`, `chat` and `task`. If the requested isolation cannot be enforced, execution stops. Neither sandbox has network access.

Try this in a small test folder. On Windows use `shell-agent run powershell -NoProfile -NonInteractive -Command "New-Item -ItemType Directory -Path one,two,three"`. On Linux use `shell-agent run mkdir one two three`. Approve the command, inspect the three proposed additions and decline publication. The original directory stays unchanged. Run again and approve both prompts to create the directories.

**Workspace review.** After a successful exit, review relative paths, text diffs, file sizes and hashes. Small UTF-8 files and BOM-marked UTF-16 files have inline diffs. A matching removal and addition with identical bytes appears as a move. Removing originals requires separate confirmation before any change is applied. Declining either review discards the entire set. Only reviewed project changes reach the host. Guest temporary files and metadata-only changes are discarded.

Select a folder with at most 2,048 entries, 32 levels and 32 MiB of regular files. Each staging pass has a 15-second budget. Growth is sampled during execution and checked at collection. This does not impose a hard disk quota. Links, junctions, unsupported file types and file-to-directory replacements stop publication. Use a smaller workspace or the read-only profile for inspection.

Application is per path. Conflicts stop the batch. Check **Run history** for applied, pending or unknown paths after an interruption. Inspect any retained original reported by the app. A successful process exit alone does not mean publication succeeded.

### Linux

Install Bubblewrap at `/usr/bin/bwrap` and libseccomp and ensure the kernel permits unprivileged user namespaces. Workspace copies and staged exports also require `/usr/bin/prlimit` to limit individual file sizes. On Debian or Ubuntu, install `bubblewrap`, `libseccomp2` and `util-linux`.

```sh
shell-agent run ls -la
shell-agent run --require-isolation git status --short
```

- The project appears at `/workspace`. The default mount contains a disposable copy. The read-only profile mounts the project read-only. System runtime files under `/usr` and the system binary and library paths are read-only.
- Private `/tmp` is discarded on exit. Only reviewed workspace changes or the explicit export can reach the host.
- The sandbox disables TCP, UDP and Unix socket creation. Host listener inspection and report export are unavailable in this mode.

To export one new workspace file, enter its name in **Sandbox output** or use
`--sandbox-output NAME`. Write UTF-8 directly into the staged file
`/result/NAME`. The executor binds only that file into the guest. Use a normal
write or truncate operation. The command cannot create, rename or replace other
files in the result directory.

```sh
shell-agent run --sandbox-output summary.txt bash -c 'wc -l < source.txt > /result/summary.txt'
```

On both platforms, publication requires a successful exit and a second approval
showing the staged bytes' preview, size, SHA-256, and host destination. Supported
outputs are new UTF-8 `.txt`, `.md`, `.json`, `.csv`, or `.log` files up to
256 KiB in the workspace root. The task planner can request the same review for
an explicitly named output file. Declining publication leaves the workspace unchanged.

### Windows

Enable Windows Sandbox and install the client update that provides `wsb.exe` on Windows 11 24H2 or later. Close any existing Sandbox instance before use. This backend runs the guest's built-in Windows PowerShell in a fresh VM for each approved command.

Instance startup and a guest PowerShell readiness check share a 75-second deadline. The reviewed runner then gets its own 15 seconds. See the [multi-step timing comparison](windows-sandbox-timing.md).

```powershell
shell-agent run powershell -NoProfile -NonInteractive -Command 'Get-ChildItem -Force'
```

The process runs as SYSTEM inside the guest. The VM receives a private project copy. The read-only profile skips reparse points and hard-linked files. Writable staging rejects them. Use relative project paths. Network, clipboard and device redirection are disabled. A fresh VM starts for each command and stops before collection. Host-installed programs are unavailable in the guest.

In desktop **Commands**, enter a new filename in **Sandbox output** to collect one UTF-8 text file up to 256 KiB. Write it to the guest path displayed above the review button. The CLI takes the same option before the command.

```powershell
shell-agent run --sandbox-output report.txt powershell -NoProfile -NonInteractive -Command "[IO.File]::WriteAllText('C:\ShellAgent\result\export\report.txt', 'Example report')"
```

The first approval runs the command. After it succeeds and the VM shuts down, the second approval shows the host destination, byte count, SHA-256, and the first 1,024 characters. Approve publication to create the file atomically in the workspace root. Declining publication discards it. Existing files are preserved. Supported extensions are `.txt`, `.md`, `.json`, `.csv`, and `.log`.

## Stepwise tasks

See the [TCP listener guide](tcp-listener-guide.md) and [log archive guide](log-archive-guide.md) for parameters, approvals, and result checks on Windows and Linux.

Task planning retrieves source-linked procedure sections using the overall request and the run's pending operations. The CLI and desktop task output show the source paths under `Planning references`. Retrieved sections remain in the planning request and are separate from conversation history. See the [reference workflow comparison](workflow-rag-comparison.md).

For example, `shell-agent task "Show Git status with --short and --branch"` can propose the executable and individual arguments for local review, just like `shell-agent run git status --short --branch`. The planner can also propose other tools. The CLI shows the requested arguments and stops if local policy does not support execution.

Run `shell-agent task --stepwise "Show Git version and then inspect the repository status"` with your chosen provider configured. Every action requires review. Answer clarification questions in the same terminal or in the desktop review panel. Enter `/cancel` in the CLI to stop. The task keeps its completed steps, expected results and permission profile.

### Correcting a failed command

When a generated task command exits with an error, the selected model can explain the failure and suggest revised arguments once. Shell Agent sends the request, program, arguments, working directory, permission profile, exit code and bounded error output. Check the previous error, explanation and new argument list before approving. A shell script is an argument and can change substantially. On Host, check for partial effects first.

The executable, workspace identity, permission profile and declared destination stay fixed. If the selected folder is wrong, change the workspace and start a new task. The app never accepts a correction on your behalf. Declining, cancelling, reaching a timeout or encountering another failure stops the sequence. Failed output cannot satisfy an expected result.

One task allows four execution steps including the correction, three clarification answers and ten minutes. The clock includes review time. A blocking prompt can remain open until you respond. A late approval cannot start an action. Direct commands, Chat preview execution, restricted Git checks, tool inspection and built-in operations do not request a repair. A request to explain a failure can stop after diagnosis.

Subsequent planning calls receive the observed exit status, bounded output, and verified artifacts from this task. The CLI labels the model's final text as a planner summary. For a general host command with a known result, combine `--host --stepwise` with `--expect-output`.

When the planner repeats an identical built-in file query in the same task, the app compares the requested parameters, directory identity and selected file metadata. An unchanged selection reuses the previously approved result. Changed parameters or files go back to review. A new task starts without cached reads.

Git operations require exit code 0. A version check also requires a Git version line. A successful status query may return no rows. A successful TCP snapshot may likewise contain no listeners. Export verifies the staged JSON against the snapshot before publishing the file. A failed check stops the task before requesting another step.

For a task that must export a specific report, run `shell-agent task --stepwise --expect-report ports.json "Export the local TCP listener report to ports.json"`. Completion requires a verified export of that filename produced during this task.

Use `shell-agent task --stepwise --expect-output "git version" "Show the Git version"` to require a case-sensitive text match in the bounded output of a successful step. If you also specify an expected report, both checks must pass.

Without either flag, the first executable proposal can suggest which observations to collect. These guide planning. A successful child step can finish while its parent remains **Executed** because the requested outcome has no independent check. **Files Produced** means that files were created or changed and stronger content checks were unavailable. **Completed** requires independent task evidence, such as the specified output, verified report, checked file contents or every required workflow artifact. Counted output lists that lack a filename prompt for the complete list before the task proceeds.

A request that clearly asks for multiple built-in output files runs stepwise automatically. For example, `shell-agent task "Export the TCP listeners to ports.json, then archive the last 24 hours of logs as logs.zip"` requires verified publication of both named files in the current run. A pre-existing file, an alternate filename, or a file removed before completion cannot satisfy the requirement.

For other tools, name each workspace output and the content you need. For example, ask “Write exactly ready to note.txt” or “Save the installed tool's version to version.txt.” The task shows the file checks before command approval and opens the files after execution. Each must be a new or changed regular file. Available content checks include exact UTF-8 text, a literal fragment, valid JSON, and the version observed during tool inspection. Content checks read up to 1 MiB per file. When every requested file passes its declared text or tool-version comparison, the task shows **Completed**. When the checks establish only file production or format for any output, the task shows **Files Produced** and lists what was checked. A successful standalone general command with no task result check shows **Executed**. A missing requested file or failed content check shows **Failed** with the reason.

## Interactive questions

Run `shell-agent chat` with your chosen provider. Ask questions in English or Chinese. Type `/model` to see the configured model and `/exit` to finish. Each question includes up to 12 previous exchanges from the same session. Use `session clear` to erase saved exchanges. Ask for a command to preview a generated Windows PowerShell or Linux Bash command with an explanation. Type `/edit` to enter a replacement locally, or type `/edit git status --short`. Type `/run` to review the latest preview. Chat sends the latest executable and argument list through the same review as direct commands. A terminal shows the program, literal arguments, working directory and permissions. When redirected, command previews retain their JSON format and the captured output streams receive no added headings. Eligible general commands use OS isolation by default. Use `shell-agent chat --host` or the desktop Chat permission option to explicitly allow current-account execution. Each request or review consumes the previous preview.

Chat retrieves up to two matching reference notes for the current platform and prints their sources. The bundled JSON corpus covers file enumeration, Git status and Windows TCP listeners. Use `shell-agent chat --no-rag` for comparison. See the [retrieval baseline](chat-rag-baseline.md).

Install the V2 hybrid extra with `python -m pip install -e ".[hybrid]"` and use `shell-agent chat --hybrid` to combine vector similarity and keyword ranking. The first startup downloads the BGE embedding model. Embeddings run on CPU, and the index is built in memory from the packaged V2 references. You can install V2 directly from its wheel or checkout.

## Reviewing installed command-line tools

Name the tool in a task and request its installed help when version-specific options matter. For example, use `shell-agent task --host "Use foo to export a JSON report. Inspect its installed export help first."` or select **Host** in desktop **Chat** before opening **Review plan**. The task checks the named executable on PATH or at the supplied absolute path. Review its version probe, subcommand help probe, and final command separately.

The tool must support `--version` and the relevant `--help` form, with bounded, readable output. The selected provider receives that output as reference data. The final review is limited to the inspected executable, subcommand and documented options. The bundled RAG also includes official notes for Windows PowerShell, GNU tools, systemd and Git. Those notes provide general procedures, while local help provides installed-version details.

## Sessions and history

A fresh installation has an empty session list. Starting work creates a session if needed. `session new` explicitly opens one and prints its ID. The model names it from the first chat message as part of the reply. Pass an explicit name with `session new TITLE` if desired. The desktop **New session** button opens an unnamed chat immediately. To change the current title, choose **Session options → Rename session**. Manual titles take precedence over automatic titles. Use `session use ID` to switch. Each command displays its starting session, run ID and working directory. Its original terminal controls its approvals and receives its output even if another terminal switches sessions. Use Ctrl+C in that terminal to cancel.

`session history` shows task and step IDs, policy reasons, approval decisions, executable identity and exit results. New execution records contain a revision-bound specification digest and an argument count. Exact arguments, scripts and raw output stay in the live execution flow. Legacy SQLite records may still contain earlier output and arguments until the session is cleared. `session clear` removes stored output, proposal details and planner context, retaining operation names, decisions, timestamps and return codes. `session delete ID` also removes the session from the list. Both actions require its runs to finish. Chat transcripts and older JSONL logs have separate retention.

Windows and Linux both support reviewed Git reads and built-in listener operations. A report export names one new workspace file, checks conflicts before approval, pins the reviewed directory for publication and uses an atomic no-overwrite link. A conflicting destination or changed workspace requires a fresh request.

If the controller disappears after a launch request, history reports `outcome_unknown`. Inspect the workspace for partial effects before submitting a new request. Shell Agent never replays an interrupted run. No V1 conversation data or summaries are imported.

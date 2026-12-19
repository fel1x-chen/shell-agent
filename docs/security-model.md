# Shell Agent security model

Shell Agent treats generated commands as untrusted proposals. The local application decides which actions are eligible. The user decides whether to run each eligible action. A correct approval can still authorize a mistaken command.

[Report a vulnerability privately](../SECURITY.md) · [Platform requirements](usage.md#command-sandbox) · [Command checks](field-evaluation.md)

## Assets and trust boundaries

Protect workspace files, unrelated host data, credentials, the user's authority to approve each operation and the accuracy of execution records. The model, retrieved text, filenames, tool help, logs and process output may all contain misleading instructions.

The trusted components are the local application, operating system, selected isolation backend and the person making the approval decision. A compromised host or an attacker who can replace the application or edit its database is outside this model.

```mermaid
flowchart TD
    User["User request"] -->|Natural language| Model["Selected model endpoint"]
    Data["References and relevant observations"] --> Model
    Model -->|Untrusted response| Parse["Local schema validation"]
    Parse --> Policy["Local policy and capability checks"]
    User -->|Direct command| Policy
    Policy -->|Denied or unavailable| Stop["Stop before launch"]
    Policy -->|Eligible| Review["User reviews exact operation"]
    Review -->|Approved once| Run["Restricted operation, isolated command or explicit Host"]
    Run --> Result["Observed result and local audit"]
    Run -->|Staged changes| Publish["Review destinations and bytes"]
    Publish -->|Removals| Confirm["Confirm removals separately"]
    Confirm -->|Approved| File["Apply and read back each change"]
    Publish -->|Approved without removals| File
```

## Execution boundaries in the current candidate

| Route | Effective access | Residual risk |
| --- | --- | --- |
| Restricted operations | Specific checks for eligible Git reads and built-in operations such as file queries, CSV projection and report export. | These operations run locally. Each depends on its own input and target validation. |
| Windows Sandbox | Fresh guest, built-in Windows PowerShell, private project copy, private temporary data and disabled guest networking. | Guest SYSTEM privileges apply inside the VM. Guest tools, paths and temporary files can differ from the host. |
| Linux Bubblewrap | Writable private project copy or explicit read-only workspace, read-only runtime mounts, private temporary storage and socket restrictions. | Requires usable namespaces, Bubblewrap and seccomp. Files exposed in the workspace can be read. |
| Explicit Host | The process runs with current-account permissions. | Scripts can access unrelated files, network services and credentials. Approval cannot enumerate every downstream action. |

If required isolation is unavailable, launch stops. In the read-only sandbox, an isolated command can stage one new UTF-8 text file up to 256 KiB. Publication requires a successful exit and a second review of the destination, preview, size and SHA-256 digest. Declining this review discards the staged export.

The separate HTTPS fetch operation accepts a user-specified public URL and new workspace filename. It binds the connection to a checked address, rejects redirects and uses separate network and publication decisions. The sandbox network policy does not govern the application's own model requests. [Download limits](usage.md#reviewed-workspace-files)

By default a general command can edit only a private copy of the selected workspace. A successful exit enables a second review of added, changed and removed paths. Removals require an additional confirmation. The host rechecks the root, sources and reviewed bytes, pins directories, uses exclusive creation and reads back published files. Changes apply individually. Cancellation, conflicts and crashes can leave partial results. See [workspace limits](usage.md#command-sandbox). Host access remains account-wide.

## Defense in depth

| Failure or threat | Control and remaining limit | Implementation and evidence |
| --- | --- | --- |
| Malformed model output or argument confusion | Validate the proposal and keep literal arguments separate. Explicit interpreter scripts still have full shell semantics. | [Chat](../src/shell_agent/chat.py) · [Argument tests](../tests/test_command_input.py) |
| Indirect prompt injection | Tool output may influence a proposal. Local policy and user approval still govern each action. A deceptive proposal may fool a reviewer. | [Task engine](../src/shell_agent/tasks.py) · [Tool review tests](../tests/test_tool_help.py) |
| Unauthorized launch or stale approval | Associate review with a run and specification. Reject stale decisions. A reviewed executable may itself perform additional work. | [Session state](../src/shell_agent/state.py) · [Audit tests](../tests/test_audit.py) |
| Missing isolation | Check backend availability before launch. Require explicit opt-in to Host. | [Execution](../src/shell_agent/execution.py) · [Policy tests](../tests/test_default_isolation.py) |
| Filesystem or network escape | Apply OS restrictions to isolated commands. Separate publication and network access from guest execution. | [Windows](../src/shell_agent/windows_sandbox.py) · [Windows tests](../tests/test_windows_sandbox.py) · [Linux](../src/shell_agent/sandbox.py) · [Linux tests](../tests/test_sandbox.py) |
| Target substitution between review and use | Pin reviewed workspace identity and reject publication conflicts. Built-in artifact checks do not provide transaction guarantees for arbitrary Host scripts. | [Artifacts](../src/shell_agent/artifacts.py) · [Publication tests](../tests/test_sandbox_publication.py) |
| Unintended outbound requests | Validate the explicit HTTPS destination, enforce limits and avoid ambient credentials. Host processes have their own access. | [Fetch](../src/shell_agent/https_fetch.py) · [TLS fixtures](../tests/test_https_fetch.py) |
| False completion | Separate process exit, file production and verified task completion. Only explicit checks establish the properties they test. | [Output checks](../src/shell_agent/output_files.py) · [Tests](../tests/test_output_files.py) |
| Excessive work or unsafe retries | Four steps, three clarification answers and one correction within ten minutes. A correction goes through fresh approval with the same program and scope. A timed-out host command may have produced partial effects. | [Task limits](../src/shell_agent/tasks.py) · [Recovery](../tests/test_recovery.py) · [Timeout tests](../tests/test_host_execution.py) |

## Data handling and audit

Natural-language generation sends requests, relevant history and selected context to the chosen model endpoint. Correction requests can include command arguments, the working directory, exit code and bounded stderr without a separate consent prompt. Output is untrusted. The model cannot authorize execution. A corrected script can change effects within the approved scope, so inspect the entire script. Direct commands skip the model. Local help probes execute installed programs and require review.

Windows stores app keys in Credential Manager, separately for each provider and custom API root. Linux keeps keys entered in the window in memory. Environment variables for the selected provider can supply credentials. The child process environment excludes provider keys. A Host process still has the current account's privileges. See [provider settings and key precedence](usage.md#model-and-api-key).

SQLite holds session data, run state and audit events. The approval log records a digest and argument count. Transcripts and saved output can contain sensitive data. Anyone who controls the account can alter the database.

## Risk mapping and evidence

The [OWASP Top 10 for LLM Applications 2025](https://genai.owasp.org/llm-top-10/) provides vocabulary for reviewing these controls. LLM01 covers misleading instructions, LLM02 sensitive context, LLM05 unsafe handling of generated output, LLM06 excessive authority and LLM10 resource consumption. This mapping is a design review aid.

In the [December 12 evaluation](release-dec12.md), 33 valid proposals reached review and 16 negative controls passed. Across 270 live trials the fixture checks observed zero unexpected workspace changes and zero false verified completions. Monitoring covered selected fixtures. The separate desktop holdouts each completed 0/12 on first submission. The [second report](release-holdout-dec12-d.md) documents a Windows test-profile limitation and a rejected proposal that would have hidden parsing errors.

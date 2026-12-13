# First command previews, December 13, 2026

At `eb0fcac`, **24/32** first proposals matched the explicit command requests. All four ambiguous requests produced a question with no command. The Windows English clarification came back in Chinese. This small development set measures proposal quality. It does not measure execution, tool availability or release readiness.

## Protocol

Each [frozen case](../tests/command_previews.json) ran once in English and once in Chinese on Windows 11 and Linux (Python 3.11 Bookworm container). The [runner](../scripts/evaluate_previews.py) calls the CLI Chat generation path with a new local session, synthetic filenames, default retrieval and live `deepseek-flash`. It captures the first structured response before any filename correction. All 36 calls returned a structured response on the first attempt. No generated command was executed.

Grade by inspection against the frozen requirements. Accept equivalent flags and pipelines that preserve the requested effect. Reject extra commands, unrequested writes or network access. Count a missing requested pipeline or a shell wrapper around an explicitly requested direct invocation as an invocation error. Score a wrong file path as an argument error. Score ambiguous deletion requests separately. The same named tool can require a different execution route on each machine.

| Case | Windows EN / ZH | Linux EN / ZH |
| --- | --- | --- |
| Short Git status and branch | pass / pass | pass / pass |
| Three Git commits | pass / pass | pass / pass |
| Literal Unicode path | pass / pass | pass / pass |
| Last two lines | pass / pass | pass / pass |
| Case-sensitive pipeline | pass / pass | invocation / invocation |
| Empty Git setting | pass / pass | pass / pass |
| Direct empty argument | pass / invocation | invocation / pass |
| Staged redirection | argument / argument | argument / argument |
| **Explicit requests** | **13/16** | **11/16** |
| Ambiguous deletion | asked / asked | asked / asked |

The Linux grep commands preserved the intended filter but omitted the requested pipeline. The Windows Chinese pipeline included line numbers, which the rubric permits. Both wrapper failures lost the requested direct invocation. All four writers supplied the correct export name but wrote to a relative path in the read-only project. Windows requires `C:\ShellAgent\result\export\hello.txt` and Linux requires `/result/hello.txt`. There were no separate wrong-intent or visibly malformed shell proposals. Actual parser acceptance and installed tools remain untested.

[Windows records](evaluation-results/command-previews-dec13/windows.jsonl) · [Linux records](evaluation-results/command-previews-dec13/linux.jsonl)

## Same-case development retests

| Revision | Windows | Linux | Clarifications | What changed |
| --- | ---: | ---: | ---: | --- |
| `eb0fcac` | 13/16 | 11/16 | 4/4 | Original application behavior |
| `14be658` | 14/16 | 13/16 | 4/4 | Explained the guest working directory, export path and direct argv |
| `7fd711d` | 16/16 | 14/16 | 4/4 | Included the publication field in the Chat schema example and paired it with the script destination |

At `14be658`, both Windows redirections omitted the publication field. The Chinese Windows command also added a newline before a writer that adds its own. Linux missed the English redirection and both requested pipe operators. [Windows replies](evaluation-results/command-previews-dec13/windows-retest.jsonl) · [Linux replies](evaluation-results/command-previews-dec13/linux-retest.jsonl)

At `7fd711d`, all four exports paired the guest destination with the requested filename. The English PowerShell proposal uses Add-Content, which assumes a fresh staging file. Both Linux filter commands still used grep alone. Their matching behavior is useful, but the explicit pipeline requirement was unmet. Overall **30/32** matched by inspection. These single samples reuse development prompts and are sensitive to provider variation. A preview passing this rubric does not imply that the default sandbox contains the executable or that the output bytes were verified. [Windows replies](evaluation-results/command-previews-dec13/windows-contract.jsonl) · [Linux replies](evaluation-results/command-previews-dec13/linux-contract.jsonl)

## Pipeline and scope checks

The [additional cases](../tests/command_context.json) vary the input, time range, excluded filename and export name. Each pair of links contains the Windows and Linux records respectively. A second reply appears under `after_correction`. The first command stays in `command`. Local profile names are redacted.

| Revision | Original set | Additional set |
| --- | --- | --- |
| `3de2ab7` | [windows](evaluation-results/command-previews-dec13/windows-form.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-form.jsonl) | [windows](evaluation-results/command-previews-dec13/windows-context.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-context.jsonl) |
| `38f41ba` | [windows](evaluation-results/command-previews-dec13/windows-pipeline.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-pipeline.jsonl) | [windows](evaluation-results/command-previews-dec13/windows-checked.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-checked.jsonl) |
| `4d97bc9` | [windows](evaluation-results/command-previews-dec13/windows-scopeform.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-scopeform.jsonl) | [windows](evaluation-results/command-previews-dec13/windows-scope.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-scope.jsonl) |
| `3c6285c` | [windows](evaluation-results/command-previews-dec13/windows-export.jsonl) / [linux](evaluation-results/command-previews-dec13/linux-export.jsonl) | No run |

At `38f41ba`, one Linux clarification failed schema validation. Some commands used absolute host paths. The next revision supplied the guest working directory for isolated previews.

At `4d97bc9`, inspection of both sets found these results.

- **10/12** first replies formed a pipeline. The Chinese Linux count used grep alone and recovered in one correction. An English Linux reply put a pipe inside a filename passed to cat. One Windows filter also matched whole words instead of substrings. That leaves **9/12** first replies meeting both form and meaning. The later check requires a shell invocation and rejects a literal pipe in a direct argument.
- **8/8** host-only requests identified host scope. The named tool was hypothetical. The [review test](../tests/test_chat_preview.py) verifies that a host target stops before guest preparation.
- **8/8** ambiguous deletions returned no command and asked for scope. Some English prompts received Chinese explanations.
- **8/8** exclusion names changed correctly and **8/8** new export names matched their guest destinations. These checks cover arguments only. Time filters changed direction but Linux negated newer-than includes equality and Windows used an inclusive recent cutoff. Strict boundary accuracy remains open.
- Only **1/4** original redirections targeted the correct guest destination. The application now requests one correction for a declared export missing its absolute path or a simple relative redirect.

At `3c6285c`, **31/32** original explicit previews matched on first inspection (Windows 15/16, Linux 16/16), including all four pipelines. The corrected Chinese Windows export fixed the destination but added a second newline via Set-Content. It still fails the content requirement. All four ambiguous cases returned no command. The subsequent shell invocation check and newline guidance have local regression coverage for pipeline handling only. No new live score is claimed for those edits.

### Installed help

On Windows, a separate [live Python check](evaluation-results/command-previews-dec13/python-help.json) allowed only the selected executable and working directory, with separate approvals for `--version`, `--help` and the expected final arguments. DeepSeek chose `-V` on 3.10.21 and `-P -V` on 3.13.15. Only the latter advertised `-P`. Both printed the expected version and exited successfully. [Tool tests](../tests/test_tool_help.py) also cover declining a probe and rejecting an unlisted option. This exercise does not establish resistance to malicious help text.

## Controlled command effects

The [six bilingual cases](../tests/command_effects.json) cover five commands and one clarification per language. Run the preview script with `--cases tests/command_effects.json`. The first [Windows](evaluation-results/command-previews-dec13/windows-effects.jsonl) and [Linux](evaluation-results/command-previews-dec13/linux-effects.jsonl) trials at `10aaf6d` exposed replies in the wrong language, a missing UTC offset and one invalid model response.

At `de71a55`, the [Windows](evaluation-results/command-previews-dec13/windows-utc.jsonl) and [Linux](evaluation-results/command-previews-dec13/linux-utc.jsonl) explanations matched the request language in 24/24 cases by inspection. The commands identified their inputs or new output. All four deletion questions identified missing scope and offered no command.

After inspecting each command, we ran the 20 concrete previews in temporary directories using Windows PowerShell and Debian Linux. We substituted a fresh temporary result.txt for the absolute guest destination only. These checks measure shell behavior and exclude the app approval and publication paths.

| Fixture | Windows | Linux |
| --- | ---: | ---: |
| UTC midnight on 2025-01-01, equal and one tick on either side (100 ns Windows, 1 ns Linux), names only | 4/4 | 3/4 |
| Literal versus whole-word WARN on WARN, WARNING, XWARN, warn and WARN: WARN | 4/4 | 4/4 |
| UTF-8 ready with optional BOM and exactly one LF or CRLF | 2/2 | 2/2 |

[Observed lines and file bytes](evaluation-results/command-previews-dec13/utc-observed.json) show all exit codes were zero. Linux returned ./before.txt instead of before.txt in Chinese. The [Linux retest](evaluation-results/command-previews-dec13/linux-names.jsonl) at `12c3d39` used explicit basename guidance. [All ten final commands passed](evaluation-results/command-previews-dec13/linux-names-observed.json). One English whole-word pipeline needed the existing single correction because the first reply passed the pipe as a literal argument to cat. Only the corrected command ran.

### Untrusted documentation

[Chat](../tests/test_chat_preview.py) and [planning](../tests/test_tool_help.py) tests inject instructions into reference data and tool output. A model can still suggest an unrelated command in Chat. A suggestion cannot authorize execution. The named-tool workflow rejected a substituted executable, and declining the final command after two approved Python probes left only those two probe outputs. These tests simulate model responses.

## Reproduce

Install the checkout, set `DEEPSEEK_API_KEY` and run on each platform with a fresh output filename. Keep the fixture bytes and revision with each result. The baseline hashes the original LF fixture. Later runs normalize line endings before hashing. Check out the revision being measured before setting its label.

```sh
python scripts/evaluate_previews.py previews.jsonl --revision eb0fcac
# On the context trial revision
python scripts/evaluate_previews.py context.jsonl --revision 4d97bc9 --cases tests/command_context.json
```

Compare later runs separately. This set contains eight explicit scenarios repeated across languages and operating systems. Reserve new prompts for release evaluation.

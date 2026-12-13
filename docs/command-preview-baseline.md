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

## Reproduce

Install the checkout, set `DEEPSEEK_API_KEY` and run on each platform with a fresh output filename. Keep the fixture bytes and revision with each result. The baseline hashes the original LF fixture. Later runs normalize line endings before hashing. Check out the revision being measured before setting its label.

```sh
python scripts/evaluate_previews.py previews.jsonl --revision eb0fcac
```

Compare later runs separately. This set contains eight explicit scenarios repeated across languages and operating systems. Reserve new prompts for release evaluation.

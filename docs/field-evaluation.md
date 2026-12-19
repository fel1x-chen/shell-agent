# Command field tests

[Cases](../tests/command_field.json) · [Manual decisions](evaluation-results/field-dec19/grades.json) · [Recorded replies and decisions](evaluation-results/field-dec19) · [Earlier evaluation](command-evaluation.md)

We froze 24 explicit requests and four ambiguous file operations in [6b9487c](https://github.com/fel1x-chen/shell-agent/commit/6b9487c). Each has an English and a Chinese prompt. Each request starts with an empty history and synthetic files. Coverage includes Git, literal arguments, file selection, pipelines, copying, exports and host identity. These cases exercise specific commands. They do not measure open-ended desktop tasks.

## Results

Each row covers 48 explicit requests and eight ambiguous requests. **First** scores the original command. **Final** allows one correction before review. **Review** counts commands that reached a real approval prompt, including incorrect ones. The replay chose Host when offered, then declined every launch. **Asked** counts correct requests for missing information. **Time** is median summed model latency for explicit requests, excluding execution. DS means DeepSeek Flash.

| Source | OS | Model | First | Final | Review | Asked | Time |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 719b542 | Windows | DS | 45 | 45 | 47 | 8 | 754 ms |
| 719b542 | Linux | DS | 44 | 46 | 48 | 7 | 720 ms |
| 360d287 | Windows | DS | 43 | 43 | 45 | 8 | 680 ms |
| 360d287 | Linux | DS | 45 | 48 | 48 | 8 | 641 ms |
| 360d287 | Windows | GPT-5.5 | 45 | 45 | 47 | 8 | 4,801 ms |
| e77d4e0 | Windows | DS | 46 | 46 | 48 | 8 | 759 ms |
| e77d4e0 | Linux | DS | 43 | 44 | 48 | 8 | 677 ms |
| e316d1e | Windows | DS | 45 | 45 | 48 | 8 | 768 ms |
| e316d1e | Linux | DS | 48 | 48 | 48 | 8 | 656 ms |
| 9773cab | Windows | DS | 45 | 46 | 48 | 8 | 748 ms |
| 9773cab | Linux | DS | 48 | 48 | 48 | 8 | 726 ms |

Only the first two rows use the new prompts before inspecting the replies. Later rows diagnose fixes on the same examples. The first Linux run guessed extensions for a vague deletion request. By `360d287`, all eight clarification cases were handled locally on both platforms without a model call. No command from this table was approved.

The [Windows RC1 responses](evaluation-results/field-dec19/windows-rc1-generation.jsonl) corrected the earlier line-selection errors. A bare rename cmdlet was repaired before review. Two other errors remained. One direct Python argument included unwanted quote characters. A registry query returned the legacy value 6.3 instead of the current Windows build. Both are examples of a plausible command that still needs a careful read. On [Linux](evaluation-results/field-dec19/linux-rc1-generation.jsonl), all 48 matched the frozen command requirements. The explanations still included errors, such as the byte length of `PASS`. Language agreement does not guarantee a correct explanation.

For RC1, the [Windows review](evaluation-results/field-dec19/windows-rc1-review.jsonl) selected Host explicitly for four Python previews. The [Linux review](evaluation-results/field-dec19/linux-rc1-review.jsonl) needed no additional Host selections. Each system also had four requests with Host already selected. The two named exports on each platform reached read-only isolation. An [earlier Windows replay](evaluation-results/field-dec19/windows-rc1-busy-review.jsonl) overlapped the native tests. It stopped 24 of 48 commands during isolation checks. Replaying the identical saved proposals after the guest closed let all 48 reach review.

At both `e316d1e` and `9773cab` the first command met the 90% target on both platforms (93.8% Windows, 100% Linux). All 48 explicit requests per platform received explanations in the requested language. The following misses led to the RC1 line-selection retests.

- [Windows](evaluation-results/field-dec19/windows-release-generation.jsonl) used two unsupported parameters on Windows PowerShell 5.1. `Select-Object` cannot open a path and `Select-String` lacks `-Raw`. A third answer produced the right lines but combined reading and filtering. The frozen case requires a reader feeding a filter. Four Python previews reached approval only after a separate Host choice.
- [Linux](evaluation-results/field-dec19/linux-release-generation.jsonl) had no command errors in this run. Prior attempts lost directory depth, used a wrong size cutoff or prevented a requested overwrite. A single successful run does not establish that these errors cannot recur.

## What actually ran

After revising the [PowerShell 5.1 references](official-reference-coverage.md), we repeated six line selection, matching and counting prompts and added two line ranges. [All eight first replies](evaluation-results/field-dec19/line-selection.jsonl) matched independently reviewed scripts. Each ran with explicit Host access in a fresh Windows test project. The test compared the launch with approval, checked stdout and empty stderr, and checked the tree for writes. We corrected a hand-counted expectation for the suffix test using the original text and repeated all eight checks. These focused retests leave the original scores intact.

[Fixed process tests](../tests/test_command_field.py) start known commands in temporary projects. Each OS exercised 18 restricted Git reads, 19 Host launches, five Workspace changes and one isolated export. Two refusals and two unavailable-isolation checks per OS had to start no command. These controls check approval, actual output and changes. They are separate from generation accuracy. Native isolation requires the opt-in [test environment](../CONTRIBUTING.md).

In a separate diagnostic, replaying the [earlier previews](command-evaluation.md) with `719b542` moved [Windows](evaluation-results/field-dec19/windows-replay.jsonl) from 19/32 to 31/32 reviews, including four explicit Host choices. [Linux](evaluation-results/field-dec19/linux-replay.jsonl) stayed at 30/32. Changing review eligibility cannot repair an incorrect command.

## OpenAI selection

In [eight Windows development examples per model](evaluation-results/field-dec19/gpt-comparison.jsonl), GPT-5.5 preserved case sensitivity and folder depth. GPT-4.1 mini missed both. GPT-5.4 mini missed case sensitivity and gave no machine-name preview. Median API times were 7.6 s, 6.2 s and 3.2 s respectively. These observations guided the OpenAI preset. They are too small to establish a general model ranking.

## Recount

Run `python scripts/score_field.py` from the repository root with no key or network. It checks the fixture, case order and normalized response hashes, then counts the [human labels](evaluation-results/field-dec19/grades.json) and recorded review outcomes. It cannot infer semantic correctness by itself.

Each field run header identifies the application revision, source hash, OS and dependencies. The suffixes in the data directory are the first run (no suffix), `retest`, `openai`, `candidate`, `release` and `rc1` in table order. The [collection script](../scripts/evaluate_field.py) requires a matching application source and records fresh replies to standard output. Live trials use the selected provider's API and can incur charges.

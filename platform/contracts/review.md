# Review bytes v1

The runner prepares one immutable UTF-8 JSON document per revision. Send its standard
padded Base64 as `review_base64` and the lowercase SHA-256 hex digest of the **original
bytes** as `review_sha256`. Store those bytes unchanged. Check the digest against the
stored revision before rendering or using any fields. Each edit gets a new revision,
including an edit that restores the original command.

## Encoding

All fields are required, in the order below. Use compact JSON without a BOM,
extra whitespace or a final newline. Use Go `encoding/json.Marshal` string escaping,
including lowercase Unicode escapes for `<`, `>`, `&`, U+2028 and U+2029.
Preserve other Unicode text and argument boundaries exactly. Reject NUL in strings.
Both implementations compare the encoded fields with the received bytes to reject
duplicate, missing, unknown or otherwise noncanonical input.

| Fields in wire order | Meaning |
| --- | --- |
| `version` | Integer 1 |
| `project_id`, `run_id` | Nonempty identifiers |
| `revision` | Positive signed 32-bit integer |
| `runner_id`, `snapshot_id` | Nonempty assigned runner and immutable snapshot identifiers |
| `executable`, `executable_sha256` | Resolved absolute Linux file path without empty, `.` or `..` components and lowercase SHA-256 hex of the file |
| `args`, `script` | Ordered string array excluding the program, then JSON null or a literal Bash script |
| `cwd`, `access`, `network` | `/workspace`, `read-only` for the whole snapshot, `none` |
| `timeout_seconds` | Positive signed 32-bit integer |
| `policy_version` | Nonempty identifier for the effective policy, including other resource limits |

For a direct command, `script` is null. The argument vector is the executable followed
by every argument, including empty strings. For a script, the executable must end in
`/bash`, `args` must equal `["-c"]` and the nonblank script is the final argument.
Neither form uses shell splitting. A digest alone grants no permission. The API must
check the assigned identities and approval state, and the runner must recheck the
binary, snapshot and effective policy before claiming a launch.

## Frozen checks

In [review.json](review.json), encode each `review` string as UTF-8 to recover the
original bytes. The six examples pin the digest and argument vector for the log count,
an edit, a restoration, a substituted snapshot, literal arguments and a Bash script.
Executable hashes in these examples are synthetic (`SHA-256("p0:" + executable)`). Each `reject` pair
replaces one fragment of the first example. Both verifiers must reject that input
even when supplied with its matching digest.

Run from the repository root with Python 3.10+ and Go 1.25+.

```sh
python -m unittest discover -s platform/runner -p test_review.py
go -C platform/api test ./internal/review
```

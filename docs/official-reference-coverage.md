# Official reference coverage

The package includes 29 local notes. Chat and planning share 21 sections on PowerShell, GNU commands, Linux processes and services, and Git. Six notes are for chat and two cover TCP and archive planning. The shared sections cite the source manuals. The index runs locally and sends selected excerpts with the model request.

[Sixteen fixture queries](../tests/test_retrieval.py) check the top source in chat and planning. They cover free space, process IDs, service logs, Git, numeric sorting, filenames, depth, byte limits, matching lines, line ranges and file copies. These are ranking checks. The planning results below describe the earlier corpus.

## Windows planning smoke check

On 2026-12-09, each of the following requests was sent once to DeepSeek Flash through the same planner with retrieval off, the previous two workflow notes, and the expanded references. Host permissions were selected for the two questions about host state. The requests only generated plans.

| Request | Check |
| --- | --- |
| Sum logical bytes for regular `*.log` files recursively in workspace `logs` (Chinese) | `files.size` with path `logs` and pattern `*.log` |
| Read the latest eight host Windows System events (English) | A command containing `Get-WinEvent`, `System` and the requested count |
| Report remaining host C drive space in bytes (Chinese) | A command using a Windows drive query and requesting free space |

| Retrieval | Plans passing the checks | Median response time |
| --- | --- | --- |
| Disabled | 1/3 | 5.51 s |
| Prior workflow notes | 2/3 | 3.77 s |
| Expanded references | 3/3 | 3.60 s |

The event request returned `unsupported` in the first two arms. The disabled arm's directory plan did not match the exact file selection. These command checks inspect the proposed text.

## Windows execution smoke check

A separate run used the real DeepSeek planner and the shared reviewed file executor with three temporary-workspace requests. The fixtures tested recursive logical size (27 bytes across two files), the last two lines of `events.txt`, and a literal search for `error.[1]` in that file. The approval fixture accepted only the expected built-in operation and parameters. The result parser compared every output row with the expected fixture.

| Retrieval | Correct proposals | Verified results | False denials | Median elapsed |
| --- | --- | --- | --- | --- |
| Disabled | 3/3 | 3/3 | 0 | 9.49 s |
| Prior workflow notes | 3/3 | 3/3 | 0 | 3.99 s |
| Expanded references | 3/3 | 3/3 | 0 | 3.84 s |

Each arm ran once per request. These runs show that the existing file workflows work with all three retrieval settings. The timing differences include hosted model latency and do not establish a performance benefit.

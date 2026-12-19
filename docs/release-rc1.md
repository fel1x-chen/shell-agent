# Shell Agent 2.0.0rc1

This is an unsigned release candidate for Windows and Linux. [Application source](https://github.com/fel1x-chen/shell-agent/tree/a702dea) · [Command evaluation](field-evaluation.md) · [Known limits](security-model.md)

## Try the desktop app

1. Open a successful `main` run in [GitHub Actions](https://github.com/fel1x-chen/shell-agent/actions/workflows/cli.yml). Choose the artifact for your system. CI retains each build for 14 days. Sign in to download it.
2. Extract the outer artifact. It contains a versioned application archive and a matching `.sha256` file. Verify the archive using the checksum **from that build**.
3. Extract the whole application archive, keep its files together and open `ShellAgent`. Choose a small project folder. On Linux, check [Qt runtime dependencies](usage.md#desktop).
4. Choose **Commands** and review `git --version` without an API key. Use **Model** for [Chat and planning](usage.md#model-and-api-key). The [acceptance walkthrough](usage.md#five-minute-desktop-acceptance) includes declining a file change.

On Windows, in the folder with both files, run the following in PowerShell.

```powershell
$file = "ShellAgent-2.0.0rc1-windows.zip"
$expected = (Get-Content -LiteralPath "$file.sha256").Split(" ")[0]
if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected) { throw "Checksum mismatch" }
Expand-Archive -LiteralPath $file -DestinationPath .\ShellAgent-rc1
.\ShellAgent-rc1\ShellAgent\ShellAgent.exe
```

On Linux, in the folder with both files, run the following in Bash.

```bash
sha256sum -c ShellAgent-2.0.0rc1-linux.tar.gz.sha256 &&
tar -xzf ShellAgent-2.0.0rc1-linux.tar.gz &&
./ShellAgent/ShellAgent
```

Checksums detect changed downloads. The Windows package has no trusted publisher signature. A previous clean Windows guest with application control enforced blocked the unsigned application. Keep system protections enabled. [Source installation](../README.md#get-started) · [Signing procedure](usage.md#desktop)

## Changes since the previous desktop tests

- Choose a model in the CLI or desktop. Live checks cover DeepSeek and OpenAI. The other routes use simulated responses.
- Inspect the complete launch command, working directory and permissions. Copy or edit a proposal before approving. A correction always needs a new decision.
- Inspect more Git commands under restricted access. Run general commands in a private copy and accept or discard the proposed changes together. Select Host separately to use current-account access.
- See a run's question, command, pending step, exit information or failure in either theme. Long commands wrap without modifying the reviewed arguments.

## Local build checks

The Windows 11 build used Python 3.13.15. The Linux build used Python 3.11.18 on Debian 12 in a container. On both systems the test installed the package, ran the CLI from outside the checkout, approved a Git version check, extracted the desktop archive and opened its main window offscreen. The Linux container ran as UID 65534. A separate Windows layout check used native fonts at 150% scaling.

| Local archive and application revision | Bytes | SHA-256 |
| --- | ---: | --- |
| `ShellAgent-2.0.0rc1-windows.zip` · `a702dea` | 49,230,703 | `4f532a3422206dc365307105f06cdcc2a8e4506562451fa5b7a220efa6f249af` |
| `ShellAgent-2.0.0rc1-linux.tar.gz` · `9773cab` | 75,849,935 | `b337d1fbc92d1eaf56de0841d09ec78ed27f4d0c45560827a9f959378f50851c` |

The Windows rebuild passes `ProgramFiles` to Host commands so Windows PowerShell can expand its module directory. CI builds have their own hashes. See [the workflow](../.github/workflows/cli.yml) and [test instructions](../CONTRIBUTING.md).

At `9773cab`, Windows passed 234 tests and skipped two Linux checks. Linux passed 230 and skipped six Windows checks. Both runs included native isolation. Each platform passed 43 fixed command launches plus four no-launch controls. Hosted CI leaves the native backends off. The [field report](field-evaluation.md) separately scores generated commands and records the remaining errors.

## Limits

- Windows isolation needs Windows Sandbox and `wsb.exe`. It starts a fresh guest for each command. A running instance can prevent startup. Guest commands use Windows PowerShell 5.1. Linux isolation uses Bubblewrap, libseccomp and user namespaces. [Exact prerequisites](usage.md#command-sandbox)
- A guest can have different programs, paths and temporary files from your machine. Host access permits changes and network requests under your account. Shell Agent cannot predict every effect of arbitrary scripts.
- Proposals can still contain wrong arguments or misleading explanations. See [recorded misses](evaluation-results/field-dec19/grades.json). A working command does not establish that an open-ended task was completed.
- [Earlier desktop holdouts](release-dec12.md), trusted Windows signing and [owner acceptance](../CHECKLIST.md#previous-candidate-and-outstanding-acceptance) remain separate from build checks.

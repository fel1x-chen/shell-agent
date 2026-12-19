# Contributing to Shell Agent

Start with [the command workflow](docs/project-overview.md) and [open work](CHECKLIST.md). Use English for project text, code and UI. English and Chinese requests are both supported.

## Develop and test

From a clone, activate a Python 3.10+ virtual environment and run the following.

```sh
python -m pip install -e ".[desktop]"
python -m pip check
shell-agent --version
python -m unittest discover -s tests
```

Set `QT_QPA_PLATFORM=offscreen` for headless Qt tests. See [Linux dependencies](docs/usage.md#desktop). The standard suite uses temporary projects and simulated providers. Do not supply API keys to CI.

For native isolation checks, verify [the prerequisites](docs/usage.md#command-sandbox) and enable the relevant flag in a test shell. On Windows, close other Windows Sandbox instances first. On Linux, run as an ordinary user with working user namespaces.

```powershell
$env:SHELL_AGENT_TEST_WINDOWS_SANDBOX = '1'
python -m unittest discover -s tests
```

```bash
QT_QPA_PLATFORM=offscreen SHELL_AGENT_TEST_SANDBOX=1 python -m unittest discover -s tests
```

## Send a change

- Include a minimal reproduction with synthetic paths, the expected command or effect, and the tests you ran. Record skipped platforms.
- Keep direct entry independent of providers. An edit or correction needs fresh approval. A declined command must leave the workspace untouched.
- For an execution change, test the reviewed arguments against the observed launch and check output or files. For a desktop change, check both themes and a compact window.
- Keep frozen prompts and original failures intact. Report retests separately. Recount evidence offline with `python scripts/score_commands.py` and `python scripts/score_field.py`.

Report security issues [privately](SECURITY.md). Keep real API keys, machine paths and confidential output out of patches, reports and screenshots.

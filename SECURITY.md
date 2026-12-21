# Security policy

## Report a vulnerability privately

Email the maintainer at [felix.chen.cs@gmail.com](mailto:felix.chen.cs@gmail.com) with the subject **Shell Agent security report**. Keep sensitive details out of public issues, pull requests and screenshots.

Include the following when available.

- Commit or package version, operating system, shell, interface and selected permissions.
- Minimal steps using synthetic files in a disposable directory.
- The command and scope shown at review, the decision you made and the effect you observed.
- Expected behavior, affected data and a redacted excerpt of relevant output.

Remove API keys, tokens, personal paths and private file contents. A description is sufficient for an initial report. Avoid sending executable attachments.

## Supported versions

| Version | Status |
| --- | --- |
| V2 on `main` | Active development. Report issues against the latest revision or identify the affected candidate. |
| V1 on `v1-archive` | Archived for research. Security fixes target V2. |

## What to report

Report execution without approval, differences between preview and launch, writes beyond reviewed targets, sandbox boundary failures, credential exposure or untrusted content that obtains new authority. Include any case where an apparent refusal still causes a side effect.

For a harmless command suggestion error, an incorrect explanation or a missing feature, use a [public issue](https://github.com/fel1x-chen/shell-agent/issues) with synthetic data.

## Handling and disclosure

The maintainer reviews the report privately, reproduces the behavior where possible and assesses the affected versions and impact. Confirmed fixes should include a regression test. Coordinate public disclosure with the maintainer so users can apply the fix or a documented mitigation.

## Before running commands

Host access uses your account's privileges, including access to local files and the network. Review the exact script and working directory. Natural-language requests, references and relevant diagnostic output can reach the selected model provider. Check the endpoint before using private data. Use direct command entry to skip model generation.

See the [security model](docs/security-model.md) for trust boundaries, platform differences, test coverage and known limitations.

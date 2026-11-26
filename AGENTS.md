This file owns the working principles of this repository and the standards that every change must meet.

- All agents MUST follow this file and the user's explicit instructions.
- Platform instructions with a higher priority prevail.
- The capitalized requirement words, such as MUST and MAY, have the meanings that BCP 14 (RFC 2119 and RFC 8174) defines.

This repository publishes the shared agent workflow that its projects install at a tagged release. It follows the shared rules that it publishes. The sections below add what is specific to this repository.

# This Repository

**Environment.** Development happens on the host, without a devcontainer. [README.md](README.md) describes the setup and the gate.

**Python versions.**

- The tools under `tools/`, and every tool that a project runs on the host, MUST run on Python 3.9 and use only the standard library.
- Python 3.9 is supported only because macOS provides it. It is end-of-life.
- A file that runs on a project's own Python MAY require a newer version. README lists the minimum of each file.
- A test of such a file skips below that minimum, and the skip states the reason.
- Confirm with the user any change to a minimum version.

**Coverage.** `pyproject.toml` requires 100% statement coverage and branch coverage. Confirm a change of that threshold with the user.

**Tests.**

- A test MUST NOT read or write a real project checkout, such as a sibling checkout in `~/Code`. It builds each repository that it needs under a temporary directory.
- No test reaches the network or the real Codex CLI.

**Releases and tags.**

- A release is an annotated tag `vMAJOR.MINOR.PATCH` on `main`. Its message summarizes the release.
- A project installs a release by its tag, so a tag MUST NOT move once it is pushed.
- Ask the user before you create a tag, and before every push.

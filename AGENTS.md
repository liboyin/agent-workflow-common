This file owns the working principles of this repository and the standards that every change must meet.

- All agents MUST read [WORKFLOW.md](WORKFLOW.md), and follow it, this file and the user's explicit instructions.
- Platform instructions with a higher priority prevail.
- The capitalized requirement words, such as MUST and MAY, have the meanings that BCP 14 (RFC 2119 and RFC 8174) defines.

This repository publishes the shared agent workflow that its projects install at a tagged release. It follows WORKFLOW.md, the shared rules that it publishes. The sections below add what is specific to this repository.

# This Repository

**Environment.** Development happens on the host, without a devcontainer. [README.md](README.md) describes the setup and the gate. Like the projects, this repository may be developed on several machines and in several harnesses, which share no agent memory, as [WORKFLOW.md](WORKFLOW.md#scope-and-decisions) requires.

**Documents.**

- [DESIGN.md](DESIGN.md) owns the release model, the layout that a project installs, and the user's accepted decisions.
- [release.json](release.json) lists the published files. Each one lives here at the path that a project installs it at.
- [.agents/README.md](.agents/README.md) is published too. It describes the tools to the projects.
- [templates/](templates/) holds a minimal version of each local file of a project. It is not published. [tests/test_templates.py](tests/test_templates.py) builds a project from it, and [README.md](README.md#adopt-the-workflow) says how to use it.

**Python versions.**

- The tools under `.agents/tools/`, and every tool that a project runs on the host, MUST run on Python 3.9 and use only the standard library.
- Python 3.9 is supported only because macOS 27 Golden Gate provides it. It is end-of-life. Revisit the minimum after the next macOS release.
- A file that runs on a project's own Python MAY require a newer version. README lists the minimum of each file.
- A test of such a file skips below that minimum, and the skip states the reason.
- Confirm with the user any change to a minimum version.

**Gates.** `./run-gates.sh` runs pytest with the coverage gate on Python 3.9 and on the newest stable Python, mypy on 3.9 and ruff on the newest. [README.md](README.md#development) describes it.

- It runs no `sync.py --check`, because this repository is the source of a release.
- `worktree_gates.py prepare` runs it in a gate worktree, as for a project.
- CI keeps its own jobs and does not run `run-gates.sh`, because it also tests every Python version between 3.9 and the newest ([D10](DESIGN.md#d10)). Change the two files together.

**Coverage.** `pyproject.toml` requires 100% statement coverage and branch coverage. Confirm a change of that threshold with the user.

**Tests.**

- A test MUST NOT read or write a real project checkout, such as a sibling checkout in `~/Code`. It builds each repository that it needs under a temporary directory.
- No test reaches the network or the real Codex CLI.
- Each guard in `sync.py` that protects a project's files is a high-impact invariant, and it needs mutation evidence.

**Safety.**

- The projects' checkouts in `~/Code` and their host data are real host data. Never change a project checkout from this repository, and never read a `.env` file.
- `dispatch.py` runs the Codex CLI without its sandbox, which here means on the host. Ask the user before the first dispatch of each change.

**Releases and tags.**

- A release is an annotated tag `vMAJOR.MINOR.PATCH` on `main`. Its message summarizes the release.
- A project installs a release by its tag, so a tag MUST NOT move once it is pushed.
- Ask the user before you create a tag, and before every push.

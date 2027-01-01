This file owns the working principles of this repository and the standards that every change must meet.

- All agents MUST read [WORKFLOW.md](WORKFLOW.md), and follow it, this file and the user's explicit instructions.
- Platform instructions with a higher priority prevail.
- The capitalized requirement words, such as MUST and MAY, have the meanings that BCP 14 (RFC 2119 and RFC 8174) defines.

This repository publishes the shared agent workflow that its projects install at a tagged release. It follows WORKFLOW.md, the shared rules that it publishes. The sections below add what is specific to this repository.

# This Repository

**Environment.** Development usually happens on the host, without a dev container. It MAY happen in a project's dev container too, and the gate works in both. [README.md](README.md#development) describes the setup and the gate. Like the projects, this repository may be developed on several machines and in several harnesses, which share no agent memory, as [WORKFLOW.md](WORKFLOW.md#scope-and-decisions) requires.

**Documents.**

- [DESIGN.md](DESIGN.md) owns the release model, the layout that a project installs, and the user's accepted decisions.
- [CHANGELOG.md](CHANGELOG.md) owns the changes and the update steps of each release. It is not published, but `sync.py` reads it from the release that it installs.
- [release.json](release.json) lists the published files. Each one lives here at the path that a project installs it at.
- [.agents/README.md](.agents/README.md) is published too. It describes the tools to the projects.
- [templates/](templates/) holds a minimal version of each local file of a project. It is not published. [tests/test_templates.py](tests/test_templates.py) builds a project from it, and [README.md](README.md#adopt-the-workflow) says how to use it.
- [project-reviews.md](project-reviews.md) records whole-repository reviews before releases.
- [scripts/release_check.py](scripts/release_check.py) checks the state that each step of a [release](README.md#make-a-release) needs. It is not published.
- [scripts/audit_tests.py](scripts/audit_tests.py) maps a project's old tests of the shared tools to the tests of a release, through [tests/lineage.json](tests/lineage.json). It is not published.
- [prompts/dev-container-clis.md](prompts/dev-container-clis.md) is a prompt for an agent in one project. It keeps the `gh` login of a dev container on a volume, and at the user's request moves the agent CLIs to the shared installer. It is not published.
- The `.claude/skills` symlink is a local convenience for Claude Code and is never published.

**Public interfaces.** The published files in [release.json](release.json), the CLIs of `.agents/tools/*.py`, `mutate.py` and `worktree_gates.py`, the `agent-workflow.json` schema, and the contracts of `scripts/install-agent-clis.sh` and `scripts/update-dependencies.sh`.

**Python versions.**

- Project-Python tools (`check_coverage.py` and `mutate.py`) MAY require a newer version. [.agents/README.md](.agents/README.md#python-versions) lists the minimum of each file and records POSIX-only support ([D25](DESIGN.md#d25)).
- Every other Python tool is a host tool. Host tools MUST run on Python 3.9 with only the standard library ([D24](DESIGN.md#d24)).
- A test of a 3.11+ file skips below that minimum, and the skip states the reason.
- Confirm with the user any change to a minimum version.

**Gates.** `scripts/run-gates.sh` runs `pytest -n auto` with the coverage gate on Python 3.9 and on the newest stable Python, mypy on 3.9 and 3.11+, ruff on the newest and `check_docs.py` on 3.9. [README.md](README.md#development) describes it.

- It runs no `sync.py --check`, because this repository is the source of a release.
- `worktree_gates.py prepare` runs it in a gate worktree, as for a project.
- CI keeps its own jobs and does not run `scripts/run-gates.sh`, because it also tests every Python version between 3.9 and the newest ([D10](DESIGN.md#d10)), on Linux and at both ends on macOS ([D49](DESIGN.md#d49)). Change the two files together.

**Coverage.** `pyproject.toml` requires 90% statement coverage and branch coverage ([D28](DESIGN.md#d28)). Confirm a change of that threshold with the user.

**Tests.**

- A test MUST NOT read or write a real project checkout, such as a sibling checkout in `~/Code`. It builds each repository that it needs under a temporary directory.
- No test reaches the network or the real Codex CLI.
- Each guard in `sync.py` that protects a project's files is a high-impact invariant, and it needs mutation evidence.
- A tool or a guard that comes from a project keeps the project's tests of it. The completion record names each test that is left out, and why.
- A change that removes or renames a test adds its entry to [tests/lineage.json](tests/lineage.json), keyed by the test's ID, such as `tests/test_sync.py::test_name`, with the release and the reason. A project's audit of its old tests reads it, and `release_check.py prep` checks it.

**Review.** Every formal review uses Codex ([D12](DESIGN.md#d12)). The harness of the current conversation decides how the reviewer starts ([D57](DESIGN.md#d57)).

- Under Codex, the main agent starts the reviewer as a Codex subagent.
- Under any other harness, `dispatch.py` runs the Codex CLI without its sandbox, on the host or in the dev container that the agent runs in. The user accepted this access in this file.

**Safety.**

- The projects' checkouts in `~/Code` and their host data are real host data. Never change a project checkout from this repository, and never read a `.env` file.

**Releases and tags.**

- [README.md](README.md#make-a-release) describes the release procedure.
- If a change alters a published file or a public interface, or makes a project change its own files, its commit adds lines under `## Unreleased` in [CHANGELOG.md](CHANGELOG.md). Each step that a project must take goes under `### Update steps`.
- The boundary of each change states its changelog entry, or why it needs none. The reviewer checks the entry against the diff.
- A release is an annotated tag `vMAJOR.MINOR.PATCH` on `main`. Its message summarizes the release.
- A project installs a release by its tag, so a tag MUST NOT move once it is pushed.
- Ask the user before you create a tag, and before every push. One question MAY cover several of these actions if it names each action, its target and the tag's message.

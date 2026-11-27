# agent-workflow-common

The shared agent workflow of the author's projects: the rules, the review and task skills, and the tools that run them. Each project commits a copy of a tagged release and keeps it in step with `sync.py`.

## What a release holds

[release.json](release.json) lists the published files. Each one lives here at the path that a project installs it at, so this repository uses its own release.

- [WORKFLOW.md](WORKFLOW.md), [STYLE.md](STYLE.md) and [tasks/README.md](tasks/README.md): the shared rules. A project's AGENTS.md links WORKFLOW.md and adds its own sections.
- [.agents/skills/](.agents/skills/): the adversarial review and grouped task execution skills, with `mutate.py` and `worktree_gates.py`.
- [.agents/tools/](.agents/tools/): `sync.py`, `check_docs.py`, `snapshot.py` and `dispatch.py`.
- [check-coverage.sh](check-coverage.sh) and [update-dependencies.sh](update-dependencies.sh): the coverage gate and the dependency update of a uv project.
- [.agents/README.md](.agents/README.md): the reference of every published tool and its configuration.

What a project keeps for itself, such as its review profile, its AGENTS.md sections and its own entries in `agent-workflow.json`, is never published. [DESIGN](DESIGN.md) owns the release model and the decisions behind it.

## Install or update a release

From the project's root, with a clean working tree in the paths that the release manages:

```sh
python3 .agents/tools/sync.py . --ref v1.0.0
```

The first install needs a copy of `sync.py`: run it from a checkout of this repository, and name the project.

- `sync.py` writes each published file, and removes the files that the previous release published and this one dropped. It records the version, each file's hash and mode, and a digest in the project's `agent-workflow.json`.
- It replaces or removes only a file that Git can restore exactly, and it refuses before any write otherwise. That covers an uncommitted change, a change that `git status` hides, an untracked or ignored file, a symlink and a submodule.
- It refuses a file that Git's attributes or settings would convert, and any `filter` attribute, because a synced file must have the same bytes in every clone.
- Review the diff, run the project's gates and commit the result.
- `sync.py --check` is a gate. It fails when a synced file no longer matches the recorded release, and it needs no network.

[.agents/README.md](.agents/README.md#syncpy) describes every argument.

## Python versions

| File | Minimum Python | Runs on |
|---|---|---|
| `.agents/tools/*.py` | 3.9, standard library only | Any Python, including the one that macOS 27 Golden Gate provides |
| `worktree_gates.py` | 3.9, standard library only | Any Python |
| `mutate.py` | 3.11, with pytest | The project's Python |
| `check-coverage.sh` | 3.11, with pytest and pytest-cov | The project's Python |

Python 3.9 is supported only because macOS 27 Golden Gate provides it as its system Python. It is end-of-life. Revisit the minimum after the next macOS release.

## Make a release

1. Commit the change on a work branch. Pass the gate and the review that [AGENTS.md](AGENTS.md) requires, as the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure) describes.
2. With the user's approval, push the branch and open a pull request. CI must pass on it.
3. Land the evidence commit on `main` with `worktree_gates.py land`, which fast-forwards `main` to the reviewed tip and that commit. With the user's approval, push `main`. GitHub then marks the pull request as merged.
4. With the user's approval, tag the landed commit with an annotated tag, such as `git tag -a v2.0.0`, whose message summarizes the release. Then push the tag. A tag never moves once it is pushed, because the projects install by tag.

## Development

The project uses [uv](https://docs.astral.sh/uv/). `uv sync --locked` creates the venv on Python 3.9, which `.python-version` pins. Run the gate before a commit:

```sh
./run-gates.sh
```

- It runs pytest on Python 3.9 and on the newest stable Python, mypy on 3.9, and ruff on the newest Python. CI runs pytest on every minor version between them.
- mypy runs on 3.9, because the mypy releases that run on the newest Python cannot target 3.9.
- pytest requires 100% statement coverage and branch coverage of `.agents/tools/` and the review tools. Below Python 3.11, coverage leaves out `mutate.py`, whose tests skip there.
- Tests run in random order. Reproduce an ordering failure with the printed `--randomly-seed=<seed>`.
- Each test owns its Git repositories under a temporary directory. No test reaches the network or the real Codex CLI.

**Mutation runs.** `mutate.py` counts every module from inside the repository as an import that escaped its copy, and `.venv` and `.venv-newest` lie inside it. Run it from a venv outside the repository:

```sh
UV_PROJECT_ENVIRONMENT=/tmp/aw-mutate uv sync --locked --python 3.15
/tmp/aw-mutate/bin/python .agents/skills/adversarial-review/references/mutate.py MUTANTS.py --repo . --evidence /tmp/evidence.md
```

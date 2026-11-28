# agent-workflow-common

The shared agent workflow of the author's projects: the rules, the review and task skills, and the tools that run them. Each project commits a copy of a tagged release and keeps it in step with `sync.py`.

## What a release holds

[release.json](release.json) lists the published files. Each one lives here at the path that a project installs it at, so this repository uses its own release.

- [WORKFLOW.md](WORKFLOW.md), [STYLE.md](STYLE.md) and [tasks/README.md](tasks/README.md): the shared rules. A project's AGENTS.md links WORKFLOW.md and adds its own sections.
- [.agents/skills/](.agents/skills/): the adversarial review and grouped task execution skills, with `mutate.py` and `worktree_gates.py`.
- [.agents/tools/](.agents/tools/): `sync.py`, `check_docs.py` and `dispatch.py`.
- [check-coverage.sh](check-coverage.sh) and [update-dependencies.sh](update-dependencies.sh): the coverage gate and the dependency update of a uv project.
- [.agents/README.md](.agents/README.md): the reference of every published tool and its configuration.

What a project keeps for itself, such as its review profile, its AGENTS.md sections and its own entries in `agent-workflow.json`, is never published. [DESIGN](DESIGN.md) owns the release model and the decisions behind it.

## Adopt the workflow

A project adopts the workflow once, from a checkout of this repository at the tag that it installs. [Install or update a release](#install-or-update-a-release) covers the later updates.

### Prerequisites

- Git, and Python 3.9 or later for the tools. The [Python versions](#python-versions) list the minimum of each file.
- The project's own Python, 3.11 or later, with pytest, pytest-cov, pytest-randomly, mypy and ruff for the default gates and mutation runs.
- [uv](https://docs.astral.sh/uv/) for `update-dependencies.sh`.
- The default gates run `ruff check .`, which also reads the synced tools. This repository lints them under its own rules, so a project excludes them, with `extend-exclude = [".agents"]` under `[tool.ruff]`.
- One package at the repository root ([D13](DESIGN.md#d13)). Its import name is the `pyproject.toml` project name with dashes replaced by underscores. A `src/` layout is not supported.
- The `package` key of `agent-workflow.json` names that package. `check-coverage.sh` refuses a key that differs.
- `.python-version` at the root pins the project's Python. `check-coverage.sh` refuses a `python3` that does not match it.
- Branch measurement is on, with `branch = true` under `[tool.coverage.run]` in `pyproject.toml`, because the gate checks branch coverage.
- The package imports from the working tree that the gates run in, such as through the editable install of `uv sync`. Otherwise `check-coverage.sh` stops, and tells you to set `PYTHONPATH` to the tree's root.

### The main harness and the reviewer

The user chooses the main harness, such as Claude Code, Codex or Gemini CLI. Every formal review uses Codex as the reviewer ([D12](DESIGN.md#d12)).

- Under Codex, the main agent starts the reviewer as a Codex subagent. It needs nothing more.
- Under any other harness, the main agent runs `dispatch.py`. It needs the Codex CLI with a login, and it runs the CLI on the host without its sandbox.
- If the project uses `dispatch.py`, the user decides before the first review whether to accept that host access. AGENTS.md records the decision.

### Start a new project

[templates/](templates/) holds a minimal version of each local file. A sync never writes these files, and the release does not publish them. A Markdown template ends in `.template`, because its links resolve only in a project.

| Template | Project file | Content |
|---|---|---|
| `AGENTS.md.template` | `AGENTS.md` | The link to WORKFLOW.md and the project's own sections, with the host-access decision |
| `DESIGN.md.template` | `DESIGN.md` | The requirements, the architecture and the decisions |
| `tests/README.md.template` | `tests/README.md` | The conventions of the tests |
| `.agents/review-profile.md.template` | `.agents/review-profile.md` | The review focus areas and the scratch-copy safety rules |
| `tasks/TODO.md.template`, `tasks/open/`, `tasks/closed/` | The same paths | The task index and the task directories |
| `run-gates.sh` | `run-gates.sh` | The default gate script |
| `agent-workflow.json` | `agent-workflow.json` | The `package` key and the reviewer's `dispatch` settings |

1. Commit the project's current state, so that the install starts from a clean working tree.
2. Copy the templates into the project, from the root of this repository. `PROJECT` is the project's path:

   ```sh
   : "${PROJECT:?set PROJECT to the project path}"
   find templates -type f | while read -r file; do
       target="$PROJECT/${file#templates/}"
       mkdir -p "$(dirname "$target")" && cp -p "$file" "${target%.template}"
   done
   ```

3. Replace each placeholder in angle brackets. Replace each `my_app`, in `run-gates.sh`, `agent-workflow.json` and AGENTS.md, with the package.
4. Choose the reviewer's model and effort in `agent-workflow.json`. Under a harness other than Codex, record the host-access decision in AGENTS.md.
5. Commit the local files. The install refuses an uncommitted `agent-workflow.json`, because Git holds no copy of it.
6. Install the release from the project's root, as [Install or update a release](#install-or-update-a-release) describes.
7. Run `.agents/tools/check_docs.py` and `./run-gates.sh`, and commit the result.
8. Check the review prompt without a dispatch. Make a commit on a work branch, and prepare a reviewer worktree for it:

   ```sh
   python3 .agents/skills/adversarial-review/references/worktree_gates.py prepare ../review-check
   .agents/tools/dispatch.py --target ../review-check --record notes.md --boundary tasks/open/T1.md \
       --purpose 'Check the configuration.' --dry-run
   python3 .agents/skills/adversarial-review/references/worktree_gates.py remove ../review-check
   ```

   The dry run prints the prompt and runs no command of the Codex CLI. It leaves the login unchecked.

### Switch over a project with its own copies

A project that already holds copies of the shared files keeps its own rules and records. The [switch-over notes of T1](tasks/closed/T1.md#switch-over-notes) hold the specifics of the four original projects.

1. Commit the project's work, and switch to a work branch. The first install replaces each old copy at a path that the release publishes.
2. Install the release. Move the project's own rules out of the old copies before you commit:
   - AGENTS.md keeps the link to WORKFLOW.md and only the project's own sections. The [template](templates/AGENTS.md.template) shows them.
   - The focus areas and the scratch-copy rules of an old review skill move to `.agents/review-profile.md`. That file also says that a scratch copy does not isolate settings, services or host data.
3. Keep DESIGN.md, `tests/README.md` and the tasks. Create each local file that the project lacks from its template.
4. Set `check_docs` in `agent-workflow.json` for the older records, as [the configuration](.agents/README.md#configuration) describes. `changed_lines_only` limits the style check to changed lines. `tasks.id` and `tasks.title_separators` accept other task IDs and titles.
5. Add the `package` and `dispatch` keys, and keep the project's other keys. The install adds the `sync` key.
6. Delete the tests of the shared tools, which this repository owns now, and the coverage settings that measured those tools.
7. Change each reference to an old path of a tool into its path under `.agents/tools/` or `.agents/skills/`.
8. Write `run-gates.sh` from its template, and add the project's own gates to it.
9. Run `.agents/tools/check_docs.py` and `./run-gates.sh`, and commit the switch-over on the work branch as one change.
10. Pass the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure) on the range of that branch, and land it.

## Install or update a release

From the project's root, with a clean working tree in the paths that the release manages:

```sh
python3 .agents/tools/sync.py . --ref <tag>
```

`<tag>` is the release, such as `v2.0.0`. A new project installs the tag whose guide it follows, because an older release lacks tools that the guide uses. The first install needs a copy of `sync.py`: run it from a checkout of this repository, and name the project, as in `python3 ../agent-workflow-common/.agents/tools/sync.py . --ref <tag>`. To update a project to a newer release, follow the [update steps](.agents/README.md#update-to-a-release).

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
| `mutate.py` | 3.11, with pytest, pytest-cov and pytest-randomly | The project's Python |
| `check-coverage.sh` | 3.11, with pytest and pytest-cov | The project's Python |

Python 3.9 stays supported because macOS 27 Golden Gate provides it as its system Python. A Swift project on macOS 27 also has a Python testing framework that may require this repository. Revisit the minimum after the next macOS release.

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

- It runs pytest on Python 3.9 and on the newest stable Python, mypy on 3.9, ruff on the newest Python, and `check_docs.py` on 3.9. CI runs pytest on every minor version between them.
- mypy runs on 3.9, because the mypy releases that run on the newest Python cannot target 3.9.
- pytest requires 100% statement coverage and branch coverage of `.agents/tools/` and the review tools. Below Python 3.11, coverage leaves out `mutate.py`, whose tests skip there.
- Tests run in random order. Reproduce an ordering failure with the printed `--randomly-seed=<seed>`.
- Each test owns its Git repositories under a temporary directory. No test reaches the network or the real Codex CLI.
- `agent-workflow.json` sets `package` to `review_repo`, this repository's shared test fixture, because the standalone scripts here are not an installable package.

**Mutation runs.** `mutate.py` ignores dependencies in the active virtual environment, so run it directly from `.venv-newest`:

```sh
.venv-newest/bin/python .agents/skills/adversarial-review/references/mutate.py MUTANTS.py --repo . --evidence /tmp/evidence.md
```

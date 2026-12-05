# agent-workflow-common

The shared agent workflow of the author's projects: the rules, the review and task skills, and the tools that run them. Each project commits a copy of a tagged release and keeps it in step with `sync.py`.

## What a release holds

[release.json](release.json) lists the published files, and each one lives here at its project path. [.agents/README.md](.agents/README.md#synced-files) groups the published files and names what stays local to each project. [DESIGN.md](DESIGN.md) owns the release model and the decisions behind it.

## Adopt the workflow

A project adopts the workflow once, from a checkout of this repository at the tag that it installs. [Install or update a release](#install-or-update-a-release) covers later updates.

### Prerequisites

- A POSIX environment (Linux or macOS), Git, and [uv](https://docs.astral.sh/uv/) for `scripts/update-dependencies.sh`. Windows is not supported ([D25](DESIGN.md#d25)).
- The Python versions and test packages listed in [.agents/README.md](.agents/README.md#python-versions), plus mypy and ruff for the default gates.
- Exclude `.agents` from the project's ruff run (`extend-exclude = [".agents"]` under `[tool.ruff]`), because this repository lints the synced tools under its own rules.
- One package at the repository root ([D13](DESIGN.md#d13)), matching `pyproject.toml`'s `[project].name` (dashes as underscores) and `agent-workflow.json`'s `package` key. A `src/` layout is not supported.
- `.python-version` pinning the project's Python, `branch = true` under `[tool.coverage.run]`, and the package importable from the working tree (such as via `uv sync`).

### The main harness and the reviewer

[WORKFLOW.md](WORKFLOW.md#scope-and-decisions) sets the harness rule: the user chooses the main harness, and every formal review uses Codex ([D12](DESIGN.md#d12)). Under another harness, `dispatch.py` runs the Codex CLI without its sandbox, wherever the main agent runs, such as on the host or in a dev container. The user decides before the first review whether to accept that access and records the decision in AGENTS.md.

### Start a new project

[templates/](templates/) holds a minimal version of each local file. A sync never writes these files, and the release does not publish them. A Markdown template ends in `.template`, because its links resolve only in a project.

| Template | Project file | Content |
|---|---|---|
| `AGENTS.md.template` | `AGENTS.md` | The link to WORKFLOW.md and the project's own sections, with the dispatch decision |
| `DESIGN.md.template` | `DESIGN.md` | The requirements, the architecture and the decisions |
| `tests/README.md.template` | `tests/README.md` | The conventions of the tests |
| `.agents/review-profile.md.template` | `.agents/review-profile.md` | The review focus areas and the scratch-copy safety rules |
| `tasks/TODO.md.template`, `tasks/open/`, `tasks/closed/` | The same paths | The task index and the task directories |
| `scripts/run-gates.sh` | `scripts/run-gates.sh` | The default gate script |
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

3. Replace each placeholder in angle brackets. Replace each `my_app`, in `scripts/run-gates.sh`, `agent-workflow.json` and AGENTS.md, with the package.
4. Choose the reviewer's model and effort in `agent-workflow.json`. Under a harness other than Codex, record the user's approval for unsandboxed dispatch in AGENTS.md.
5. Commit the local files. The install refuses an uncommitted `agent-workflow.json`, because Git holds no copy of it.
6. Install the release from the project's root, as [Install or update a release](#install-or-update-a-release) describes.
7. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the result.
8. On the first review candidate's work branch, check the prompt with a dry run. Replace `T1` with the ID of a completion record committed at the candidate tip.

   ```sh
   python3 .agents/skills/adversarial-review/references/worktree_gates.py prepare ../review-check
   .agents/tools/dispatch.py --target ../review-check --record notes.md --boundary tasks/closed/T1.md \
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
   - Read the diff of every replaced copy with `git diff HEAD`. An old STYLE.md, task rules or scratch recipe can hold project rules too, such as what counts as a host check.
   - The first install removes no old copy, because no previous manifest names one. An old copy of a shared file that the release dropped stays, such as a reference of an old review skill. Delete each one after you confirm that it copies a file of this repository.
   - Never delete a project's own file, such as `.agents/review-profile.md`, or an ignored file. [release.json](release.json) does not list them either.
3. Keep DESIGN.md, `tests/README.md` and the tasks. Create each local file that the project lacks from its template.
4. Set `check_docs` in `agent-workflow.json` for the older records, as [the configuration](.agents/README.md#configuration) describes. `changed_lines_only` limits the style check to changed lines. `tasks.id` and `tasks.title_separators` accept other task IDs and titles.
5. Add the `package` and `dispatch` keys, and keep the project's other keys. The install adds the `sync` key.
6. Delete the tests of the shared tools, which this repository owns now, and the coverage settings that measured those tools. First, map each of them to a test here, at the tag, that protects the same property:
   - The project's task records name the defects that its tests guard, such as the review findings that a fix closed.
   - A test without a counterpart marks a guard that the release may lack. Probe the release for it in a scratch copy.
   - Report each gap that the probe confirms as a task here, and land the switch-over only on a release that fixes it.
7. Change each reference to an old path of a tool into its path under `.agents/tools/` or `.agents/skills/`. Repoint each link to a heading that the reduced AGENTS.md lost. WORKFLOW.md has the same headings, and `check_docs.py` lists the broken links.
8. Write `scripts/run-gates.sh` from its template, and add the project's own gates to it.
9. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the switch-over on the work branch as one change.
10. Pass the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure) on the range of that branch, and land it.

## Install or update a release

From the project's root, with a clean working tree in the paths that the release manages:

```sh
python3 .agents/tools/sync.py . --ref <tag>
```

`<tag>` is the release, such as `v5.3.1`. The install sees only the edits that `git status` reports, and the [installer reference](.agents/README.md#syncpy) names the edits that Git hides. The first install runs `sync.py` from a checkout of this repository, naming the project. For updates, follow the [update steps](.agents/README.md#update-to-a-release), and see [.agents/README.md](.agents/README.md#syncpy) for all arguments, safety guards and `--check` details.

## Make a release

[scripts/release_check.py](scripts/release_check.py) checks the state that each step needs, and changes nothing. Its `--help` text lists each check. It exits 0 when every check passes and 1 when one waits or fails. Run it again after a `WAIT`, and fix a `FAIL` before the step.

1. Prepare the release on a branch named `release/vMAJOR.MINOR.PATCH`, from local `main`. If `main` holds reviewed work that landed but was not pushed, the release ships it, and the release's review takes local `main` as its base. Include the version bump in `pyproject.toml` and `uv.lock`, the update to `tasks/TODO.md`, the release heading in `DESIGN.md`, the rename of `## Unreleased` in [CHANGELOG.md](CHANGELOG.md) to the release's version, and updated example tags in the candidate. Check that the section's update steps name every change that a project makes to its own files. Run `scripts/release_check.py vMAJOR.MINOR.PATCH prep` locally to check those committed files before the review.
2. Run the gates and complete the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure). Append the verdict and evidence in a single commit on the reviewed tip.
3. With the user's approval, push the release branch and open a draft pull request to `main` with `gh pr create --draft --repo github.com/liboyin/agent-workflow-common --base main --head release/vMAJOR.MINOR.PATCH`. `--repo` keeps `gh` from choosing another repository, such as one that `GH_REPO` names. The pull request runs CI. Run `scripts/release_check.py vMAJOR.MINOR.PATCH ci` until its checks pass. It checks that the pull request is still a draft, and finds the run of the evidence commit in that pull request. That run must have merged an ancestor of the evidence commit, and [all CI checks](.agents/README.md#check-github-ci) of the run must pass.
   - If CI fails, fix the cause in a new commit above the evidence commit. Prepare with `--previous`, obtain a follow-up verdict, append its evidence in a new evidence commit and push again. The pull request runs CI again, and the new evidence commit replaces the old one in every later step.
4. Move the main checkout off `main`, such as onto the release branch. Run `scripts/release_check.py vMAJOR.MINOR.PATCH land`. Then run `worktree_gates.py land` with the finished reviewer worktree, the evidence commit and the completion records. The tool fast-forwards local `main`. With the user's approval, push `main`. GitHub then marks the pull request as merged.
   - Never merge the pull request on GitHub, and keep it a draft, which GitHub cannot merge. Each of GitHub's merge methods creates a new commit, so `main` and the tag would no longer point to the reviewed evidence commit.
5. With the user's approval, create the annotated tag with `git tag -a vMAJOR.MINOR.PATCH <evidence-sha>` and a message that summarizes the release and points to its section in CHANGELOG.md. Run `scripts/release_check.py vMAJOR.MINOR.PATCH tag`, which checks that remote `main` and the tag point to the evidence commit.
6. With the user's approval, push the tag. Run `scripts/release_check.py vMAJOR.MINOR.PATCH published`. The [tag rules](AGENTS.md#this-repository) apply after publication.

## Development

The project uses [uv](https://docs.astral.sh/uv/). `uv sync --locked` creates the venv on Python 3.9, which `.python-version` pins. Run the gate before a commit:

```sh
scripts/run-gates.sh
```

- It runs fast checks first: ruff on the newest Python, `check_docs.py` on 3.9, and mypy on 3.9 and 3.11+, followed by `pytest -n auto` on Python 3.9 and the newest stable Python. CI runs pytest on every minor version between them.
- pytest requires 90% statement coverage and branch coverage of `.agents/tools/` and the review tools ([D28](DESIGN.md#d28)). Below Python 3.11, coverage leaves out `mutate.py` and `check_coverage.py`, whose tests skip there.
- Tests run in random order. Reproduce an ordering failure with the printed `--randomly-seed=<seed>`.
- The gate works on the host and in a dev container. It sets its own venvs, `.venv` and `.venv-newest`, whatever `UV_PROJECT_ENVIRONMENT` says. In a linked worktree, such as `worktree_gates.py prepare`'s temporary gate checkout, it caches both venvs by `uv.lock`'s SHA-256 under `XDG_CACHE_HOME` when writable, and falls back to `.venv` and `.venv-newest` otherwise. Where uv may not download Python, as with `UV_PYTHON_DOWNLOADS=never`, install Python 3.9 and the newest Python first, or allow the download for the run.
- Each test owns its Git repositories under a temporary directory. No test reaches the network or the real Codex CLI.
- `agent-workflow.json` sets `package` to `review_repo`, this repository's shared test fixture, because the standalone scripts here are not an installable package.

**Mutation runs.** `mutate.py` ignores dependencies in the active virtual environment, so run it directly from `.venv-newest`:

```sh
.venv-newest/bin/python .agents/skills/adversarial-review/references/mutate.py MUTANTS.py --repo . --evidence /tmp/evidence.md
```

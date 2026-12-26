# agent-workflow-common

The shared agent workflow of the author's projects: the rules, the review and task skills, and the tools that run them. Each project commits a copy of a tagged release and keeps it in step with `sync.py`.

## What a release holds

[release.json](release.json) lists the published files, and each one lives here at its project path. [.agents/README.md](.agents/README.md#synced-files) groups the published files and names what stays local to each project. [DESIGN.md](DESIGN.md) owns the release model and the decisions behind it.

## Adopt the workflow

A project installs a release by its tag, such as `v5.9.0`. It installs, updates to a later release and conforms to it as [Conform to the release](.agents/README.md#conform-to-the-release) describes. That section is synced, so each project holds the guidance of its installed release. It lists the conformance rules that `sync.py --check` runs, and the checklist of the steps that need judgment.

- **Requirements.** A POSIX environment (Linux or macOS), Git, and [uv](https://docs.astral.sh/uv/) for `scripts/update-dependencies.sh` in a Python project. Windows is not supported ([D25](DESIGN.md#d25)). [.agents/README.md](.agents/README.md#python-versions) lists the Python versions. The guide of each language names the tools that its gates need.
- **Languages.** Python, Swift, and TypeScript or JavaScript, alone or together ([D48](DESIGN.md#d48)). Each has a [guide](.agents/README.md#language-guides) with its setup and gates. A Python project has one package at its root, and its name matches the project name ([D13](DESIGN.md#d13)).
- **The reviewer.** The user chooses the main harness, and every formal review uses Codex ([D12](DESIGN.md#d12)). Under another harness, `dispatch.py` runs the Codex CLI without its sandbox, so the user decides before the first review whether to accept that.

### Start a new project

[templates/](templates/) holds a minimal version of each local file. A sync never writes these files, and the release does not publish them. A Markdown template ends in `.template`, because its links resolve only in a project.

| Template | Project file | Content |
|---|---|---|
| `AGENTS.md.template` | `AGENTS.md` | The link to WORKFLOW.md and the project's own sections, with the dispatch decision |
| `DESIGN.md.template` | `DESIGN.md` | The requirements, the architecture and the decisions |
| `tests/README.md.template` | `tests/README.md` | The conventions of the tests |
| `.agents/review-profile.md.template` | `.agents/review-profile.md` | The review focus areas and the scratch-copy safety rules |
| `tasks/TODO.md.template`, `tasks/open/`, `tasks/closed/` | The same paths | The task index and the task directories |
| `scripts/run-gates.sh` | `scripts/run-gates.sh` | The default gate script of a Python project |
| `agent-workflow.json` | `agent-workflow.json` | The `languages` and `package` keys and the reviewer's `dispatch` settings |

1. Commit the project's current state, so that the install starts from a clean working tree.
2. Copy the templates into the project, from the root of this repository. `PROJECT` is the project's path:

   ```sh
   : "${PROJECT:?set PROJECT to the project path}"
   find templates -type f | while read -r file; do
       target="$PROJECT/${file#templates/}"
       mkdir -p "$(dirname "$target")" && cp -p "$file" "${target%.template}"
   done
   ```

3. Replace each placeholder in angle brackets. Replace each `my_app`, in `scripts/run-gates.sh` and `agent-workflow.json`, with the package. If the project is not in Python alone, set `languages`, and give `scripts/run-gates.sh` the gate commands of each language's guide. Without Python, remove the `package` key and the last three commands of the script.
4. Commit the local files. The install refuses an uncommitted `agent-workflow.json`, because Git holds no copy of it.
5. Follow [Conform to the release](.agents/README.md#conform-to-the-release) from the project's root.

### Switch over a project with its own copies

A project that already holds copies of the shared files keeps its own rules and records. Commit its work, switch to a work branch, and follow [Conform to the release](.agents/README.md#conform-to-the-release). Items 6 to 9 of its checklist cover the old copies. Keep DESIGN.md, `tests/README.md` and the tasks, and create each local file that the project lacks from its template. Pass the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure) on the branch, and land it.

### Move a dev container to the shared installer

[prompts/dev-container-clis.md](prompts/dev-container-clis.md) is a prompt for an agent in one project. It moves the project's dev container to `scripts/install-agent-clis.sh`, and to volumes that keep the state of the agent CLIs, and the login of `gh`, across rebuilds. The release does not publish it.

## Make a release

[scripts/release_check.py](scripts/release_check.py) checks the state that each step needs, and changes nothing. Its `--help` text lists each check. It exits 0 when every check passes and 1 when one waits or fails. Run it again after a `WAIT`, and fix a `FAIL` before the step.

1. Prepare the release on a branch named `release/vMAJOR.MINOR.PATCH`, from local `main`. If `main` holds reviewed work that landed but was not pushed, the release ships it, and the release's review takes local `main` as its base.
   - Put the preparation in the candidate of the last change that the release ships, so that one review covers both ([D49](DESIGN.md#d49)). It is a change of its own only if that change has already landed.
   - Bump the version in `pyproject.toml`, `uv.lock` and the upgrade step of `tasks/TODO.md`, and update the example tags. Name the version in the release heading of `DESIGN.md`, and rename `## Unreleased` in [CHANGELOG.md](CHANGELOG.md) to it.
   - Check that the section's update steps name every change that a project makes to its own files. Run `scripts/release_check.py vMAJOR.MINOR.PATCH prep` locally to check those committed files before the review.
2. Run the gates and complete the [review procedure](.agents/skills/adversarial-review/SKILL.md#procedure). Append the verdict and evidence in a single commit on the reviewed tip.
3. With the user's approval, push the release branch and open a draft pull request to `main` with `gh pr create --draft --repo github.com/liboyin/agent-workflow-common --base main --head release/vMAJOR.MINOR.PATCH`. `--repo` keeps `gh` from choosing another repository, such as one that `GH_REPO` names. The pull request runs CI. Run `scripts/release_check.py vMAJOR.MINOR.PATCH ci` until its checks pass. It checks that the pull request is still a draft, and finds the run of the evidence commit in that pull request. That run must have merged an ancestor of the evidence commit, and [all CI checks](.agents/README.md#check-github-ci) of the run must pass.
   - If every unsuccessful job never started, such as when GitHub had no machine for it, the check reports `WAIT` and prints the command that reruns those jobs. Rerun them on the same commit, because a new commit would need new gates and a new review.
   - If CI fails for another reason, fix the cause in a new commit above the evidence commit. Prepare with `--previous`, obtain a follow-up verdict, append its evidence in a new evidence commit and push again. The pull request runs CI again, and the new evidence commit replaces the old one in every later step.
4. Move the main checkout off `main`, such as onto the release branch. Run `scripts/release_check.py vMAJOR.MINOR.PATCH land`. Then run `worktree_gates.py land` with the finished reviewer worktree, the evidence commit and the completion records. The tool fast-forwards local `main`. With the user's approval, push `main`. GitHub then marks the pull request as merged.
   - One question MAY cover this push and steps 5 and 6, under the [approval rule](AGENTS.md#this-repository). If a check between them fails, stop and fix the cause. Ask again if an action, its target or the tag's message changes.
   - Never merge the pull request on GitHub, and keep it a draft, which GitHub cannot merge. Each of GitHub's merge methods creates a new commit, so `main` and the tag would no longer point to the reviewed evidence commit.
5. With the user's approval, create the annotated tag with `git tag -a vMAJOR.MINOR.PATCH <evidence-sha>` and a message that summarizes the release and points to its section in CHANGELOG.md. Run `scripts/release_check.py vMAJOR.MINOR.PATCH tag`, which checks that remote `main` and the tag point to the evidence commit.
6. With the user's approval, push the tag. Run `scripts/release_check.py vMAJOR.MINOR.PATCH published`. The [tag rules](AGENTS.md#this-repository) apply after publication.

## Development

The project uses [uv](https://docs.astral.sh/uv/). `uv sync --locked` creates the venv on Python 3.9, which `.python-version` pins. Run the gate before a commit:

```sh
scripts/run-gates.sh
```

- It runs fast checks first: ruff on the newest Python, `check_docs.py` on 3.9, and mypy on 3.9 and 3.11+, followed by `pytest -n auto` on Python 3.9 and the newest stable Python. CI runs pytest on every minor version between them on Linux, and on the two ends on macOS. On a push to `main`, CI skips its jobs if a pull request run already passed the same commit ([D50](DESIGN.md#d50)).
- pytest requires 90% statement coverage and branch coverage of `.agents/tools/` and the review tools ([D28](DESIGN.md#d28)). Below Python 3.11, coverage leaves out `mutate.py` and `check_coverage.py`, whose tests skip there.
- Tests run in random order. Reproduce an ordering failure with the printed `--randomly-seed=<seed>`.
- The gate works on the host and in a dev container. It sets its own venvs, `.venv` and `.venv-newest`, whatever `UV_PROJECT_ENVIRONMENT` says. In a linked worktree, such as `worktree_gates.py prepare`'s temporary gate checkout, it caches both venvs by `uv.lock`'s SHA-256 under `XDG_CACHE_HOME` when writable, and falls back to `.venv` and `.venv-newest` otherwise. Where uv may not download Python, as with `UV_PYTHON_DOWNLOADS=never`, install Python 3.9 and the newest Python first, or allow the download for the run.
- Each test owns its Git repositories under a temporary directory. No test reaches the network or the real Codex CLI.
- `agent-workflow.json` sets `package` to `review_repo`, this repository's shared test fixture, because the standalone scripts here are not an installable package.

**Mutation runs.** `mutate.py` ignores dependencies in the active virtual environment, so run it directly from `.venv-newest`:

```sh
.venv-newest/bin/python .agents/skills/adversarial-review/references/mutate.py MUTANTS.py --repo . --evidence /tmp/evidence.md
```

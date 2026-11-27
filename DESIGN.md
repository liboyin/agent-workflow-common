# Design

This file owns the release model of the shared workflow, the layout that a project installs, and the user's accepted decisions. [README.md](README.md) owns the procedures.

## 1. Release model

<a id="d1"></a>**D1: pin and copy.** A project commits a copy of the shared files at a tagged release.

- `agent-workflow.json` records the release in the `version` field of its `sync` object.
- `.agents/tools/sync.py` installs a release into a project. Its `--check` mode is a gate that fails when a committed copy no longer matches its release.
- There are no symlinks, submodules or package installs. Each project stays self-contained.
- The model follows the way the projects pin `docker-build-common` by its tag.

<a id="d2"></a>**D2: the manifest.** The `sync` object holds the version, each synced path with the SHA-256 and the mode of its content, and a digest of both.

- `--check` reads only the committed manifest. It runs offline and needs no checkout of this repository.
- The digest makes a version that was edited by hand, or a manifest that a merge mixed, fail the check.
- A synced file is read from Git objects, so its bytes and its mode are exactly the release's.

<a id="d3"></a>**D3: what a sync may change.** A sync writes only the paths that the release or the previous manifest names.

- It removes a file that the previous release synced and the new release dropped.
- It refuses a project whose working tree has changes in those paths.
- It replaces a tracked, unchanged file at a path that the release newly manages. The first sync of a project replaces its old copies this way.
- It refuses an untracked file at such a path, because Git holds no copy of it.
- It replaces or removes only a file that Git can restore exactly. A change that `git status` hides, such as under `--assume-unchanged`, stops it.
- It refuses a file that the attributes of the commit, or this clone's own attributes and settings, would convert. It also refuses any `filter` attribute.
- Another clone's own settings, such as `core.autocrlf`, can still convert a synced file there. `--check` then reports it in that clone.

## 2. Layout

<a id="d4"></a>**D4: the synced files keep the paths that the projects already use.** This repository holds each synced file at its project path, and [release.json](release.json) lists them.

| Path in a project | Content |
|---|---|
| `.agents/skills/adversarial-review/` | The review skill, its references, `mutate.py` and `worktree_gates.py` |
| `.agents/skills/grouped-task-execution/SKILL.md` | The grouped task skill |
| `.agents/tools/` | `check_docs.py`, `snapshot.py`, `dispatch.py` and `sync.py` |
| `.agents/README.md` | The reference for the shared tools, the scripts and `agent-workflow.json` |
| `WORKFLOW.md` | The shared workflow rules |
| `STYLE.md` | The writing rules and the glossary |
| `tasks/README.md` | The task rules |
| `check-coverage.sh`, `update-dependencies.sh` | The coverage gate and the dependency update |

<a id="d5"></a>**D5: local deviations live only in files that a sync never touches.**

- AGENTS.md holds the project's own sections, and links to `WORKFLOW.md`, which every agent MUST read.
- `.agents/review-profile.md` holds the project's review focus areas and its scratch-copy safety rules. The review skill tells the reviewer to read it.
- `tests/README.md`, DESIGN.md, the tasks and the project's own objects in `agent-workflow.json` stay local.
- A synced file links only to files that every project has: AGENTS.md, DESIGN.md, `tests/README.md` and the review profile. It links to no anchor in a local file.

<a id="d6"></a>**D6: this repository uses what it publishes.** It holds the synced files at their project paths, follows the shared rules, and adds its own sections in AGENTS.md. Their tests live here, and the projects no longer copy them.

## 3. Configuration

<a id="d7"></a>**D7: the package name comes from `agent-workflow.json`.** `mutate.py` and `worktree_gates.py` read its top-level `package` key. `check-coverage.sh` derives the package from the `pyproject.toml` project name, with dashes replaced by underscores, so that it stays byte-identical in every project.

<a id="d8"></a>**D8: the reviewer's model and effort come only from `agent-workflow.json`.** `dispatch.py` requires `dispatch.model` and `dispatch.effort`, and no skill names a model.

## 4. Python versions

<a id="d9"></a>**D9: each file states its minimum Python.**

- The tools, `sync.py` and `worktree_gates.py` run on Python 3.9 and use only the standard library. Python 3.9 is supported only because macOS 27 Golden Gate provides it. Revisit the minimum after the next macOS release.
- `check-coverage.sh` and `mutate.py` run on the project's Python. Their minimum is 3.11, because the script uses `python3 -P` and the projects range from 3.11 to 3.14.
- CI runs the tests on every minor version from 3.9 to the newest stable release.

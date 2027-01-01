# Design

This file owns the release model of the shared workflow, the layout that a project installs, and the user's accepted decisions. [README.md](README.md) owns the procedures.

## Active architecture and contracts

This summary gives the current state of the accepted decisions below. Sections 1 to 25 hold the full chronological decision log, including superseded details and rationale.

- **Release model and sync ([D1](#d1), [D2](#d2), [D27](#d27), [D40](#d40), [D43](#d43)):** Projects commit copies of the files in [release.json](release.json) at an annotated tag `vMAJOR.MINOR.PATCH`. `.agents/tools/sync.py` installs from Git objects, protects ordinary working trees, lists remaining references to dropped files, and prints `CHANGELOG.md` sections since the previous version. `sync.py --check` validates the offline manifest and runs `.agents/tools/conformance.py` on the project's own files.
- **Layout and progressive disclosure ([D4](#d4), [D5](#d5), [D36](#d36), [D44](#d44), [D48](#d48), [D56](#d56)):** Synced files live at their project paths, scripts live under `scripts/`, and language guides live under `.agents/languages/` (`python`, `swift`, `typescript`). Local rules live only in unsynced files (`AGENTS.md`, `DESIGN.md`, `tests/README.md`, `.agents/review-profile.md`, `tasks/`, `scripts/run-gates.sh`, and project keys in `agent-workflow.json`). Activity-specific synced docs live in `.agents/conformance.md` and `.agents/dev-containers.md`.
- **Configuration and platforms ([D7](#d7), [D8](#d8), [D13](#d13), [D25](#d25), [D48](#d48), [D49](#d49)):** `agent-workflow.json` holds `languages` (default `["python"]`), `package`, `dispatch.model`, `dispatch.effort`, and tool objects. For Python, `package` matches the `pyproject.toml` root package name with hyphens replaced by underscores. Unknown top-level keys fail `sync.py --check`. Tools target Linux and macOS on POSIX filesystems preserving execute bits.
- **Python versions and gates ([D9](#d9), [D24](#d24), [D26](#d26), [D31](#d31), [D35](#d35), [D36](#d36), [D38](#d38), [D49](#d49)):** Host tools run on Python 3.9 with only the standard library. Project-Python tools (`check_coverage.py`, `mutate.py`) require Python 3.11+. Every project owns one gate command, `scripts/run-gates.sh`, starting with `sync.py --check`. Default coverage is 90% per file and total for statement and branch metrics (`common.coverage_shortfalls`). This repository's CI tests Python 3.9 to 3.15 on Linux and 3.9 plus 3.15 on macOS, skipping push runs already passed by a pull request run ([D50](#d50)).
- **Review, mutation evidence, and landing ([D11](#d11), [D12](#d12), [D16](#d16), [D17](#d17), [D18](#d18), [D19](#d19), [D20](#d20), [D22](#d22), [D28](#d28), [D32](#d32), [D33](#d33), [D41](#d41), [D42](#d42), [D47](#d47), [D51](#d51), [D52](#d52), [D53](#d53), [D57](#d57), [D58](#d58)):** Formal reviews assess committed candidates (`base..tip`) with Codex. The harness of the current conversation decides how the reviewer starts. Under Codex this uses a subagent, and under Claude Code or Antigravity `dispatch.py` runs the Codex CLI with optional `--model` and `--effort`. The reviewer also proposes a better design where it sees one, and the main agent decides on it within the limits of D58. Project reviews are read-only and run by the main agent. `worktree_gates.py` gates the tip in a temporary worktree (`CHECK_DOCS_BASE`), creates a clean reviewer worktree, tracks `start` and `finish`, checks sole-parent append-only evidence commits with `check_docs.py`, and fast-forwards `main`. `mutate.py` runs isolated scratch tests and parallel mutants with provenance checks, crash warnings, uncommitted-edit warnings, and `STALE` reporting.
- **Releases, governance, and dev containers ([D35](#d35), [D37](#d37), [D39](#d39), [D43](#d43), [D46](#d46), [D50](#d50), [D52](#d52), [D54](#d54), [D55](#d55), [D56](#d56)):** Releases bundle prep into the final candidate and check draft-PR CI via `scripts/release_check.py`. Releases then land locally and push an annotated tag. Rule-changing governance diffs require user review before commit. New tasks include self-contained context for a fresh agent. Dev containers include `gh` with `GH_CONFIG_DIR` persistence by default, and install the three agent CLIs via `scripts/install-agent-clis.sh` only at the user's request.

## 1. Release model

<a id="d1"></a>**D1: pin and copy.** A project commits a copy of the shared files at a tagged release.

- `agent-workflow.json` records the release in the `version` field of its `sync` object.
- `.agents/tools/sync.py` installs a release into a project. Its `--check` mode is a gate that fails when a committed copy no longer matches its release.
- There are no symlinks, submodules or package installs. Each project stays self-contained.
- The model follows the way the projects pin `docker-build-common` by its tag.

<a id="d2"></a>**D2: the manifest.** The `sync` object holds the version, each synced path with the SHA-256 and the mode of its content, and a digest of both.

- `--check` compares the working files with the manifest in the working tree's `agent-workflow.json`. It runs offline and needs no checkout of this repository. It does not ask Git whether either is committed.
- The digest makes a version that was edited by hand, or a manifest that a merge mixed, fail the check.
- A synced file is read from Git objects, so its bytes and its mode are exactly the release's.

<a id="d3"></a>**D3: what a sync may change.** A sync writes only the paths that the release or the previous manifest names. It assumes an ordinary checkout, as [D17](#d17) and [D27](#d27) describe.

- It removes a file that the previous release synced and the new release dropped.
- It refuses a project whose working tree has changes in those paths, as `git status` reports them.
- It replaces a tracked, unchanged file at a path that the release newly manages. The first sync of a project replaces its old copies this way.
- It refuses an untracked or ignored file at such a path, because Git holds no copy of it.
- It replaces an edit that Git hides from `git status`, such as one under `--assume-unchanged` or `--skip-worktree`. Git then holds no copy of that edit.
- A clone's own settings, such as `core.autocrlf`, can convert a synced file there. `--check` then reports it in that clone.

## 2. Layout

<a id="d4"></a>**D4: the synced files keep the paths that the projects already use.** This repository holds each synced file at its project path. [release.json](release.json) lists them and [.agents/README.md](.agents/README.md#synced-files) groups them by role.

<a id="d5"></a>**D5: local deviations live only in files that a sync never touches.**

- AGENTS.md holds the project's own sections, and links to `WORKFLOW.md`, which every agent MUST read.
- `.agents/review-profile.md` holds the project's review focus areas and its scratch-copy safety rules. The review skill tells the reviewer to read it.
- `tests/README.md`, DESIGN.md, the tasks and the project's own objects in `agent-workflow.json` stay local.
- A synced file links only to files that every project has: AGENTS.md, DESIGN.md, `tests/README.md` and the review profile. It links to no anchor in a local file.
- This repository's unpublished [templates/](templates/) holds a minimal version of each local file, and a test builds a project from it ([T5](tasks/closed/T5.md)).

<a id="d6"></a>**D6: this repository uses what it publishes.** It holds the synced files at their project paths, follows the shared rules, and adds its own sections in AGENTS.md. Their tests live here, and the projects no longer copy them.

## 3. Configuration

<a id="d7"></a>**D7: the package name comes from `agent-workflow.json`.** `mutate.py` reads its top-level `package` key. `check-coverage.sh` (replaced by `.agents/tools/check_coverage.py` in [D26](#d26)) derives the package from the `pyproject.toml` project name with dashes replaced by underscores and refuses a `package` key that differs ([D13](#d13)).

<a id="d8"></a>**D8: the reviewer's model and effort come only from `agent-workflow.json`.** `dispatch.py` requires `dispatch.model` and `dispatch.effort`, and no skill names a model.

## 4. Python versions

<a id="d9"></a>**D9: each file states its minimum Python.**

- The tools, `sync.py` and `worktree_gates.py` run on Python 3.9 and use only the standard library. Python 3.9 stays supported because Xcode provides it on macOS. A Swift project on macOS 27 has a Python testing framework that may require this repository ([D24](#d24)).
- `.agents/tools/check_coverage.py` (which replaced `check-coverage.sh` in [D26](#d26)) and `mutate.py` run on the project's Python. Their minimum is 3.11, because `check_coverage.py` uses `tomllib` and the projects range from 3.11 to 3.15.
- CI runs the tests on every minor version from 3.9 to the newest stable release.

## 5. Decisions for v2.0.0

<a id="5-decisions-for-the-next-release"></a>The user accepted D10 to D20 on 27 November 2026 after the [v1.0.0 review](project-reviews.md#findings-and-acceptance-checks), and D21 to D24 on 28 November 2026 after the [pre-v2.0.0 review](project-reviews.md#project-review-before-v200).

<a id="d10"></a>**D10: each project owns one gate command, `run-gates.sh`.** CI, the main agent and the review procedure run `./run-gates.sh` and nothing else. AGENTS.md says what it runs.

- The script is local, and a sync never touches it, so each project chooses its own gates.
- In a project that installs a release, the script MUST run `.agents/tools/sync.py --check`.
- This repository's CI keeps its own jobs, because it also tests the Python versions between 3.9 and the newest. Its `run-gates.sh` runs the two ends locally.
- For the original projects, the default runs `.agents/tools/check_coverage.py` ([D26](#d26), replacing `./check-coverage.sh`), `mypy <package>`, `ruff check .`, `.agents/tools/check_docs.py` ([D23](#d23)) and `sync.py --check`.
- This replaced the list of four gates that WORKFLOW.md, the tool reference and `worktree_gates.py` repeated. [T3](tasks/closed/T3.md) implemented it.

<a id="d11"></a>**D11: the reviewer assesses committed candidates only.** The main agent commits the candidate on a work branch, and the review assesses the range from a base commit to a tip commit.

- A commit identifies the content exactly, gives a base-to-tip diff, and is available on another machine once it is pushed.
- Review fixes are new commits on the branch. The main agent squashed them before the merge, until [D18](#d18) kept every reviewed commit.
- The freeze of uncommitted work is removed, with the parallel-candidates procedure. Parallel work happens on another branch or in another Git worktree.
- A simplified `worktree_gates.py` stays. It runs `./run-gates.sh` in a fresh worktree at the tip. After the gates and identity check pass, it creates a separate reviewer worktree at the same commit. It disables hooks and checks the tip's containment before the gates. Logic, documentation and workflows that only the freeze needed went.
- The user first chose to remove `worktree_gates.py`. The review of T4's plan showed that a commit still needs those tested safeguards, so the user chose to keep the simplified tool.
- Branches and squashes are now open and encouraged, so the freeze no longer pays for its complexity. [T4](tasks/closed/T4.md) implemented it.

<a id="d12"></a>**D12: the user chooses the main harness, and every formal review uses Codex.** The installed WORKFLOW.md states both rules and links to the review skill for the dispatch procedure. [D57](#d57) replaces the first rule.

- A main agent under Codex starts the reviewer as a Codex subagent, and needs nothing more.
- A main agent under any other harness uses `dispatch.py`. That path needs the Codex CLI with a login, and the project accepts that the CLI runs without its sandbox wherever the main agent runs, on the host or in a dev container.
- The installation guide states this before the first review, and the project records that decision in AGENTS.md. [T5](tasks/closed/T5.md) implemented it.

<a id="d13"></a>**D13: the supported layout is one package at the repository root.** Its import name is the `pyproject.toml` project name with dashes replaced by underscores, and the `package` key of `agent-workflow.json` names the same package.

- All four original projects use this layout. A `src/` layout and an import name that differs from the project name are not supported.
- The installation guide states these prerequisites together, and `.agents/tools/check_coverage.py` ([D26](#d26), replacing `check-coverage.sh`) refuses a `package` key that differs. [T5](tasks/closed/T5.md) implemented it.

<a id="d14"></a>**D14: `update-dependencies.sh` inherits the project's uv index settings.** The script selects no index. uv's own configuration, such as `UV_DEFAULT_INDEX`, `uv.toml` and `[tool.uv]`, decides where the lock resolves.

- The project owns that choice. A lock resolved through a mirror records the mirror's URLs, and the documentation says so.
- [T6](tasks/closed/T6.md) corrected the documentation, which promised a direct connection to PyPI.

<a id="d15"></a>**D15: the implementation choices of T3 to T5.** The user settled them on 27 November 2026. Each task's decision points hold the options and the trade-offs.

- [T3](tasks/closed/T3.md#decision-points): this repository's CI keeps its own jobs.
- [T4](tasks/closed/T4.md#decision-points): the tip is the source checkout's `HEAD`, and the base defaults to its merge base with `main`. The candidate includes task closure with the verdict pending. A tool checks that the tree for `main` equals the reviewed tip, except for verdicts and evidence appended to the named completion records. A fix is a new commit. The next release is `v2.0.0`.
- T4: the landing operation fast-forwards the destination branch to the exact checked commit. If the branch diverges, integrate its new tip into the candidate, rerun the gates and obtain a full assessment against the new base before landing.
- T4: the preparation refuses uncommitted changes in the source checkout, except in the paths that `worktree_gates.local_only` declares. A project moves local-only content into ignored files where it can.
- [T5](tasks/closed/T5.md#decision-points): README holds the first adoption, and `.agents/README.md` the update steps. Unsynced templates come with a test. `dispatch.py` gains a prompt-only mode, and AGENTS.md records the host-access decision. `check-coverage.sh` checks the `package` key, and the switch-over notes keep each project's specifics.

<a id="d16"></a>**D16: agentic operations are sequential.** The user decided it on 27 November 2026. [WORKFLOW.md](WORKFLOW.md#scope-and-decisions) states the obligation, and this decision holds the reason why the tools rely on it.

- Only one agent changes the repository at a time, so a race inside one tool command is not a risk that the tools carry. Parallel reviewers only read.
- The shared tools therefore guard against mistakes and against the states that Git leaves, not against a concurrent change during one of their commands.
- The tools add no locks, compare-and-swap updates or rollbacks for concurrent changes. [D17](#d17) limits which mistakes they guard against.
- [T4](tasks/closed/T4.md)'s review proposed such guards in its later rounds. They went with this decision, which supersedes the user's earlier choice of a rollback after a racing checkout.

<a id="d17"></a>**D17: the tools guard against results that Git cannot restore.** The user decided it on 27 November 2026, after T4's review, and [D20](#d20) refines it.

- A tool refuses a mistake whose result a restore from Git or a rerun cannot repair. Examples are unreviewed content on `main`, gate results for another tree and the loss of an ignored file.
- A visible failure that an operator can safely retry needs no guard of its own. An example is an invalid configuration: the command stops with Git's error or the tool's, and a rerun after the fix succeeds. A leftover worktree is another.
- A command that succeeds on a wrong input needs a guard if the result could certify the wrong work, land unreviewed changes or destroy unique data.
- For example, Git returns an empty diff, with status 0, for a follow-up from the new tip to itself. It also fast-forwards `main` over an unreviewed change below a stacked candidate's base. [T9](tasks/closed/T9.md) and [T8](tasks/closed/T8.md) refuse these.
- The tools assume an ordinary repository and filesystem. They do not guard against replacement refs, grafts, sparse checkout, `core.symlinks` off, special files, nested repositories or a symlinked directory.
- Nor do they guard against a path name that ends in a space or holds a carriage return, or a symlink chain that leaves the tree and returns. An edit that Git's filters hide from `git status` is out of scope too.
- [T4](tasks/closed/T4.md)'s review rounds added such guards, and the simplification after its review removed them.

<a id="d18"></a>**D18: keep the final reviewed tip in the destination history.** This supersedes the post-review squash in D11 and the landing procedure in D15. The completion record can cite the commit the reviewer assessed.

- The main agent may squash before review. Review fixes are new commits. If the agent later rewrites the candidate, the rewritten tip needs a review.
- One evidence commit has the final reviewed tip as its sole parent. Its only changes are appends to the named completion records.
- The destination must be at the prepared base. An already landed evidence commit permits an idempotent retry. One fast-forward brings the reviewed tip and its evidence to the destination together. [T8](tasks/closed/T8.md) implemented the landing.

<a id="d19"></a>**D19: use the prepared candidate to identify each review.** A follow-up compares the tip of the previous assessment with the new tip. A changed base needs a full assessment because a tip-to-tip diff can hide a discarded destination change. A finished reviewer worktree cannot start another assessment. [T9](tasks/closed/T9.md) covers follow-ups.

- Keep the separate gate and reviewer worktrees of D11. Ignored gate output can affect what a reviewer sees in a reused checkout.
- Verify the same reviewer root, base and tip before dispatch and before accepting the verdict. A clean starting state under D17 makes before-and-after snapshot files redundant.
- [T10](tasks/closed/T10.md) retired snapshots from this procedure, and [D21](#d21) removes `snapshot.py` before `v2.0.0`.

<a id="d20"></a>**D20: distinguish a safe failure from a false success.** This refines D17. A visible failure that an operator can safely retry needs little extra handling. Git can also succeed on the wrong range or checkout.

- The review tools must detect a wrong input when accepting it could certify the wrong work, land unreviewed changes or destroy unique data.
- [T11](tasks/closed/T11.md) aligned the guidance with this distinction. WORKFLOW owns the single-writer obligation, and D16 owns its rationale.

<a id="d21"></a>**D21: remove `snapshot.py` before `v2.0.0`.** No workflow step uses snapshots after D19, and no consumer has migrated to `v2.0.0`.

- Removing `.agents/tools/snapshot.py` now avoids carrying an unused tool until `v3.0.0`.
- [T13](tasks/closed/T13.md) deleted the script, its tests, its `release.json` entry and its active references.

<a id="d22"></a>**D22: harden `mutate.py` and `dispatch.py` for default `uv` projects and committed candidates.** The user decided this on 28 November 2026.

- `mutate.py` ignores files inside the active virtual environment (`sys.prefix != sys.base_prefix`) in its repository-escape check, so a default in-repo `.venv` works. Application modules must still load from the scratch copy, and non-venv modules from the original repository still fail provenance.
- `mutate.py` drops its obsolete `--untracked` option, which belonged to v1.0.0 uncommitted candidates.
- `pytest-randomly` is a mandatory prerequisite for projects using `mutate.py`.
- `dispatch.py` refuses a finished reviewer worktree during `--dry-run` too, and refuses conflicting mode flags. `worktree_gates.py finish` keeps `--root`, `--base` and `--tip` required to preserve D19. [T14](tasks/closed/T14.md) and [T16](tasks/closed/T16.md) implemented this.

<a id="d23"></a>**D23: run `check_docs.py` in `run-gates.sh` and CI, and add `--base`.** The user decided this on 28 November 2026.

- The mechanical prose style rules of `STYLE.md` stay.
- `check_docs.py --base COMMIT` diffs against `COMMIT` instead of `HEAD`, so projects using `changed_lines_only` can validate committed ranges.
- `run-gates.sh`, `templates/run-gates.sh` and `.github/workflows/CI.yaml` run `.agents/tools/check_docs.py`. [T15](tasks/closed/T15.md) implemented this.

<a id="d24"></a>**D24: keep Python 3.9 for host tools and defer `check-coverage.sh` and `package` consolidation.** The user decided this on 28 November 2026.

- Python 3.9 stays the host-tool minimum ([D9](#d9)), because a Swift project on macOS 27 still has a Python testing framework that may require this repository.
- Replacing `check-coverage.sh` with a Python tool waited past `v2.0.0` and was implemented for `v3.0.0` ([D26](#d26), [T17](tasks/closed/T17.md)).
- On 29 November 2026, the user kept host Python 3.9 and deferred reconsideration of D24 until deployment on the macOS project. [D49](#d49) ends that deferral ([T23](tasks/closed/T23.md)).

## 6. Decisions for v3.0.0

The user accepted D25 to D28 on 29 November 2026 after tagging `v2.0.0`.

<a id="d25"></a>**D25: POSIX-only support (Linux and macOS).** The shared tools, scripts and tests target Linux and macOS on POSIX filesystems that preserve execute bits, such as ext4, Btrfs, APFS or the OverlayFS of a Docker container. Windows and mounts without POSIX execute-bit support are out of scope ([T22](tasks/closed/T22.md)). On 30 November 2026, the user widened the list of three filesystems to this capability, after a project's dev container on OverlayFS looked unsupported.

<a id="d26"></a>**D26: shared tool module (`common.py`) and Python coverage gate (`check_coverage.py`).** This updates [D4](#d4), [D7](#d7), [D9](#d9), [D10](#d10), [D13](#d13) and [D24](#d24).

- `.agents/tools/common.py` (Python 3.9, standard library only) shares Git execution, JSON config loading, parent-symlink checks, checkout permissions and atomic writes across the workflow tools ([T19](tasks/closed/T19.md)).
- `.agents/tools/check_coverage.py` (Python 3.11+, using `tomllib` and `sys.executable -m pytest`) replaces `check-coverage.sh` ([T17](tasks/closed/T17.md)). It runs under `mypy`, `ruff` and coverage measurement like the other tools, and keeps the existing coverage-gate contract.
- Consumers updating to `v3.0.0` replace `./check-coverage.sh` with `.agents/tools/check_coverage.py` in their local `run-gates.sh`.

<a id="d27"></a>**D27: simplify `sync.py` under D17.** This updates [D3](#d3) to align `sync.py` with [D17](#d17) ([T20](tasks/closed/T20.md)).

- `sync.py` drops pre-D17 guards for exotic Git states: `--assume-unchanged`, `--skip-worktree`, sparse checkouts, `core.filemode=false`, `.gitattributes`, `core.autocrlf`, `core.attributesFile`, `filter` drivers and `GIT_OBJECT_DIRECTORY` routing.
- It keeps core guards for ordinary repositories: uncommitted, untracked and ignored files, symlinks, non-files, nested repositories and submodules. It also keeps manifest digest checks, atomic writes and fetch-repo hook isolation.

<a id="d28"></a>**D28: faster validation and mutation runs, and a 90% coverage threshold.**

- `run-gates.sh` and CI run `pytest -n auto` via `pytest-xdist`, and `pyproject.toml` lowers this repository's coverage gate from 100% to 90% ([T19](tasks/closed/T19.md)).
- `mutate.py` adds `--jobs` for parallel mutant execution in deterministic evidence order and passes `-x` to pytest on mutant and baseline runs ([T21](tasks/closed/T21.md)). It clones scratch copies with copy-on-write reflinks (`FICLONE`), falling back to `shutil.copy2` for strict inode isolation.

<a id="d29"></a>**D29: review ergonomics (`dispatch.py` no-rerun guidance and `worktree_gates.py land --remove`).**

- `dispatch.py` explicitly instructs the reviewer in both first-assessment and follow-up prompts not to rerun passing gates or hash-matched mutation evidence without a specific failure hypothesis ([T24](tasks/closed/T24.md)).
- `worktree_gates.py land --remove` checks the reviewer worktree for ignored files before moving the branch and removes the worktree once landing succeeds ([T24](tasks/closed/T24.md)).

<a id="d30"></a>**D30: governance anti-overengineering and workflow friction reductions.**

- `WORKFLOW.md` adds explicit guidance against guarding exotic environments outside documented assumptions, retryable visible failures and speculative layers, and `.agents/review-profile.md` drops the stale `filter` attribute note.
- `SKILL.md` and `tasks/README.md` move hash-matched `mutate.py --repo <reviewer-worktree>` runs after `prepare` so the digest matches the committed tip and reviewers reuse evidence without rerunning.
- `WORKFLOW.md` exempts mechanical path updates implied by user-approved changes from separate governance pauses. `AGENTS.md` and its template record one-time `dispatch.py` host-access approval instead of re-asking per change, and `tasks/README.md` lets cohesive ad-hoc batches share one completion record.
- `STYLE.md` and `check_docs.py` unify the sentence limit to 35 words for both prose and list items and fix the slash pattern so hyphenated file paths such as `templates/run-gates.sh` are not flagged as prose alternatives ([T25](tasks/closed/T25.md)).

## 7. Decisions for v4.0.0

<a id="d31"></a>**D31: a default coverage threshold of 90% for projects.** The user decided on 29 November 2026 to raise the default of `check_coverage.py` from 80% to 90%, the threshold of this repository ([D28](#d28)) ([T34](tasks/closed/T34.md)).

- A project gates at 90% statement and branch coverage, for each file and in total, unless it sets `COVERAGE_THRESHOLD`.
- `COVERAGE_THRESHOLD` stays for older projects whose existing coverage is lower. The user considered removing it, and kept it for them the same day.
- A project's own `--cov-fail-under` still floors the total, as youtube-collector's T14 found. A project that lowers the threshold lowers that setting too. `.agents/README.md` says so.
- This repository's own gate stays separate: `tests/check_repo_coverage.py` reads its threshold from `pyproject.toml`.

## 8. Decisions for v4.1.0

The user accepted D32 on 30 November 2026 after the [v4.0.0 review](project-reviews.md#project-review-of-v300-to-v400), and D33 when they asked for [T30](tasks/closed/T30.md) and [T31](tasks/closed/T31.md) on the same day.

<a id="d32"></a>**D32: release bundling, single-home group evidence, `run-gates.sh` tests and filesystem scope ([T37](tasks/closed/T37.md)).**

- **Release preparation stays in the reviewed candidate.** The final candidate before a tag includes the version bump (`pyproject.toml` and `uv.lock`), `tasks/TODO.md`, the `DESIGN.md` section heading and example tag updates, so `main` receives no unreviewed post-landing release commits.
- **Single-home shared evidence and no `Pending.` stubs.** Completion records omit the final review and evidence sections until landing instead of writing `Pending.` placeholders. For a task group landing together, one anchor record holds the shared review and compact mutation evidence, and each sibling record appends a short verdict and link.
- **Protect `run-gates.sh` isolation with stubbed-`uv` tests.** `tests/test_run_gates.py` checks `VIRTUAL_ENV` and `UV_PROJECT_ENVIRONMENT` isolation and fail-fast behavior without hard-coding Python versions or exact gate order.
- **Clarify POSIX filesystem scope for `core.filemode=false`.** All projects run on Linux and macOS on filesystems that preserve execute bits ([D25](#d25)). `worktree_gates.py` forces `core.filemode=true` so repo-level `core.filemode=false` cannot hide mode flips during review. `sync.py` stays under [D27](#d27), while `--check` inspects file modes directly.

<a id="d33"></a>**D33: no verdict reuse, traceable kills and one coverage calculation ([T30](tasks/closed/T30.md) and [T31](tasks/closed/T31.md)).**

- **A verdict covers only the tip that it assessed.** The cosmetic-follow-up shortcut of the evidence-reuse guide had no landing path under [D18](#d18), so it is removed. A cosmetic fix gets a follow-up review, which MAY reuse mutation evidence whose inputs did not change.
- **The boundary at the tip is the closed record.** The candidate closes each task before its review, so the dispatch names `tasks/closed/<ID>.md`.
- **`KILLED` is mechanical, and a durable record traces each accepted kill.** `mutate.py` says so in its description and its report. The completion record keeps each accepted kill's replacement, failing test and failure excerpt. The records from T2 to T35 lack these details, and their evidence files were temporary.
- **`common.py` owns the coverage arithmetic.** `coverage_shortfalls` applies the threshold to each file and the total, on Python 3.9. `check_coverage.py` keeps its package discovery and `COVERAGE_THRESHOLD`, and `tests/check_repo_coverage.py` keeps the threshold of `pyproject.toml` ([D28](#d28)).

## 9. Decisions for v5.0.0

<a id="d34"></a>**D34: release branch CI and tagged project installs.** The user approved this on 1 December 2026 ([T40](tasks/closed/T40.md)). [D37](#d37) replaces the push trigger with a pull request.

- A push to a release branch runs CI on the evidence commit before `main` moves. The [release procedure](README.md#make-a-release) uses that result to land directly from the release branch.
- A published tag gives projects a stable source revision under [D1](#d1). The [shared workflow release policy](WORKFLOW.md#shared-workflow-releases) distinguishes normal project installs from release candidate tests.

<a id="d35"></a>**D35: a checked release, indexed deferrals and the candidate base in the gates.** The user accepted proposals 1 and 3 of the [review after v4.1.0](project-reviews.md#project-review-after-v410) and asked for T28 on 1 December 2026. On 3 December 2026, the user withdrew proposal 2, a project review mandated before each release, as too rigid ([T28](tasks/closed/T28.md) and [T41](tasks/closed/T41.md)).

- **A script checks each step of a release.** `scripts/release_check.py` is local to this repository and only reads. It checks the release branch, the version, the CI run of the evidence commit in the remote's GitHub repository, `main` and the annotated tag, at the stage that the [release procedure](README.md#make-a-release) names. It needs the network and `gh`, so the gates test it with a stub and a local remote.
- **TODO indexes the deferred findings.** A finding that a record defers, and that no open task holds, gets one line with its revisit trigger. A change checks the index for triggers that it fires.
- **`prepare` passes the candidate's base to `check_docs.py`.** It sets `CHECK_DOCS_BASE`, which is the default of `--base`. A project's `run-gates.sh` needs no change. A project with `changed_lines_only` sets the variable in CI for the same range. An environment variable keeps the local script of each project unchanged, which an option in `templates/run-gates.sh` would not.

<a id="d36"></a>**D36: projects keep their scripts in `scripts/`.** The user decided this on 3 December 2026 ([T42](tasks/closed/T42.md)). It supersedes the root path of the gate command in [D10](#d10) and the root path of `update-dependencies.sh`.

- The gate command is `scripts/run-gates.sh`. `worktree_gates.py prepare` runs it, and it refuses a tip without it. When the tip still has `run-gates.sh` at the root, the error says where it moved.
- The release publishes `scripts/update-dependencies.sh`. `sync.py` installs it and removes the old root copy, as it does for any path that a release drops.
- Each script changes into the parent of its own directory, with `CDPATH` cleared, so it runs from any working directory.
- A project MAY add its own scripts to `scripts/`. This repository keeps `scripts/release_check.py` there.
- The move breaks every project that updates, so the next release is a major version. To update, a project runs `git mv run-gates.sh scripts/`, changes its `cd` line to the parent directory, and points its CI and AGENTS.md at the new path.

<a id="d37"></a>**D37: a release runs CI through a pull request, and agents report unexplained departures from common practice.** The user decided both on 3 December 2026 ([T41](tasks/closed/T41.md#pull-request-releases)).

- The release branch opens a pull request to `main`, and its pull request run of CI decides the `ci` stage of `scripts/release_check.py`. CI no longer runs on a push to `release/*`. A pull request shows the release, its checks and its discussion in one place, which is common practice on GitHub.
- The landing stays local. `worktree_gates.py land` fast-forwards `main` to the reviewed evidence commit, and GitHub marks the pull request as merged when `main` is pushed. GitHub's merge methods each create a new commit, which the tag could not point to as the reviewed commit. The pull request stays a draft, which GitHub cannot merge, and the `ci` stage fails a pull request that is ready to merge. No repository setting blocks every merge method while it allows the direct push of `main`, so the draft is the guard.
- [WORKFLOW.md](WORKFLOW.md#scope-and-decisions) asks every agent to tell the user when a procedure departs from common practice without a recorded reason. The user noticed such a departure here, a CI trigger on a special branch name where a pull request is the usual path.

## 10. Decisions for v5.1.0

<a id="d38"></a>**D38: post-v5.0.0 hardening, release-prep checks and faster gates and tools.** The user accepted proposals 1 to 4 and 6 of the [v5.0.0 review](project-reviews.md#project-review-at-v500) on 4 December 2026 ([T44](tasks/closed/T44.md)). Proposal 5 (a template bootstrap helper) is delayed until more projects adopt the workflow.

- **`scripts/run-gates.sh` runs fast static checks first and caches linked-worktree venvs by `uv.lock`.** `ruff`, `check_docs.py` and both `mypy` runs execute before the two pytest suites so quick errors stop early. In a linked worktree such as `worktree_gates.py prepare`'s temporary gate checkout, the script reuses lock-keyed venvs under `XDG_CACHE_HOME` when writable, falling back to `.venv` and `.venv-newest`.
- **`check_docs.py` memoizes file reads and anchor sets per run and uses `common.load_json_object`.** Repeated `#fragment` links read and parse each target file once, and broken symlinks or directories at `agent-workflow.json` stop with exit 2.
- **`mutate.py --workers` adds opt-in pytest-xdist parallelism for `--tests` runs.** Narrow mutant batches stay serial per mutant and parallelize across mutants via `--jobs`. `--workers` is refused without `--tests` so nested worker pools cannot spawn.
- **`scripts/release_check.py` gains an offline `prep` stage, and `sync.py --help` uses a generic tag placeholder.** `prep` verifies `pyproject.toml`, `uv.lock`, the `DESIGN.md` heading, `tasks/TODO.md` and the example tags in `README.md` and `.agents/README.md` locally before pushing. `sync.py --ref` help text uses `v1.2.3` instead of a release number that drifts.
- **Portable UTF-8 locale and `worktree_gates.py` guards.** `common.utf8_locale()` selects `en_US.UTF-8` on macOS (`darwin`) and `C.UTF-8` on Linux, paired with `PYTHONUTF8=1`. `worktree_gates.py prepare` refuses reviewer worktree paths inside or containing the source repository before running gates, and `_is_local` strips trailing slashes from `worktree_gates.local_only` entries.

<a id="d39"></a>**D39: expanded governance file list and per-file pre-commit summary.** The user decided on 4 December 2026 to include `DESIGN.md` and `.agents/README.md` among the [governance files](WORKFLOW.md#governance-files). Before committing a rule-changing governance edit, the agent finishes the rest of the independent work and drafts the edit in the working tree so checks run. It then presents each governance file's diff with a clear note summarizing what changed in each file.

## 11. Decisions for v5.2.0

<a id="d40"></a>**D40: a changelog holds the update steps, and the tools report what a sync leaves to the project.** The user asked for this on 4 December 2026, after a project's update from `v4.1.0` to `v5.1.0` ([T46](tasks/closed/T46.md) and [T47](tasks/closed/T47.md)).

- Update steps lived only in tag messages. A project that skipped a release had to find and read each tag, and a tag message cannot be corrected or reviewed after it is pushed.
- [CHANGELOG.md](CHANGELOG.md) holds the changes and the update steps of each release, in a reviewed commit. The tag message summarizes the release and points to its section.
- `sync.py` reads the file from the release that it installs and prints the sections after the previously installed version. The file is not published, because a project needs only the sections of its own update.
- Each change adds its lines under `## Unreleased` in the same commit, and its boundary states the entry. The task that creates a requirement knows it best, and the review then checks the entry against the diff. The release renames the section.
- `scripts/release_check.py prep` checks that the release has a section with update steps, and that no `## Unreleased` section is left. The update steps name each change to a project's own files, such as a section that a new rule needs.
- An install of an untagged commit, which tests a release candidate, also prints `## Unreleased`.
- After an install, `sync.py` lists the tracked files that still name a removed file. The project's first update to `v5.1.0` left a moved script in `.dockerignore`, where no check would find it.
- A relative `--source` path is resolved from the caller's directory, because Git fetches from the sync's own temporary repository.
- `worktree_gates.py land` refuses a branch that a worktree has checked out, before Git does, and names the remedy.

## 12. Decisions for v5.3.0

<a id="d41"></a>**D41: friction from a project's first grouped task under `v5.2.0`.** The user accepted four proposals on 4 December 2026, after youtube-collector's group of T40 to T42 ([T48](tasks/closed/T48.md) to [T51](tasks/closed/T51.md)).

- DESIGN.md stays a governance file ([D39](#d39)), because its decisions authorize product changes. Recording that an accepted decision is implemented, without changing what it requires, is not a rule-changing edit, so a closing needs no governance pause for it.
- `close_task.py` takes over the mechanical steps of a closing: the move, the index line and the links. The group fixed broken links by hand at each of its three closings.
- `check_docs.py` names the remedy when a style rule flags an old line that a change touched, instead of a new rule in a governance file. An error message is the earlier home that WORKFLOW.md's lesson order prefers.
- `mutate.py` reports a stale mutant and runs the rest. Each review fix in the group made one mutant stale, and the old refusal stopped the whole batch.

## 13. Decisions for v5.3.1

<a id="d42"></a>**D42: fixes after the release of `v5.3.0`.** The user asked for three fixes on 5 December 2026, after the release and youtube-collector's update ([T53](tasks/closed/T53.md) to [T55](tasks/closed/T55.md)).

- `check_docs.py` keeps one Markdown model for its checks and for `close_task.py`. Indented code and a fence inside a block quote are code in both. A tool that edits links must not edit code.
- `worktree_gates.py land` runs the evidence commit's `check_docs.py`, because the gates run before the evidence exists. The check uses the commit's own copy, as the gates use the tip's own script.
- A release branch starts from local `main`, which may hold reviewed work that landed but was not pushed. `release_check.py land` needs remote `main` below local `main`, so that the push of `main` fast-forwards.

## 14. Decisions for v5.4.0

<a id="d43"></a>**D43: friction from youtube-whisperer's switch-over to `v5.3.1`.** The user accepted these proposals on 5 December 2026, after the switch-over of youtube-whisperer from its own copies (its T6).

- What a project must change was recorded as a history of changes, in the changelog's update steps and in completion records. A project that installs after a long gap had to replay that history, and missed a step of `v5.0.0`.
- A conformance check of the project's end state replaces those steps where a tool can decide. A short cumulative checklist in `.agents/README.md` holds the steps that need judgment. `release_check.py prep` requires each new requirement on a project's own files to have one or the other.
- A lineage file records each test that a release renames or retires. A project's audit of its old tests then needs a hand probe only for an unmatched test.
- A tool repoints the links to a moved heading. A link text that is exactly the old file name changes with it, and the documentation check counts that as a change of the destination only.
- A synced file installed unchanged needs no second diff review in the project. A first install still needs the review of what it removes from the old copies.
- `scripts/run-gates.sh` is the one list of the gates. AGENTS.md named them too, and the two drifted apart.
- A completion record holds evidence, not instructions for future work.

<a id="d44"></a>**D44: progressive disclosure of documentation.** The user set this guideline on 5 December 2026, before `v5.4.0`.

- All documentation, governance files included, is structured so that an agent receives the information of one activity, such as testing or a release, when it works on that activity.
- The documents that every agent reads route to the rest, and do not fill an agent's context window with text that its current work does not need.
- WORKFLOW.md states the rule under Documentation, and the project review checks it as a lens of its own.

## 15. Decisions for v5.5.0

<a id="d45"></a>**D45: fixes from the first install over old copies of `v5.4.0`.** On 5 December 2026, handbrake-daemon's switch-over met seven frictions. The user asked to fix six of them, and approved this release ([T65](tasks/closed/T65.md)).

- A first install runs `sync.py` from a disposable checkout of the tag's full reference, in a subshell that stops at the first failure.
- The rule of retired paths also reads the dev container's files, where a creation hook calls scripts and may clone this repository.
- A switch-over may land before a release that fixes a gap in the release that its audit uncovers, if the user accepts the gap as a deferred finding. [T66](tasks/closed/T66.md) holds such a gap, which the user accepted without change on 7 December 2026.

## 16. Decisions for v5.5.1

<a id="d46"></a>**D46: no conformance rule opens an environment file.** On 5 December 2026, the review of handbrake-daemon's update to `v5.5.0` found that the rule of retired paths would open a `.devcontainer/.env`, which every project forbids reading. The user chose to skip environment files by name, over an allowlist of suffixes, and to release the fix as `v5.5.1` ([T68](tasks/closed/T68.md)).

- The rule skips `.env`, `.env.*` and `*.env` in each directory that it lists, before it opens any file. Where the names overlap the workflow suffixes, such as `.env.yml`, the skip takes precedence.

## 17. Decisions for v5.5.2

<a id="d47"></a>**D47: the main agent runs the project review.** On 5 December 2026, a project review of handbrake-daemon went to Codex, because the skill did not say who reviews, and the user stopped it. The user approved the clarification and this release.

- The project review is a read-only assessment, which WORKFLOW.md exempts from the formal review, so the rule that every formal review uses Codex does not apply to it.
- The main agent reviews in its own session, and MAY give a lens to a subagent of its own harness. It dispatches another harness, such as Codex, only if the user asks.

## 18. Decisions for v5.6.0

<a id="d48"></a>**D48: one release with a guide for each language.** On 24 December 2026, the user chose this for projects outside Python, and for a project in several languages ([T71](tasks/closed/T71.md)). ClipboardTTS (Swift), menu-ai (TypeScript) and meme-ai (a Python backend with a JavaScript frontend) are the cases in view.

- The `languages` list of `agent-workflow.json` names a project's languages. Without it, a project counts as Python, so an existing project needs no change.
- Each language has a guide under `.agents/languages/`, with its setup, gates, coverage and mutation testing. The rules that every agent reads name no language's tools ([D44](#d44)). Every release installs every guide, so [D1](#d1) and [D2](#d2) stay as they are.
- The user preferred guides to settings that each project writes for itself, so that they need not remember or update each project's settings.
- Three branches, one for each language, were rejected. 18 of the 21 files that `v5.5.2` publishes are shared, so most changes would need three ports, reviews and releases. A project in two languages would need two branches at once.
- The coverage threshold is 90% in every language, for each file and for the project. A project may override either. Each language uses the metrics that its tools report, and in a project with several languages each one passes on its own.
- `check-coverage.sh` stays a retired path, except in a project that lists `swift`, where it can be the active gate.
- [D13](#d13) stays. The user chose that meme-ai renames its project to `backend`, the name of its package, over a `package` key that may differ from the project name.
- Shared coverage and mutation tools for Swift and TypeScript are left to [T73](tasks/open/T73.md).

<a id="d49"></a>**D49: fixes and simplifications from the review after `v5.5.2`.** On 24 December 2026, the user accepted these after the [project review](project-reviews.md#project-review-after-v552) ([T74](tasks/closed/T74.md)).

- **CI tests macOS too.** It runs the oldest and the newest Python there. [D25](#d25) supports macOS, and two tests had failed on it unnoticed ([T72](tasks/closed/T72.md)).
- **The user may select a reviewer for one review.** `dispatch.py` takes `--model` and `--effort`, and [D8](#d8) keeps the default in the configuration. The user kept that default, after one review with another model.
- **A Swift project keeps its tests in `tests/`.** The user chose this over a move of the shared file to `TESTING.md`, which every Python project would have to follow. `check_docs.py` compares the case of each link, so that macOS and Linux report the same problems.
- **An unknown top-level key fails `sync.py --check`.** A misspelled `languages` left a project on the rules of Python without a word.
- **TODO holds no release history.** CHANGELOG.md owns it, and the copy went stale twice.
- **A release is prepared in the candidate of its last change,** as [D32](#d32) says. Seven releases had a separate preparation task, each with its own gates and review.
- **The package setting stays explicit.** [T23](tasks/closed/T23.md) waited for the macOS project, which sets no package since [D48](#d48). [T7](tasks/closed/T7.md), an upgrade in a clean clone, closes too, because youtube-collector has updated in place six times.

## 19. Decisions for v5.6.1

<a id="d50"></a>**D50: less friction at the end of a release.** On 24 December 2026, the user accepted these after the release of `v5.6.0` ([T75](tasks/closed/T75.md)).

- **A job that never started is no CI failure.** GitHub had no macOS machine for one job of `v5.6.0` in three attempts. `release_check.py` now waits for a rerun on the same commit, because a new commit would need new gates and a new review.
- **CI skips a commit that a pull request run already passed.** A release pushes that same commit to `main`. The run merged it into an earlier `main`, which the commit contains, so it tested the same files. GitHub has no setting for this, so a first job looks for the run. A commit pushed without a pull request runs every job.
- **One macOS job runs both Python versions** of [D49](#d49), so that a release waits for one macOS machine instead of four.
- **One question MAY cover several pushes and the tag** if it names each action, its target and the tag's message. The user still approves each of them before it happens.

## 20. Decisions for v5.7.0

<a id="d51"></a>**D51: a change that only sets a project's version skips the formal review.** On 24 December 2026, the user approved this after ClipboardTTS reviewed two such releases, and neither review had a finding ([T76](tasks/closed/T76.md)).

- The gates and the completion record stay. The review added a reviewer worktree, a dispatch and an evidence commit for one version string in two files.
- A tool of the project must compare the built version with the declared one, because the gates alone may not. Without such a tool, the change needs the review.
- A version change with any other edit needs the review. The releases of this repository therefore never use the exemption, because each one also changes the changelog and the example tags of a published file.

## 21. Decisions for v5.8.0

<a id="d52"></a>**D52: approval of a goal is not the review of a governance diff.** On 25 December 2026, the user asked for this clarification after an agent committed rule changes whose goals the user had approved, but whose diffs the user had not seen ([T81](tasks/closed/T81.md)).

- WORKFLOW.md states the rule. The grouped task skill and the review procedure each remind the agent before the commit, because a task can reach its commit through either one.
- The exceptions for mechanical updates, synced files and implemented decisions stay.

<a id="d53"></a>**D53: `mutate.py` warns where it cannot decide.** The user decided this on 25 December 2026 ([T79](tasks/closed/T79.md) and [T80](tasks/closed/T80.md)).

- **A probable crash of the mutated code keeps the verdict `KILLED` and gets a warning.** A `TypeError` can also be the behavior that a test protects, so neither its type nor the place where it starts can reject a kill. [D33](#d33) still requires the reading of each failure.
- **Uncommitted edits to tracked files get a warning, not a refusal.** A refusal, or a copy of `HEAD`, would stop a developer from probing an edit before its commit. The review procedure runs the tool on a clean reviewer worktree.

## 22. Decisions for v5.9.0

<a id="d54"></a>**D54: a shared script installs the agent CLIs, and each container's configuration keeps their state.** On 25 December 2026, the user accepted this after a review of the dev containers of eleven projects ([T83](tasks/closed/T83.md)).

- Four projects kept Claude Code and Codex on a volume, one of them also linked `~/.gemini` to it, and seven lost all state at each rebuild. The install steps were copies that had drifted.
- **The script belongs to this release,** because four projects already sync from it with a drift check. `docker-build-common` reaches only a project that builds an image with it. A custom dev container Feature would need its own publication, and care with the existing volumes.
- **The script installs and does not configure.** Named volumes and environment variables also hold for the editor's extensions, which can start before the creation hook ends.
- **Antigravity CLI gets a volume at `~/.gemini`,** not a link into another volume. If `~/.gemini` already existed as a directory, the hook with the link kept the state in the container without a message.
- **Each project has its own volumes.** The user signs in once for each project, and an agent in one project cannot read the sessions and the logins of another.
- **The installers run when the container is created,** not when the image is built. The CLIs update themselves, and a cached image layer would keep an old release. Codex also installs into `CODEX_HOME`, which the volume would hide.
- **The migration is a prompt,** because the projects differ in their users, base images, tests and records.

## 23. Decisions for v5.10.0

<a id="d55"></a>**D55: each dev container keeps its `gh` login on its own volume, and SSH access stays with the project.** On 26 December 2026, the user accepted this after a review of the same dev containers ([T85](tasks/closed/T85.md)). It extends [D54](#d54) to the GitHub CLI, `gh`.

- Four projects installed `gh` in their images. Two of them kept its login on a volume, and the other two lost it at each rebuild.
- **The container's configuration keeps the login,** through `GH_CONFIG_DIR`. `docker-build-common` installs `gh`, but it runs only during the build of an image, and a login must never enter an image. `scripts/install-agent-clis.sh` stays unchanged, because it configures nothing.
- **The user accepts the login as plain text on the volume.** The container has no keyring. An agent in the container can use the login, which is not limited to the project's repository. Mode 700 keeps out only other users.
- **Each project has its own login.** `gh` 2.108 made expiring credentials the default, and each refresh replaces them, so a shared or copied login can stop working.
- **A login that survives a rebuild also protects the other logins.** GitHub keeps ten tokens for each combination of user, application and scopes, and it revokes one when an eleventh is created.
- **Git uses SSH, and `gh` uses its token.** GitHub's API does not accept an SSH key, so the SSH access of a container does not replace the login.
- **SSH access is out of scope.** Each project chooses how its container gets a key. A forwarded SSH agent is preferred, and a mount of `~/.ssh` is the older way. The setup of the agent belongs to the host.
- **`setup-github-ssh.sh` stays in the projects for now.** Four projects hold copies that differ only in a comment. Reconsider a shared script when another project moves to agent forwarding.

<a id="d56"></a>**D56: progressive disclosure split, generic example tags, active design summary, self-contained tasks, and governance refinements.** On 30 December 2026, the user accepted these after the [project review after v5.9.0](project-reviews.md#project-review-after-v590) ([T89](tasks/closed/T89.md)).

- **Split `.agents/README.md` into `.agents/conformance.md` and `.agents/dev-containers.md`, and trim duplicated prose while preserving bullet lists.** `.agents/README.md` had grown to 33.3 KB across five distinct activities. Moving install and conformance rules to `.agents/conformance.md` and dev-container CLI and `gh` state to `.agents/dev-containers.md` follows [D44](#d44) and keeps lower-case kebab-case naming consistent with `.agents/review-profile.md` and `.agents/skills/*/references/*.md`. Tool sections in `.agents/README.md` route full flag details to `--help`, and `WORKFLOW.md` routes specialized landing and first-install mechanics to their owners without collapsing bullet lists into paragraphs.
- **Make `gh` and `GH_CONFIG_DIR` the default for dev containers, and make the three agent CLIs opt-in at the user's request.** This amends [D54](#d54) and [D55](#d55). Container images (such as through `docker-build-common`) continue to install `gh` by default, while `scripts/install-agent-clis.sh` and the three CLI harness volumes are added only when the user asks for them.
- **Name the three main harnesses and default models, add a governance-pruning review lens, and adopt the Oxford comma.** `WORKFLOW.md` and `adversarial-review/SKILL.md` name Claude Code (Claude), Codex (GPT), and Antigravity (Gemini). `project-review/SKILL.md` adds a governance-pruning lens to report rules that have become SOTA common knowledge without removing them automatically. `STYLE.md` adds the Oxford comma rule.
- **Use generic `v1.2.3` example tags in `README.md` and `.agents/README.md`.** Updating concrete release tags in synced `.agents/README.md` forced churn in consumer projects on every release even when the file's substance did not change. `scripts/release_check.py prep` drops the `readme tags` and `tools tags` checks (amending [D38](#d38)), and no separate release-preparation script is added because `release_check.py prep` already checks the remaining five edits offline.
- **Keep an active-architecture summary at the top of `DESIGN.md`.** Agents can read the current contracts without scanning 23 chronological sections of superseded history, while every `#d1` to `#d56` anchor remains intact.
- **Every new task assumes a different agent in a fresh session will execute it.** `tasks/README.md` requires self-contained context (paths, symbols or lines, evidence, constraints, expected outcome, and validation criteria) whenever a task is recorded.

## 24. Decisions for v5.10.1

<a id="d57"></a>**D57: the main harness is the harness of the current conversation.** On 30 December 2026, the user corrected the first rule of [D12](#d12) while installing `v5.10.0` ([T91](tasks/closed/T91.md)).

- D12 said that the user chooses the main harness, so the template of AGENTS.md asked each project to record a choice that nobody makes.
- A project can be developed in several harnesses. AGENTS.md therefore names no main harness, and says how the reviewer starts under Codex and under any other harness.
- The rest of D12 stays: every formal review uses Codex, and the user decides whether to accept the dispatch without a sandbox.

## 25. Decisions after v5.10.1

<a id="d58"></a>**D58: the reviewer proposes better designs, and the main agent decides on them.** On 31 December 2026, the user gave this direction after a review in meme-ai took seven assessments. On 1 January 2027, the user settled its limits ([T95](tasks/closed/T95.md)).

- **The main agent MAY make a design switch alone, within limits.** [WORKFLOW.md](WORKFLOW.md#design-switch) lists them. This narrows the rule that the user confirms every choice of architecture, and only during a review.
- **Every decision of the user limits the switch, not only those in DESIGN.** In meme-ai, the user's decision to keep the backup commands in README stood only in the boundary of a task.
- **The limits do not hide a better design from the user.** If a significantly better architecture needs only a minor change to the current design, or a relaxed requirement, the main agent raises the choice with its trade-off. In meme-ai, the user reversed the decision on the backup commands on the same day, once the restore block had become too complex.
- **A fresh reviewer assesses the new design.** The reviewer that proposed it would judge its own idea. The main agent makes at most one switch alone in a change, so that successive reviewers cannot replace the design again and again.
- **The reviewer considers the design in each assessment of the complete candidate, and in a follow-up only for a reason.** A late switch costs the most, and a repeated request invites manufactured proposals.
- **The second assessment in a row with a new Blocking finding in the same part makes the main agent reconsider the design.** Two reviews in meme-ai support this number. In one, a limit of three would have left four of the seven assessments to come. In the other, a new approach after the second assessment ended the review at the third. The main agent MAY keep the design, with a recorded reason.
- **The dispatch stays as it is.** It sends no summary of the architecture and no doubt of the main agent. After a declined proposal, the reviewer learns only that it was declined. `dispatch.py` needs no change, because its first prompt asks for the report of the skill.

<a id="d59"></a>**D59: remove the Honest verification section from `WORKFLOW.md`.** On 1 January 2027, the user accepted removing the Honest verification section from [WORKFLOW.md](WORKFLOW.md) after the [project review after v5.10.1](project-reviews.md#project-review-after-v5101) ([T99](tasks/closed/T99.md)).

- **Remove the Honest verification section.** Its verification basics are baseline engineering practice, and [STYLE.md](STYLE.md#glossary) keeps the definition of host checks.
- **Keep the docstring requirement.** Older projects do not have consistent docstrings yet, so the rule stays explicit.

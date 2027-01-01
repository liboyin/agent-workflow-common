# Project review before consumer migration

Reviewed on 27 November 2026 at tag `v1.0.0`, commit `bc1d3ab`.

Keep the tagged release model. Before migrating the first project, address two checks that can succeed against the wrong input. A reviewer can receive an empty diff for a committed candidate, and the coverage gate can pass without measuring the application.

## Findings and acceptance checks

The priorities below express the recommended repair order. The main agent validated every finding at `v1.0.0`, and each one has a task. The user decided the design questions on 27 November 2026, and [DESIGN](DESIGN.md#5-decisions-for-the-next-release) records them as D10 to D14. [tasks/TODO.md](tasks/TODO.md) holds the order.

### 1. High priority — A committed candidate can produce an empty review diff

The workflow permits review after a work-branch commit. The dispatch prompt describes the candidate as the working tree, takes its base from the current `HEAD`, and defaults the scope to changed tracked files. On a clean branch that comparison is empty. The reviewer lacks the starting revision for a change spanning several commits. [Workflow](WORKFLOW.md#validation-and-review) and [dispatch prompt](.agents/tools/dispatch.py).

Give both reviewer paths an explicit base and tip for committed work. Keep the base and selected paths for working-tree reviews. Check a clean branch with two candidate commits. The prompt should identify a range whose diff contains both changes. Also check a dirty candidate with a named untracked file.

**Disposition:** validated. [T4](tasks/closed/T4.md) fixes it. The user removed the review of uncommitted work ([D11](DESIGN.md#d11)), so the check of a dirty candidate no longer applies.

### 2. High priority — Coverage can pass without measuring the application

The gate verifies that the application imports from the expected directory. It then checks percentages for the files pytest includes in its report. A consumer can configure pytest to measure a different package and still pass. This matters during migration because consumers change their coverage settings. Coverage gate (`check-coverage.sh`) and [switch-over notes](tasks/closed/T1.md#switch-over-notes).

The probe used a temporary project named `example`. It contained an untouched function in `example`, one assignment in `other`, and a passing test that imported only `other`. With branch measurement enabled, pytest configured with `--cov=other`, and `COVERAGE_THRESHOLD=100`, the gate reported 100% statement coverage and exited 0.

Require the intended application sources in the measurement and preserve additional project-owned sources. Use the probe as a regression test. The gate should fail when the application goes untested and pass when the tests cover the required sources.

**Disposition:** validated by the same probe. [T2](tasks/closed/T2.md) fixed it.

### 3. Medium priority — Harness portability depends on Codex for review

The shared workflow promises harness independence. The review skill specifies a Codex subagent for Codex and the Codex CLI for every other harness. The CLI requires login and runs with sandbox and approval checks disabled. An adopter can discover this dependency at its first mandatory review. [Harness rules](WORKFLOW.md#scope-and-decisions), [reviewer selection](.agents/skills/adversarial-review/SKILL.md#reviewer-session), and [CLI arguments](.agents/tools/dispatch.py).

Decide whether every project needs a Codex reviewer. If so, document the prerequisite and host-access decision at installation. If projects may choose another reviewer, define the required inputs, independence and verdict. Check that a non-Codex adopter can identify its approved review path before starting work.

**Disposition:** Codex stays the reviewer of every project ([D12](DESIGN.md#d12)). [T5](tasks/closed/T5.md) documents the prerequisite and the host-access decision.

### 4. Medium priority — First installation leaves prerequisites undisclosed

In a temporary Git repository with an empty initial commit, installing the local tag succeeded. The offline integrity check passed. The generated configuration contained only the `sync` key. The installed documentation checker then reported 18 missing references, including the review profile, AGENTS.md and the task directories.

Projects own those files by design. The installation guide ends with running project gates, while the reusable instructions for preparing local files reside in a closed task. [Installation guide](.agents/conformance.md), [layout decision](DESIGN.md#d5), and [switch-over notes](tasks/closed/T1.md#switch-over-notes).

Move the reusable onboarding steps into the guide. Identify what a new consumer creates and what a migrating consumer preserves. Follow the guide in a minimal temporary consumer through the documentation check, gates and review-prompt preparation.

**Disposition:** validated by the same probe. [T5](tasks/closed/T5.md) writes the guide.

### 5. Medium priority — The tools assume one package at the repository root

Coverage derives the import name from the distribution name and expects its directory at the repository root. The review tools read a separate package setting. Changing that setting cannot make coverage accept a conventional `src/` layout or a different distribution and import name. The worktree runner also hard-codes four gate commands. The publisher already has its own gate exception. [Package decision](DESIGN.md#d7), `check-coverage.sh`, [worktree runner](.agents/skills/adversarial-review/references/worktree_gates.py), and [publisher instructions](AGENTS.md).

Decide which layouts the framework supports. For the original project layout, state the prerequisites together in the installation guide. For broader support, declare source roots once and verify a consumer whose distribution and import names differ under `src/`.

**Disposition:** the root-package layout is the only one supported ([D13](DESIGN.md#d13)). [T5](tasks/closed/T5.md) states its prerequisites. [T3](tasks/closed/T3.md) and [T4](tasks/closed/T4.md) remove the hard-coded gates and the publisher's exception.

### 6. Low priority — The dependency updater promises a direct PyPI connection

The tool reference says updates contact PyPI directly. The script invokes `uv lock` and `uv sync --locked` without selecting an index. Its commands leave index selection to uv configuration. [Update instructions](.agents/languages/python.md#updating-dependencies) and [update script](scripts/update-dependencies.sh).

Decide who owns index selection. If direct PyPI access is required, enforce the choice and test it with a configured mirror and a stubbed command. Otherwise, document how the script inherits the project's uv settings.

**Disposition:** the project's uv settings select the index ([D14](DESIGN.md#d14)). [T6](tasks/closed/T6.md) corrected the documentation.

## Design choices that could simplify the framework

1. **Let each project own one gate command.** The [workflow](WORKFLOW.md#validation-and-review), [tool reference](.agents/README.md#the-review-tools) and [worktree runner](.agents/skills/adversarial-review/references/worktree_gates.py) repeat the four-command policy. CI and worktree validation could call one project-owned entry point. The existing commands could serve as the default for the original consumers.
2. **Prefer committed candidates for independent review.** A work-branch commit identifies the content, supports a base-to-tip comparison and lets another machine retrieve the candidate once the commit is available there. Projects that need concurrent work on uncommitted candidates could retain the freeze and comparison procedure. Scratch isolation for tests and mutants still applies. [Parallel review procedure](https://github.com/liboyin/agent-workflow-common/blob/v1.0.0/.agents/skills/adversarial-review/references/parallel-candidates.md).
3. **Prepare upgrades in a disposable clean clone.** An upgrade commit could go through normal Git review. This would reduce the local states the installer must handle, at the cost of a different upgrade procedure and a separate first-adoption migration. Keep the existing protections while installation into a developer's checkout remains supported. [Replacement guarantees](DESIGN.md#d3) and [installer](.agents/tools/sync.py).

Dispositions of the design choices:

1. Accepted as [D10](DESIGN.md#d10), with `run-gates.sh` as the command in every project. [T3](tasks/closed/T3.md) implements it.
2. Accepted as [D11](DESIGN.md#d11), without the freeze for uncommitted work. [T4](tasks/closed/T4.md) implements it.
3. Deferred until a few projects have used the framework. [T7](tasks/closed/T7.md) holds it.

## Verification and limits

The assessment checked the publisher's documents, tool implementations and release manifest. The publisher's documentation check passed across 17 files before this report. The installation and coverage probes used temporary directories. The assessment did not run the full Python matrix, dispatch a live reviewer or access sibling project checkouts.

The earlier release record documents successful installation and offline integrity checks in clones of all four original projects. It leaves each consumer's gates for its switch-over. [Recorded migration evidence](tasks/closed/T1.md#dry-run).

---

## Project review before v2.0.0

Reviewed on 28 November 2026 at commit `09c0700` on `main`.

Hold tagging `v2.0.0` until the adoption defects and breaking-release choices below are settled. The pin-and-copy model, committed review ranges and project-owned `run-gates.sh` are sound, and `check_docs.py` passes cleanly. The review found two silent adoption blockers in `mutate.py`, three failing tests under a non-`0022` umask, code and documentation drift, and an unused v1.0.0 tool still scheduled for publication.

### Decisions before tagging v2.0.0

Because no consumer project has migrated yet, changes to published paths, `agent-workflow.json` keys, CLI contracts, minimum Python versions and `templates/` are cheapest before `v2.0.0`. The user settled all nine items on 28 November 2026:

1. **Remove `snapshot.py` before `v2.0.0`.** Accepted ([D21](DESIGN.md#d21), [T13](tasks/closed/T13.md)).
2. **Ignore the active virtual environment in [mutate.py](.agents/skills/adversarial-review/references/mutate.py)'s repository escape check.** Accepted ([D22](DESIGN.md#d22), [T14](tasks/closed/T14.md)).
3. **Run [check_docs.py](.agents/tools/check_docs.py) in `run-gates.sh` and CI, keeping mechanical style rules and adding `--base`.** Accepted ([D23](DESIGN.md#d23), [T15](tasks/closed/T15.md)).
4. **Keep Python 3.9 for host tools.** Accepted ([D9](DESIGN.md#d9), [D24](DESIGN.md#d24)). A Swift project on macOS 27 still has a Python testing framework that may require this repository.
5. **Defer replacing `check-coverage.sh` with a Python tool past `v2.0.0`.** Accepted ([D24](DESIGN.md#d24), [T17](tasks/closed/T17.md)).
6. **Keep `agent-workflow.json`'s `package` key required until Python 3.11 or later.** Accepted ([D24](DESIGN.md#d24), [T23](tasks/closed/T23.md)).
7. **Make `pytest-randomly` a mandatory prerequisite.** Accepted ([D22](DESIGN.md#d22), [T16](tasks/closed/T16.md)).
8. **Update `templates/` with risk appetite and scoped dispatch approval before consumer migration.** Accepted ([T16](tasks/closed/T16.md)).
9. **Apply breaking CLI cleanups while keeping `finish`'s `--root`, `--base` and `--tip` flags.** Accepted ([D22](DESIGN.md#d22), [T14](tasks/closed/T14.md)). `mutate.py` drops `--untracked`, and `dispatch.py` refuses finished worktrees during `--dry-run` and conflicting flags.

The user also approved fixing every straightforward pre-`v2.0.0` defect in [T14](tasks/closed/T14.md) and [T16](tasks/closed/T16.md). Simplifying `sync.py` under [D17](DESIGN.md#d17) is non-breaking for ordinary repositories and stays deferred past `v2.0.0`.

### Internal consistency findings

- **High priority — `mutate.py` fails on a default `uv sync` checkout.** Its provenance check rejects any imported module under the repository root, which includes `pytest` and dependencies in `.venv`. [README](README.md#adopt-the-workflow) recommends `uv sync` without stating that `.venv` must live outside the repository.
- **High priority — `mutate.py` requires `pytest-randomly` and `pytest-cov` without documenting them.** It passes `--randomly-seed=20261108` and `--no-cov` unconditionally to `pytest`. Neither [README](README.md#adopt-the-workflow), [.agents/README.md](.agents/README.md#python-versions), nor `mutate.py` lists `pytest-randomly` as a prerequisite, so a new project fails with pytest exit 4.
- **High priority — Three `sync.py` tests assume `umask` is `0022`.** [sync.py](.agents/tools/sync.py) applies the process umask when writing files, but [tests/test_sync.py](tests/test_sync.py) hard-codes `0o644` and `0o755`. Those three tests fail under `umask 0000` and under the Linux desktop default `umask 0002`.
- **Medium priority — `worktree_gates.py` still uses `core.hooksPath=/dev/null` for hook isolation.** [T1](tasks/closed/T1.md#first-ci-run) showed that Git 2.56 still runs `hook.<name>.command` hooks under `core.hooksPath=/dev/null`, so `sync.py` isolated Git configuration instead. [worktree_gates.py](.agents/skills/adversarial-review/references/worktree_gates.py) still relies on `NO_HOOKS`, including during `land`, while its docstring promises no repository hook runs.
- **Medium priority — `check_docs.py` is absent from `run-gates.sh` and CI, and cannot gate `changed_lines_only` commits.** [WORKFLOW.md](WORKFLOW.md#validation-and-review) requires `check_docs.py` before every Markdown commit while naming `./run-gates.sh` the sole gate command. Because `check_docs.py` runs `git diff HEAD`, `changed_lines_only` checks become silent no-ops once a candidate is committed under [D11](DESIGN.md#d11).
- **Medium priority — `snapshot.py` is retired from the workflow yet still published in `release.json`.** [D19](DESIGN.md#d19) and [.agents/README.md](.agents/README.md) retired snapshots from review, and `snapshot.py` still described the removed frozen working tree. Keeping 193 lines of code and 328 lines of tests in `v2.0.0` defers cleanup to `v3.0.0`.
- **Medium priority — `worktree_gates.py` lacks type validation for `agent-workflow.json`.** Unlike the other tools, `load_local_only` turns a string `local_only` into single-character paths and lets a non-object document crash with an uncaught traceback.
- **Low priority — `dispatch.py --dry-run` skips finished-worktree checks and ignores conflicting flags.** A dry run exits 0 on a finished worktree that a real dispatch refuses with exit 2. Combining `--resume` with first-assessment flags, or passing `--delta` without `--resume`, is silently ignored.
- **Low priority — `run-gates.sh` emits a `VIRTUAL_ENV` mismatch warning when invoked from an activated venv.** Unsetting `VIRTUAL_ENV` in [run-gates.sh](scripts/run-gates.sh) removes the warning.
- **Low priority — Documentation and publisher metadata have drifted from `main`.**
  - [DESIGN.md](DESIGN.md#5-decisions-for-the-next-release) still frames closed tasks T2 to T11 as pending for the next release and lists D15 after D17.
  - [AGENTS.md](AGENTS.md) omits the `Public interfaces` and `Review` sections that [tasks/README.md](tasks/README.md#bound-a-task) and [templates/AGENTS.md.template](templates/AGENTS.md.template) expect, and omits [project-reviews.md](project-reviews.md) from its Documents list.
  - [templates/AGENTS.md.template](templates/AGENTS.md.template) places dispatch approval unconditionally under `Review`, even for Codex projects that do not run `dispatch.py`.
  - [agent-workflow.json](agent-workflow.json) sets `package` to the test fixture `review_repo`, and `.claude/settings.json` plus the `.claude/skills` symlink are committed without documentation in `AGENTS.md` or `README.md`.
  - [evidence-reuse.md](.agents/skills/adversarial-review/references/evidence-reuse.md) still mentions in-scope untracked inputs, and `check-coverage.sh` and [update-dependencies.sh](scripts/update-dependencies.sh) still mention a dev container in comments and errors.
  - [.agents/README.md](.agents/README.md#syncpy) and `sync.py` still use `v1.0.0` in examples, [pyproject.toml](pyproject.toml) still sets `version = "0.1.0"`, and `worktree_gates.py land` gives a conflated message when a branch is simply behind `review.base`.

### Duplications in rules and tooling

- **Repeated prose across four documents.** The Python version matrix, the synced-files list and the root-package rule each appear in three or four files. The harness and evidence-retention rules repeat too, conflicting with [STYLE.md](STYLE.md#structure) rule 5.
- **Dual package configuration.** Consumer projects declare the package name in both `pyproject.toml` and `agent-workflow.json`, requiring extra cross-check code in `check-coverage.sh`.
- **Duplicated low-level helpers across six standalone scripts.** Config parsing (`agent-workflow.json`), Git subprocess wrappers, atomic temp-file writes and symlink-containment walks are each re-implemented five or six times with subtle behavioral drift.

### Overengineering and over-defensiveness

- **Defensive asymmetry across tools.** [D17](DESIGN.md#d17) simplified `worktree_gates.py` for ordinary repositories, while [sync.py](.agents/tools/sync.py) still carries roughly 250 lines of pre-D17 defenses. Those cover exotic states such as `filter.unset` drivers, dual temp-repo conversion simulation and `core.attributesFile` pointing at a synced file. `check-coverage.sh` also keeps symlinked-directory guards that D17 put out of scope.
- **Bash wrapper around four inline Python programs.** `check-coverage.sh` starts `python3` four times and invokes `pytest` separately, leaving about 180 lines of embedded Python outside `mypy`, `ruff` and `coverage.py`.
- **High review-lifecycle ceremony.** A normal change uses `prepare`, `start`, `dispatch`, `verify`, `finish`, `land` and `remove`. It also copies `--root`, `--base` and `--tip` into `finish` and leaves intermediate worktrees on disk until landing.
- **Cost of 100% branch coverage on CLI glue.** Covering every defensive CLI branch across roughly 2,800 lines of tools requires roughly 5,600 lines of tests and slows local gates to several minutes.
- **Heuristic prose linting in `check_docs.py`.** Link, anchor and task checks give clear signal. Regex checks for word counts, slashes and single-line paragraphs add about 200 lines of Markdown and diff parsing plus writing friction.

### Undocumented assumptions

- `mutate.py` requires `pytest-randomly`, `pytest-cov` and a virtualenv located outside the repository root.
- [`templates/run-gates.sh`](templates/scripts/run-gates.sh) and `check-coverage.sh` assume `python3`, `pytest`, `mypy` and `ruff` sit directly on `PATH` and belong to the same environment.
- `check-coverage.sh` derives the package by replacing `-` with `_`, so `[project].name` in `pyproject.toml` must be lowercase and use only hyphens.
- Scripts assume a POSIX shell, `LC_ALL=C.UTF-8` and `/dev/null`, and `tests/test_sync.py` assumes `umask` is `0022`.
- `mutate.py` strips the child environment to `PATH`, `HOME`, `TMPDIR`, `LC_ALL` and `PYTHONPATH`, so consumer tests cannot depend on ambient variables like `TZ` or `SSL_CERT_FILE`.
- `dispatch.py` depends on unversioned Codex CLI flags and JSONL event keys (`thread.started` and `agent_message`) with no documented minimum CLI version.
- `check_docs.py` assumes `HEAD` exists, `worktree_gates.py` defaults to branch `main` and requires at least one `tasks/closed/<ID>.md` record at landing, and `sync.py` hard-codes the author's GitHub URL.

### Simplifications if assumptions change

1. **Drop Python 3.9 and require Python 3.11 or later.** Consumer projects already require Python 3.11 and `uv`. Dropping 3.9 removes the dual venvs in `run-gates.sh`, `COVERAGE_OMIT_BELOW_3_11`, the Python 3.9 mypy split and two CI legs, and makes `tomllib` available to every tool.
2. **Replace `check-coverage.sh` with a Python tool.** One Python script removes three interpreter startups, guarantees `sys.executable -m pytest` matches the checked Python, and puts the code under `mypy`, `ruff` and coverage measurement.
3. **Apply D17 to `sync.py` or run syncs in a clean temporary worktree.** Dropping exotic Git-filter and conversion simulation while keeping clean-tree, untracked, symlink and manifest checks removes roughly half of `sync.py` and its tests.
4. **Remove `snapshot.py` before `v2.0.0`.** Eliminates an unused tool and its tests while zero consumers have migrated.
5. **Make `agent-workflow.json`'s `package` key an optional override.** Deriving the package from `pyproject.toml` by default removes duplicate configuration and the cross-check in `check-coverage.sh`.
6. **Introduce one shared internal helper module under `.agents/tools/`.** Centralizing Git execution, config parsing, atomic writes and path checks removes duplicated code and prevents drift across tools.
7. **Exclude `sys.prefix` and `site-packages` from `mutate.py`'s repo-escape check.** Checking application provenance without rejecting an in-repo `.venv` makes `mutate.py` work with default `uv sync`.
8. **Scope `check_docs.py` to links and tasks, or add `--base` and run it in `run-gates.sh` and CI.** Either turns documentation validation into a real gate instead of a prose-only rule.

### Accelerating mutation tests and adversarial reviews

The main bottlenecks are serial execution, redundant work across rounds and uncalibrated scope. These changes shorten feedback loops without materially weakening test or review guarantees:

- **Parallelize `mutate.py` with `--jobs`.** Each mutant already uses its own isolated copy, `HOME`, `TMPDIR` and pytest `--basetemp`. Running mutants concurrently in a worker pool cuts wall time linearly while writing evidence in deterministic order.
- **Stop each mutant on its first kill (`-x`).** Passing `--exitfirst` to pytest avoids running remaining tests after the first behavioral failure. Pytest still runs teardown on the failing test, so teardown errors stay caught.
- **Avoid full byte copies for every mutant.** Because `replace_text` replaces targets atomically via a new temporary file, hardlink or copy-on-write copies make per-mutant tree setup nearly instant.
- **Run `mutate.py` against the prepared reviewer worktree.** Running it pre-commit produces a candidate digest that differs from the committed tip, prompting the reviewer to rerun mutants. Running `--repo` on the reviewer worktree produces hash-matched provenance that the reviewer can accept under [the review skill](.agents/skills/adversarial-review/SKILL.md#evidence-retention).
- **Tighten mutant scope to high-impact invariants and exact node IDs.** Reserve mutants for data loss, unreviewed landing, containment escape and premature acknowledgement. On follow-ups, rerun only mutants whose mutated file or killing tests changed.
- **Parallelize `run-gates.sh` and pytest.** Add `pytest-xdist` (`-n auto`) for subprocess-heavy suites, and run the Python 3.9 and 3.15 legs concurrently in [run-gates.sh](scripts/run-gates.sh). Reuse cached virtualenvs keyed by `uv.lock` instead of rebuilding two fresh virtualenvs on every `prepare`.
- **Add `dispatch.follow_up_effort` (for example `medium`).** Keep `high` effort for first assessments, and use `medium` for focused follow-up diffs to reduce latency and Codex quota burn.
- **Add `Risk appetite` to the review-profile template and cap ping-pong.** Move the risk-appetite rules from [this repository's profile](.agents/review-profile.md#risk-appetite) into [the template](templates/.agents/review-profile.md.template). Sync with the user if round 2 still leaves Blocking findings.
- **Reinforce no redundant reruns in `dispatch.py`.** Tell the reviewer not to rerun passing gates or hash-matched mutation evidence unless investigating a specific failure hypothesis.
- **Batch tightly coupled tasks and trim worktree bookkeeping.** Review cohesive multi-task slices together, allow `worktree_gates.py land --remove` to clean up the final worktree, and reduce repeated `--root`, `--base` and `--tip` handoffs.

### Verification and limits (v2.0.0 review)

The review inspected all governance files, `DESIGN.md`, `README.md`, `.agents/README.md`, skills, templates, `release.json`, `pyproject.toml`, CI, shell scripts, all six Python tools and recent completion records (`T1`, `T5`, `T10`, `T11`, `T12`). `.agents/tools/check_docs.py` passed across 28 files with 0 problems. `./run-gates.sh` exited 1 in the Python 3.9 pytest leg with 415 passed, 72 skipped and 3 failed in `tests/test_sync.py`. Those failures came from host `umask 0000` (100.00% coverage reached), so mypy, Python 3.15 pytest and ruff did not run. The review did not run the full Python 3.10 to 3.15 matrix, dispatch a live reviewer or access sibling project checkouts.

---

## Project review before v3.0.0

Reviewed on 29 November 2026 at `06a3b7f` on `main`, thirteen commits after `v2.0.0`. The publisher passed its local gates. The user confirmed that deployment starts with v3. Existing installations and backward compatibility are outside the release scope. I recommend fixing the mutation timeout and correcting the installer’s safety contract before tagging.

### Before tagging

1. **A timed-out mutation can leave a test process running.** The runner applies the timeout to pytest. A temporary probe used a simulated pytest module that started a bounded child. The runner reported a timeout at 0.2 seconds, and the child wrote a marker at 0.5 seconds. The runner can meanwhile remove the scratch tree and proceed to other mutants.

   Start pytest in an owned POSIX process group and stop the group on timeout before removing the tree. Exercise that path with a real bounded child. The existing timeout test mocks the exception. [Mutation runner](.agents/skills/adversarial-review/references/mutate.py) and [timeout tests](tests/test_mutate.py).
2. **The installer promises safeguards that v3 deliberately removed.** D3 still says an edit hidden by `--assume-unchanged` stops an install. In a temporary repository, Git reported a clean managed path and the installer replaced its edited bytes. D27 permits that outcome.

   Rewrite D3 in the present tense for ordinary checkouts and name the exclusions in the installed reference where an operator decides whether to sync. Also describe the offline check as comparing working files with the local manifest. It passed with a newly written, untracked manifest. [D3](DESIGN.md#d3), [D27](DESIGN.md#d27) and [installer reference](.agents/README.md#syncpy).

### Other findings

- **Committed prose can escape the configured style gate.** The adoption guide recommends `changed_lines_only` for legacy files. In a clean candidate containing a newly committed semicolon, the default command passed. Supplying the parent as `--base` detected the violation. Preparation already resolves the candidate base.

  Pass it to the gate and use it in the default script, preserving the working-tree default for local edits. Explain how CI supplies the equivalent range. Link and task checks still run. [Template gate](templates/scripts/run-gates.sh), [preparation](.agents/skills/adversarial-review/references/worktree_gates.py) and [documentation checker](.agents/tools/check_docs.py).
- **The mutation tool can dirty the reviewer's read-only tree before a scratch run starts.** Running the prepared tree's copy of `mutate.py --help` created ignored bytecode for `common.py`. The ignored-file check then prevents `land --remove` from moving the branch. Use `python -B` for reviewer-side tool invocations or direct the bytecode cache outside the worktree. Keep the ignored-file protection. [Mutation runner](.agents/skills/adversarial-review/references/mutate.py) and [landing checks](.agents/skills/adversarial-review/references/worktree_gates.py).
- **The cosmetic-verdict shortcut has no landing path.** The reuse guide permits a cosmetic follow-up to reuse the verdict. Landing requires the evidence commit's sole parent to be the reviewed tip and permits only evidence appends. Remove the shortcut. A changed candidate gets a fresh assessment, or an exempt documentation edit can follow landing. Keep the separate provision for reusing mutation results with matching inputs. [Evidence reuse](.agents/skills/adversarial-review/references/evidence-reuse.md) and [D18](DESIGN.md#d18).
- **The committed evidence is less detailed than the retention rule requires.** T19 records the candidate digest, seed, mutant IDs and kill count. T24 and T25 also report successful batches. The records lack exact replacements, test IDs and failure excerpts for the cited batches. A second machine therefore cannot inspect which assertion killed each mutant.

  Preserve one compact evidence artifact per candidate and link it from each task. Identify any historical detail that cannot be recovered. [Closure rule](.agents/skills/adversarial-review/SKILL.md#evidence-retention), [T19](tasks/closed/T19.md#review-verdict), [T24](tasks/closed/T24.md#review-verdict) and [T25](tasks/closed/T25.md#review-verdict).
- **The meaning of a mutation kill depends on which document is open.** The runner describes an assertion failure, but a test body raising an unexpected `TypeError` can produce `KILLED`. The scratch guide requires the reviewer to inspect the failure detail before accepting it. Distinguish the mechanical result from accepted evidence in the CLI description and report. [Mutation runner](.agents/skills/adversarial-review/references/mutate.py) and [scratch recipe](.agents/skills/adversarial-review/references/scratch-testing.md#choose-the-tests).

### Simplifications and documentation ergonomics

- **Defer the package-setting decision until macOS deployment.** Both readers of `package` already run on project Python 3.11 or newer. The user kept Python 3.9 for host tools and will consider D24 again after deployment on the macOS project. [D24](DESIGN.md#d24) and [T23](tasks/closed/T23.md).
- **Give the coverage arithmetic one owner.** The publisher and consumer separately parse the same four counters and apply the same per-file and total thresholds. Keep the publisher's Python matrix and the consumer's whole-package discovery. Extract the pure report evaluation into a Python 3.9-compatible helper, with one set of tests for statement-only and branch-only shortfalls. [Publisher gate](tests/check_repo_coverage.py) and [consumer gate](.agents/tools/check_coverage.py).
- **Shorten the review instructions around the actual commands.** Keep the sequence and responsibility for each step in the procedure. Link to CLI help for argument details and keep rare cases in references. For example, preparation closes a recorded task, yet dispatch still offers its open-task path. Use the closed path present at the reviewed tip.

  Link to the gate template from the publisher guide and describe only the required calls in the installed reference. The project currently tests a second, verbatim shell script embedded in prose. [Review procedure](.agents/skills/adversarial-review/SKILL.md#procedure), [gate reference](.agents/README.md#run-gatessh) and [template tests](tests/test_templates.py).
- **Keep the larger trade-offs separate from the release fixes.** The separate gate and reviewer worktrees prevent ignored gate output from affecting the review. The exact-tip parent check prevents unreviewed content from landing. Both have concrete purposes. Revisit disposable-clone upgrades after real consumers have exercised the current installer, as T7 already requests. [D18](DESIGN.md#d18), [D19](DESIGN.md#d19) and [T7](tasks/closed/T7.md).

### Proposed work for the first deployment

| When | Proposed task | Acceptance check |
|---|---|---|
| Before tagging | [T26: Stop timed-out mutation processes](tasks/closed/T26.md) | A bounded child cannot write after the timeout returns. |
| Before tagging | [T27: Correct the installer safety contract](tasks/closed/T27.md) | The first-install guidance describes Git-visible changes and the working-tree manifest accurately. |
| Next | [T28: Check committed prose against the candidate base](tasks/closed/T28.md) | The prepared gate catches a newly committed violation in a legacy document. |
| Next | [T29: Keep reviewer tools from writing bytecode](tasks/closed/T29.md) | The normal scratch command leaves the reviewer tree eligible for cleanup. |
| Next | [T30: Align review instructions and mutation evidence](tasks/closed/T30.md) | A reader can follow the landing procedure and trace a reported kill to its failing test. |
| Optional | [T31: Share the coverage calculation](tasks/closed/T31.md) | Both gates enforce the same file and total thresholds on Python versions they support. |

The shared tool guide now explains how to inspect existing GitHub CI with `gh` before repeating checks. The required gate in a prepared worktree still runs. [Checking GitHub CI](.agents/README.md#check-github-ci).

### Verification and limits for v3.0.0

The assessment covered the release manifest, changes since v2, governance, decision and completion records, tools, templates, tests, dependency update script and CI configuration. Independent readers inspected committed snapshots. The publisher's full Linux gate passed on Python 3.9 and 3.15, including the per-file coverage gate, mypy, ruff and the documentation check. Python 3.15 passed 568 tests with 99.4% statement coverage and 98.5% branch coverage.

The probes used temporary repositories or directories. The assessment did not run on macOS, run the intermediate Python CI jobs, dispatch a live reviewer or exercise a real consumer checkout. The findings are release recommendations awaiting disposition.

---

## Project review of v3.0.0 to v4.0.0

Reviewed on 30 November 2026 across `v3.0.0` (`74a04c8`) to `v4.0.0` (`f5404b1`), with `ba7a1da` (recording [T36](tasks/open/T36.md)) as context on `main`. The review found no Blocking defects in the code fixes motivated by `youtube-collector`'s switch-over ([T32](tasks/closed/T32.md), [T29](tasks/closed/T29.md), [T33](tasks/closed/T33.md), [T34](tasks/closed/T34.md) and [T35](tasks/closed/T35.md)). The issues are release and evidence hygiene, stale documentation, a policy tension around `core.filemode=false`, and small validation and test gaps.

### Findings after v4.0.0

- **Non-blocking — `tasks/TODO.md` is two releases stale.** [tasks/TODO.md](tasks/TODO.md) still states that T32 is closed pending release and lists releasing `v3.0.1` as step 1, even though `v3.0.1` and `v4.0.0` both shipped. Update the release summary and recommended order.
- **Non-blocking — The `v4.0.0` version bump bypassed the landing procedure.** Commit `f5404b1` bumped [pyproject.toml](pyproject.toml) and `uv.lock` directly on `main` after evidence commit `442e159`, with no gate run, review or record. Unlike `v3.0.1`, release metadata updates missed the candidate.
- **Non-blocking — Shared group evidence was duplicated across four records and omitted mutation details.** Commit `442e159` pasted the same 35-line review and results block into [T29](tasks/closed/T29.md), [T33](tasks/closed/T33.md), [T34](tasks/closed/T34.md) and [T35](tasks/closed/T35.md), against [the task rules](tasks/README.md#if-several-tasks-share-evidence). The mutation table omitted exact replacements, commands, provenance lines and failure excerpts, repeating [T30](tasks/closed/T30.md).
- **Non-blocking — Policy tension and filesystem assumption around `core.filemode=false`.** [D27](DESIGN.md#d27) drops `core.filemode=false` from `sync.py` as an exotic Git state, while [T32](tasks/closed/T32.md) forces `-c core.filemode=true` in [worktree_gates.py](.agents/skills/adversarial-review/references/worktree_gates.py). That override only works on POSIX filesystems that preserve execute bits, not on mounts that genuinely lack them. On 30 November 2026, the user confirmed that all projects run on Linux and macOS with ext4, Btrfs or APFS. The user kept `worktree_gates.py` and `sync.py` as designed and asked to document that boundary in [DESIGN.md](DESIGN.md) and [.agents/README.md](.agents/README.md#the-review-tools).
- **Non-blocking — `worktree_gates._read()` accepts empty and multiline identity strings.** Beyond [T36](tasks/open/T36.md) (unchecked `started` and `reviewed` booleans), a scratch probe showed that an empty or multiline `base` passes `verify()` and can inject a fake `PREVIOUS` line into [dispatch.py](.agents/tools/dispatch.py)'s parser. Requires corrupted or hand-edited Git metadata.
- **Non-blocking — Narrow test gaps in T29 and T34.** In [tests/test_common.py](tests/test_common.py), the bytecode-restore test covers only `sync.py` starting from `False`, and the tool list is manual. In [tests/test_check_coverage.py](tests/test_check_coverage.py), `test_reports_at_or_above_default_threshold_pass` puts both files at exactly 90% instead of one above, and no default-threshold test checks `TOTAL` failing at 89%.
- **Non-blocking — Residual wording drift in `README.md` and `DESIGN.md`.** [README.md](README.md#adopt-the-workflow) and [D12](DESIGN.md#d12) still say "host access" or "host-access decision" right after T33 generalized `dispatch.py` to the host or a dev container. Section 7 of [DESIGN.md](DESIGN.md) is still titled `Decisions after v3.0.1` instead of `Decisions for v4.0.0`.
- **Nits.** Example tags still cite `v3.0.0` in [.agents/README.md](.agents/README.md#syncpy), [conformance.md](.agents/conformance.md) and [sync.py](.agents/tools/sync.py). The six tools name the saved `dont_write_bytecode` flag `_WROTE_BYTECODE` (inverted sense). Closed records keep permanent `Pending.` text from pre-review stubs, and [T36](tasks/open/T36.md) says `worktree_gates.py` writes `true` or `false` when it only writes `True`.

### Strategic proposals and dispositions (v4.0.0 review)

1. **Bundle release preparation into the final reviewed candidate.** Accepted on 30 November 2026. Include `pyproject.toml`, `uv.lock`, `tasks/TODO.md`, the `DESIGN.md` section heading and example tag updates in the reviewed release candidate before tagging.
2. **Use single-home shared evidence for task groups and omit pre-review `Pending.` stubs.** Accepted on 30 November 2026. Leave `"The review verdict is pending."` out of `**Outcome:**` and omit empty `## Validation` and `## Review` sections until the append commit. For a task group, record the shared review and compact exact mutation evidence once in an anchor record and append a short verdict and link to each sibling record.
3. **Add an invariant-only stubbed-`uv` test for `run-gates.sh`.** Accepted on 30 November 2026. Protect `unset VIRTUAL_ENV`, `UV_PROJECT_ENVIRONMENT` isolation and fail-fast behavior without hard-coding Python versions or exact gate order.
4. **Auto-discover `.agents/` scripts in `tests/test_common.py` and tighten `worktree_gates._read()` with T36.** Deferred on 30 November 2026 as low value for now.

### Verification and limits for v4.0.0

The review inspected the full `v3.0.0..v4.0.0` diff (10 commits, 28 files), tag annotations, `ba7a1da`, all touched tools, tests, templates and governance documents, with an independent read-only subagent. `.agents/tools/check_docs.py` passed across 53 files with 0 problems and left no bytecode under `.agents/tools/`. Running `tests/test_common.py`, `tests/test_worktree_gates.py`, `tests/test_check_coverage.py` and `tests/test_templates.py` through `mutate.py --repo . --tests` on CPython 3.15 passed 194 tests with verified provenance, and three scratch probes verified `core.filemode=false` before `prepare`, `_read()` edge cases and end-to-end T29 reviewer worktree cleanup. Both recorded mutation candidate digests (`93ae799` and `5449dc9`) matched independent recomputations from Git trees. The review did not run `./run-gates.sh`, Python 3.9 pytest or a live Codex dispatch, and never accessed sibling project checkouts or `.env` files.

## Project review before v4.1.0

This section was reconstructed on 1 December 2026 from committed records, because the review itself was never recorded here. It reviewed `v4.0.0..98c5c8d` on 30 November 2026, before `v4.1.0` was tagged.

- **What the records hold:** [T39](tasks/closed/T39.md) fixed two Non-blocking findings on mutation evidence. The [T31 replay](tasks/closed/T31.md#historical-replay) had dropped a newline and indentation from two excerpts, and `mutate.py` normalized the symlink targets that its digest hashed.
- **What is lost:** T39 covers only the findings on mutation evidence. Any other finding, proposal, disposition and limit of this review lived only in the session that ran it.
- **Cause:** nothing required the session to record the review. The [review after v4.1.0](#project-review-after-v410) found this. The user decided on 3 December 2026 not to mandate a project review before each release.

## Project review after v4.1.0

Reviewed on 1 December 2026 at `524d266` on `main`, which is `v4.1.0` and five commits. One Claude Opus 5.5 subagent reviewed the whole repository under the [project review skill](.agents/skills/project-review/SKILL.md). The code and the new release procedure were sound, and no finding was Blocking. The findings were about record keeping.

### Findings after v4.1.0

- **Non-blocking — The pre-release review of v4.1.0 was never recorded.** T31, T39 and TODO cited it, but this file had no section for it, and the release procedure had no step to record it. The [section above](#project-review-before-v410) now holds what the records keep.
- **Non-blocking — T36 did not hold the finding that the v4.0.0 review deferred into it.** An empty or multiline `base` in a worktree record passes `verify()`. TODO also asked to consider T36 for the next release, against the deferral.
- **Non-blocking — T28's gap was real.** A scratch probe with `changed_lines_only: ["DESIGN.md"]` and a committed semicolon passed `check_docs.py` without `--base` (exit 0) and failed with it (exit 1). `prepare` and CI ran it without `--base`.
- **Nit — The release procedure gave no path for failed release-branch CI.**
- **Nit — AGENTS.md named `.claude/settings.json`, which an earlier commit removed.**
- **Nit — TODO was stale after v4.1.0.** It still said that `v4.1.0` ships, and it left out T40.
- **Nit — Small drift.** The header of `run-gates.sh` left out `check_docs.py`. `tests/README.md` left out `COVERAGE_OMIT_CHECK_COVERAGE`. `dispatch.py` had wrong blank lines. The heading of the release policy in WORKFLOW.md broke the file's pattern of bold labels.
- **Nit — Two reviewer worktrees of v4.1.0 were still registered.**

### Strategic proposals and dispositions after v4.1.0

1. **A read-only script checks each step of a release.** Accepted on 1 December 2026. [T41](tasks/closed/T41.md) adds `scripts/release_check.py`.
2. **The release procedure runs and records a project review.** Accepted on 1 December 2026, then withdrawn on 3 December 2026 as too rigid. The procedure mandates no project review.
3. **TODO indexes the deferred findings.** Accepted on 1 December 2026. T41 adds the index and its rules.
4. **Open tasks.** The user asked for T28, which [T28](tasks/closed/T28.md) closes. T36 now holds both deferred checks of a worktree record. T7 and T23 keep waiting for their triggers.

The user asked on 1 December 2026 to fix every confirmed finding. [T41](tasks/closed/T41.md) fixes them. The main agent removed both reviewer worktrees with `worktree_gates.py remove` after checking that they were clean.

### Verification and limits after v4.1.0

The reviewer read the governance and design documents, the tools, the tests, the templates, the configuration, CI and the open tasks. `check_docs.py` passed on 57 files. Through `mutate.py` on CPython 3.15.2, 616 tests passed, with verified provenance. The review did not run `./run-gates.sh`, the Python 3.9 tests, mypy, ruff or hosted CI. It never read a sibling checkout or a `.env` file, and it left the repository clean.

---

## Project review at v5.0.0

Reviewed on 4 December 2026 at `a28ceb8` (`v5.0.0`) on `main` under the [project review skill](.agents/skills/project-review/SKILL.md). The release is healthy with no Blocking findings. The issues are three validation gaps in `worktree_gates.py` and `check_docs.py`, recurring release-metadata drift, and gate and checker speedups.

### Findings at v5.0.0

- **Non-blocking — `worktree_gates.py prepare` accepts a worktree path inside the source repository.** [worktree_gates.py](.agents/skills/adversarial-review/references/worktree_gates.py) documents a path outside the repository, but `prepare` runs the gates and creates a nested worktree inside the checkout, leaving `git status` dirty.
- **Non-blocking — `worktree_gates.local_only` misses directory entries with a trailing slash.** `_is_local` builds `f'{path}/'` without stripping trailing slashes, so an entry such as `.devcontainer/` never matches `.devcontainer/compose.yaml`.
- **Non-blocking — `check_docs.py` silently ignores a broken symlink or directory at `agent-workflow.json`.** Unlike the other five tools, `load_config` checks `is_file()` instead of calling `common.load_json_object`, so broken symlinks and directories fall back to defaults with exit 0.
- **Nit — Stale example tag `v4.1.0` in published `sync.py`.** `sync.py --ref` help text still names `v4.1.0` after [T43](tasks/closed/T43.md) updated the Markdown docs to `v5.0.0`.
- **Nit — `tasks/TODO.md` and `tasks/open/T7.md` wording drift.** [tasks/TODO.md](tasks/TODO.md) still uses present tense for `v5.0.0`, and [T7](tasks/closed/T7.md) still cites T2 to T6 as pending dependencies.
- **Nit — `gh pr create` in `README.md` assumes an interactive terminal.** Step 3 omits `--title` and `--body` (or `--fill`).
- **Nit — `scripts/release_check.py` leaves `TypeError` uncaught in `pull_request()`.** Stubbed JSON `null` or `123` raises an uncaught `TypeError` instead of `CannotCheck`.
- **Nit — Untested `LC_ALL=C.UTF-8` on macOS.** `mutate.py` and three test files hard-code `C.UTF-8`, which macOS does not ship.

### Strategic proposals and dispositions at v5.0.0

1. **Reorder `scripts/run-gates.sh` for fail-fast checks and cache linked-worktree venvs by `uv.lock` hash.** Accepted on 4 December 2026 ([D38](DESIGN.md#d38), [T44](tasks/closed/T44.md)).
2. **Memoize per-file reads and anchor extraction in `check_docs.py`.** A single run on 60 files made 674 reads and 509 anchor parses. Accepted on 4 December 2026 ([D38](DESIGN.md#d38), [T44](tasks/closed/T44.md)).
3. **Add opt-in `--workers` xdist parallelism for `mutate.py --tests`.** Accepted on 4 December 2026 ([D38](DESIGN.md#d38), [T44](tasks/closed/T44.md)).
4. **Use a generic placeholder tag in `sync.py --help` and add a local `prep` stage to `scripts/release_check.py`.** Accepted on 4 December 2026 ([D38](DESIGN.md#d38), [T44](tasks/closed/T44.md)).
5. **Consider a template bootstrap helper if more projects adopt the workflow.** Delayed on 4 December 2026. Revisit when additional projects adopt the workflow.
6. **Keep `T7`, `T23` and `T36` deferred and update `T7`'s stale dependency wording.** Accepted on 4 December 2026 ([T44](tasks/closed/T44.md)).

The user asked on 4 December 2026 to fix every finding except the interactive `gh pr create` nit (ignored for now) and to implement proposals 1 to 4 and 6. [T44](tasks/closed/T44.md) implements them.

### Verification and limits at v5.0.0

The review read all governance documents, `DESIGN.md`, `README.md`, `.agents/README.md`, skills, tools, scripts, CI, templates, open tasks and tests. `check_docs.py` passed across 60 files (0.336 s, 674 reads, 509 anchor parses), `ruff` and both `mypy` runs passed, and `mutate.py --tests tests` passed 660 tests in 108.15 s on CPython 3.15.2 with verified provenance. Isolated `/tmp` probes confirmed the four code findings. The review did not run macOS, Python 3.9 to 3.14 pytest legs, or live GitHub and Codex calls, and it left the repository clean.

## Project review after v5.5.2

Reviewed on 24 December 2026 at `da7993f` on local `main`, which holds [T71](tasks/closed/T71.md) and [T72](tasks/closed/T72.md) above `v5.5.2`, under the [project review skill](.agents/skills/project-review/SKILL.md). Claude Opus 5.6 reviewed in the main session. The repository is healthy with no Blocking findings. The main gap is macOS, which is supported but which CI never tested.

### Findings after v5.5.2

- **Non-blocking — CI never runs on macOS.** Every job of [CI.yaml](.github/workflows/CI.yaml) used Ubuntu, so the two failures that [T72](tasks/closed/T72.md) fixed went unnoticed.
- **Non-blocking — No way to select a reviewer for one review.** The review skill allows the user's choice, but `dispatch.py` had no option for it. The review of T71 needed a private wrapper.
- **Non-blocking — `dispatch.py` passes a deprecated setting.** Codex CLI 0.180.0 warns that `-c model_reasoning_effort` is deprecated in favor of `--effort`.
- **Non-blocking — `Tests/` of a Swift project clashes with `tests/README.md`.** The documentation check passes on a usual macOS volume. A clone on a case-sensitive volume had three broken links in WORKFLOW.md.
- **Non-blocking — A misspelled `languages` key is ignored.** With `langauges`, `sync.py --check` passed, and a Swift project counted as Python.
- **Nit — `prepare` finds an occupied path only after the gates.** The gates take more than two minutes.
- **Nit — Stale pointers in `scripts/update-dependencies.sh`.** T71 moved the section that its comments name.
- **Nit — AGENTS.md lists six of the ten host tools.** It leaves out `conformance.py`, `close_task.py`, `relink.py` and `audit_tests.py`.
- **Nit — The source of Python 3.9 on macOS.** The documents name macOS 27. On the reviewed host, Xcode provides it.
- **Nit — Stale release history in `tasks/TODO.md`.** It says that `v5.5.2` ships, after its release.

### Strategic proposals and dispositions after v5.5.2

1. **Remove the release history from `tasks/TODO.md`.** Accepted on 24 December 2026 ([D49](DESIGN.md#d49)).
2. **Prepare a release in the candidate of its last change.** Seven releases had a separate preparation task. Accepted on 24 December 2026 ([D49](DESIGN.md#d49)).
3. **Close [T7](tasks/closed/T7.md) and [T23](tasks/closed/T23.md), do [T64](tasks/closed/T64.md), and keep [T36](tasks/open/T36.md) and [T73](tasks/open/T73.md).** Accepted on 24 December 2026.

The user asked on 24 December 2026 to fix every finding. [T74](tasks/closed/T74.md) implements them.

### Verification and limits after v5.5.2

The review read the tools, the scripts, CI, the skills, the guides, the templates, the open tasks and the governance documents, and parts of the larger test files. On macOS arm64, 900 tests passed on CPython 3.15.3 in 57 s. Probes in throwaway repositories confirmed the findings on `Tests/`, the misspelled key and the occupied path. Two runs of pytest side by side took about as long as one after the other, so no cheap gain in gate speed was found. Nothing ran on Linux. The review left the repository clean.

## Project review before v5.9.0

Reviewed on 25 December 2026 at `ef5f86f` on local `main`, which holds [T83](tasks/closed/T83.md) above `v5.8.0`, under the [project review skill](.agents/skills/project-review/SKILL.md). Gemini reviewed in the main session at high effort. The repository is healthy with no Blocking findings, and one release-prep defect in `CHANGELOG.md`.

### Findings before v5.9.0

- **Non-blocking — Uncited numbered step in `## Unreleased` fails `release_check.py prep`.** Step 2 of `CHANGELOG.md` names the optional dev-container migration without citing an install step, a conformance rule or a checklist item.
- **Non-blocking — `check_docs.py` strips only single-backtick code spans.** Unlike `close_task.py`, `_CODE` breaks on multi-backtick spans, producing false link and style errors and exposing fake HTML anchors.
- **Non-blocking — `mutate.py` issues a Linux `FICLONE` ioctl on macOS.** `_copy_file` passes `0x40049409` on every platform before falling back to `shutil.copy2`.
- **Nit — Fired revisit trigger in `tasks/TODO.md`.** Finding 3 of [T19](tasks/closed/T19.md) stayed listed after three later edits to `tests/test_repo_coverage.py`.
- **Nit — Stale pointer and contract gap in `.agents/README.md`.** `## Project scripts` still called `run-gates.sh` "the next section" after T83 inserted `## install-agent-clis.sh`, and the table did not say to set and create `CODEX_HOME` and `CLAUDE_CONFIG_DIR` before the script runs.
- **Nit — Case-sensitive environment-file skip in `conformance.py`.** `_is_environment_file` would not skip `.ENV` or `.Env.local` on a case-insensitive macOS volume.
- **Nit — Non-atomic writes in `close_task.py`.** Unlike `relink.py`, `close_task.py` overwrites Markdown files in place.

### Strategic proposals and dispositions before v5.9.0

1. **Use generic tag placeholders in `README.md` and `.agents/README.md`, and script release preparation.** Deferred past `v5.9.0`.
2. **Split `.agents/README.md` and trim `WORKFLOW.md` for progressive disclosure.** Deferred past `v5.9.0`.
3. **Keep [T36](tasks/open/T36.md) deferred and [T73](tasks/open/T73.md) open, and resolve T19 finding 3.** Accepted on 25 December 2026.
4. **Share the script-loader helper across `tests/test_*.py`.** Deferred past `v5.9.0`.

The user asked on 25 December 2026 to fix the `CHANGELOG.md`, `check_docs.py`, `mutate.py`, `conformance.py`, `.agents/README.md` and `tasks/TODO.md` findings and prepare `v5.9.0` together. [T84](tasks/closed/T84.md) implements them, leaving the strategic proposals deferred and indexing the non-atomic writes nit in [tasks/TODO.md](tasks/TODO.md#deferred-findings) (revisit on the next edit to `close_task.py` or a truncated file).

### Verification and limits before v5.9.0

The review read the governance documents, `DESIGN.md`, `README.md`, `CHANGELOG.md`, `.agents/README.md`, the skills, the guides, the tools, the scripts, CI, the templates, the open tasks, recent closed records and the tests. On Linux x86_64, `check_docs.py` passed on 105 files, `ruff` and both `mypy` runs passed, and `mutate.py --repo . --tests tests --workers auto` passed 967 tests in 39 s with verified provenance. Isolated scratch runs passed 760 tests (4 skipped) on Python 3.9 and 967 on Python 3.15, and scratch probes confirmed the `CHANGELOG.md` and `check_docs.py` defects. Nothing ran on macOS or live external services, and the review left the repository clean.

## Project review after v5.9.0

Reviewed on 30 December 2026 at `e52febc` on `main`, four commits above `v5.9.0` holding [T85](tasks/closed/T85.md), under the [project review skill](.agents/skills/project-review/SKILL.md). Gemini reviewed in the main session at high effort. The repository is healthy with no Blocking findings and all gates passing on Python 3.9 and 3.15.

### Findings after v5.9.0

- **Non-blocking — Dev-container migration prompt cites an unreleased `.agents/README.md` contract.** [prompts/dev-container-clis.md](prompts/dev-container-clis.md) requires only a release that holds `scripts/install-agent-clis.sh` (`v5.9.0`), while [T85](tasks/closed/T85.md)'s `GH_CONFIG_DIR` and mode `700` contract stays under `## Unreleased` in [CHANGELOG.md](CHANGELOG.md). Resolved by shipping the next release before dev-container migrations start.
- **Non-blocking — `mutate.py` treats an empty `MUTANTS = []` list as a passing run.** `run_mutants` checks `len(stale) == len(mutants)`, skips the baseline, writes `BASELINE none: every mutant is stale` and exits `0`. Tracked in [T86](tasks/closed/T86.md).
- **Non-blocking — `prompts/dev-container-clis.md` does not guard against `mkdir -p -m 700` preserving wider modes on existing volume directories.** A scratch probe showed `mkdir -p -m 700` leaves an existing `0o751` directory at `0o751`, whereas `install -d -m 700` tightens it to `0o700`. Tracked in [T87](tasks/open/T87.md).
- **Nit — `scripts/install-agent-clis.sh` lacks `curl` timeouts, and `.agents/README.md` omits its `curl` and `$HOME/.local/bin` assumptions.** Tracked in [T87](tasks/open/T87.md).
- **Nit — `AGENTS.md` omits `scripts/audit_tests.py` and `prompts/dev-container-clis.md` from `Documents`.** Tracked in [T88](tasks/closed/T88.md).

### Strategic proposals and dispositions after v5.9.0

1. **Split `.agents/README.md` into `.agents/conformance.md` and `.agents/dev-containers.md`, trim duplicated `--help` tool prose, and trim `WORKFLOW.md` for progressive disclosure ([D44](DESIGN.md#d44)).** Accepted on 30 December 2026 ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).
2. **Use generic `v1.2.3` example tags in `README.md` and `.agents/README.md`, and drop the example-tag checks from `scripts/release_check.py`.** Accepted on 30 December 2026 without adding a separate `prep_release.py` script ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).
3. **Add an active-architecture summary to `DESIGN.md`.** Accepted on 30 December 2026 ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).
4. **Keep [T36](tasks/open/T36.md) deferred and [T73](tasks/open/T73.md) open, and keep all 10 deferred findings in `tasks/TODO.md`.** Accepted on 30 December 2026.

The user also decided on 30 December 2026 that every new task in `tasks/open/` assumes a different agent in a fresh session will execute it, so it records self-contained context ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).

### Verification and limits after v5.9.0

The review read the governance documents, `DESIGN.md`, `README.md`, `CHANGELOG.md`, `.agents/README.md`, the skills, the guides, the tools, the scripts, CI, the templates, the open tasks, recent closed records, `prompts/dev-container-clis.md`, `tests/lineage.json` and the test suite. On Linux x86_64, `check_docs.py` passed on 107 files, `ruff` and both `mypy` runs passed, and `mutate.py --repo . --tests tests --workers auto` passed 974 tests in 32.71 s with verified provenance. Isolated scratch coverage gates passed 767 tests (4 skipped, 99.4% statement and 98.1% branch) on Python 3.9.25 and 974 tests (99.2% statement and 97.9% branch) on Python 3.15.2. Scratch probes confirmed the `mutate.py` empty-list and `mkdir -p -m 700` behaviors. Nothing ran on macOS, intermediate Python versions or live external services, and the review left the repository clean.

## Project review after v5.10.1

Reviewed on 1 January 2027 at `683f119` on `main`, 25 commits above `v5.10.1`, under the [project review skill](.agents/skills/project-review/SKILL.md). Gemini reviewed in the main session at high effort. The repository is healthy with no Blocking findings and all gates passing on Python 3.9 and 3.15.

### Findings after v5.10.1

- **Non-blocking — `dispatch.py` `parse_events` crashes with `AttributeError` on non-object JSON lines or non-object `error` and `item` fields.** A scratch probe confirmed that `null`, `123`, `"hi"`, or a string `error` raises an uncaught traceback instead of reporting the failure cause and log path. Tracked in [T98](tasks/open/T98.md).
- **Non-blocking — Commit `3f9f038` edited `tests/test_mutate.py` directly on `main` without gates or formal review.** Accepted without change on 1 January 2027 because the one-line tuple-to-list edit is trivial and passed full isolated gates.
- **Nit — `mutate.py` `advice()` reports `rejected` ahead of timeouts and unverified provenance.** A scratch probe confirmed that a rejected mutant that also times out or escapes provenance hides the timeout or provenance failure in its `advice:` line. Fixed in [T99](tasks/closed/T99.md).
- **Nit — `tasks/TODO.md` omits [T93](tasks/open/T93.md) from `Recommended order` and still gates the next release on [T87](tasks/open/T87.md).** Fixed in [T99](tasks/closed/T99.md).

### Strategic proposals and dispositions after v5.10.1

1. **Governance pruning on `WORKFLOW.md`.** On 1 January 2027, the user accepted removing the Honest verification section and kept the docstring requirement for older projects ([D59](DESIGN.md#d59), [T99](tasks/closed/T99.md)).
2. **Document CPython bytecode inspection as a runtime assumption in `mutate.py`.** Accepted on 1 January 2027 ([T99](tasks/closed/T99.md)).

### Verification and limits after v5.10.1

The review read the governance documents, `DESIGN.md`, `README.md`, `CHANGELOG.md`, `release.json`, `.agents/README.md`, `.agents/conformance.md`, and `.agents/dev-containers.md`. It also read the skills, the guides, the tools, the scripts, CI, the templates, the open tasks, recent closed records, `prompts/dev-container-clis.md`, and the `v5.10.1..HEAD` test diffs. On Linux x86_64, `check_docs.py` passed on 121 files, and `mutate.py --repo . --tests tests --workers auto` passed 1027 tests in 15.17 s with verified provenance. An isolated clone passed `scripts/run-gates.sh`, including `ruff` and `mypy` on 3.9 and 3.11+. Python 3.9.25 gave 771 passed and 4 skipped with 99.4% statement and 98.2% branch coverage, and Python 3.15.2 gave 1027 passed with 99.2% statement and 97.9% branch coverage. Scratch probes verified `release_check.lineage_result`, `release_check.uncited_steps`, `SyntaxError` reraise frames, `dispatch.parse_events`, and `mutate.advice`. Nothing ran on macOS, intermediate Python versions, or live external services, and the review left the repository clean.

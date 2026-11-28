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

The gate verifies that the application imports from the expected directory. It then checks percentages for the files pytest includes in its report. A consumer can configure pytest to measure a different package and still pass. This matters during migration because consumers change their coverage settings. [Coverage gate](check-coverage.sh) and [switch-over notes](tasks/closed/T1.md#switch-over-notes).

The probe used a temporary project named `example`. It contained an untouched function in `example`, one assignment in `other`, and a passing test that imported only `other`. With branch measurement enabled, pytest configured with `--cov=other`, and `COVERAGE_THRESHOLD=100`, the gate reported 100% statement coverage and exited 0.

Require the intended application sources in the measurement and preserve additional project-owned sources. Use the probe as a regression test. The gate should fail when the application goes untested and pass when the tests cover the required sources.

**Disposition:** validated by the same probe. [T2](tasks/closed/T2.md) fixed it.

### 3. Medium priority — Harness portability depends on Codex for review

The shared workflow promises harness independence. The review skill specifies a Codex subagent for Codex and the Codex CLI for every other harness. The CLI requires login and runs with sandbox and approval checks disabled. An adopter can discover this dependency at its first mandatory review. [Harness rules](WORKFLOW.md#scope-and-decisions), [reviewer selection](.agents/skills/adversarial-review/SKILL.md#reviewer-session), and [CLI arguments](.agents/tools/dispatch.py).

Decide whether every project needs a Codex reviewer. If so, document the prerequisite and host-access decision at installation. If projects may choose another reviewer, define the required inputs, independence and verdict. Check that a non-Codex adopter can identify its approved review path before starting work.

**Disposition:** Codex stays the reviewer of every project ([D12](DESIGN.md#d12)). [T5](tasks/closed/T5.md) documents the prerequisite and the host-access decision.

### 4. Medium priority — First installation leaves prerequisites undisclosed

In a temporary Git repository with an empty initial commit, installing the local tag succeeded. The offline integrity check passed. The generated configuration contained only the `sync` key. The installed documentation checker then reported 18 missing references, including the review profile, AGENTS.md and the task directories.

Projects own those files by design. The installation guide ends with running project gates, while the reusable instructions for preparing local files reside in a closed task. [Installation guide](README.md#install-or-update-a-release), [layout decision](DESIGN.md#d5), and [switch-over notes](tasks/closed/T1.md#switch-over-notes).

Move the reusable onboarding steps into the guide. Identify what a new consumer creates and what a migrating consumer preserves. Follow the guide in a minimal temporary consumer through the documentation check, gates and review-prompt preparation.

**Disposition:** validated by the same probe. [T5](tasks/closed/T5.md) writes the guide.

### 5. Medium priority — The tools assume one package at the repository root

Coverage derives the import name from the distribution name and expects its directory at the repository root. The review tools read a separate package setting. Changing that setting cannot make coverage accept a conventional `src/` layout or a different distribution and import name. The worktree runner also hard-codes four gate commands. The publisher already has its own gate exception. [Package decision](DESIGN.md#d7), [coverage gate](check-coverage.sh), [worktree runner](.agents/skills/adversarial-review/references/worktree_gates.py), and [publisher instructions](AGENTS.md).

Decide which layouts the framework supports. For the original project layout, state the prerequisites together in the installation guide. For broader support, declare source roots once and verify a consumer whose distribution and import names differ under `src/`.

**Disposition:** the root-package layout is the only one supported ([D13](DESIGN.md#d13)). [T5](tasks/closed/T5.md) states its prerequisites. [T3](tasks/closed/T3.md) and [T4](tasks/closed/T4.md) remove the hard-coded gates and the publisher's exception.

### 6. Low priority — The dependency updater promises a direct PyPI connection

The tool reference says updates contact PyPI directly. The script invokes `uv lock` and `uv sync --locked` without selecting an index. Its commands leave index selection to uv configuration. [Update instructions](.agents/README.md#updating-dependencies) and [update script](update-dependencies.sh).

Decide who owns index selection. If direct PyPI access is required, enforce the choice and test it with a configured mirror and a stubbed command. Otherwise, document how the script inherits the project's uv settings.

**Disposition:** the project's uv settings select the index ([D14](DESIGN.md#d14)). [T6](tasks/closed/T6.md) corrected the documentation.

## Design choices that could simplify the framework

1. **Let each project own one gate command.** The [workflow](WORKFLOW.md#validation-and-review), [tool reference](.agents/README.md#the-review-tools) and [worktree runner](.agents/skills/adversarial-review/references/worktree_gates.py) repeat the four-command policy. CI and worktree validation could call one project-owned entry point. The existing commands could serve as the default for the original consumers.
2. **Prefer committed candidates for independent review.** A work-branch commit identifies the content, supports a base-to-tip comparison and lets another machine retrieve the candidate once the commit is available there. Projects that need concurrent work on uncommitted candidates could retain the freeze and comparison procedure. Scratch isolation for tests and mutants still applies. [Parallel review procedure](https://github.com/liboyin/agent-workflow-common/blob/v1.0.0/.agents/skills/adversarial-review/references/parallel-candidates.md).
3. **Prepare upgrades in a disposable clean clone.** An upgrade commit could go through normal Git review. This would reduce the local states the installer must handle, at the cost of a different upgrade procedure and a separate first-adoption migration. Keep the existing protections while installation into a developer's checkout remains supported. [Replacement guarantees](DESIGN.md#d3) and [installer](.agents/tools/sync.py).

Dispositions of the design choices:

1. Accepted as [D10](DESIGN.md#d10), with `run-gates.sh` as the command in every project. [T3](tasks/closed/T3.md) implements it.
2. Accepted as [D11](DESIGN.md#d11), without the freeze for uncommitted work. [T4](tasks/closed/T4.md) implements it.
3. Deferred until a few projects have used the framework. [T7](tasks/open/T7.md) holds it.

## Verification and limits

The assessment checked the publisher's documents, tool implementations and release manifest. The publisher's documentation check passed across 17 files before this report. The installation and coverage probes used temporary directories. The assessment did not run the full Python matrix, dispatch a live reviewer or access sibling project checkouts.

The earlier release record documents successful installation and offline integrity checks in clones of all four original projects. It leaves each consumer's gates for its switch-over. [Recorded migration evidence](tasks/closed/T1.md#dry-run).

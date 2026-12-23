# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, the index of open tasks and the index of deferred findings. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [v1.0.0 review](../project-reviews.md#findings-and-acceptance-checks) produced T2 to T12, and the [pre-v2.0.0 review](../project-reviews.md#project-review-before-v200) produced T13 to T17. `v2.0.0` shipped on 28 November 2026. On 29 November 2026, `v3.0.0` shipped with [T17](closed/T17.md), [T19](closed/T19.md) to [T22](closed/T22.md) and [T24](closed/T24.md) to [T27](closed/T27.md), `v3.0.1` shipped with [T32](closed/T32.md), and `v4.0.0` shipped with [T29](closed/T29.md) and [T33](closed/T33.md) to [T35](closed/T35.md). On 30 November 2026, `v4.1.0` shipped with [T30](closed/T30.md), [T31](closed/T31.md) and [T37](closed/T37.md) to [T39](closed/T39.md). On 4 December 2026, `v5.0.0` shipped with [T40](closed/T40.md), [T28](closed/T28.md), [T41](closed/T41.md) and [T42](closed/T42.md), which moved project scripts to `scripts/`. [T43](closed/T43.md) prepared it.

`v5.1.0` shipped with [T44](closed/T44.md), [D39](../DESIGN.md#d39) and [T45](closed/T45.md), which prepared it. `v5.2.0` shipped with [T46](closed/T46.md) and [T47](closed/T47.md). `v5.3.0` shipped with [T48](closed/T48.md) to [T51](closed/T51.md), and [T52](closed/T52.md) prepared it. `v5.3.1` shipped with [T53](closed/T53.md) to [T55](closed/T55.md), and [T56](closed/T56.md) prepared it. `v5.4.0` shipped with [T57](closed/T57.md) to [T62](closed/T62.md), and [T63](closed/T63.md) prepared it.

`v5.5.0` shipped with [T65](closed/T65.md), and [T67](closed/T67.md) prepared it. `v5.5.1` shipped with [T68](closed/T68.md), and [T69](closed/T69.md) prepared it. `v5.5.2` ships with a clarification of the project-review skill, and [T70](closed/T70.md) prepared it.

1. Switch the remaining projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) and its [lessons](closed/T1.md#lessons-of-the-first-switch-over) hold the specifics.
2. Update the switched-over projects to `v5.5.2`, with the update steps in [CHANGELOG.md](../CHANGELOG.md).

[T7](open/T7.md) (upgrades in a clean clone), [T23](open/T23.md) (revisit the package setting after macOS deployment) and [T36](open/T36.md) (check the values in a worktree record) wait for their revisit triggers. [T73](open/T73.md) (shared tools for Swift and TypeScript) waits until a project in one of these languages installs the guides.

## Shared constraints

- Projects receive changes to synced files through a release.
- The user reviews the diff of every rule-changing edit to a [governance file](../WORKFLOW.md#governance-files) before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T23](open/T23.md) — Low, deferred. Revisit the package setting after deployment on the macOS project.
- [T36](open/T36.md) — Low, deferred. Check the values in a worktree record.
- [T64](open/T64.md) — Low. Drop the old fragment when a heading becomes a whole file.
- [T73](open/T73.md) — Low. Share coverage and mutation tools for Swift and TypeScript.

## Deferred findings

Each line is a review finding that a record deferred and that no open task holds, with its revisit trigger. [README.md](README.md#defer-a-task-or-accept-it-without-change) says when a line is added and removed.

- `land` still reads repo-local `hook.*.event` configuration on Git 2.56, because `git branch` needs the repository's configuration. [T14](closed/T14.md#review-verdict), finding 1. Trigger: Git adds a flag that disables hooks, or a project uses hooks in its repository configuration.
- An inherited `GIT_LITERAL_PATHSPECS=1` disables pathspec magic in `sync.py`. [T19](closed/T19.md#review-verdict), review finding 1. Trigger: a project sets it.
- `tests/check_repo_coverage.py` takes the first `--cov-fail-under` in `pyproject.toml`, even in a comment. [T19](closed/T19.md#review-verdict), review finding 2. Trigger: `pyproject.toml` gains a second occurrence.
- No committed wrapper test isolates a failure of branch coverage alone in one file. [T19](closed/T19.md#review-verdict), review finding 3. Trigger: the next edit to `tests/test_repo_coverage.py`.
- `land --remove` removes the caller's path, not the prepared root, and prints no `LANDED` line if that removal fails. [T24](closed/T24.md#review-verdict), review finding 1. Trigger: a removal fails on a subdirectory or a locked worktree.
- `tests/test_dispatch.py` checks only the opening phrase of the no-rerun instruction. [T24](closed/T24.md#review-verdict), review finding 2. Trigger: a change to the wording of that instruction.
- The slash rule of `check_docs.py` flags an extensionless path with a hyphen, such as `hooks/pre-commit`, outside backticks. [T25](closed/T25.md#review-verdict), review finding 1. Trigger: a false positive that backticks cannot avoid.
- A `mutate.py` batch that mixes a mutant without a test selection and one with a selection runs its baseline on the selected tests only. A test that already fails can then read as a kill. [T51](closed/T51.md), review finding 10. Trigger: the next change to how `run_mutants` selects its baseline.
- `check_docs.classify` approximates CommonMark's containers. A heading that returns from a nested list item to its parent's content margin is measured before the nested item closes, so `close_task.py` can rewrite a link in indented code right after it. [T53](closed/T53.md), finding 1 of the fourth assessment. Trigger: a report of another misread container, or the next change to `classify`.
- `scripts/release_check.py prep` matches the exact phrase `Update the switched-over projects to \`vX.Y.Z\`` in `tasks/TODO.md`, so rewording that instruction could hide a stale target. [T44](closed/T44.md#review-and-evidence), finding 5. Trigger: rewording of the upgrade step in `tasks/TODO.md` or the next edit to `prep_checks`.

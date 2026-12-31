# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, the index of open tasks and the index of deferred findings. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

1. Switch the remaining projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) and its [lessons](closed/T1.md#lessons-of-the-first-switch-over) hold the specifics.
2. Update the switched-over projects to `v5.10.1`, with the update steps in [CHANGELOG.md](../CHANGELOG.md).
3. Complete [T86](open/T86.md), [T87](open/T87.md), and [T88](open/T88.md), and prepare the next release in the candidate of the last change ([D49](../DESIGN.md#d49)), before the dev-container migrations start.
4. Move the dev containers to `scripts/install-agent-clis.sh` with the [migration prompt](../prompts/dev-container-clis.md), in its order. The user starts each one.

[T36](open/T36.md) (check the values in a worktree record) waits for its revisit trigger. [T73](open/T73.md) (shared tools for Swift and TypeScript) waits until a project in one of these languages installs the guides. [CHANGELOG.md](../CHANGELOG.md) holds what each release shipped.

## Shared constraints

- Projects receive changes to synced files through a release.
- The user reviews the diff of every rule-changing edit to a [governance file](../WORKFLOW.md#governance-files) before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T92](open/T92.md) — Medium. Make randomized test order the default in the TypeScript guide.
- [T94](open/T94.md) — Medium. Say why a dispatched review ended without a report.
- [T95](open/T95.md) — Medium. Let the reviewer propose a better architecture.
- [T86](open/T86.md) — Low. Refuse an empty MUTANTS list in `mutate.py`.
- [T87](open/T87.md) — Low. Harden dev-container CLI installer and migration prompt.
- [T88](open/T88.md) — Low. List `scripts/audit_tests.py` and `prompts/dev-container-clis.md` in `AGENTS.md`.
- [T93](open/T93.md) — Low. Keep dev dependencies when `update-dependencies.sh` runs with `default-groups` empty.
- [T96](open/T96.md) — Low. Accept a `SyntaxError` that the tested code raises on purpose.
- [T97](open/T97.md) — Low. Approve a decision and its DESIGN text in one question.
- [T36](open/T36.md) — Low, deferred. Check the values in a worktree record.
- [T73](open/T73.md) — Low. Share coverage and mutation tools for Swift and TypeScript.

## Deferred findings

Each line is a review finding that a record deferred and that no open task holds, with its revisit trigger. [README.md](README.md#defer-a-task-or-accept-it-without-change) says when a line is added and removed.

- `land` still reads repo-local `hook.*.event` configuration on Git 2.56, because `git branch` needs the repository's configuration. [T14](closed/T14.md#review-verdict), finding 1. Trigger: Git adds a flag that disables hooks, or a project uses hooks in its repository configuration.
- An inherited `GIT_LITERAL_PATHSPECS=1` disables pathspec magic in `sync.py`. [T19](closed/T19.md#review-verdict), review finding 1. Trigger: a project sets it.
- `tests/check_repo_coverage.py` takes the first `--cov-fail-under` in `pyproject.toml`, even in a comment. [T19](closed/T19.md#review-verdict), review finding 2. Trigger: `pyproject.toml` gains a second occurrence.
- `land --remove` removes the caller's path, not the prepared root, and prints no `LANDED` line if that removal fails. [T24](closed/T24.md#review-verdict), review finding 1. Trigger: a removal fails on a subdirectory or a locked worktree.
- `tests/test_dispatch.py` checks only the opening phrase of the no-rerun instruction. [T24](closed/T24.md#review-verdict), review finding 2. Trigger: a change to the wording of that instruction.
- The slash rule of `check_docs.py` flags an extensionless path with a hyphen, such as `hooks/pre-commit`, outside backticks. [T25](closed/T25.md#review-verdict), review finding 1. Trigger: a false positive that backticks cannot avoid.
- A `mutate.py` batch that mixes a mutant without a test selection and one with a selection runs its baseline on the selected tests only. A test that already fails can then read as a kill. [T51](closed/T51.md), review finding 10. Trigger: the next change to how `run_mutants` selects its baseline.
- `check_docs.classify` approximates CommonMark's containers. A heading that returns from a nested list item to its parent's content margin is measured before the nested item closes, so `close_task.py` can rewrite a link in indented code right after it. [T53](closed/T53.md), finding 1 of the fourth assessment. Trigger: a report of another misread container, or the next change to `classify`.
- `mutate.py` gives no crash warning if a test changes the directory before it runs a script by a relative path. [T79](closed/T79.md#review-and-evidence), finding 1 of the second assessment. Trigger: a project's tests do this, or the next change to `_crash_line`.
- `close_task.py` overwrites Markdown files in place instead of atomically via `common.write_atomic`. [T84](closed/T84.md), from the [project review before v5.9.0](../project-reviews.md#findings-before-v590). Trigger: the next edit to `close_task.py`, or a report of a truncated Markdown file.
- `tests/lineage.json` omits four changed parametrized pytest cases in `tests/test_release_check.py` (`readme-tag`, `tools-tag`, `missing-tools-tag`, and `install-step-not-in-readme`). `scripts/audit_tests.py` and `release_check.py` track AST function-level IDs only. [T89](closed/T89.md), review finding 4. Trigger: `scripts/audit_tests.py` and `scripts/release_check.py` are extended to track parametrized case IDs.

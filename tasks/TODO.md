# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [v1.0.0 review](../project-reviews.md#findings-and-acceptance-checks) produced T2 to T12, all now closed. The [pre-v2.0.0 review](../project-reviews.md#project-review-before-v200) produced T13 to T17, shaped by [D21](../DESIGN.md#d21) to [D24](../DESIGN.md#d24). Finish T13 to T16 before tagging `v2.0.0`.

1. [T13](open/T13.md): remove retired `snapshot.py` before `v2.0.0`.
2. [T14](open/T14.md): harden `mutate.py`, `dispatch.py`, `worktree_gates.py`, `run-gates.sh` and `tests/test_sync.py`.
3. [T15](open/T15.md): add `--base` to `check_docs.py` and run it in `run-gates.sh` and CI.
4. [T16](open/T16.md): update `templates/`, adoption prerequisites and stale documentation.
5. Release `v2.0.0`, as [README](../README.md#make-a-release) describes.
6. Switch the projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) hold each project's specifics.

[T7](open/T7.md) (upgrades in a clean clone) and [T17](open/T17.md) (Python coverage gate and `package` key) wait for their revisit triggers.

## Shared constraints

- Each task changes synced files, so a project receives it only through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md, `.agents/review-profile.md` and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T13](open/T13.md) — Medium. Remove retired `snapshot.py` before `v2.0.0`.
- [T14](open/T14.md) — High. Harden `mutate.py`, `dispatch.py`, `worktree_gates.py`, `run-gates.sh` and sync tests.
- [T15](open/T15.md) — Medium. Add `--base` to `check_docs.py` and run it in `run-gates.sh` and CI.
- [T16](open/T16.md) — Medium. Update templates, adoption prerequisites and stale documentation for `v2.0.0`.
- [T17](open/T17.md) — Low, deferred. Replace `check-coverage.sh` with a Python tool and revisit `package` configuration.

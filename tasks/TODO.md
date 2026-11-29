# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [v1.0.0 review](../project-reviews.md#findings-and-acceptance-checks) produced T2 to T12, the [pre-v2.0.0 review](../project-reviews.md#project-review-before-v200) produced T13 to T17, and `v2.0.0` shipped on 28 November 2026. For `v3.0.0`, [T17](closed/T17.md), [T19](closed/T19.md) to [T22](closed/T22.md), [T24](closed/T24.md) and [T25](closed/T25.md) are closed pending release.

1. Release `v3.0.0`, as [README](../README.md#make-a-release) describes.
2. Switch the projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) hold each project's specifics.

[T7](open/T7.md) (upgrades in a clean clone) and [T23](open/T23.md) (revisit `package` key after Python 3.9) wait for their revisit triggers.

## Shared constraints

- Each task changes synced files, so a project receives it only through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md, `.agents/review-profile.md` and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T23](open/T23.md) — Low, deferred. Revisit `agent-workflow.json`'s `package` key after dropping Python 3.9.

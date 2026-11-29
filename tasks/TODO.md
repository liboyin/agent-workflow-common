# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [v1.0.0 review](../project-reviews.md#findings-and-acceptance-checks) produced T2 to T12, the [pre-v2.0.0 review](../project-reviews.md#project-review-before-v200) produced T13 to T17, and `v2.0.0` shipped on 28 November 2026. For `v3.0.0`, [T17](closed/T17.md), [T19](closed/T19.md) to [T22](closed/T22.md), [T24](closed/T24.md) and [T25](closed/T25.md) are closed pending release.

1. Consider the proposed pre-tag fixes, [T26](open/T26.md) and [T27](open/T27.md). The [v3 release review](../project-reviews.md#proposed-work-for-the-first-deployment) lists the other proposals.
2. Release `v3.0.0`, as [README](../README.md#make-a-release) describes.
3. Switch the projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) hold each project's specifics.

[T7](open/T7.md) (upgrades in a clean clone) and [T23](open/T23.md) (revisit the package setting after macOS deployment) wait for their revisit triggers.

## Shared constraints

- Projects receive changes to synced files through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md, `.agents/review-profile.md` and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T23](open/T23.md) — Low, deferred. Revisit the package setting after deployment on the macOS project.
- [T26](open/T26.md) — High, proposed. Stop timed-out mutation processes.
- [T27](open/T27.md) — High, proposed. Correct the installer safety contract.
- [T28](open/T28.md) — Medium, proposed. Check committed prose against the candidate base.
- [T29](open/T29.md) — Medium, proposed. Keep reviewer tools from writing bytecode.
- [T30](open/T30.md) — Medium, proposed. Align review instructions and mutation evidence.
- [T31](open/T31.md) — Low, proposed. Share the coverage calculation.

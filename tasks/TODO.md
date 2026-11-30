# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [v1.0.0 review](../project-reviews.md#findings-and-acceptance-checks) produced T2 to T12, and the [pre-v2.0.0 review](../project-reviews.md#project-review-before-v200) produced T13 to T17. `v2.0.0` shipped on 28 November 2026. On 29 November 2026, `v3.0.0` shipped with [T17](closed/T17.md), [T19](closed/T19.md) to [T22](closed/T22.md) and [T24](closed/T24.md) to [T27](closed/T27.md), `v3.0.1` shipped with [T32](closed/T32.md), and `v4.0.0` shipped with [T29](closed/T29.md) and [T33](closed/T33.md) to [T35](closed/T35.md). `v4.1.0` ships with [T37](closed/T37.md) and [T38](closed/T38.md), the accepted follow-ups from the [v4.0.0 review](../project-reviews.md#project-review-of-v300-to-v400), and with [T30](closed/T30.md) and [T31](closed/T31.md).

`v4.1.0` also includes [T39](closed/T39.md), which fixes mutation evidence findings from its pre-release review.

1. Switch the remaining projects over with the [adoption guide](../README.md#switch-over-a-project-with-its-own-copies). The [switch-over notes of T1](closed/T1.md#switch-over-notes) and its [lessons](closed/T1.md#lessons-of-the-first-switch-over) hold the specifics.
2. Consider [T28](open/T28.md) and [T36](open/T36.md) for the next release.

[T7](open/T7.md) (upgrades in a clean clone) and [T23](open/T23.md) (revisit the package setting after macOS deployment) wait for their revisit triggers.

## Shared constraints

- Projects receive changes to synced files through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md, `.agents/review-profile.md` and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T23](open/T23.md) — Low, deferred. Revisit the package setting after deployment on the macOS project.
- [T28](open/T28.md) — Medium, proposed. Check committed prose against the candidate base.
- [T36](open/T36.md) — Low, proposed. Check the types of the review marks in a worktree record.

# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [framework review](../project-reviews.md) of `v1.0.0` produced T2 to T7, and the user's decisions D10 to D14 in [DESIGN](../DESIGN.md#5-decisions-for-the-next-release) shape them. Finish T2 to T6 before any project switches over.

1. T2 (coverage gate) is closed: [its record](closed/T2.md).
2. T3 (`run-gates.sh`) and T4 (committed review ranges) are closed: [T3's record](closed/T3.md) and [T4's record](closed/T4.md).
3. Prioritize T8 (landing the reviewed range). T9 (follow-up range), T10 (worktree verification) and T11 (guard policy) can proceed independently. Align the T5 adoption guide with the resulting interfaces. T6 (dependency update) can land at any time.
4. Release the next version, as [README](../README.md#make-a-release) describes. T4 changes the CLI of `worktree_gates.py` and `dispatch.py`, so the version number states that.
5. Switch the projects over with the guide of T5. The [switch-over notes of T1](closed/T1.md#switch-over-notes) hold each project's specifics.

T7 (upgrades in a clean clone) waits for its revisit trigger.

## Shared constraints

- Each task changes synced files, so a project receives it only through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T5](open/T5.md) — Medium. Write the adoption guide, with its prerequisites (D12, D13).
- [T6](open/T6.md) — Low. Document that the dependency update inherits uv's index settings (D14).
- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.
- [T8](open/T8.md) — High. Land the prepared range and its evidence together.
- [T9](open/T9.md) — Medium. Bind each follow-up to the previously assessed tip.
- [T10](open/T10.md) — Medium. Verify the same prepared reviewer worktree before and after review.
- [T11](open/T11.md) — Medium. Clarify which workflow failures need a guard.

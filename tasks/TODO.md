# TODO — Open work

This file holds the recommended order, the constraints that several tasks share, and the index of open tasks. [README.md](README.md) owns how tasks are recorded, bounded and closed.

## Recommended order

The [framework review](../project-reviews.md) of `v1.0.0` produced T2 to T7, and the user's decisions D10 to D14 in [DESIGN](../DESIGN.md#5-decisions-for-the-next-release) shape them. Finish T2 to T6 before any project switches over.

1. T2 (coverage gate). It is independent of the others.
2. T3 (`run-gates.sh`), then T4 (committed review ranges), which runs the gate command that T3 defines.
3. T5 (adoption guide), which describes the results of T3 and T4. T6 (dependency update) can land at any time.
4. Release the next version, as [README](../README.md#make-a-release) describes. T4 changes the CLI of `worktree_gates.py` and `dispatch.py`, so the version number states that.
5. Switch the projects over with the guide of T5. The [switch-over notes of T1](closed/T1.md#switch-over-notes) hold each project's specifics.

T7 (upgrades in a clean clone) waits for its revisit trigger.

## Shared constraints

- Each task changes synced files, so a project receives it only through a release.
- WORKFLOW.md, STYLE.md, AGENTS.md and the skill files are governance files. The user reviews their diff before the commit.
- The projects in `~/Code` stay read-only. Tests and probes build their repositories under temporary directories.

## Open tasks

- [T2](open/T2.md) — High. Make the coverage gate measure the application.
- [T3](open/T3.md) — Medium. Let each project own one gate command, run-gates.sh (D10).
- [T4](open/T4.md) — High. Review committed candidates from a base to a tip (D11).
- [T5](open/T5.md) — Medium. Write the adoption guide, with its prerequisites (D12, D13).
- [T6](open/T6.md) — Low. Document that the dependency update inherits uv's index settings (D14).
- [T7](open/T7.md) — Low, deferred. Prepare upgrades in a disposable clean clone.

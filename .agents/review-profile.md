# Review Profile

This file names the review focus areas and the scratch-copy safety rules of `agent-workflow-common`. The [review skill](skills/adversarial-review/SKILL.md) tells the reviewer to read it. It is local to this repository, and a sync never installs it in a project.

## Focus areas

- Data loss in `sync.py`: each removal and replacement of a project's file, and the refusals that protect uncommitted and untracked work.
- Path containment: a path from a release, a manifest or a preparation record that could lead outside the project, the worktree or the copy.
- The landing: a commit that reaches `main` with content that the review did not assess, or a review that read another tree than the gates.
- The offline check: a project whose synced files differ from their release, but which `sync.py --check` still passes.
- Content in a synced file that is specific to one project. Every project receives the same bytes.
- Python 3.9 compatibility, and the standard-library rule for the tools that a project runs on the host.
- Tests that can pass for the wrong reason, such as a stub that never runs or a fixture that hides the real behavior.
- The changelog entry: a published change without a line under `## Unreleased`, or a change that a project must make to its own files without an update step.

## Risk appetite

[D17](../DESIGN.md#d17) and [D20](../DESIGN.md#d20) decide which mistakes the tools guard against. Classify a finding with them:

- A finding is Blocking only if a realistic use can certify the wrong work, land unreviewed changes or destroy unique data. A synced file that differs from its release counts too.
- A finding that needs an unusual environment is at most Non-blocking, unless DESIGN names the case.
- Unusual environments include path names that are not UTF-8, and special files. So do Git filters and diff drivers on files that no release manages, and the repository states that D17 lists.
- A visible failure that a rerun repairs after a fix is at most Non-blocking, unless it breaks the gates on a supported platform. D17 often makes it no finding. An example is a command that stops with status 2 and names its cause.
- `check_docs.py` is a check for the main agent, and it guards no landing. Its findings are rarely Blocking.

## Scratch-copy safety

- A scratch run MUST NOT read or write a project checkout, such as a sibling in `~/Code`. Every repository that a test uses lives under its own temporary directory.
- A probe or a mutant of `sync.py` MUST use a temporary project and a local release source. It never reaches GitHub.
- A mutant that weakens a refusal in `sync.py` or `worktree_gates.py` can delete or overwrite files. Give it only the tests whose repositories live under their own `tmp_path`.
- Never run the real Codex CLI from a scratch run.

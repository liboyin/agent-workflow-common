# Writing tests

This file owns the conventions for the tests of this repository. [WORKFLOW.md](../WORKFLOW.md#tests) and [AGENTS.md](../AGENTS.md) own the rules that they apply.

## Layout

- Each published script has one test file, named after it, such as `test_sync.py` for `sync.py`.
- A test loads a script by its file path, because the scripts are not a package.
- [review_repo.py](review_repo.py) builds the owned repository that the tests of the review tools share.

## Owned state

- Each test builds every repository that it uses under its own `tmp_path`. It never reads a project checkout.
- [conftest.py](conftest.py) hides the inherited Git configuration from every test, and from every git process that the code under test starts.
- It also removes `CHECK_DOCS_BASE`, which `worktree_gates.py prepare` sets for this repository's own gates and which no owned repository holds.
- A test runs a shell script through the `run_shell_script` fixture. The script sees an environment built from scratch, with an owned home and an owned temporary directory.
- A test that needs a release source creates a local repository and passes its path. No test reaches GitHub.
- A stub replaces each external command, such as the Codex CLI, `gh`, `uv`, mypy or ruff. The stub records its arguments for the test to check.

## Python versions

- A test of a file whose minimum Python is newer than 3.9 skips below that minimum, and the skip names the reason.
- Coverage leaves out such a file below its minimum. `scripts/run-gates.sh` and CI set `COVERAGE_OMIT_BELOW_3_11` for `mutate.py` and `COVERAGE_OMIT_CHECK_COVERAGE` for `check_coverage.py`.

#! /bin/bash
# The local gate, which runs what CI runs (.github/workflows/CI.yaml) on the oldest and the newest
# supported Python, fast static checks first:
#   - ruff on the newest Python, whose target version comes from requires-python;
#   - check_docs.py on Python 3.9;
#   - mypy on Python 3.9 (for 3.9 tools) and on the newest Python targeting 3.11 (for 3.11+ tools);
#   - pytest with the 90% coverage gate on Python 3.9 and on the newest stable Python.
#
# Usage: scripts/run-gates.sh
# Each Python has its own venv, created by uv from uv.lock: .venv for 3.9 (.python-version), and
# .venv-newest for the newest. In a linked worktree (such as worktree_gates.py prepare's temporary
# gate worktree), venvs are cached by uv.lock's SHA-256 under XDG_CACHE_HOME when writable so
# repeated preparations do not rebuild both environments from scratch. Below 3.11, mutate.py and
# check_coverage.py are left out of the coverage measurement, because they need Python 3.11 and
# their tests skip below it.
set -euo pipefail
# An active venv or a dev container's UV_PROJECT_ENVIRONMENT would point uv at another project's
# environment, which uv would then rebuild on Python 3.9. Each step names its own venv instead.
unset VIRTUAL_ENV

# An exported CDPATH would resolve the relative scripts/.. in another directory.
CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

newest=3.15
venv_39=.venv
venv_newest=.venv-newest
if [ -f .git ] && [ -f uv.lock ]; then
    lock_hash=$(
        if command -v sha256sum >/dev/null 2>&1; then
            sha256sum uv.lock | awk '{print $1}'
        elif command -v shasum >/dev/null 2>&1; then
            shasum -a 256 uv.lock | awk '{print $1}'
        fi
    )
    if [ -n "$lock_hash" ]; then
        cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/agent-workflow-common/venvs/$lock_hash"
        if mkdir -p "$cache_dir" 2>/dev/null && [ -w "$cache_dir" ]; then
            venv_39="$cache_dir/py3.9"
            venv_newest="$cache_dir/py$newest"
        fi
    fi
fi
export UV_PROJECT_ENVIRONMENT="$venv_39"

echo "== ruff on Python $newest"
UV_PROJECT_ENVIRONMENT="$venv_newest" uv run --locked --python "$newest" ruff check .
echo '== check_docs on Python 3.9'
uv run --locked --python 3.9 .agents/tools/check_docs.py
echo '== mypy on Python 3.9'
uv run --locked --python 3.9 mypy --python-version 3.9
echo "== mypy on Python $newest (3.11+ tools)"
UV_PROJECT_ENVIRONMENT="$venv_newest" uv run --locked --python "$newest" mypy --python-version 3.11 .agents/tools/check_coverage.py .agents/skills/adversarial-review/references/mutate.py
echo '== pytest on Python 3.9'
COVERAGE_OMIT_BELOW_3_11='*/references/mutate.py' COVERAGE_OMIT_CHECK_COVERAGE='*/tools/check_coverage.py' uv run --locked --python 3.9 python tests/check_repo_coverage.py
echo "== pytest on Python $newest"
UV_PROJECT_ENVIRONMENT="$venv_newest" uv run --locked --python "$newest" python tests/check_repo_coverage.py
echo 'run-gates: every gate passed'

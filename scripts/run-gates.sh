#! /bin/bash
# The local gate, which runs what CI runs (.github/workflows/CI.yaml) on the oldest and the newest
# supported Python:
#   - pytest with the 90% coverage gate on Python 3.9 and on the newest stable Python;
#   - mypy on Python 3.9 (for 3.9 tools) and on the newest Python targeting 3.11 (for 3.11+ tools);
#   - ruff on the newest Python, whose target version comes from requires-python.
#   - check_docs.py on Python 3.9.
#
# Usage: scripts/run-gates.sh
# Each Python has its own venv, created by uv from uv.lock: .venv for 3.9 (.python-version), and
# .venv-newest for the newest. Below 3.11, mutate.py and check_coverage.py are left out of the
# coverage measurement, because they need Python 3.11 and their tests skip below it.
set -euo pipefail
# An active venv or a dev container's UV_PROJECT_ENVIRONMENT would point uv at another project's
# environment, which uv would then rebuild on Python 3.9. Each step names its own venv instead.
unset VIRTUAL_ENV
export UV_PROJECT_ENVIRONMENT=.venv

# An exported CDPATH would resolve the relative scripts/.. in another directory.
CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

newest=3.15

echo '== pytest on Python 3.9'
COVERAGE_OMIT_BELOW_3_11='*/references/mutate.py' COVERAGE_OMIT_CHECK_COVERAGE='*/tools/check_coverage.py' uv run --locked --python 3.9 python tests/check_repo_coverage.py
echo '== mypy on Python 3.9'
uv run --locked --python 3.9 mypy --python-version 3.9
echo "== mypy on Python $newest (3.11+ tools)"
UV_PROJECT_ENVIRONMENT=.venv-newest uv run --locked --python "$newest" mypy --python-version 3.11 .agents/tools/check_coverage.py .agents/skills/adversarial-review/references/mutate.py
echo "== pytest on Python $newest"
UV_PROJECT_ENVIRONMENT=.venv-newest uv run --locked --python "$newest" python tests/check_repo_coverage.py
echo "== ruff on Python $newest"
UV_PROJECT_ENVIRONMENT=.venv-newest uv run --locked --python "$newest" ruff check .
echo '== check_docs on Python 3.9'
uv run --locked --python 3.9 .agents/tools/check_docs.py
echo 'run-gates: every gate passed'

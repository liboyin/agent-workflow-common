#! /bin/bash
# The local gate, which runs what CI runs (.github/workflows/CI.yaml) on the oldest and the newest
# supported Python:
#   - pytest with the 100% coverage gate on Python 3.9 and on the newest stable Python;
#   - mypy on Python 3.9, because the mypy releases that run on the newest Python cannot target 3.9;
#   - ruff on the newest Python, whose target version comes from requires-python.
#
# Usage: ./run-gates.sh
# Each Python has its own venv, created by uv from uv.lock: .venv for 3.9 (.python-version), and
# .venv-newest for the newest. Below 3.11, mutate.py is left out of the coverage measurement,
# because it needs Python 3.11 and its tests skip below it.
set -euo pipefail
unset VIRTUAL_ENV

cd "$(dirname "${BASH_SOURCE[0]}")"

newest=3.15

echo '== pytest on Python 3.9'
COVERAGE_OMIT_BELOW_3_11='*/references/mutate.py' uv run --locked --python 3.9 pytest
echo '== mypy on Python 3.9'
uv run --locked --python 3.9 mypy
echo "== pytest on Python $newest"
UV_PROJECT_ENVIRONMENT=.venv-newest uv run --locked --python "$newest" pytest
echo "== ruff on Python $newest"
UV_PROJECT_ENVIRONMENT=.venv-newest uv run --locked --python "$newest" ruff check .
echo '== check_docs on Python 3.9'
uv run --locked --python 3.9 .agents/tools/check_docs.py
echo 'run-gates: every gate passed'

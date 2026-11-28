#! /bin/bash
# Run the test suite and enforce the coverage policy that AGENTS.md delegates to this script:
# statement and branch coverage must each reach the threshold for every measured file and for the
# project as a whole. coverage.py reports line coverage as statement coverage, so the two are one
# check here. pytest's own --cov-fail-under only guards the project total, which is why per-file
# enforcement lives here instead of in pyproject.toml.
#
# The measurement always includes the package: the gate passes --cov=<package> to pytest before the
# caller's options, and pytest-cov keeps every other --cov source that the project's options name.
# The gate then requires every module of the package in the report, because a bare --cov, an omit
# pattern or --cov-reset can still drop one. A module is a .py file under the package directory whose
# name, and each directory name between, is a Python identifier. The gate refuses a symlinked
# directory in the package, a symlink whose target it cannot inspect, and a directory that it cannot list.
# It also refuses a report without branch data, which needs branch = true under [tool.coverage.run].
#
# Usage: ./check-coverage.sh [pytest options...]
# Extra arguments are forwarded to pytest. Selecting a subset of tests makes the per-file gate
# meaningless, so pass options (e.g. -x, -q), not test paths.
#
# Environment:
#   COVERAGE_THRESHOLD  Minimum percentage per file and for the total, from 0 to 100 inclusive.
#                       Defaults to 80 when unset or empty; an invalid value fails before pytest runs.
#
# Run from the repository root: the gate also refuses to run unless python3 matches the version
# that .python-version pins and the package resolves to this tree's. The package is the project name
# in pyproject.toml with dashes replaced by underscores, so this script is the same in every project.
# It needs Python 3.11 or later, for python3 -P and tomllib.
#
# This file is synced from agent-workflow-common; .agents/README.md describes it. Change it there.
set -uo pipefail

threshold="${COVERAGE_THRESHOLD:-80}"
# Reject an unusable threshold before running the suite: NaN compares false against every
# percentage, and an out-of-range value makes the per-file comparisons pass or fail vacuously.
python3 - "$threshold" <<'PY' || exit 1
"""Exit with a message unless the threshold is a number in [0, 100]."""
import sys

raw_threshold = sys.argv[1]
try:
    threshold = float(raw_threshold)
except ValueError:
    threshold = float('nan')
# The chained comparison is false for NaN and both infinities, so it also enforces finiteness.
if not 0 <= threshold <= 100:
    sys.exit(f"check-coverage: COVERAGE_THRESHOLD must be a number from 0 to 100, got {raw_threshold!r}")
PY

# Run the suite only on the interpreter the repository pins. A dev container built before a
# Python upgrade keeps its old venv, and the suite would pass there on the wrong interpreter, so
# the gate refuses instead. .python-version is read from the working directory, which is the
# repository root when the gate runs; python3 is the PATH interpreter, which in the dev container
# is the venv that also provides pytest. A pin such as 3.14 accepts any 3.14.x; a full version
# such as 3.14.4 must match exactly.
python3 - <<'PY' || exit 1
"""Exit with a message unless python3 matches the .python-version pin in the working directory."""
import platform
import sys
from pathlib import Path

try:
    lines = Path('.python-version').read_text(encoding='utf-8').splitlines()
except OSError as error:
    sys.exit(f"check-coverage: cannot read .python-version ({error.strerror}); run the gate from the repository root")
pins = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#')]
if not pins:
    sys.exit("check-coverage: .python-version names no Python version")
pin, actual = pins[0], platform.python_version()
if actual != pin and not actual.startswith(f'{pin}.'):
    sys.exit(f"check-coverage: python3 is Python {actual}, but .python-version pins {pin}; "
             "rebuild the dev container so its venv uses the pinned interpreter")
PY

# Measure only the package in this tree. pytest does not put the working directory on sys.path, so
# in a separate git worktree the dev container's editable install would supply the main tree's
# package, and the gate would pass on the wrong files. -P gives this check that same sys.path:
# without it, python3 reading its program from stdin would look in the working directory first. A
# package directory that is a symlink resolves to its target on both sides, so the check also requires
# the resolved package to lie inside the working directory. When agent-workflow.json has a package key,
# which mutate.py reads, it must name the same package, because the two tools would otherwise test
# different code. A symlinked agent-workflow.json is refused, because the gate reads only the project's own.
package="$(python3 -P - <<'PY'
"""Print the project's package, or exit with a message unless it resolves to the working directory's."""
import importlib.util
import json
import sys
import tomllib
from pathlib import Path

root = Path.cwd().resolve()
try:
    with open('pyproject.toml', 'rb') as handle:
        name = tomllib.load(handle)['project']['name']
except OSError as error:
    sys.exit(f"check-coverage: cannot read pyproject.toml ({error.strerror}); run the gate from the repository root")
except (tomllib.TOMLDecodeError, KeyError, TypeError):
    sys.exit("check-coverage: pyproject.toml names no project; the package comes from [project] name")
if not isinstance(name, str):
    sys.exit("check-coverage: pyproject.toml names no project; the package comes from [project] name")
package = name.replace('-', '_')
if Path('agent-workflow.json').is_symlink():
    sys.exit("check-coverage: agent-workflow.json is a symlink; the gate reads only the project's own file")
try:
    with open('agent-workflow.json', encoding='utf-8') as handle:
        configuration = json.load(handle)
except FileNotFoundError:
    configuration = {}
except (OSError, ValueError) as error:
    sys.exit(f"check-coverage: cannot read agent-workflow.json ({error}); "
             "the gate checks its package key against pyproject.toml")
if not isinstance(configuration, dict):
    sys.exit("check-coverage: agent-workflow.json is not a JSON object; "
             "the gate checks its package key against pyproject.toml")
if 'package' in configuration and configuration['package'] != package:
    sys.exit(f"check-coverage: agent-workflow.json names the package {configuration['package']!r}, but the "
             f"pyproject.toml project name {name!r} gives {package!r}; the supported layout is one package at the "
             "root, and both must name it")
expected = root / package
spec = importlib.util.find_spec(package)
origin = None if spec is None else spec.origin
actual = None if origin is None else Path(origin).resolve().parent
if actual is not None and actual == expected.resolve() and not actual.is_relative_to(root):
    sys.exit(f"check-coverage: {package} is a symlink to {actual}, outside the working directory; "
             "the gate measures only a package inside the tree")
if actual is None or actual != expected.resolve():
    sys.exit(f"check-coverage: {package} resolves to {actual}, not {expected}; "
             "set PYTHONPATH to this tree's root so the gate measures this tree")
print(package)
PY
)" || exit 1

report="$(mktemp -t coverage-XXXXXXXX.json)"
trap 'rm -f "$report"' EXIT

pytest --cov-report="json:$report" --cov="$package" "$@"
pytest_status=$?
if [ ! -s "$report" ]; then
    echo "check-coverage: pytest produced no coverage report (exit ${pytest_status})" >&2
    exit 1
fi

python3 - "$report" "$threshold" "$package" <<'PY'
"""Report every module of the package that is not measured, and every file below the threshold."""
import json
import os
import sys
from pathlib import Path

report_path, raw_threshold, package = sys.argv[1], sys.argv[2], sys.argv[3]
threshold = float(raw_threshold)
with open(report_path, encoding='utf-8') as handle:
    report = json.load(handle)
if 'num_branches' not in report['totals']:
    sys.exit("check-coverage: the coverage report holds no branch data; set branch = true under "
             "[tool.coverage.run], because the gate checks branch coverage")


def cannot_list(error):
    """Stop the gate, because a directory that it cannot list could hide a module of the package."""
    sys.exit(f"check-coverage: cannot list {os.path.relpath(error.filename, root)} ({error.strerror}); "
             f"the gate must see every module of {package}")


def package_modules(directory):
    """Return the resolved path of every module under the package directory, which must be resolved.

    Only a directory whose name is an identifier can hold modules, so the walk skips the others. It
    refuses a symlinked directory, because neither os.walk nor coverage.py looks behind one, and a
    symlink whose target it cannot inspect, which could be such a directory.
    """
    modules = set()
    for parent, directories, names in os.walk(directory, onerror=cannot_list):
        directories[:] = [name for name in directories if name.isidentifier()]
        for name in directories:
            if Path(parent, name).is_symlink():
                sys.exit(f"check-coverage: {os.path.relpath(Path(parent, name), root)} is a symlinked directory "
                         f"in {package}, and coverage.py finds no module behind it; replace it with the directory")
        for name in names:
            path = Path(parent, name)
            if name.endswith('.py') and name[:-3].isidentifier():
                modules.add(path.resolve())
            # os.walk lists a symlink among the files when it cannot stat the target, even a directory.
            elif name.isidentifier() and path.is_symlink() and not os.path.isfile(path):
                sys.exit(f"check-coverage: {os.path.relpath(path, root)} is a symlink in {package} whose target "
                         "the gate cannot inspect, and it could hide a module; replace it with what it links to")
    return modules


# coverage.py reports a path relative to the working directory, or an absolute one outside it, and a
# package that is symlinked inside the tree under its target's path, so both sides compare resolved.
root = Path.cwd().resolve()
measured = {(root / path).resolve() for path in report['files']}
unmeasured = sorted(package_modules((root / package).resolve()) - measured)
if unmeasured:
    print(f"\ncheck-coverage: the coverage report lacks these modules of {package}:", file=sys.stderr)
    for path in unmeasured:
        print(f"  {os.path.relpath(path, root)}", file=sys.stderr)
    print("Measure the whole package: remove a bare --cov, an omit pattern or --cov-reset that drops them, "
          "and give each directory of the package an __init__.py.", file=sys.stderr)


def percentages(summary):
    """Return (statement %, branch %) for a coverage summary, with None where nothing is measured."""
    statements = summary['num_statements']
    branches = summary['num_branches']
    statement_percent = None if statements == 0 else 100.0 * summary['covered_lines'] / statements
    branch_percent = None if branches == 0 else 100.0 * summary['covered_branches'] / branches
    return statement_percent, branch_percent


failures = []
for path, data in sorted(report['files'].items()):
    statement_percent, branch_percent = percentages(data['summary'])
    if statement_percent is None:  # An empty module such as __init__.py measures nothing.
        continue
    if statement_percent < threshold or (branch_percent is not None and branch_percent < threshold):
        failures.append((path, statement_percent, branch_percent))

total_statement, total_branch = percentages(report['totals'])
if total_statement is not None and total_statement < threshold:
    failures.append(('TOTAL', total_statement, total_branch))
elif total_branch is not None and total_branch < threshold:
    failures.append(('TOTAL', total_statement, total_branch))

if failures:
    print(f"\nCoverage below {threshold:g}% (statement/branch):", file=sys.stderr)
    for path, statement_percent, branch_percent in failures:
        branch_text = 'n/a' if branch_percent is None else f'{branch_percent:.1f}%'
        print(f"  {path}: {statement_percent:.1f}% / {branch_text}", file=sys.stderr)
if failures or unmeasured:
    sys.exit(1)

# A package of empty modules measures no statement, so the total can be None on a passing run too.
total_statement_text = 'n/a' if total_statement is None else f'{total_statement:.1f}%'
total_branch_text = 'n/a' if total_branch is None else f'{total_branch:.1f}%'
print(f"\nCoverage gate passed: every file and the total reach {threshold:g}% "
      f"(total {total_statement_text} statement / {total_branch_text} branch).")
PY
coverage_status=$?

if [ "$pytest_status" -ne 0 ]; then
    exit "$pytest_status"
fi
exit "$coverage_status"

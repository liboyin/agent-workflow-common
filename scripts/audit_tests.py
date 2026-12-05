#!/usr/bin/env python3
"""Match a project's old tests of the shared tools with the tests of a release of agent-workflow-common.

A project that switches over from its own copies deletes its tests of the shared tools, because this repository
owns them now. Checklist item 8 of ``.agents/README.md`` asks to map each one to a test here first. Run this
script from a checkout of this repository at the release, and name the project's old test files:

    scripts/audit_tests.py ../project/tests/tooling/test_review_tools.py ../project/tests/test_check_coverage.py

It reads each test function's name from the files, and sorts each one:

- ``SAME``: a test of the same name exists in ``tests/`` here.
- ``RENAMED``: ``tests/lineage.json`` names its counterparts, with the release and the reason.
- ``RETIRED``: the lineage names no counterpart, because a release removed the feature by design.
- ``UNMATCHED``: no test and no lineage entry. Read the test, and probe the release for the guard that it
  protects. Report each gap as a task here.

Module-level probe sources, such as a ``test_*`` function inside a string, are not tests and are not read. The
exit status is 0 when every test matched, 1 when one is unmatched, and 2 when a file cannot be read or parsed.
The script needs Python 3.9 or later. It uses only the standard library and runs no Git command.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINEAGE = 'tests/lineage.json'


def test_names(source: str) -> set[str]:
    """Return the names of the test functions of a Python source: module-level ones and methods of test classes.

    Raises:
        SyntaxError: If the source does not parse.
    """
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith('Test'):
            names.update(item.name for item in node.body
                         if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith('test'))
    return names


def release_tests(root: Path) -> set[str]:
    """Return the names of every test in ``tests/`` of the checkout at ``root``."""
    names: set[str] = set()
    for path in sorted((root / 'tests').glob('test_*.py')):
        names |= test_names(path.read_text(encoding='utf-8'))
    return names


def load_lineage(root: Path) -> dict[str, dict[str, object]]:
    """Return the ``tests`` object of the lineage file, which maps each old test to its entry.

    Raises:
        ValueError: If the file is not a JSON object with a ``tests`` object.
    """
    data = json.loads((root / LINEAGE).read_text(encoding='utf-8'))
    tests = data.get('tests') if isinstance(data, dict) else None
    if not isinstance(tests, dict):
        raise ValueError(f'{LINEAGE} has no tests object')
    return tests


def classify(old: set[str], current: set[str], lineage: dict[str, dict[str, object]]) -> list[tuple[str, str, str]]:
    """Return each old test, sorted by name, with its kind and the detail that explains it."""
    rows = []
    for name in sorted(old):
        entry = lineage.get(name)
        if name in current:
            rows.append((name, 'SAME', ''))
        elif entry is None:
            rows.append((name, 'UNMATCHED', 'probe the release for the guard that it protects'))
        else:
            now = entry.get('now')
            detail = f"{entry.get('since', '?')}: {entry.get('note', '')}"
            if isinstance(now, list) and now:
                rows.append((name, 'RENAMED', f"-> {', '.join(str(test) for test in now)} ({detail})"))
            else:
                rows.append((name, 'RETIRED', f'({detail})'))
    return rows


def main(argv: list[str] | None = None) -> int:
    """Audit the named test files.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero when every test matched, one when a test is unmatched, two when a file cannot be read.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='+', type=Path, help="the project's old test files")
    args = parser.parse_args(argv)
    try:
        old: set[str] = set()
        for path in args.files:
            old |= test_names(path.read_text(encoding='utf-8'))
        rows = classify(old, release_tests(ROOT), load_lineage(ROOT))
    except (OSError, SyntaxError, ValueError) as error:
        print(f'audit_tests: {error}', file=sys.stderr)
        return 2
    for name, kind, detail in rows:
        print(f'{kind} {name} {detail}'.rstrip())
    counts = {kind: sum(row[1] == kind for row in rows) for kind in ('SAME', 'RENAMED', 'RETIRED', 'UNMATCHED')}
    print('audit_tests: ' + ', '.join(f'{count} {kind.lower()}' for kind, count in counts.items()))
    return 1 if counts['UNMATCHED'] else 0


if __name__ == '__main__':
    sys.exit(main())

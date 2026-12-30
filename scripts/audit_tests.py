#!/usr/bin/env python3
"""Match a project's old tests of the shared tools with the tests of a release of agent-workflow-common.

A project that switches over from its own copies deletes its tests of the shared tools, because this repository
owns them now. Checklist item 8 of ``.agents/conformance.md`` asks to map each one to a test here first. Run this
script from a checkout of this repository at the release, and name the project's old test files:

    scripts/audit_tests.py ../project/tests/tooling/test_review_tools.py ../project/tests/test_check_coverage.py

It reads each test of the files, with its file and class, and sorts each one by its name:

- ``SAME``: one test of the same name exists in ``tests/`` here. The row names its file and class. Check that
  it tests the same tool, because two tools can have tests of the same name.
- ``RENAMED``: ``tests/lineage.json`` names its counterparts, with the release and the reason.
- ``RETIRED``: the lineage names no counterpart, because a release removed the feature by design.
- ``AMBIGUOUS``: another old test has the same name, or more than one test here and lineage entry could answer
  for it. Read the old test, and find the one that tests its tool.
- ``UNMATCHED``: no test and no lineage entry. Read the test, and probe the release for the guard that it
  protects. Report each gap as a task here.

A lineage entry's key is a test ID, ``FILE::NAME`` or ``FILE::CLASS::NAME``, for a test that this repository
removed. ``release_check.py prep`` requires one for each such test. A key of a bare name is a test of a
project's own copies, which never existed here. Module-level probe sources, such as a ``test_*`` function
inside a string, are not tests and are not read. The exit status is 0 when every test matched once, 1 when one
is ambiguous or unmatched, and 2 when a file cannot be read or parsed.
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


def _tests(source: str) -> list[tuple[str | None, str]]:
    """Return the class, or None, and the name of each test function of a Python source.

    A test is a module-level function, or a method of a test class, whose name starts with ``test``.

    Raises:
        SyntaxError: If the source does not parse.
    """
    found: list[tuple[str | None, str]] = []
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
            found.append((None, node.name))
        elif isinstance(node, ast.ClassDef) and node.name.startswith('Test'):
            found += [(node.name, item.name) for item in node.body
                      if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith('test')]
    return found


def test_names(source: str) -> set[str]:
    """Return the names of the test functions of a Python source: module-level ones and methods of test classes.

    Raises:
        SyntaxError: If the source does not parse.
    """
    return {name for _, name in _tests(source)}


def test_ids(path: str, source: str) -> set[str]:
    """Return the ID of each test of the source of the file ``path``: ``path::name`` or ``path::Class::name``.

    Raises:
        SyntaxError: If the source does not parse.
    """
    return {'::'.join(part for part in (path, cls, name) if part) for cls, name in _tests(source)}


def release_tests(root: Path) -> dict[str, list[str]]:
    """Return each test name in ``tests/`` of the checkout at ``root``, with the sorted IDs of its tests."""
    found: dict[str, list[str]] = {}
    for path in sorted((root / 'tests').glob('test_*.py')):
        for test_id in test_ids(f'tests/{path.name}', path.read_text(encoding='utf-8')):
            found.setdefault(bare_name(test_id), []).append(test_id)
    return {name: sorted(ids) for name, ids in found.items()}


def bare_name(key: str) -> str:
    """Return the function name of a test ID or of a bare name."""
    return key.rsplit('::', 1)[-1]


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


def _matches(name: str, current: dict[str, list[str]], lineage: dict[str, dict[str, object]]) -> list[str]:
    """Return the current tests and the lineage keys that could answer for an old test of the name ``name``."""
    return current.get(name, []) + sorted(f'lineage {key}' for key in lineage if bare_name(key) == name)


def classify(old: set[str], current: dict[str, list[str]],
             lineage: dict[str, dict[str, object]]) -> list[tuple[str, str, str]]:
    """Return each old test ID, sorted, with its kind and the detail that explains it.

    An old test with no current test and no lineage entry of its name is unmatched. One with a match is ambiguous
    when another old test has its name, or when more than one current test or lineage entry could answer for it.
    Each match is named, so the reader can pick the one that tests its tool.
    """
    names = [bare_name(test_id) for test_id in old]
    rows = []
    for test_id in sorted(old):
        name = bare_name(test_id)
        matches = _matches(name, current, lineage)
        if not matches:
            rows.append((test_id, 'UNMATCHED', 'probe the release for the guard that it protects'))
        elif names.count(name) > 1 or len(matches) > 1:
            shared = 'another old test has its name; ' if names.count(name) > 1 else ''
            detail = f"{shared}matches {', '.join(matches)}; read the old test to find its tool's"
            rows.append((test_id, 'AMBIGUOUS', detail))
        elif name in current:
            rows.append((test_id, 'SAME', f'in {matches[0]}'))
        else:
            entry = lineage[matches[0][len('lineage '):]]
            now = entry.get('now')
            detail = f"{entry.get('since', '?')}: {entry.get('note', '')}"
            if isinstance(now, list) and now:
                rows.append((test_id, 'RENAMED', f"-> {', '.join(str(test) for test in now)} ({detail})"))
            else:
                rows.append((test_id, 'RETIRED', f'({detail})'))
    return rows


def main(argv: list[str] | None = None) -> int:
    """Audit the named test files.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero when every test matched once, one when a test is ambiguous or unmatched, two when a file cannot be
        read.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='+', type=Path, help="the project's old test files")
    args = parser.parse_args(argv)
    try:
        old: set[str] = set()
        for path in args.files:
            old |= test_ids(str(path), path.read_text(encoding='utf-8'))
        rows = classify(old, release_tests(ROOT), load_lineage(ROOT))
    except (OSError, SyntaxError, ValueError) as error:
        print(f'audit_tests: {error}', file=sys.stderr)
        return 2
    for name, kind, detail in rows:
        print(f'{kind} {name} {detail}'.rstrip())
    kinds = ('SAME', 'RENAMED', 'RETIRED', 'AMBIGUOUS', 'UNMATCHED')
    counts = {kind: sum(row[1] == kind for row in rows) for kind in kinds}
    print('audit_tests: ' + ', '.join(f'{count} {kind.lower()}' for kind, count in counts.items()))
    return 1 if counts['AMBIGUOUS'] or counts['UNMATCHED'] else 0


if __name__ == '__main__':
    sys.exit(main())

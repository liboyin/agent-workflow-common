#!/usr/bin/env python3
"""Run this repository's pytest suite and enforce per-file and total statement and branch coverage.

The threshold is read from ``--cov-fail-under=<N>`` in ``pyproject.toml`` so ``pyproject.toml``
stays the single source of truth. Both statement coverage and branch coverage must reach the
threshold for every measured file and for the project total.

Runs on Python 3.9 or later using only the standard library.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

_FAIL_UNDER_RE = re.compile(r'--cov-fail-under=(\d+(?:\.\d+)?)')


def read_threshold(root: Path) -> float:
    """Read the numeric ``--cov-fail-under`` threshold from ``root / 'pyproject.toml'``."""
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    match = _FAIL_UNDER_RE.search(text)
    if match is None:
        raise ValueError('pyproject.toml does not set --cov-fail-under')
    threshold = float(match.group(1))
    if not 0.0 <= threshold <= 100.0:
        raise ValueError(f'--cov-fail-under must be between 0 and 100, got {threshold}')
    return threshold


def _percentages(summary: dict[str, object]) -> tuple[float | None, float | None]:
    """Return ``(statement %, branch %)`` from one coverage.py summary mapping."""
    statements = summary['num_statements']
    covered_lines = summary['covered_lines']
    branches = summary['num_branches']
    covered_branches = summary['covered_branches']
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (
        statements, covered_lines, branches, covered_branches,
    )):
        raise ValueError('coverage summary has non-integer counters')
    assert isinstance(statements, int) and isinstance(covered_lines, int)
    assert isinstance(branches, int) and isinstance(covered_branches, int)
    statement_pct = None if statements == 0 else 100.0 * covered_lines / statements
    branch_pct = None if branches == 0 else 100.0 * covered_branches / branches
    return statement_pct, branch_pct


def evaluate_report(report: dict[str, object], threshold: float) -> bool:
    """Enforce ``threshold`` on statement and branch coverage for every measured file and total."""
    totals = report.get('totals')
    files = report.get('files')
    if not isinstance(totals, dict) or not isinstance(files, dict):
        raise ValueError('coverage report lacks totals or files')
    if 'num_branches' not in totals:
        raise ValueError('coverage report holds no branch data; set branch = true under [tool.coverage.run]')
    failures: list[tuple[str, float | None, float | None]] = []
    for path, entry in sorted(files.items()):
        if not isinstance(entry, dict) or not isinstance(entry.get('summary'), dict):
            raise ValueError(f'coverage report entry {path!r} lacks a summary')
        statement_pct, branch_pct = _percentages(entry['summary'])
        if (statement_pct is not None and statement_pct < threshold) or (
            branch_pct is not None and branch_pct < threshold
        ):
            failures.append((str(path), statement_pct, branch_pct))
    total_statement, total_branch = _percentages(totals)
    if (total_statement is not None and total_statement < threshold) or (
        total_branch is not None and total_branch < threshold
    ):
        failures.append(('TOTAL', total_statement, total_branch))
    if failures:
        print(f'\nCoverage below {threshold:g}% (statement/branch):', file=sys.stderr)
        for path, statement_pct, branch_pct in failures:
            stmt_text = 'n/a' if statement_pct is None else f'{statement_pct:.1f}%'
            branch_text = 'n/a' if branch_pct is None else f'{branch_pct:.1f}%'
            print(f'  {path}: {stmt_text} / {branch_text}', file=sys.stderr)
        return False
    stmt_text = 'n/a' if total_statement is None else f'{total_statement:.1f}%'
    branch_text = 'n/a' if total_branch is None else f'{total_branch:.1f}%'
    print(
        f'Coverage gate passed: every file and total reach {threshold:g}% '
        f'(total {stmt_text} statement / {branch_text} branch).',
    )
    return True


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    """Run ``pytest -n auto`` and enforce per-file and project-total statement and branch coverage."""
    args = sys.argv[1:] if argv is None else list(argv)
    project_root = Path.cwd() if root is None else root
    try:
        threshold = read_threshold(project_root)
    except (OSError, ValueError) as error:
        print(f'check-repo-coverage: {error}', file=sys.stderr)
        return 1
    descriptor, raw_report = tempfile.mkstemp(prefix='repo-coverage-', suffix='.json')
    os.close(descriptor)
    report_path = Path(raw_report)
    has_workers = any(arg == '-n' or arg.startswith('-n') for arg in args)
    worker_args = [] if has_workers else ['-n', 'auto']
    try:
        pytest_status = subprocess.run(
            [sys.executable, '-m', 'pytest', *worker_args, f'--cov-report=json:{report_path}', *args],
            cwd=project_root,
            check=False,
        ).returncode
        if not report_path.exists() or report_path.stat().st_size == 0:
            print(f'check-repo-coverage: pytest produced no coverage report (exit {pytest_status})', file=sys.stderr)
            return pytest_status if pytest_status != 0 else 1
        try:
            data = json.loads(report_path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('coverage report is not a JSON object')
            passed = evaluate_report(data, threshold)
        except (OSError, ValueError) as error:
            print(f'check-repo-coverage: {error}', file=sys.stderr)
            return pytest_status if pytest_status != 0 else 1
    finally:
        report_path.unlink(missing_ok=True)
    if pytest_status != 0:
        return pytest_status
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())

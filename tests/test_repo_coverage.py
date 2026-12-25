"""Exercise the repository's per-file and per-metric coverage gate wrapper."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import check_repo_coverage
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tests' / 'check_repo_coverage.py'


def _run_miniature_project(tmp_path, low_source, test_body, *, well_branches=False):
    """Run ``check_repo_coverage.py`` against a miniature tree copying this repository's ``pyproject.toml``."""
    shutil.copyfile(ROOT / 'pyproject.toml', tmp_path / 'pyproject.toml')
    tools = tmp_path / '.agents' / 'tools'
    tools.mkdir(parents=True)
    (tmp_path / '.agents' / 'skills' / 'adversarial-review' / 'references').mkdir(parents=True)
    if well_branches:
        well_source = (
            'n = 99\n'
            + ''.join(f'for v in (True, False):\n    if v:\n        x{i} = 1\n' for i in range(10))
        )
    else:
        well_source = ''.join(f'n = {n}\n' for n in range(100))
    (tools / 'well.py').write_text(well_source, encoding='utf-8')
    (tools / 'low.py').write_text(low_source, encoding='utf-8')
    tests = tmp_path / 'tests'
    tests.mkdir()
    (tests / 'test_policy.py').write_text(
        'from pathlib import Path\n'
        'from runpy import run_path\n\n\n'
        'def test_decision():\n'
        '    root = Path(__file__).resolve().parents[1]\n'
        "    tools = root / '.agents' / 'tools'\n"
        "    assert run_path(str(tools / 'well.py'))['n'] == 99\n"
        "    covered = run_path(str(tools / 'low.py'))\n"
        f'{test_body}',
        encoding='utf-8',
    )
    home = tmp_path / 'home'
    temp = tmp_path / 'tmp'
    home.mkdir()
    temp.mkdir()
    result = subprocess.run(
        [
            sys.executable, str(SCRIPT), '-n', '2', '-q', '-p', 'no:cacheprovider',
            '--randomly-seed=20261108', f'--basetemp={tmp_path / "basetemp"}',
        ],
        cwd=tmp_path,
        env={
            'PATH': os.defpath,
            'HOME': str(home),
            'TMPDIR': str(temp),
            'LC_ALL': 'en_US.UTF-8' if sys.platform == 'darwin' else 'C.UTF-8',
            'PYTHONUTF8': '1',
            'PYTHONDONTWRITEBYTECODE': '1',
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert list(temp.glob('repo-coverage-*.json')) == []
    return result


@pytest.mark.parametrize(('low_source', 'test_body', 'expected', 'well_branches', 'total_fails'), [
    (
        'def decision(flag):\n    if flag:\n        return 1\n    return 0\n',
        "    assert covered['decision'](True) == 1\n",
        'TOTAL: ',
        False,
        True,
    ),
    (
        'def decision(flag):\n    return int(flag)\n',
        "    assert 'decision' in covered\n",
        '.agents/tools/low.py: 50.0% / n/a',
        False,
        False,
    ),
    (
        'def decision(flag):\n    result = 0\n    if flag:\n        result = 1\n    return result\n',
        "    assert covered['decision'](True) == 1\n",
        '.agents/tools/low.py: 100.0% / 50.0%',
        True,
        False,
    ),
], ids=['low-project-branch', 'low-single-file', 'low-single-file-branch'])
def test_repo_gate_rejects_low_branch_or_single_file_coverage_despite_high_combined_score(
    tmp_path, low_source, test_body, expected, well_branches, total_fails,
):
    """A 50% project branch rate or single-file statement/branch shortfall must fail despite >= 90% combined score."""
    result = _run_miniature_project(tmp_path, low_source, test_body, well_branches=well_branches)

    assert result.returncode == 1, f'exit {result.returncode}, expected 1\n{result.stdout}{result.stderr}'
    assert 'Coverage below 90% (statement/branch):' in result.stderr
    assert expected in result.stderr
    assert ('TOTAL:' in result.stderr) is total_fails


def test_repo_gate_passes_when_every_file_and_metric_reaches_threshold(tmp_path):
    """When every measured file and total reach 90% statement and branch coverage, the gate passes."""
    result = _run_miniature_project(
        tmp_path,
        'def decision(flag):\n    if flag:\n        return 1\n    return 0\n',
        "    assert covered['decision'](True) == 1\n    assert covered['decision'](False) == 0\n",
    )

    assert result.returncode == 0, f'exit {result.returncode}, expected 0\n{result.stdout}{result.stderr}'
    assert 'Coverage gate passed: every file and total reach 90%' in result.stdout


def test_evaluate_report_rejects_missing_branch_data():
    """Reports without branch data fail clearly instead of silently skipping branch checks."""
    with pytest.raises(ValueError, match='no branch data'):
        check_repo_coverage.evaluate_report({'totals': {'num_statements': 1, 'covered_lines': 1}, 'files': {}}, 90.0)


def test_read_threshold_requires_cov_fail_under(tmp_path):
    """Missing --cov-fail-under in pyproject.toml fails cleanly."""
    (tmp_path / 'pyproject.toml').write_text('[project]\nname = "x"\n', encoding='utf-8')
    with pytest.raises(ValueError, match='--cov-fail-under'):
        check_repo_coverage.read_threshold(tmp_path)


def test_evaluate_report_rejects_a_missing_counter_as_a_value_error():
    """A missing counter is a ValueError that main() reports, not an uncaught KeyError."""
    report = {'totals': {'num_statements': 1, 'covered_lines': 1, 'num_branches': 0}, 'files': {}}
    with pytest.raises(ValueError, match="invalid coverage report field 'covered_branches'"):
        check_repo_coverage.evaluate_report(report, 90.0)

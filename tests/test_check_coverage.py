"""Exercise check_coverage.py with a stubbed pytest subprocess and synthetic reports, and with the real pytest."""

import importlib.util
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

if sys.version_info < (3, 11):
    pytest.skip("check_coverage.py runs on the project's Python, whose minimum is 3.11", allow_module_level=True)

SCRIPT = Path(__file__).resolve().parents[1] / '.agents' / 'tools' / 'check_coverage.py'
SPEC = importlib.util.spec_from_file_location('check_coverage', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
check_coverage = importlib.util.module_from_spec(SPEC)
sys.modules['check_coverage'] = check_coverage
SPEC.loader.exec_module(check_coverage)


def summary(statements, covered_lines, branches, covered_branches):
    """Build a coverage.py JSON summary with the keys the gate reads."""
    return {
        'num_statements': statements,
        'covered_lines': covered_lines,
        'num_branches': branches,
        'covered_branches': covered_branches,
    }


def report(files, package_files=('sample_app/__init__.py',)):
    """Build a coverage.py JSON report whose totals sum the given per-file summaries."""
    files = {**{path: summary(0, 0, 0, 0) for path in package_files}, **files}
    keys = ('num_statements', 'covered_lines', 'num_branches', 'covered_branches')
    totals = {key: sum(data[key] for data in files.values()) for key in keys}
    return {'files': {path: {'summary': data} for path, data in files.items()}, 'totals': totals}


MATCHING_PIN = object()


def run_gate(
    tmp_path, monkeypatch, capsys, *, coverage_report=None, pytest_status=0, threshold=None, args=(),
    python_version=MATCHING_PIN, package_root=None, package_link=None, pyproject='[project]\nname = "sample-app"\n',
    modules=(), links=None, setup=None, raw_report_text=None,
):
    """Run ``check_coverage.main`` in ``tmp_path`` with a stubbed pytest subprocess.

    Returns:
        A ``(result, recorded_args)`` tuple where ``result`` has ``returncode``, ``stdout`` and
        ``stderr``, and ``recorded_args`` is the list of arguments passed after ``-m pytest``, or
        None if pytest was not invoked.
    """
    project = tmp_path / 'project'
    temp = tmp_path / 'tmp'
    project.mkdir(exist_ok=True)
    temp.mkdir()
    actual = platform.python_version()
    if python_version is MATCHING_PIN:
        python_version = '.'.join(actual.split('.')[:2]) + '\n'
    if python_version is not None:
        (project / '.python-version').write_text(python_version, encoding='utf-8')
    if pyproject is not None:
        (project / 'pyproject.toml').write_text(pyproject, encoding='utf-8')
    if package_link is None:
        (project / 'sample_app').mkdir()
        (project / 'sample_app' / '__init__.py').touch()
    else:
        (project / 'sample_app').symlink_to(package_link)
    for module in modules:
        (project / 'sample_app' / module).parent.mkdir(parents=True, exist_ok=True)
        (project / 'sample_app' / module).touch()
    for link, target in (links or {}).items():
        (project / 'sample_app' / link).symlink_to(target)
    if setup is not None:
        setup(project)

    recorded = None

    def fake_run(command, **kwargs):
        nonlocal recorded
        assert command[:3] == [sys.executable, '-m', 'pytest']
        recorded = list(command[3:])
        for item in recorded:
            if item.startswith('--cov-report=json:'):
                dest = Path(item.split(':', 1)[1])
                if raw_report_text is not None:
                    dest.write_text(raw_report_text, encoding='utf-8')
                elif coverage_report is not None:
                    dest.write_text(json.dumps(coverage_report), encoding='utf-8')
        return subprocess.CompletedProcess(command, pytest_status)

    monkeypatch.chdir(project)
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    monkeypatch.setenv('TMPDIR', str(temp))
    if threshold is None:
        monkeypatch.delenv('COVERAGE_THRESHOLD', raising=False)
    else:
        monkeypatch.setenv('COVERAGE_THRESHOLD', threshold)
    monkeypatch.syspath_prepend(str(package_root or project))
    capsys.readouterr()
    with patch.object(check_coverage.subprocess, 'run', fake_run):
        returncode = check_coverage.main(list(args))
    captured = capsys.readouterr()
    assert list(temp.iterdir()) == []
    return SimpleNamespace(returncode=returncode, stdout=captured.out, stderr=captured.err), recorded


PASSING_REPORT = report({'pkg/a.py': summary(100, 90, 20, 18), 'pkg/b.py': summary(50, 45, 10, 9)})
DEFAULT_THRESHOLDS = pytest.mark.parametrize('threshold', [None, '', '90'], ids=['unset', 'empty', 'explicit'])


@pytest.mark.parametrize(
    'threshold', ['nan', 'NaN', 'inf', '-inf', 'infinity', '-1', '-0.5', '100.1', '1e3', 'eighty', '80%'],
)
def test_invalid_threshold_fails_clearly_without_running_pytest(tmp_path, monkeypatch, capsys, threshold):
    """Non-numeric, non-finite and out-of-range thresholds exit non-zero with a message before pytest runs."""
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, threshold=threshold)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith('check-coverage: COVERAGE_THRESHOLD')
    assert repr(threshold) in result.stderr
    assert result.stdout == ''


def test_a_package_from_another_tree_fails_without_running_pytest(tmp_path, monkeypatch, capsys, tmp_path_factory):
    """A sample_app that resolves elsewhere stops the gate, naming both locations."""
    other = tmp_path_factory.mktemp('other-tree')
    (other / 'sample_app').mkdir()
    (other / 'sample_app' / '__init__.py').touch()

    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, package_root=other)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith('check-coverage: sample_app resolves to')
    assert str((other / 'sample_app').resolve()) in result.stderr
    assert str((tmp_path / 'project' / 'sample_app').resolve()) in result.stderr
    assert 'PYTHONPATH' in result.stderr


@pytest.mark.parametrize('inside', [False, True], ids=['outside', 'inside'])
def test_a_symlinked_package_runs_pytest_only_if_it_resolves_inside_the_working_tree(
    tmp_path, monkeypatch, capsys, tmp_path_factory, inside,
):
    """A package symlink resolves to its target on both sides of the check, so only containment can refuse it."""
    parent = tmp_path / 'project' / 'src' if inside else tmp_path_factory.mktemp('other-tree')
    target = parent / 'sample_app'
    target.mkdir(parents=True)
    (target / '__init__.py').touch()

    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, package_link=target)

    if inside:
        assert result.returncode == 0, result.stderr
        assert recorded is not None
    else:
        assert recorded is None
        assert result.returncode != 0
        assert result.stderr.startswith(f'check-coverage: sample_app is a symlink to {target.resolve()}, outside ')
        assert 'PYTHONPATH' not in result.stderr


@pytest.mark.parametrize(('pyproject', 'message'), [
    (None, 'check-coverage: cannot read pyproject.toml'),
    ('[project\n', 'check-coverage: pyproject.toml names no project'),
    ('[tool.x]\n', 'check-coverage: pyproject.toml names no project'),
    ('project = "x"\n', 'check-coverage: pyproject.toml names no project'),
    ('[project]\nname = 3\n', 'check-coverage: pyproject.toml names no project'),
], ids=['missing', 'invalid', 'no-project', 'project-not-a-table', 'name-not-a-string'])
def test_a_project_without_a_name_fails_without_running_pytest(tmp_path, monkeypatch, capsys, pyproject, message):
    """The package comes only from pyproject.toml's project name, so the gate stops without one."""
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, pyproject=pyproject)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith(message)


def test_the_package_is_the_project_name_with_underscores(tmp_path, monkeypatch, capsys):
    """A dashed project name maps to its package, and the gate checks that package, not another."""
    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, pyproject='[project]\nname = "other-app"\n',
    )

    assert recorded is None
    assert result.stderr.startswith('check-coverage: other_app resolves to None, not ')


def write_configuration(content):
    """Return a setup step that writes ``agent-workflow.json`` with the given bytes into the project."""
    return lambda project: (project / 'agent-workflow.json').write_bytes(content)


@pytest.mark.parametrize('content', [
    b'{"package": "sample_app", "dispatch": {"model": "m", "effort": "e"}}',
    b'{"check_docs": {}}',
], ids=['same-package', 'no-package-key'])
def test_a_configuration_that_agrees_with_the_project_name_runs_pytest(tmp_path, monkeypatch, capsys, content):
    """A package key equal to the derived package, or none at all, lets the gate measure the package."""
    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, setup=write_configuration(content),
    )

    assert result.returncode == 0, result.stderr
    assert recorded is not None
    assert '--cov=sample_app' in recorded


@pytest.mark.parametrize(('content', 'message'), [
    (b'{"package": "other_app"}', "agent-workflow.json names the package 'other_app', but the pyproject.toml "
     "project name 'sample-app' gives 'sample_app'; the supported layout is one package at the root"),
    (b'{"package": "sample-app"}', "agent-workflow.json names the package 'sample-app', but"),
    (b'{"package": ["sample_app"]}', "agent-workflow.json names the package ['sample_app'], but"),
    (b'{"package": "sample_app"', 'agent-workflow.json: '),
    (b'\xff', 'agent-workflow.json: '),
    (b'["sample_app"]', 'agent-workflow.json is not a JSON object'),
], ids=['other-package', 'dashed', 'not-a-string', 'invalid-json', 'not-utf-8', 'not-an-object'])
def test_a_configuration_that_names_another_package_fails_without_running_pytest(
    tmp_path, monkeypatch, capsys, content, message,
):
    """mutate.py reads the package key, so a key that names another package, or an unreadable file, stops the gate."""
    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, setup=write_configuration(content),
    )

    assert recorded is None
    assert result.returncode == 1
    assert result.stderr.startswith(f'check-coverage: {message}')


def test_a_symlinked_configuration_fails_without_reading_its_target(tmp_path, monkeypatch, capsys):
    """The gate reads only the project's own configuration, never a file that a symlink leads to."""
    outside = tmp_path / 'outside.json'
    outside.write_text('{"package": "sample_app"}', encoding='utf-8')
    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT,
        setup=lambda project: (project / 'agent-workflow.json').symlink_to(outside),
    )

    assert recorded is None
    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: agent-workflow.json is a symlink or not a regular file')


def test_a_report_without_branch_data_fails_with_the_setting_to_change(tmp_path, monkeypatch, capsys):
    """Without branch measurement the report holds no branches, and the gate names the setting instead of crashing."""
    without = report({'pkg/a.py': summary(10, 10, 0, 0)})
    for data in [without['totals'], *(entry['summary'] for entry in without['files'].values())]:
        del data['num_branches'], data['covered_branches']
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=without)

    assert recorded is not None
    assert result.returncode == 1
    assert 'check-coverage: the coverage report holds no branch data; set branch = true under' in result.stderr
    assert 'Traceback' not in result.stderr


@pytest.mark.parametrize(('raw', 'expected'), [
    ('{', 'check-coverage: coverage-'),
    ('{}', 'check-coverage: coverage report lacks totals or files'),
    (
        json.dumps({'totals': summary(1, 1, 0, 0), 'files': {'sample_app/__init__.py': {}}}),
        "check-coverage: coverage report entry 'sample_app/__init__.py' lacks a summary",
    ),
    (
        json.dumps({
            'totals': {**summary(1, 1, 0, 0), 'num_statements': True},
            'files': {'sample_app/__init__.py': {'summary': summary(0, 0, 0, 0)}},
        }),
        "check-coverage: invalid coverage report field 'num_statements'",
    ),
], ids=['bad-json', 'missing-keys', 'missing-summary', 'bad-metric'])
def test_malformed_coverage_reports_fail_clearly(tmp_path, monkeypatch, capsys, raw, expected):
    """Malformed JSON or unexpected report shapes fail with a gate error instead of a traceback."""
    result, _ = run_gate(tmp_path, monkeypatch, capsys, raw_report_text=raw)

    assert result.returncode == 1
    assert expected in result.stderr


def test_the_working_tree_package_runs_pytest(tmp_path, monkeypatch, capsys):
    """A package resolving to the working directory passes the check and reaches pytest."""
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT)

    assert result.returncode == 0, result.stderr
    assert recorded is not None


def test_matching_pins_run_pytest(tmp_path, monkeypatch, capsys):
    """A full-version pin equal to the interpreter, after comment and blank lines, lets the gate run pytest."""
    actual = platform.python_version()

    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, python_version=f'# pin\n\n{actual}\n',
    )

    assert recorded is not None
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('pin_kind', ['other-major', 'longer-minor-prefix', 'other-patch'])
def test_interpreter_not_matching_the_pin_fails_without_running_pytest(tmp_path, monkeypatch, capsys, pin_kind):
    """A pin naming another version, a shorter minor that is only a string prefix, or another patch fails first."""
    actual = platform.python_version()
    major, minor = actual.split('.')[:2]
    pin = {
        'other-major': f'{int(major) + 1}.{minor}',
        'longer-minor-prefix': f'{major}.{minor[:-1]}' if len(minor) > 1 else f'{major}.{minor}9',
        'other-patch': f'{major}.{minor}.9999',
    }[pin_kind]

    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, python_version=f'{pin}\n',
    )

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith(f'check-coverage: running Python {actual}, but .python-version pins {pin};')
    assert result.stdout == ''


@pytest.mark.parametrize(('python_version', 'message'), [
    (None, 'check-coverage: cannot read .python-version'),
    ('# no version here\n\n', 'check-coverage: .python-version names no Python version'),
], ids=['missing', 'empty'])
def test_unusable_python_version_file_fails_without_running_pytest(
    tmp_path, monkeypatch, capsys, python_version, message,
):
    """A missing .python-version, or one without a version line, stops the gate before pytest runs."""
    result, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, python_version=python_version,
    )

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith(message)


@pytest.mark.parametrize(
    ('threshold', 'coverage_report'),
    [
        ('0', report({'pkg/a.py': summary(10, 0, 4, 0)})),
        ('100', report({'pkg/a.py': summary(10, 10, 4, 4)})),
    ],
    ids=['zero-with-no-coverage', 'hundred-with-full-coverage'],
)
def test_boundary_thresholds_are_accepted_and_applied(tmp_path, monkeypatch, capsys, threshold, coverage_report):
    """Thresholds of 0 and 100 are valid and gate a report at exactly that coverage."""
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, coverage_report=coverage_report, threshold=threshold)

    assert recorded is not None
    assert result.returncode == 0, result.stderr
    assert f'every file and the total reach {threshold}%' in result.stdout


def test_a_package_of_empty_modules_passes(tmp_path, monkeypatch, capsys):
    """A report whose files measure no statement passes, and its total reads n/a instead of crashing the gate."""
    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=report({}), threshold='100')

    assert result.returncode == 0, result.stderr
    assert 'every file and the total reach 100% (total n/a statement / n/a branch).' in result.stdout


def test_hundred_threshold_still_rejects_incomplete_coverage(tmp_path, monkeypatch, capsys):
    """The inclusive upper bound keeps comparing files rather than accepting everything."""
    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=report({'pkg/a.py': summary(10, 9, 4, 4)}), threshold='100',
    )

    assert result.returncode == 1
    assert 'pkg/a.py: 90.0% / 100.0%' in result.stderr


def test_pytest_receives_owned_report_path_then_forwarded_arguments(tmp_path, monkeypatch, capsys):
    """The gate passes a JSON report path inside TMPDIR followed by the caller's options unchanged."""
    _, recorded = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, args=('-q', '-p', 'no:cacheprovider'),
    )

    assert recorded is not None
    report_option, package_option, *forwarded = recorded
    assert report_option.startswith(f'--cov-report=json:{tmp_path / "tmp"}/coverage-')
    assert package_option == '--cov=sample_app'
    assert forwarded == ['-q', '-p', 'no:cacheprovider']


def test_missing_report_fails_with_pytest_status(tmp_path, monkeypatch, capsys):
    """A pytest run that writes no report fails the gate and names pytest's exit status."""
    result, recorded = run_gate(tmp_path, monkeypatch, capsys, pytest_status=4)

    assert recorded is not None
    assert result.returncode == 1
    assert 'check-coverage: pytest produced no coverage report (exit 4)' in result.stderr


@DEFAULT_THRESHOLDS
def test_reports_at_or_above_default_threshold_pass(tmp_path, monkeypatch, capsys, threshold):
    """With the default 90, files above it and a file exactly at it pass the gate."""
    at_threshold = report({'pkg/a.py': summary(100, 95, 20, 19), 'pkg/b.py': summary(100, 90, 50, 45)})

    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=at_threshold, threshold=threshold)

    assert result.returncode == 0, result.stderr
    assert 'Coverage gate passed: every file and the total reach 90%' in result.stdout
    assert result.stderr == ''


@DEFAULT_THRESHOLDS
@pytest.mark.parametrize(
    ('low', 'expected'),
    [(summary(100, 89, 10, 10), 'pkg/b.py: 89.0% / 100.0%'), (summary(100, 100, 100, 89), 'pkg/b.py: 100.0% / 89.0%')],
    ids=['statements', 'branches'],
)
def test_single_file_below_default_threshold_fails_despite_passing_total(
    tmp_path, monkeypatch, capsys, threshold, low, expected,
):
    """A file below 90% statement or branch coverage fails the gate and is named while the total passes."""
    coverage_report = report({'pkg/a.py': summary(400, 400, 100, 100), 'pkg/b.py': low})

    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=coverage_report, threshold=threshold)

    assert result.returncode == 1
    assert 'Coverage below 90% (statement/branch):' in result.stderr
    assert expected in result.stderr
    assert 'pkg/a.py' not in result.stderr
    assert 'TOTAL' not in result.stderr


@DEFAULT_THRESHOLDS
@pytest.mark.parametrize(
    ('files', 'expected'),
    [
        ({'pkg/a.py': summary(100, 89, 10, 10), 'pkg/b.py': summary(100, 89, 10, 10)}, 'TOTAL: 89.0% / 100.0%'),
        ({'pkg/a.py': summary(100, 100, 50, 44), 'pkg/b.py': summary(100, 100, 50, 45)}, 'TOTAL: 100.0% / 89.0%'),
    ],
    ids=['statements', 'branches'],
)
def test_total_below_default_threshold_fails_and_names_total(tmp_path, monkeypatch, capsys, threshold, files, expected):
    """A project total below 90% statement or branch coverage fails the gate and reports TOTAL."""
    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=report(files), threshold=threshold)

    assert result.returncode == 1
    assert 'Coverage below 90% (statement/branch):' in result.stderr
    assert expected in result.stderr


def test_pytest_failure_status_takes_precedence_over_passing_coverage(tmp_path, monkeypatch, capsys):
    """A failing pytest exit status is returned even when the coverage comparison passes."""
    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, pytest_status=3)

    assert result.returncode == 3
    assert 'Coverage gate passed' in result.stdout


def test_a_report_without_a_module_of_the_package_fails_and_names_it(tmp_path, monkeypatch, capsys):
    """A module of the package missing from the report fails the gate, even when every reported file passes."""
    without_package = report({'pkg/a.py': summary(10, 10, 4, 4)}, package_files=())

    result, _ = run_gate(tmp_path, monkeypatch, capsys, coverage_report=without_package)

    assert result.returncode == 1
    assert 'check-coverage: the coverage report lacks these modules of sample_app:\n  sample_app/__init__.py\n' in (
        result.stderr
    )
    assert 'Coverage gate passed' not in result.stdout


def test_every_module_in_the_subpackages_must_be_in_the_report(tmp_path, monkeypatch, capsys):
    """Each module counts, at any depth, so a report that holds the package's other modules still fails."""
    present = ('sample_app/__init__.py', 'sample_app/sub/__init__.py')
    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=report({}, package_files=present),
        modules=('sub/__init__.py', 'sub/deep/__init__.py', 'sub/deep/mod.py'),
    )

    assert result.returncode == 1
    assert '\n  sample_app/sub/deep/__init__.py\n  sample_app/sub/deep/mod.py\n' in result.stderr
    assert '  sample_app/sub/__init__.py' not in result.stderr


def test_a_symlinked_module_matches_the_target_path_that_coverage_reports(tmp_path, monkeypatch, capsys):
    """coverage.py reports a symlinked module under its target's path, so the gate resolves both sides."""
    coverage_report = report({'shared.py': summary(1, 1, 0, 0)})

    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=coverage_report, links={'link.py': '../shared.py'},
        setup=lambda project: (project / 'shared.py').touch(),
    )

    assert result.returncode == 0, result.stderr


def test_a_symlinked_directory_in_the_package_fails_the_gate(tmp_path, monkeypatch, capsys):
    """Neither the walk nor coverage.py looks behind a directory symlink, so a subpackage there is refused."""
    def make_real(project):
        real = project / 'real_sub'
        real.mkdir()
        (real / '__init__.py').touch()
        (real / 'extra.py').touch()

    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, links={'sub': '../real_sub'}, setup=make_real,
    )

    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: sample_app/sub is a symlinked directory in sample_app')
    assert 'Coverage gate passed' not in result.stdout


@pytest.mark.parametrize('target', ['missing', 'unsearchable'])
def test_a_symlink_whose_target_the_gate_cannot_inspect_fails_it(tmp_path, monkeypatch, capsys, target):
    """os.walk lists such a symlink among the files, even if it leads to a subpackage, so the gate refuses it."""
    if target == 'unsearchable' and os.geteuid() == 0:
        pytest.skip('root searches a directory without search permission')
    locked_holder = []

    def make_locked(project):
        locked = project / 'locked'
        locked_holder.append(locked)
        if target == 'unsearchable':
            real = locked / 'real_sub'
            real.mkdir(parents=True)
            (real / '__init__.py').touch()
            (real / 'extra.py').touch()
            locked.chmod(0)

    try:
        result, _ = run_gate(
            tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, links={'sub': '../locked/real_sub'},
            setup=make_locked,
        )
    finally:
        for locked in locked_holder:
            if locked.exists():
                locked.chmod(0o755)

    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: sample_app/sub is a symlink in sample_app whose target ')
    assert 'Coverage gate passed' not in result.stdout


def test_a_symlink_to_a_file_that_is_no_module_passes(tmp_path, monkeypatch, capsys):
    """A symlink to a regular file whose name is no module, such as a data file, cannot hide a subpackage."""
    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, links={'NOTES': '../notes.txt'},
        setup=lambda project: (project / 'notes.txt').touch(),
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason='root lists a directory without read permission')
@pytest.mark.parametrize('name', ['sub', 'not-a-package'])
def test_a_directory_that_the_gate_cannot_list_fails_it_only_if_it_can_hold_modules(
    tmp_path, monkeypatch, capsys, name,
):
    """An unreadable subpackage could hide a module, so it fails the gate; a directory that is no package is skipped."""
    locked_holder = []

    def lock(project):
        locked = project / 'sample_app' / name
        locked_holder.append(locked)
        locked.chmod(0)

    try:
        result, _ = run_gate(
            tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT, modules=(f'{name}/extra.py',), setup=lock,
        )
    finally:
        for locked in locked_holder:
            locked.chmod(0o755)

    if name == 'sub':
        assert result.returncode == 1
        assert result.stderr.startswith('check-coverage: cannot list sample_app/sub (Permission denied);')
    else:
        assert result.returncode == 0, result.stderr


def test_files_that_are_not_modules_of_the_package_are_not_required(tmp_path, monkeypatch, capsys):
    """A .py file whose name or directory is no identifier, and a file of another type, cannot fail the gate."""
    result, _ = run_gate(
        tmp_path, monkeypatch, capsys, coverage_report=PASSING_REPORT,
        modules=('.#lock.py', 'my-tool.py', 'my-data/script.py', 'data.txt', 'stub.pyi'),
    )

    assert result.returncode == 0, result.stderr


# The tests below run the real pytest and pytest-cov of this interpreter in a temporary project, the
# project of finding 2 of the framework review: a package example, a further source, and tests.
EXAMPLE = {'example/__init__.py': 'def untouched():\n    return 1\n'}
OTHER = {
    'other/__init__.py': 'value = 1\n',
    'tests/test_other.py': 'import other\n\n\ndef test_other():\n    assert other.value == 1\n',
}
TESTS_EXAMPLE = {
    'tests/test_example.py': 'import example\n\n\ndef test_example():\n    assert example.untouched() == 1\n',
}


def run_real_gate(tmp_path, files, addopts, coverage_settings=''):
    """Run check_coverage.py as a real subprocess with the active interpreter's pytest and pytest-cov."""
    project = tmp_path / 'project'
    home = tmp_path / 'home'
    temp = tmp_path / 'tmp'
    for directory in (project, home, temp):
        directory.mkdir()
    (project / '.python-version').write_text(platform.python_version() + '\n', encoding='utf-8')
    (project / 'pyproject.toml').write_text(
        '[project]\nname = "example"\n\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'
        f'addopts = "{addopts}"\n{coverage_settings}',
        encoding='utf-8',
    )
    for path, content in files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text(content, encoding='utf-8')
    env = {
        'PATH': os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
        'HOME': str(home),
        'TMPDIR': str(temp),
        'LC_ALL': 'en_US.UTF-8' if sys.platform == 'darwin' else 'C.UTF-8',
        'PYTHONUTF8': '1',
        'PYTHONPATH': str(project),
        'COVERAGE_THRESHOLD': '100',
    }
    result = subprocess.run(
        [sys.executable, str(SCRIPT), '-q', '-p', 'no:cacheprovider'],
        cwd=project, env=env, stdin=subprocess.DEVNULL, check=False, capture_output=True, text=True, timeout=30,
    )
    assert list(temp.iterdir()) == []
    return result


def test_the_package_is_measured_although_the_project_measures_another_source(tmp_path):
    """The probe of finding 2: the project measures only other, and the untested example still fails the gate."""
    result = run_real_gate(tmp_path, {**EXAMPLE, **OTHER}, '--cov=other --cov-branch')

    assert result.returncode == 1, f'exit {result.returncode}, expected 1\n{result.stdout}{result.stderr}'
    assert '\n  example/__init__.py: 0.0% / n/a\n' in result.stderr
    assert 'other/__init__.py' not in result.stderr
    assert 'lacks these modules' not in result.stderr


def test_the_probe_passes_once_a_test_covers_the_package(tmp_path):
    """The same project passes when its tests cover example, so the gate measures it without the project's help."""
    result = run_real_gate(tmp_path, {**EXAMPLE, **OTHER, **TESTS_EXAMPLE}, '--cov=other --cov-branch')

    assert result.returncode == 0, f'exit {result.returncode}, expected 0\n{result.stdout}{result.stderr}'
    assert 'Coverage gate passed: every file and the total reach 100%' in result.stdout


@pytest.mark.parametrize('tested', [False, True], ids=['untested', 'tested'])
def test_a_further_source_of_the_project_stays_measured(tmp_path, tested):
    """With --cov=example --cov=scripts, the gate's own --cov keeps scripts in the measurement."""
    scripts_test = (
        'import scripts\n\n\ndef test_tool():\n    assert scripts.tool() == 2\n' if tested
        else 'import scripts\n\n\ndef test_import():\n    assert scripts\n'
    )
    files = {
        **EXAMPLE, **TESTS_EXAMPLE,
        'scripts/__init__.py': 'def tool():\n    return 2\n',
        'tests/test_scripts.py': scripts_test,
    }

    result = run_real_gate(tmp_path, files, '--cov=example --cov=scripts --cov-branch')

    if tested:
        assert result.returncode == 0, f'exit {result.returncode}, expected 0\n{result.stdout}{result.stderr}'
    else:
        assert result.returncode == 1, f'exit {result.returncode}, expected 1\n{result.stdout}{result.stderr}'
        assert '\n  scripts/__init__.py: 50.0% / n/a\n' in result.stderr
        assert 'example/' not in result.stderr


def test_a_module_that_no_test_imports_fails_the_gate(tmp_path):
    """An unimported module of the package is measured at 0%, so a check of the imported files alone fails."""
    files = {**EXAMPLE, **TESTS_EXAMPLE, 'example/extra.py': 'x = 1\n'}

    result = run_real_gate(tmp_path, files, '--cov=example --cov-branch')

    assert result.returncode == 1, f'exit {result.returncode}, expected 1\n{result.stdout}{result.stderr}'
    assert '\n  example/extra.py: 0.0% / n/a\n' in result.stderr


@pytest.mark.parametrize(('addopts', 'coverage_settings'), [
    ('--cov --cov-branch', ''),
    ('--cov=example --cov-branch', '\n[tool.coverage.run]\nomit = ["example/extra.py"]\n'),
], ids=['bare-cov', 'omit'])
def test_a_setting_that_drops_a_module_of_the_package_fails_the_gate(tmp_path, addopts, coverage_settings):
    """A bare --cov measures only the files that ran, and omit drops one, so the gate names the missing module."""
    files = {**EXAMPLE, **TESTS_EXAMPLE, 'example/extra.py': 'x = 1\n'}

    result = run_real_gate(tmp_path, files, addopts, coverage_settings)

    assert result.returncode == 1, f'exit {result.returncode}, expected 1\n{result.stdout}{result.stderr}'
    assert 'check-coverage: the coverage report lacks these modules of example:\n  example/extra.py\nMeasure' in (
        result.stderr
    )
    assert 'example/__init__.py' not in result.stderr

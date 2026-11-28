"""Exercise the coverage gate script with an owned pytest stub and synthetic reports, and with the real pytest."""

import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# The tests run the gate with this interpreter's python3, which the gate requires to be 3.11 or later.
pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11), reason="check-coverage.sh runs on the project's Python, whose minimum is 3.11",
)

SCRIPT = Path(__file__).resolve().parents[1] / 'check-coverage.sh'


def summary(statements, covered_lines, branches, covered_branches):
    """Build a coverage.py JSON summary with the keys the gate reads.

    Args:
        statements: Number of measured statements.
        covered_lines: Number of executed statements.
        branches: Number of measured branches.
        covered_branches: Number of taken branches.

    Returns:
        A summary mapping in coverage.py's JSON report shape.
    """
    return {
        'num_statements': statements,
        'covered_lines': covered_lines,
        'num_branches': branches,
        'covered_branches': covered_branches,
    }


def report(files, package_files=('sample_app/__init__.py',)):
    """Build a coverage.py JSON report whose totals sum the given per-file summaries.

    Args:
        files: Mapping of measured path to its summary.
        package_files: Paths of the package's modules, added with nothing measured, because the gate
            requires every module of the package in the report. By default the stub's empty package.

    Returns:
        A report mapping with ``files`` and ``totals``.
    """
    files = {**{path: summary(0, 0, 0, 0) for path in package_files}, **files}
    keys = ('num_statements', 'covered_lines', 'num_branches', 'covered_branches')
    totals = {key: sum(data[key] for data in files.values()) for key in keys}
    return {'files': {path: {'summary': data} for path, data in files.items()}, 'totals': totals}


def python3_version():
    """Return the ``platform.python_version()`` of the ``python3`` the gate runs, and its path.

    Returns:
        The version string, such as ``3.14.4``, and the interpreter's path.
    """
    python3 = shutil.which('python3')
    assert python3 is not None, 'python3 is required by the gate script'
    probe = subprocess.run(
        [python3, '-c', 'import platform; print(platform.python_version())'],
        check=True, capture_output=True, text=True,
    )
    return probe.stdout.strip(), python3


MATCHING_PIN = object()


def run_gate(
    runner, *, coverage_report=None, pytest_status=0, threshold=None, args=(), python_version=MATCHING_PIN,
    package_root=None, package_link=None, pyproject='[project]\nname = "sample-app"\n', modules=(),
    links=None, setup=None,
):
    """Run the gate through the shared owned-subprocess runner with a ``pytest`` stub first on ``PATH``.

    The stub never runs tests: it records its arguments, copies the synthetic report (if any) to
    the ``--cov-report=json:<path>`` destination and exits with ``pytest_status``.

    Args:
        runner: The shared shell-script runner; its working directory holds the stub and its records.
        coverage_report: Report mapping for the stub to write, or None to write no report.
        pytest_status: Exit status of the stub.
        threshold: ``COVERAGE_THRESHOLD`` value, or None to leave it unset.
        args: Arguments forwarded to the gate.
        python_version: Content of the ``.python-version`` written to the working directory; by
            default the major and minor version of the gate's ``python3``, or None to write no file.
        package_root: Directory the child's ``sample_app`` resolves from, through ``PYTHONPATH``;
            by default the working directory, which then holds an empty package.
        package_link: Directory that the working directory's ``sample_app`` is a symlink to,
            instead of an empty package; the target must already hold ``__init__.py``.
        pyproject: Content of the ``pyproject.toml`` written to the working directory, or None to write
            none. By default it names the project ``sample-app``, whose package is ``sample_app``.
        modules: Further empty files to create, at paths relative to the working directory's package.
        links: Mapping of a path relative to the package to the target of a symlink created there.
        setup: A callable run after the package is built and before the gate runs.

    Returns:
        The completed process and the stub's recorded arguments, or None if the stub never ran.
    """
    actual, python3 = python3_version()
    if python_version is MATCHING_PIN:
        python_version = '.'.join(actual.split('.')[:2]) + '\n'
    if python_version is not None:
        (runner.cwd / '.python-version').write_text(python_version, encoding='utf-8')
    if pyproject is not None:
        (runner.cwd / 'pyproject.toml').write_text(pyproject, encoding='utf-8')
    if package_link is None:
        (runner.cwd / 'sample_app').mkdir()
        (runner.cwd / 'sample_app' / '__init__.py').touch()
    else:
        (runner.cwd / 'sample_app').symlink_to(package_link)
    for module in modules:
        (runner.cwd / 'sample_app' / module).parent.mkdir(parents=True, exist_ok=True)
        (runner.cwd / 'sample_app' / module).touch()
    for link, target in (links or {}).items():
        (runner.cwd / 'sample_app' / link).symlink_to(target)
    if setup is not None:
        setup()
    stub_dir = runner.cwd / 'bin'
    stub_dir.mkdir()
    invocations = runner.cwd / 'pytest-invocation'
    source = runner.cwd / 'report-source.json'
    if coverage_report is not None:
        source.write_text(json.dumps(coverage_report), encoding='utf-8')
    stub = stub_dir / 'pytest'
    stub.write_text(
        '#!/bin/bash\n'
        f'printf "%s\\n" "$@" > {shlex.quote(str(invocations))}\n'
        'for arg in "$@"; do\n'
        '    case "$arg" in\n'
        '        --cov-report=json:*)\n'
        f'            if [ -e {shlex.quote(str(source))} ]; then\n'
        f'                cp {shlex.quote(str(source))} "${{arg#--cov-report=json:}}"\n'
        '            fi ;;\n'
        '    esac\n'
        'done\n'
        f'exit {pytest_status}\n',
        encoding='utf-8',
    )
    stub.chmod(0o755)
    env = {'PYTHONPATH': str(package_root or runner.cwd)}
    if threshold is not None:
        env['COVERAGE_THRESHOLD'] = threshold
    result = runner(SCRIPT, *args, path_dirs=(stub_dir, Path(python3).parent), env=env)
    # The gate must remove its mktemp report from the owned TMPDIR on every path.
    assert list(runner.temp.iterdir()) == []
    recorded = invocations.read_text(encoding='utf-8').splitlines() if invocations.exists() else None
    return result, recorded


PASSING_REPORT = report({'pkg/a.py': summary(100, 90, 20, 18), 'pkg/b.py': summary(50, 45, 10, 9)})
DEFAULT_THRESHOLDS = pytest.mark.parametrize('threshold', [None, '', '80'], ids=['unset', 'empty', 'explicit'])


@pytest.mark.parametrize(
    'threshold', ['nan', 'NaN', 'inf', '-inf', 'infinity', '-1', '-0.5', '100.1', '1e3', 'eighty', '80%'],
)
def test_invalid_threshold_fails_clearly_without_running_pytest(run_shell_script, threshold):
    """Non-numeric, non-finite and out-of-range thresholds exit non-zero with a message before pytest runs."""
    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, threshold=threshold)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith('check-coverage: COVERAGE_THRESHOLD')
    assert repr(threshold) in result.stderr
    assert result.stdout == ''


def test_a_package_from_another_tree_fails_without_running_pytest(run_shell_script, tmp_path_factory):
    """A sample_app that resolves elsewhere stops the gate, naming both locations."""
    other = tmp_path_factory.mktemp('other-tree')
    (other / 'sample_app').mkdir()
    (other / 'sample_app' / '__init__.py').touch()

    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, package_root=other)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith('check-coverage: sample_app resolves to')
    assert str((other / 'sample_app').resolve()) in result.stderr
    assert str((run_shell_script.cwd / 'sample_app').resolve()) in result.stderr
    assert 'PYTHONPATH' in result.stderr



@pytest.mark.parametrize('inside', [False, True], ids=['outside', 'inside'])
def test_a_symlinked_package_runs_pytest_only_if_it_resolves_inside_the_working_tree(
    run_shell_script, tmp_path_factory, inside,
):
    """A package symlink resolves to its target on both sides of the check, so only containment can refuse it."""
    parent = run_shell_script.cwd / 'src' if inside else tmp_path_factory.mktemp('other-tree')
    target = parent / 'sample_app'
    target.mkdir(parents=True)
    (target / '__init__.py').touch()

    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, package_link=target)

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
def test_a_project_without_a_name_fails_without_running_pytest(run_shell_script, pyproject, message):
    """The package comes only from pyproject.toml's project name, so the gate stops without one."""
    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, pyproject=pyproject)

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith(message)


def test_the_package_is_the_project_name_with_underscores(run_shell_script):
    """A dashed project name maps to its package, and the gate checks that package, not another."""
    result, recorded = run_gate(
        run_shell_script, coverage_report=PASSING_REPORT, pyproject='[project]\nname = "other-app"\n',
    )

    assert recorded is None
    assert result.stderr.startswith('check-coverage: other_app resolves to None, not ')


def write_configuration(runner, content):
    """Return a setup step that writes ``agent-workflow.json`` with the given bytes into the working directory."""
    return lambda: (runner.cwd / 'agent-workflow.json').write_bytes(content)


@pytest.mark.parametrize('content', [
    b'{"package": "sample_app", "dispatch": {"model": "m", "effort": "e"}}',
    b'{"check_docs": {}}',
], ids=['same-package', 'no-package-key'])
def test_a_configuration_that_agrees_with_the_project_name_runs_pytest(run_shell_script, content):
    """A package key equal to the derived package, or none at all, lets the gate measure the package."""
    result, recorded = run_gate(
        run_shell_script, coverage_report=PASSING_REPORT, setup=write_configuration(run_shell_script, content),
    )

    assert result.returncode == 0, result.stderr
    assert recorded is not None
    assert '--cov=sample_app' in recorded


@pytest.mark.parametrize(('content', 'message'), [
    (b'{"package": "other_app"}', "agent-workflow.json names the package 'other_app', but the pyproject.toml "
     "project name 'sample-app' gives 'sample_app'; the supported layout is one package at the root"),
    (b'{"package": "sample-app"}', "agent-workflow.json names the package 'sample-app', but"),
    (b'{"package": ["sample_app"]}', "agent-workflow.json names the package ['sample_app'], but"),
    (b'{"package": "sample_app"', 'cannot read agent-workflow.json ('),
    (b'\xff', 'cannot read agent-workflow.json ('),
    (b'["sample_app"]', 'agent-workflow.json is not a JSON object'),
], ids=['other-package', 'dashed', 'not-a-string', 'invalid-json', 'not-utf-8', 'not-an-object'])
def test_a_configuration_that_names_another_package_fails_without_running_pytest(run_shell_script, content, message):
    """mutate.py reads the package key, so a key that names another package, or an unreadable file, stops the gate."""
    result, recorded = run_gate(
        run_shell_script, coverage_report=PASSING_REPORT, setup=write_configuration(run_shell_script, content),
    )

    assert recorded is None
    assert result.returncode == 1
    assert result.stderr.startswith(f'check-coverage: {message}')


def test_a_symlinked_configuration_fails_without_reading_its_target(run_shell_script, tmp_path):
    """The gate reads only the project's own configuration, never a file that a symlink leads to."""
    outside = tmp_path / 'outside.json'
    outside.write_text('{"package": "sample_app"}', encoding='utf-8')
    result, recorded = run_gate(
        run_shell_script, coverage_report=PASSING_REPORT,
        setup=lambda: (run_shell_script.cwd / 'agent-workflow.json').symlink_to(outside),
    )

    assert recorded is None
    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: agent-workflow.json is a symlink; the gate reads only')


def test_a_report_without_branch_data_fails_with_the_setting_to_change(run_shell_script):
    """Without branch measurement the report holds no branches, and the gate names the setting instead of crashing."""
    without = report({'pkg/a.py': summary(10, 10, 0, 0)})
    for data in [without['totals'], *(entry['summary'] for entry in without['files'].values())]:
        del data['num_branches'], data['covered_branches']
    result, recorded = run_gate(run_shell_script, coverage_report=without)

    assert recorded is not None
    assert result.returncode == 1
    assert 'check-coverage: the coverage report holds no branch data; set branch = true under' in result.stderr
    assert 'Traceback' not in result.stderr


def test_the_working_tree_package_runs_pytest(run_shell_script):
    """A package resolving to the working directory passes the check and reaches pytest."""
    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT)

    assert result.returncode == 0, result.stderr
    assert recorded is not None


def test_matching_pins_run_pytest(run_shell_script):
    """A full-version pin equal to the interpreter, after comment and blank lines, lets the gate run pytest."""
    actual, _ = python3_version()

    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, python_version=f'# pin\n\n{actual}\n')

    assert recorded is not None
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('pin_kind', ['other-major', 'longer-minor-prefix', 'other-patch'])
def test_interpreter_not_matching_the_pin_fails_without_running_pytest(run_shell_script, pin_kind):
    """A pin naming another version, a shorter minor that is only a string prefix, or another patch fails first."""
    actual, _ = python3_version()
    major, minor = actual.split('.')[:2]
    pin = {
        'other-major': f'{int(major) + 1}.{minor}',
        # '3.1' is a string prefix of '3.14.4' but names a different minor version.
        'longer-minor-prefix': f'{major}.{minor[:-1]}' if len(minor) > 1 else f'{major}.{minor}9',
        'other-patch': f'{major}.{minor}.9999',
    }[pin_kind]

    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, python_version=f'{pin}\n')

    assert recorded is None
    assert result.returncode != 0
    assert result.stderr.startswith(f'check-coverage: python3 is Python {actual}, but .python-version pins {pin};')
    assert result.stdout == ''


@pytest.mark.parametrize(('python_version', 'message'), [
    (None, 'check-coverage: cannot read .python-version'),
    ('# no version here\n\n', 'check-coverage: .python-version names no Python version'),
], ids=['missing', 'empty'])
def test_unusable_python_version_file_fails_without_running_pytest(run_shell_script, python_version, message):
    """A missing .python-version, or one without a version line, stops the gate before pytest runs."""
    result, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, python_version=python_version)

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
def test_boundary_thresholds_are_accepted_and_applied(run_shell_script, threshold, coverage_report):
    """Thresholds of 0 and 100 are valid and gate a report at exactly that coverage."""
    result, recorded = run_gate(run_shell_script, coverage_report=coverage_report, threshold=threshold)

    assert recorded is not None
    assert result.returncode == 0, result.stderr
    assert f'every file and the total reach {threshold}%' in result.stdout


def test_a_package_of_empty_modules_passes(run_shell_script):
    """A report whose files measure no statement passes, and its total reads n/a instead of crashing the gate."""
    result, _ = run_gate(run_shell_script, coverage_report=report({}), threshold='100')

    assert result.returncode == 0, result.stderr
    assert 'every file and the total reach 100% (total n/a statement / n/a branch).' in result.stdout


def test_hundred_threshold_still_rejects_incomplete_coverage(run_shell_script):
    """The inclusive upper bound keeps comparing files rather than accepting everything."""
    result, _ = run_gate(run_shell_script, coverage_report=report({'pkg/a.py': summary(10, 9, 4, 4)}), threshold='100')

    assert result.returncode == 1
    assert 'pkg/a.py: 90.0% / 100.0%' in result.stderr


def test_pytest_receives_owned_report_path_then_forwarded_arguments(run_shell_script):
    """The gate passes a JSON report path inside TMPDIR followed by the caller's options unchanged."""
    _, recorded = run_gate(run_shell_script, coverage_report=PASSING_REPORT, args=('-q', '-p', 'no:cacheprovider'))

    assert recorded is not None
    report_option, package_option, *forwarded = recorded
    assert report_option.startswith(f'--cov-report=json:{run_shell_script.temp}/coverage-')
    assert package_option == '--cov=sample_app'
    assert forwarded == ['-q', '-p', 'no:cacheprovider']


def test_missing_report_fails_with_pytest_status(run_shell_script):
    """A pytest run that writes no report fails the gate and names pytest's exit status."""
    result, recorded = run_gate(run_shell_script, pytest_status=4)

    assert recorded is not None
    assert result.returncode == 1
    assert 'check-coverage: pytest produced no coverage report (exit 4)' in result.stderr


@DEFAULT_THRESHOLDS
def test_reports_at_or_above_default_threshold_pass(run_shell_script, threshold):
    """With the default 80, files above it and a file exactly at it pass the gate."""
    at_threshold = report({'pkg/a.py': summary(100, 90, 20, 18), 'pkg/b.py': summary(100, 80, 50, 40)})

    result, _ = run_gate(run_shell_script, coverage_report=at_threshold, threshold=threshold)

    assert result.returncode == 0, result.stderr
    assert 'Coverage gate passed: every file and the total reach 80%' in result.stdout
    assert result.stderr == ''


@DEFAULT_THRESHOLDS
@pytest.mark.parametrize(
    ('low', 'expected'),
    [(summary(100, 79, 10, 10), 'pkg/b.py: 79.0% / 100.0%'), (summary(100, 100, 10, 7), 'pkg/b.py: 100.0% / 70.0%')],
    ids=['statements', 'branches'],
)
def test_single_file_below_default_threshold_fails_despite_passing_total(run_shell_script, threshold, low, expected):
    """A file below 80% statement or branch coverage fails the gate and is named while the total passes."""
    coverage_report = report({'pkg/a.py': summary(400, 400, 100, 100), 'pkg/b.py': low})

    result, _ = run_gate(run_shell_script, coverage_report=coverage_report, threshold=threshold)

    assert result.returncode == 1
    assert 'Coverage below 80% (statement/branch):' in result.stderr
    assert expected in result.stderr
    assert 'pkg/a.py' not in result.stderr
    assert 'TOTAL' not in result.stderr


def test_pytest_failure_status_takes_precedence_over_passing_coverage(run_shell_script):
    """A failing pytest exit status is returned even when the coverage comparison passes."""
    result, _ = run_gate(run_shell_script, coverage_report=PASSING_REPORT, pytest_status=3)

    assert result.returncode == 3
    assert 'Coverage gate passed' in result.stdout


def test_a_report_without_a_module_of_the_package_fails_and_names_it(run_shell_script):
    """A module of the package missing from the report fails the gate, even when every reported file passes."""
    without_package = report({'pkg/a.py': summary(10, 10, 4, 4)}, package_files=())

    result, _ = run_gate(run_shell_script, coverage_report=without_package)

    assert result.returncode == 1
    assert 'check-coverage: the coverage report lacks these modules of sample_app:\n  sample_app/__init__.py\n' in (
        result.stderr
    )
    assert 'Coverage gate passed' not in result.stdout


def test_every_module_in_the_subpackages_must_be_in_the_report(run_shell_script):
    """Each module counts, at any depth, so a report that holds the package's other modules still fails."""
    present = ('sample_app/__init__.py', 'sample_app/sub/__init__.py')
    result, _ = run_gate(
        run_shell_script, coverage_report=report({}, package_files=present),
        modules=('sub/__init__.py', 'sub/deep/__init__.py', 'sub/deep/mod.py'),
    )

    assert result.returncode == 1
    assert '\n  sample_app/sub/deep/__init__.py\n  sample_app/sub/deep/mod.py\n' in result.stderr
    assert '  sample_app/sub/__init__.py' not in result.stderr


def test_a_symlinked_module_matches_the_target_path_that_coverage_reports(run_shell_script):
    """coverage.py reports a symlinked module under its target's path, so the gate resolves both sides."""
    (run_shell_script.cwd / 'shared.py').touch()
    coverage_report = report({'shared.py': summary(1, 1, 0, 0)})

    result, _ = run_gate(run_shell_script, coverage_report=coverage_report, links={'link.py': '../shared.py'})

    assert result.returncode == 0, result.stderr


def test_a_symlinked_directory_in_the_package_fails_the_gate(run_shell_script):
    """Neither the walk nor coverage.py looks behind a directory symlink, so a subpackage there is refused."""
    real = run_shell_script.cwd / 'real_sub'
    real.mkdir()
    (real / '__init__.py').touch()
    (real / 'extra.py').touch()

    result, _ = run_gate(run_shell_script, coverage_report=PASSING_REPORT, links={'sub': '../real_sub'})

    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: sample_app/sub is a symlinked directory in sample_app')
    assert 'Coverage gate passed' not in result.stdout


@pytest.mark.parametrize('target', ['missing', 'unsearchable'])
def test_a_symlink_whose_target_the_gate_cannot_inspect_fails_it(run_shell_script, target):
    """os.walk lists such a symlink among the files, even if it leads to a subpackage, so the gate refuses it."""
    if target == 'unsearchable' and os.geteuid() == 0:
        pytest.skip('root searches a directory without search permission')
    locked = run_shell_script.cwd / 'locked'
    real = locked / 'real_sub'
    if target == 'unsearchable':
        real.mkdir(parents=True)
        (real / '__init__.py').touch()
        (real / 'extra.py').touch()
    try:
        result, _ = run_gate(
            run_shell_script, coverage_report=PASSING_REPORT, links={'sub': '../locked/real_sub'},
            setup=lambda: locked.chmod(0) if target == 'unsearchable' else None,
        )
    finally:
        if locked.exists():
            locked.chmod(0o755)

    assert result.returncode == 1
    assert result.stderr.startswith('check-coverage: sample_app/sub is a symlink in sample_app whose target ')
    assert 'Coverage gate passed' not in result.stdout


def test_a_symlink_to_a_file_that_is_no_module_passes(run_shell_script):
    """A symlink to a regular file whose name is no module, such as a data file, cannot hide a subpackage."""
    (run_shell_script.cwd / 'notes.txt').touch()

    result, _ = run_gate(run_shell_script, coverage_report=PASSING_REPORT, links={'NOTES': '../notes.txt'})

    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason='root lists a directory without read permission')
@pytest.mark.parametrize('name', ['sub', 'not-a-package'])
def test_a_directory_that_the_gate_cannot_list_fails_it_only_if_it_can_hold_modules(run_shell_script, name):
    """An unreadable subpackage could hide a module, so it fails the gate; a directory that is no package is skipped."""
    locked = run_shell_script.cwd / 'sample_app' / name
    try:
        result, _ = run_gate(
            run_shell_script, coverage_report=PASSING_REPORT, modules=(f'{name}/extra.py',),
            setup=lambda: locked.chmod(0),
        )
    finally:
        locked.chmod(0o755)

    if name == 'sub':
        assert result.returncode == 1
        assert result.stderr.startswith('check-coverage: cannot list sample_app/sub (Permission denied);')
    else:
        assert result.returncode == 0, result.stderr


def test_files_that_are_not_modules_of_the_package_are_not_required(run_shell_script):
    """A .py file whose name or directory is no identifier, and a file of another type, cannot fail the gate."""
    result, _ = run_gate(
        run_shell_script, coverage_report=PASSING_REPORT,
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


def run_real_gate(runner, files, addopts, coverage_settings=''):
    """Run the gate with the real pytest on a temporary project, at a threshold of 100.

    Args:
        runner: The shared shell-script runner; its working directory becomes the project.
        files: Mapping of project-relative path to content.
        addopts: The project's pytest options.
        coverage_settings: Further ``pyproject.toml`` text, such as a ``[tool.coverage.run]`` table.

    Returns:
        The completed process.
    """
    # The gate's python3 and pytest come from this interpreter's bin directory, as in a venv, so the
    # inner run has this pytest-cov whatever PATH the test run inherited.
    bin_dir = Path(sys.executable).parent
    assert (bin_dir / 'python3').exists() and (bin_dir / 'pytest').exists(), f'{bin_dir} lacks python3 or pytest'
    (runner.cwd / '.python-version').write_text(platform.python_version() + '\n', encoding='utf-8')
    (runner.cwd / 'pyproject.toml').write_text(
        '[project]\nname = "example"\n\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'
        f'addopts = "{addopts}"\n{coverage_settings}',
        encoding='utf-8',
    )
    for path, content in files.items():
        (runner.cwd / path).parent.mkdir(parents=True, exist_ok=True)
        (runner.cwd / path).write_text(content, encoding='utf-8')
    result = runner(
        SCRIPT, '-q', '-p', 'no:cacheprovider', path_dirs=(bin_dir,),
        env={'PYTHONPATH': str(runner.cwd), 'COVERAGE_THRESHOLD': '100'},
    )
    assert list(runner.temp.iterdir()) == []
    return result


def test_the_package_is_measured_although_the_project_measures_another_source(run_shell_script):
    """The probe of finding 2: the project measures only other, and the untested example still fails the gate."""
    result = run_real_gate(run_shell_script, {**EXAMPLE, **OTHER}, '--cov=other --cov-branch')

    assert result.returncode == 1, result.stdout + result.stderr
    assert '\n  example/__init__.py: 0.0% / n/a\n' in result.stderr
    assert 'other/__init__.py' not in result.stderr
    assert 'lacks these modules' not in result.stderr


def test_the_probe_passes_once_a_test_covers_the_package(run_shell_script):
    """The same project passes when its tests cover example, so the gate measures it without the project's help."""
    result = run_real_gate(run_shell_script, {**EXAMPLE, **OTHER, **TESTS_EXAMPLE}, '--cov=other --cov-branch')

    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Coverage gate passed: every file and the total reach 100%' in result.stdout


@pytest.mark.parametrize('tested', [False, True], ids=['untested', 'tested'])
def test_a_further_source_of_the_project_stays_measured(run_shell_script, tested):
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

    result = run_real_gate(run_shell_script, files, '--cov=example --cov=scripts --cov-branch')

    if tested:
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        assert result.returncode == 1, result.stdout + result.stderr
        assert '\n  scripts/__init__.py: 50.0% / n/a\n' in result.stderr
        assert 'example/' not in result.stderr


def test_a_module_that_no_test_imports_fails_the_gate(run_shell_script):
    """An unimported module of the package is measured at 0%, so a check of the imported files alone fails."""
    files = {**EXAMPLE, **TESTS_EXAMPLE, 'example/extra.py': 'x = 1\n'}

    result = run_real_gate(run_shell_script, files, '--cov=example --cov-branch')

    assert result.returncode == 1, result.stdout + result.stderr
    assert '\n  example/extra.py: 0.0% / n/a\n' in result.stderr


@pytest.mark.parametrize(('addopts', 'coverage_settings'), [
    ('--cov --cov-branch', ''),
    ('--cov=example --cov-branch', '\n[tool.coverage.run]\nomit = ["example/extra.py"]\n'),
], ids=['bare-cov', 'omit'])
def test_a_setting_that_drops_a_module_of_the_package_fails_the_gate(run_shell_script, addopts, coverage_settings):
    """A bare --cov measures only the files that ran, and omit drops one, so the gate names the missing module."""
    files = {**EXAMPLE, **TESTS_EXAMPLE, 'example/extra.py': 'x = 1\n'}

    result = run_real_gate(run_shell_script, files, addopts, coverage_settings)

    assert result.returncode == 1, result.stdout + result.stderr
    assert 'check-coverage: the coverage report lacks these modules of example:\n  example/extra.py\nMeasure' in (
        result.stderr
    )
    assert 'example/__init__.py' not in result.stderr

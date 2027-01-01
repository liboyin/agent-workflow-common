"""Exercise mutate.py with owned Git repositories and nested pytest runs."""

import contextlib
import os
import runpy
import signal
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import pytest

if sys.version_info < (3, 11):
    pytest.skip('mutate.py runs on the project\'s Python, whose minimum is 3.11', allow_module_level=True)

from review_repo import CALC, REFERENCES, TESTS, git, load, make_repo  # noqa: E402

mutate = load('mutate')


def write_mutants(path, *mutants):
    """Write a mutants file holding the given tuples."""
    path.write_text(f'MUTANTS = {list(mutants)!r}\n', encoding='utf-8')
    return path


def run_batch(tmp_path, repo, *mutants, extra=()):
    """Run a mutants file through the command line; return its status and the evidence path."""
    evidence = tmp_path / 'evidence.txt'
    mutants_file = write_mutants(tmp_path / 'mutants.py', *mutants)
    arguments = [str(mutants_file), '--evidence', str(evidence), '--repo', str(repo)]
    return mutate.main([*arguments, *extra]), evidence


def test_mutate_reports_a_killed_mutant_with_its_evidence(tmp_path, repo, capsys):
    """A mutant that fails its test is killed; the evidence carries provenance and leaves the repo alone."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert '[KILLED]' in text
    assert text.count('ACTUAL_IMPORT_PROVENANCE') == 2  # the baseline and the mutant
    assert 'modules=0' not in text
    assert 'CANDIDATE sha256=' in text
    assert 'randomly-seed=' in text
    assert 'BEHAVIORAL tests/test_calc.py::test_add' in text
    assert 'assert -1 == 3' in text
    assert 'threads=[]' in text
    assert 'FAILED tests/test_calc.py::test_add' in text
    assert 'advice:' not in text
    assert 'a + b' in (repo / CALC).read_text(encoding='utf-8')
    out = capsys.readouterr().out
    assert 'Not killed: 0' in out
    assert 'KILLED is mechanical: read each BEHAVIORAL line before you accept the kill as evidence.' in out


def test_mutate_gives_tests_an_owned_environment(tmp_path, repo, monkeypatch):
    """Inherited settings do not reach the tests, and home and temporary files stay in the owned copy."""
    monkeypatch.setenv('MONITOR_DIR', '/workspaces/handbrake-daemon/assets')
    probe = tmp_path / 'test_environment.py'
    probe.write_text('''import os
import tempfile
from pathlib import Path


def test_environment():
    \"\"\"Nothing leaks in.\"\"\"
    owned = Path(os.environ['MUTATE_SCRATCH']).parent / 'owned'
    assert 'MONITOR_DIR' not in os.environ
    assert Path(os.environ['HOME']) == owned
    assert Path(tempfile.gettempdir()) == owned
    assert os.environ['PYTHONUTF8'] == '1'
    assert os.environ['LC_ALL'] in ('C.UTF-8', 'en_US.UTF-8')
''', encoding='utf-8')
    status, evidence = run_batch(tmp_path, repo, (
        'M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_calc.py', 'tests/test_environment.py'],
    ), extra=('--add', f'{probe}=tests/test_environment.py'))
    assert status == 0, evidence.read_text(encoding='utf-8') if evidence.exists() else 'no evidence'


@pytest.mark.parametrize('run', [
    mutate.Run(0, '1 passed', None, ()), mutate.Run(1, '1 failed', None, ('FAILED t',)),
    mutate.Run(None, 'timed out', None, ()), mutate.Run(1, '1 error', 'seen', ('ERROR t',)),
    mutate.Run(4, 'usage', 'seen', ()), mutate.Run(1, 'no list', 'seen', ()),
    mutate.Run(1, 'no reason known', 'seen', ('FAILED t',)),
    mutate.Run(1, 'broken', 'seen', ('FAILED t',), ('NON_BEHAVIORAL t: SyntaxError',)),
    mutate.Run(1, 'mixed', 'seen', ('FAILED t', 'ERROR u'), ('BEHAVIORAL t: boom',)),
])
def test_verdict_is_invalid_without_provenance_or_behavioral_failures(run):
    """Only a failure of a test, with provenance verified, is evidence of a kill."""
    assert mutate.verdict(run) == 'INVALID'


def test_verdict_tells_survivors_from_kills():
    """A clean run survived; a behavioral failure with provenance killed."""
    assert mutate.verdict(mutate.Run(0, '1 passed', 'seen', ())) == 'SURVIVED'
    assert mutate.verdict(mutate.Run(1, '1 failed', 'seen', ('FAILED t',), ('BEHAVIORAL t: boom',))) == 'KILLED'


def test_mutate_restores_the_copy_between_mutants(tmp_path, repo):
    """Each mutant starts from the candidate: a second, equivalent mutant does not inherit the first."""
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS), ('M2', 'same', CALC, 'a + b', 'b + a', TESTS),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [KILLED]' in text
    assert 'M2 [SURVIVED]' in text


def test_mutate_counts_a_collection_error_as_invalid(tmp_path, repo):
    """A mutant that breaks imports proves nothing about behavior."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a +', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert '[INVALID]' in text
    assert 'advice: ' in text
    assert 'ERROR tests/test_calc.py' in text  # the evidence names what failed to collect


@pytest.mark.parametrize(('run', 'expected'), [
    (mutate.Run(None, 'timed out', None, ()), 'narrowest tests'),
    (mutate.Run(1, '1 failed', None, ('FAILED t',)), 'provenance was not verified'),
    (mutate.Run(4, 'usage', 'seen', ()), 'status 4'),
    (mutate.Run(1, 'mixed', 'seen', ('FAILED t', 'ERROR u'), ('BEHAVIORAL t: boom',)), 'in a finally'),
    (mutate.Run(1, 'broken', 'seen', ('FAILED t',), ('NON_BEHAVIORAL t: SyntaxError',)), 'broken code'),
    (mutate.Run(1, 'no reason known', 'seen', ('FAILED t',)), 'no failure reason'),
])
def test_advice_names_the_reason_a_run_is_not_evidence(run, expected):
    """Each kind of invalid run gets the remedy that fits it."""
    assert expected in mutate.advice(run)


@pytest.mark.parametrize(('run', 'rejected', 'expected'), [
    (mutate.Run(None, 'timed out', None, ()), 'the mutant adds a warning', 'narrowest tests'),
    (mutate.Run(1, '1 failed', None, ('FAILED t',)), 'the mutant adds a warning', 'provenance was not verified'),
    (mutate.Run(2, 'collection error', 'seen', ('ERROR t',)), 'the mutant broke syntax', 'the mutant broke syntax'),
    (mutate.Run(1, '1 failed', 'seen', ('FAILED t',), ('BEHAVIORAL t: boom',)), 'the mutant adds a warning', 'warning'),
])
def test_advice_reports_timeout_and_provenance_ahead_of_rejection(run, rejected, expected):
    """A syntax or warning rejection never hides a timeout or an unverified provenance."""
    assert expected in mutate.advice(run, rejected)


def focused(tmp_path, repo, *arguments):
    """Run tests with no mutant through the command line; return the status and the evidence text."""
    evidence = tmp_path / 'focused.txt'
    status = mutate.main(['--evidence', str(evidence), '--repo', str(repo), *arguments])
    return status, evidence.read_text(encoding='utf-8') if evidence.exists() else ''


def test_mutate_runs_tests_with_no_mutant(tmp_path, repo, capsys):
    """A focused run passes on the unmutated copy, with the candidate's identity and provenance."""
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py')
    assert status == 0
    assert 'CANDIDATE sha256=' in text
    assert "FOCUSED ['tests/test_calc.py'] exit=0 2 passed" in text
    assert 'ACTUAL_IMPORT_PROVENANCE' in text
    assert 'modules=0' not in text
    assert 'advice:' not in text
    assert 'FOCUSED' in capsys.readouterr().out


def test_mutate_reports_a_failing_focused_run(tmp_path, repo):
    """A focused run of a dirty candidate that fails its test exits with one and says why."""
    (repo / CALC).write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py')
    assert status == 1
    assert 'BEHAVIORAL tests/test_calc.py::test_add' in text
    assert 'advice:' not in text


def test_mutate_counts_a_focused_run_that_ran_nothing_as_not_evidence(tmp_path, repo):
    """A selection pytest cannot run is neither a pass nor a failure."""
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_absent.py')
    assert status == 2
    assert 'advice: ' in text


@pytest.mark.parametrize(('run', 'reason'), [
    (mutate.Run(None, 'timed out after 5 s', None, ()), 'the run timed out'),
    (mutate.Run(0, '2 passed', None, ()), 'provenance was not verified'),
    (mutate.Run(1, '1 failed', None, ('FAILED t',)), 'provenance was not verified'),
    (mutate.Run(4, 'no tests ran', 'seen', ()), 'pytest exited with status 4'),
])
def test_mutate_counts_an_unverified_focused_run_as_not_evidence(tmp_path, repo, run, reason):
    """A timeout, a run without provenance or a pytest usage error exits with two and gives the remedy."""
    with patch.object(mutate, 'run_tests', return_value=run):
        status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py')
    assert status == 2
    assert f'advice: {reason}' in text


def test_mutate_adds_a_probe_file_to_the_copy_only(tmp_path, repo):
    """A probe test reaches the copy and runs there; the repository gains nothing."""
    probe = tmp_path / 'probe.py'
    probe.write_text(
        'from sample_app.calc import add\n\n\ndef test_probe():\n    assert add(2, 2) == 5\n', encoding='utf-8',
    )
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_probe.py', '--add', f'{probe}=tests/test_probe.py')
    assert status == 1
    assert 'ADDED tests/test_probe.py sha256=' in text
    assert 'BEHAVIORAL tests/test_probe.py::test_probe' in text
    assert not (repo / 'tests/test_probe.py').exists()


def test_mutate_runs_mutants_against_an_added_probe(tmp_path, repo):
    """An added probe test can observe a mutant, and the evidence names the addition."""
    probe = tmp_path / 'probe.py'
    probe.write_text(
        'from sample_app.calc import add\n\n\ndef test_probe():\n    assert add(2, 3) == 5\n', encoding='utf-8',
    )
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_probe.py']),
        extra=('--add', f'{probe}=tests/test_probe.py'),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'ADDED tests/test_probe.py' in text
    assert 'M1 [KILLED]' in text


@pytest.mark.parametrize('value', ['no-separator', '=tests/x.py', '{source}=', '{source}=/abs.py', '{source}=../x.py'])
def test_mutate_refuses_a_malformed_addition(tmp_path, repo, capsys, value):
    """An addition needs a source and a relative path that stays inside the copy."""
    source = tmp_path / 'probe.py'
    source.touch()
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py', '--add', value.format(source=source))
    assert status == 2
    assert 'expected SOURCE=PATH' in capsys.readouterr().err
    assert text == ''


@pytest.mark.parametrize('kind', ['missing', 'directory', 'symlink'])
def test_mutate_refuses_an_addition_that_is_not_a_regular_file(tmp_path, kind):
    """Only a regular file is copied: a link could pull in content the caller did not name."""
    source = tmp_path / 'source'
    if kind == 'directory':
        source.mkdir()
    elif kind == 'symlink':
        (tmp_path / 'real').touch()
        source.symlink_to(tmp_path / 'real')
    with pytest.raises(ValueError, match='not a regular file'):
        mutate.parse_additions([f'{source}=tests/x.py'])


def test_mutate_refuses_an_addition_below_a_symlink(tmp_path):
    """A symlinked parent in the copy must not redirect the addition outside it."""
    outside, tree, source = tmp_path / 'outside', tmp_path / 'tree', tmp_path / 'probe.py'
    outside.mkdir()
    tree.mkdir()
    source.write_text('probe', encoding='utf-8')
    (tree / 'link').symlink_to(outside)
    with pytest.raises(ValueError, match='below a symlink'):
        mutate.add_file(tree, source, 'link/probe.py')
    assert not (outside / 'probe.py').exists()


def test_mutate_replaces_a_symlink_instead_of_writing_through_it(tmp_path):
    """An addition at a symlink's path replaces the link; the link's target keeps its content."""
    outside, tree, source = tmp_path / 'outside.py', tmp_path / 'tree', tmp_path / 'probe.py'
    outside.write_text('keep', encoding='utf-8')
    tree.mkdir()
    source.write_text('probe', encoding='utf-8')
    (tree / 'link.py').symlink_to(outside)
    mutate.add_file(tree, source, 'link.py')
    assert not (tree / 'link.py').is_symlink()
    assert (tree / 'link.py').read_text(encoding='utf-8') == 'probe'
    assert outside.read_text(encoding='utf-8') == 'keep'


def test_candidate_digest_tells_apart_a_mode_change_and_a_kind_change(tmp_path):
    """Equal bytes still give distinct digests for another mode or for a symlink, which evidence identity needs."""
    path = tmp_path / 'candidate'
    path.write_text('target', encoding='utf-8')
    path.chmod(0o644)
    plain = mutate.candidate_digest(tmp_path, ['candidate'])
    path.chmod(0o755)
    executable = mutate.candidate_digest(tmp_path, ['candidate'])
    path.unlink()
    path.symlink_to('target')
    link = mutate.candidate_digest(tmp_path, ['candidate'])
    assert len({plain, executable, link}) == 3


def test_candidate_digest_preserves_a_symlink_targets_trailing_slash(tmp_path):
    """A slash can change a link's behavior even when pathlib normalizes the target to the same path."""
    (tmp_path / 'target').write_text('content', encoding='utf-8')
    link = tmp_path / 'candidate'
    link.symlink_to('target')
    readable = mutate.candidate_digest(tmp_path, ['candidate', 'target'])
    link.unlink()
    link.symlink_to('target/')
    assert mutate.candidate_digest(tmp_path, ['candidate', 'target']) != readable


@pytest.mark.parametrize('arguments', [[], ['mutants.py', '--tests', 'tests/test_calc.py']])
def test_mutate_requires_either_a_mutants_file_or_tests(arguments, capsys):
    """The two modes exclude each other, and one of them is required."""
    with pytest.raises(SystemExit) as raised:
        mutate.main(['--evidence', 'e', *arguments])
    assert raised.value.code == 2
    assert 'either a mutants file or --tests' in capsys.readouterr().err


@pytest.mark.parametrize('inside_repository', [True, False])
def test_mutate_counts_an_escaped_import_as_invalid(tmp_path, repo, inside_repository):
    """A run that loads the application from the original repository or anywhere else is invalid."""
    outside = (repo if inside_repository else tmp_path) / 'outside'
    (outside / 'sample_app').mkdir(parents=True)
    (outside / 'sample_app/__init__.py').touch()
    (outside / 'sample_app/calc.py').write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    escape = f'import sys\nsys.path.insert(0, {str(outside)!r})\nfrom sample_app.calc import add'
    status, evidence = run_batch(tmp_path, repo, (
        'M1', 'adds', 'tests/test_calc.py', 'from sample_app.calc import add', escape, TESTS,
    ))
    assert status == 1
    assert '[INVALID]' in evidence.read_text(encoding='utf-8')


def test_mutate_counts_any_module_from_the_original_repository_as_invalid(tmp_path, repo):
    """Provenance covers more than the application: a helper from the original repository also escapes."""
    (repo / 'outside').mkdir()
    (repo / 'outside/helper_module.py').touch()
    escape = (
        f'import sys\nsys.path.insert(0, {str(repo / "outside")!r})\nimport helper_module\n'
        'from sample_app.calc import add'
    )
    status, evidence = run_batch(tmp_path, repo, (
        'M1', 'adds', 'tests/test_calc.py', 'from sample_app.calc import add', escape, TESTS,
    ))
    assert status == 1
    assert '[INVALID]' in evidence.read_text(encoding='utf-8')


def test_mutate_ignores_dependencies_in_an_in_repo_virtualenv_but_still_checks_application(tmp_path, repo):
    """A virtualenv inside the repository does not fail provenance, unless it supplies the application."""
    venv = repo / '.venv'
    site = venv / 'site-packages'
    site.mkdir(parents=True)
    (site / 'third_party_dep.py').write_text('VALUE = 1\n', encoding='utf-8')
    probe = tmp_path / 'test_venv.py'
    probe.write_text(f'''import sys
sys.prefix = {str(venv)!r}
sys.base_prefix = {str(tmp_path / "base")!r}
sys.path.insert(0, {str(site)!r})
import third_party_dep
from sample_app.calc import add


def test_uses_dep():
    """Third-party modules from the active in-repo venv are allowed."""
    assert add(third_party_dep.VALUE, 2) == 3
''', encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_venv.py']),
        extra=('--add', f'{probe}=tests/test_venv.py'),
    )
    assert status == 0, evidence.read_text(encoding='utf-8')
    # Even while the active venv lives inside the repository, importing a non-venv repo module still fails.
    (repo / 'outside').mkdir()
    (repo / 'outside/helper_module.py').write_text('EXTRA = 0\n', encoding='utf-8')
    helper_probe = tmp_path / 'test_venv_helper.py'
    helper_probe.write_text(f'''import sys
sys.prefix = {str(venv)!r}
sys.base_prefix = {str(tmp_path / "base")!r}
sys.path.insert(0, {str(site)!r})
sys.path.insert(0, {str(repo / "outside")!r})
import helper_module
import third_party_dep
from sample_app.calc import add


def test_uses_repo_helper():
    """Loading a non-venv helper from the original checkout still fails provenance."""
    assert add(third_party_dep.VALUE + helper_module.EXTRA, 2) == 3
''', encoding='utf-8')
    evidence.unlink()
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_venv_helper.py']),
        extra=('--add', f'{helper_probe}=tests/test_venv_helper.py'),
    )
    assert status == 2
    assert not evidence.exists()
    # Even inside the active venv, loading the application package from outside the scratch copy still fails.
    (site / 'sample_app').mkdir()
    (site / 'sample_app/__init__.py').touch()
    (site / 'sample_app/calc.py').write_text('def add(a, b):\n    return 3\n', encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_venv.py']),
        extra=('--add', f'{probe}=tests/test_venv.py'),
    )
    assert status == 2
    assert not evidence.exists()


def stand_in_run(tmp_path, pytest_source, timeout):
    """Run ``run_tests`` with a stand-in ``pytest`` module in the run's tree; return the run.

    The tree comes first on the run's ``PYTHONPATH``, so ``python -m pytest`` runs the stand-in.
    """
    tree, owned = tmp_path / 'tree', tmp_path / 'owned'
    tree.mkdir()
    owned.mkdir(exist_ok=True)
    (tree / 'pytest.py').write_text(pytest_source, encoding='utf-8')
    scratch = mutate.Scratch(tmp_path, tree, tmp_path, tmp_path, 'sample_app', '', ())
    return mutate.run_tests(scratch, tree, owned, ['t'], timeout)


def test_run_tests_ignores_a_report_left_by_an_earlier_run(tmp_path):
    """Evidence is only ever this process's own: a run that writes none has no provenance."""
    (tmp_path / 'owned').mkdir()
    stale = 'ACTUAL_IMPORT_PROVENANCE stale\nFAILURE_DETAIL BEHAVIORAL t: x\n'
    (tmp_path / 'owned/report.txt').write_text(stale, encoding='utf-8')
    run = stand_in_run(tmp_path, 'import sys\nprint("FAILED t\\n1 failed")\nsys.exit(1)\n', 30.0)
    assert (run.exit_code, run.summary) == (1, '1 failed')
    assert (run.provenance, run.details) == (None, ())
    assert mutate.verdict(run) == 'INVALID'


# The child records its ID, then waits for the test's signal, so it ends even if the runner leaks it.
_CHILD = """import os, pathlib, sys, time
marks = pathlib.Path(sys.argv[1])
(marks / 'started').write_text(str(os.getpid()))
while not (marks / 'go').exists():
    time.sleep(0.01)
(marks / 'late').write_text('the child ran after the runner returned')
"""
# The stand-in starts the child, waits until it has started, then hangs or exits. A hanging stand-in
# shares its pipes with the child, as a test's own subprocess would.
_STAND_IN = """import pathlib, subprocess, sys, time
marks = pathlib.Path({marks!r})
quiet = {{}} if {hang!r} else {{'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}}
subprocess.Popen([sys.executable, '-c', {child!r}, str(marks)], **quiet)
while not (marks / 'started').exists():
    time.sleep(0.01)
print('1 passed', flush=True)
if {hang!r}:
    time.sleep(60)
"""


@pytest.mark.parametrize('hang', [True, False])
def test_run_tests_stops_every_process_of_the_run_before_it_returns(tmp_path, hang):
    """A child that a test left running, after a timeout or a passing exit, cannot act once the run returns."""
    marks = tmp_path / 'marks'
    marks.mkdir()
    source = _STAND_IN.format(marks=str(marks), hang=hang, child=_CHILD)
    try:
        run = stand_in_run(tmp_path, source, 2.0 if hang else 30.0)
        assert (marks / 'started').exists(), 'the child never started, so the test proves nothing'
    finally:
        (marks / 'go').touch()
    # A live child sees the signal within 10 ms; only time can show that it never acts.
    time.sleep(0.5)
    assert not (marks / 'late').exists()
    assert (run.exit_code, run.summary) == ((None, 'timed out after 2 s') if hang else (0, '1 passed'))


def test_mutate_counts_broken_code_in_a_test_body_as_invalid(tmp_path, repo):
    """A SyntaxError raised while a test runs is reported as FAILED but proves nothing about behavior."""
    (repo / 'tests/test_calc.py').write_text('''def test_add():
    \"\"\"Import late, so a broken module fails the test rather than collection.\"\"\"
    from sample_app.calc import add
    assert add(1, 2) == 3
''', encoding='utf-8')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a +', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert '[INVALID]' in text
    assert 'NON_BEHAVIORAL tests/test_calc.py::test_add' in text


@pytest.mark.parametrize(('load', 'new'), [
    ('from sample_app.calc import add', 'a +'),
    ('from sample_app.calc import add', 'a + b\0'),
    ("add = runpy.run_path('sample_app/calc.py')['add']", 'a +'),
    ("path = os.path.relpath('sample_app/calc.py', tmp_path)\n    monkeypatch.chdir(tmp_path)\n"
     "    add = runpy.run_path(path)['add']", 'a +'),
    ("names = {}\n    exec(pathlib.Path('sample_app/calc.py').read_text(), names)\n    add = names['add']", 'a +'),
    ("try:\n        from sample_app.calc import add\n    except SyntaxError as error:\n"
     "        raise RuntimeError('cannot load') from error", 'a +'),
    ("code = 'from sample_app.calc import add; print(add(1, 2))'\n"
     "    add = lambda a, b: int(subprocess.run([sys.executable, '-c', code], stdout=subprocess.PIPE).stdout or 0)",
     'a +'),
], ids=['import', 'null-byte', 'relative-path', 'changed-directory', 'exec', 'wrapped', 'child-process'])
def test_mutate_counts_no_broken_syntax_as_a_kill(tmp_path, repo, load, new):
    """A mutant that does not compile proves nothing, whatever the failure of the test looks like."""
    (repo / 'tests/test_calc.py').write_text(f'''import os
import pathlib
import runpy
import subprocess
import sys


def test_add(monkeypatch, tmp_path):
    {load}
    assert add(1, 2) == 3
''', encoding='utf-8')
    git(repo, 'commit', '-q', '-a', '-m', 'load late')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', new, TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [INVALID]' in text
    assert 'FAILED tests/test_calc.py::test_add' in text
    assert 'advice: the mutant broke the syntax of its file' in text


@pytest.mark.parametrize(('name', 'text', 'expected'), [
    ('a.py', 'x = one\n', True), ('a.pyw', 'x = one\n', True), ('a', '#!/usr/bin/env python3\nx = one\n', True),
    ('a.ini', 'x = one\n', False), ('a', '#!/bin/sh\nx = one\n', False), ('a', 'x = one\n# python\n', False),
])
def test_only_the_name_or_the_first_line_shows_that_a_file_is_python(name, text, expected):
    """A setting or a shell script can look like Python source, but it has no Python syntax to break."""
    assert mutate._is_python(name, text) is expected


def test_mutate_kills_a_mutant_of_a_template_that_never_was_valid_python(tmp_path, repo):
    """A file that did not compile before has no syntax to break, whatever its name."""
    (repo / 'template.py').write_text('value = {{ name }} one\n', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''from pathlib import Path


def test_template():
    assert Path('template.py').read_text().endswith('one\\n')
''', encoding='utf-8')
    git(repo, 'add', 'template.py', 'tests')
    git(repo, 'commit', '-q', '-m', 'add a template')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'ends', 'template.py', '}} one', '}} two', TESTS))
    assert status == 0
    assert 'M1 [KILLED]' in evidence.read_text(encoding='utf-8')


def test_mutate_counts_no_broken_syntax_of_a_script_without_a_suffix_as_a_kill(tmp_path, repo):
    """The first line shows that such a file is Python."""
    (repo / 'script').write_text('#!/usr/bin/env python3\nTOTAL = 1 + 2\n', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''from pathlib import Path


def test_total():
    names = {}
    exec(Path('script').read_text(), names)
    assert names['TOTAL'] == 3
''', encoding='utf-8')
    git(repo, 'add', 'script', 'tests')
    git(repo, 'commit', '-q', '-m', 'add a script')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', 'script', '1 + 2', '1 +', TESTS))
    assert status == 1
    assert 'M1 [INVALID]' in evidence.read_text(encoding='utf-8')


@pytest.mark.parametrize('scope', ['error', 'ignore'])
@pytest.mark.parametrize('handler', [
    'raise', "raise RuntimeError('cannot load') from error", "raise ExceptionGroup('cannot load', [error])",
    'add = lambda a, b: 0',
], ids=['raised', 'wrapped', 'grouped', 'swallowed'])
def test_mutate_counts_no_mutant_that_adds_a_warning_of_the_compiler_as_a_kill(tmp_path, repo, scope, handler):
    """A filter that held only during the import can have turned the warning into a SyntaxError, or not."""
    (repo / 'tests/test_calc.py').write_text(f'''import warnings


def test_add():
    with warnings.catch_warnings():
        warnings.simplefilter({scope!r})
        try:
            from sample_app.calc import add
        except SyntaxError as error:
            {handler}
    assert add(1, 2) == 3
''', encoding='utf-8')
    git(repo, 'commit', '-q', '-a', '-m', 'filter warnings')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', "a - b if '\\q' else a", TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [INVALID]' in text
    assert 'FAILED tests/test_calc.py::test_add' in text
    assert 'advice: the mutant adds a warning of the compiler, ' in text


@pytest.mark.parametrize(('old', 'new', 'result'), [
    ('a + b', 'a - b', 'KILLED'), ('a + b', 'a +', 'INVALID'),
    ("'\\q'\n\n\ndef add(a, b):\n    return a + b", "''\n\n\ndef add(a, b):\n    return a - b or '\\q'", 'INVALID'),
], ids=['behavior', 'broken-syntax', 'moved-warning'])
def test_mutate_judges_a_mutant_of_a_file_that_already_has_a_warning(tmp_path, repo, old, new, result):
    """A warning of the candidate rejects no mutant, hides no broken syntax, and makes up for no warning elsewhere."""
    (repo / CALC).write_text("ESCAPE = '\\q'\n\n\ndef add(a, b):\n    return a + b\n", encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''import warnings


def test_add():
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            from sample_app.calc import add
        except SyntaxError:
            add = None
    assert add is not None
    assert add(1, 2) == 3
''', encoding='utf-8')
    (repo / 'pytest.ini').write_text('[pytest]\nfilterwarnings = error\n', encoding='utf-8')
    git(repo, 'add', 'pytest.ini', 'sample_app', 'tests')
    git(repo, 'commit', '-q', '-m', 'keep a warning')
    _, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, old, new, TESTS))
    assert f'M1 [{result}]' in evidence.read_text(encoding='utf-8')


@pytest.mark.parametrize(('new', 'error'), [
    ('return a + missing', 'NameError'), ('import sample_app.missing', 'ModuleNotFoundError'),
])
def test_mutate_counts_an_import_or_name_error_in_a_test_body_as_invalid(tmp_path, repo, new, error):
    """Code that refers to something that does not exist proves nothing about behavior."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'return a + b', new, TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [INVALID]' in text
    assert 'NON_BEHAVIORAL tests/test_calc.py::test_add: ' in text
    assert f'{error}: ' in text


@pytest.mark.parametrize(('source', 'load'), [
    ('x =\n', 'import sample_app.broken'),
    ('x = 1\0\n', 'import sample_app.broken'),
    ('x =\n', '''import contextlib, os, runpy, tempfile
        directory = tempfile.mkdtemp()
        path = os.path.relpath('sample_app/broken.py', directory)
        with contextlib.chdir(directory):
            runpy.run_path(path)'''),
], ids=['import', 'null-byte', 'changed-directory'])
def test_mutate_counts_a_syntax_error_in_another_file_of_the_copy_as_broken_code(tmp_path, repo, source, load):
    """A mutant that compiles can still lead the code to a module of the copy that does not."""
    (repo / 'sample_app/broken.py').write_text(source, encoding='utf-8')
    (repo / CALC).write_text(f'''def add(a, b):
    if a is None:
        {load}
    return a + b
''', encoding='utf-8')
    git(repo, 'add', 'sample_app')
    git(repo, 'commit', '-q', '-m', 'add a module that does not compile')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a is None', 'a == 1', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [INVALID]' in text
    assert 'NON_BEHAVIORAL tests/test_calc.py::test_add: ' in text


@pytest.mark.parametrize('failure', [
    "raise SyntaxError('broken PNG file')", "compile(data, '<string>', 'exec')", 'ast.parse(data)',
    'ast.parse(data, filename=ast.__file__)',
    "raise SyntaxError('no separator', ('record.dsl', 1, 1, data))",
    'ElementTree.fromstring(data)',
    "raise_from_c(SyntaxError('bad'))", "raise_from_c(ElementTree.ParseError('bad', (__file__, 1, 1, data)))",
], ids=[
    'raised', 'compile', 'ast', 'file-outside-the-copy', 'raised-with-a-name', 'library-type', 'future',
    'library-type-with-a-name',
])
@pytest.mark.parametrize('target', ['code', 'setting'])
def test_mutate_kills_a_mutant_that_lets_a_syntax_error_about_data_escape(tmp_path, repo, failure, target):
    """A SyntaxError that running code raises about its data is behavior, also if the mutated file is no Python."""
    (repo / 'sample_app/setting.ini').write_text('caught = SyntaxError\n', encoding='utf-8')
    (repo / CALC).write_text(f'''import ast
import asyncio
import builtins
import pathlib
from xml.etree import ElementTree

CAUGHT = pathlib.Path(__file__).with_name('setting.ini').read_text().partition('= ')[2].split()[0]


def raise_from_c(error):
    future = asyncio.Future(loop=asyncio.new_event_loop())
    future.set_exception(error)
    future.result()


def is_valid(data):
    try:
        {failure}
    except (getattr(builtins, CAUGHT), KeyError):
        return False
    return True
''', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''from sample_app.calc import is_valid


def test_refuses_damaged_data():
    assert is_valid('x =') is False
''', encoding='utf-8')
    git(repo, 'add', 'sample_app', 'tests')
    git(repo, 'commit', '-q', '-m', 'refuse damaged data')
    mutant = {
        'code': (CALC, '(getattr(builtins, CAUGHT), KeyError)', 'KeyError'),
        'setting': ('sample_app/setting.ini', 'caught = SyntaxError', 'caught = ValueError only'),
    }[target]
    status, evidence = run_batch(tmp_path, repo, ('M1', 'refuses', *mutant, TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'M1 [KILLED]' in text
    assert ' BEHAVIORAL tests/test_calc.py::test_refuses_damaged_data: ' in text


@pytest.mark.parametrize(('old', 'new', 'error'), [
    ('return a + b', 'return a + None', 'TypeError'),
    ('return a + b', 'return a.total + b', 'AttributeError'),
])
def test_mutate_warns_of_a_kill_that_may_be_a_crash_of_the_mutated_code(tmp_path, repo, capsys, old, new, error):
    """The verdict stays, and the evidence names the line of the mutated file that raised the exception."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, old, new, TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'M1 [KILLED]' in text
    assert 'BEHAVIORAL tests/test_calc.py::test_add' in text
    warning = f'WARNING tests/test_calc.py::test_add: line 2 of the mutated file raised the {error}.'
    assert warning in text
    assert warning in capsys.readouterr().out


def test_mutate_warns_of_a_crash_in_a_script_that_a_test_runs_by_a_relative_path(tmp_path, repo):
    """The traceback then holds the relative path, which starts at the root of the copy, where pytest runs."""
    (repo / 'script.py').write_text('TOTAL = 1 + 2\n', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''import runpy


def test_total():
    assert runpy.run_path('script.py')['TOTAL'] == 3
''', encoding='utf-8')
    git(repo, 'add', 'script.py', 'tests/test_calc.py')
    git(repo, 'commit', '-q', '-m', 'add a script')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', 'script.py', '1 + 2', '1 + None', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'WARNING tests/test_calc.py::test_total: line 1 of the mutated file raised the TypeError.' in text


@pytest.mark.parametrize(('new', 'failure'), [
    ('return a - b', 'assert -1 == 3'), ("raise ValueError('refused')", 'ValueError: refused'),
])
def test_mutate_gives_no_crash_warning_for_a_failed_assertion_or_a_refusal(tmp_path, repo, new, failure):
    """A changed result, and a refusal that the mutated file raises on purpose, suggest no crash."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'return a + b', new, TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'BEHAVIORAL tests/test_calc.py::test_add' in text
    assert failure in text
    assert 'WARNING' not in text


def test_mutate_kills_a_mutant_that_removes_a_protected_type_error(tmp_path, repo):
    """A test whose protected behavior is a TypeError kills the mutant that stops it, without a warning."""
    (repo / CALC).write_text('''def add(a, b):
    if b is None:
        raise TypeError('b is required')
    return a + (b or 0)
''', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''import pytest

from sample_app.calc import add


def test_refuses_none():
    with pytest.raises(TypeError, match='b is required'):
        add(1, None)
''', encoding='utf-8')
    git(repo, 'commit', '-q', '-a', '-m', 'refuse None')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'refuses', CALC, 'b is None', 'b is False', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'M1 [KILLED]' in text
    assert 'DID NOT RAISE' in text
    assert 'WARNING' not in text


def test_mutate_gives_no_crash_warning_for_an_exception_that_starts_in_another_file(tmp_path, repo):
    """The mutated result can make the test itself raise a TypeError, which is no crash of the mutated code."""
    (repo / 'tests/test_calc.py').write_text('''from sample_app.calc import add


def test_add():
    assert add(1, 2) + 1 == 4
''', encoding='utf-8')
    git(repo, 'commit', '-q', '-a', '-m', 'use the sum')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'return a + b', 'return None', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 0
    assert 'TypeError' in text
    assert 'WARNING' not in text


def test_mutate_kills_a_mutant_that_reports_a_syntax_error_in_a_data_file_wrongly(tmp_path, repo):
    """The code under test can compile a file of the copy as data, and the error that replaces its own is behavior."""
    (repo / 'sample_app/rules.txt').write_text('x =\n', encoding='utf-8')
    (repo / CALC).write_text('''from pathlib import Path


def check(path):
    try:
        compile(Path(path).read_text(), path, 'exec')
    except SyntaxError as error:
        raise ValueError('bad rules') from error
''', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''import pytest

from sample_app.calc import check


def test_refuses_bad_rules():
    with pytest.raises(ValueError, match='bad rules'):
        check('sample_app/rules.txt')
''', encoding='utf-8')
    git(repo, 'add', 'sample_app', 'tests')
    git(repo, 'commit', '-q', '-m', 'check rules')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'refuses', CALC, 'raise ValueError', 'raise KeyError', TESTS))
    assert status == 0
    assert 'M1 [KILLED]' in evidence.read_text(encoding='utf-8')


def test_mutate_kills_a_mutant_whose_failing_test_logged_an_error(tmp_path, repo):
    """Captured output decides nothing, even lines that look exactly like pytest's ERROR summary."""
    (repo / 'tests/test_calc.py').write_text('''import logging

from sample_app.calc import add


def test_add():
    """Log and print expected errors, as code under test may, then check the result."""
    logging.getLogger('calc').error('an expected error\\nERROR tests/test_calc.py::test_add - a continuation line')
    print('ERROR tests/test_calc.py::test_add - printed output')
    assert add(1, 2) == 3
''', encoding='utf-8')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert '[KILLED]' in text, text
    assert status == 0


def test_mutate_counts_a_teardown_error_beside_a_kill_as_invalid(tmp_path, repo):
    """A failed teardown's ERROR summary still invalidates a run whose test failed through its assertion."""
    (repo / 'tests/test_calc.py').write_text('''import pytest

from sample_app.calc import add


@pytest.fixture
def broken_teardown():
    """Fail after the test under the mutant, as a check for a leaked resource would."""
    yield
    if add(1, 2) != 3:
        raise RuntimeError('teardown failed')


def test_add(broken_teardown):
    """Check the result."""
    assert add(1, 2) == 3
''', encoding='utf-8')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert '[INVALID]' in text, text
    assert 'ERROR tests/test_calc.py::test_add' in text
    assert status == 1


def test_mutate_takes_the_outcome_that_a_project_hook_gives_a_report(tmp_path, repo):
    """A project's makereport wrapper that turns a skipped setup into an error still invalidates the run."""
    (repo / 'tests/conftest.py').write_text('''import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Treat a skipped mandatory fixture as an error, as some projects do."""
    outcome = yield
    report = outcome.get_result()
    if report.when == 'setup' and report.skipped:
        report.outcome = 'failed'
''', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('''import pytest

from sample_app.calc import add


@pytest.fixture
def mandatory():
    """Skip under the mutant, which the project's hook turns into a setup error."""
    if add(1, 2) != 3:
        pytest.skip('the dependency is unavailable')


def test_with_the_fixture(mandatory):
    """Need the fixture."""
''', encoding='utf-8')
    git(repo, 'add', 'tests/conftest.py')  # the copy holds tracked files only
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert '[INVALID]' in text, text
    assert 'ERROR tests/test_calc.py::test_with_the_fixture' in text
    assert status == 1


# Hangs after it starts a child. The child records its group, then waits for the outer test's signal,
# so it ends even if the run leaks it.
_HANG = '''import subprocess, sys, time

CHILD = """import os, pathlib, sys, time
marks = pathlib.Path(sys.argv[1])
(marks / 'started').write_text(str(os.getpgrp()))
while not (marks / 'go').exists():
    time.sleep(0.01)
(marks / 'late').write_text('the child ran after the tool was killed')
"""


def hang():
    subprocess.Popen([sys.executable, '-c', CHILD, {marks!r}])
    time.sleep(60)
'''


@pytest.mark.parametrize('place', ['test', 'conftest'])
def test_mutate_run_stops_when_the_tool_is_killed_with_its_group(tmp_path, repo, place):
    """A kill of the tool's process group, as a harness stops a command, also stops the scratch run.

    A hang in ``conftest.py`` happens before pytest configures any plugin, so the stop cannot rely on one.
    """
    marks, temporary = tmp_path / 'marks', tmp_path / 'tmp'
    marks.mkdir()
    temporary.mkdir()
    hang = _HANG.format(marks=str(marks))
    if place == 'test':
        (repo / 'tests/test_hang.py').write_text(f'{hang}\n\ndef test_hang():\n    hang()\n', encoding='utf-8')
    else:
        (repo / 'tests/conftest.py').write_text(f'{hang}\n\nhang()\n', encoding='utf-8')
        (repo / 'tests/test_hang.py').write_text('def test_hang():\n    pass\n', encoding='utf-8')
    git(repo, 'add', 'tests')
    git(repo, 'commit', '-qm', 'hang')
    command = [
        sys.executable, '-B', str(REFERENCES / 'mutate.py'), '--tests', 'tests/test_hang.py', '--repo', str(repo),
        '--evidence', str(tmp_path / 'evidence.txt'), '--timeout', '120',
    ]
    tool = subprocess.Popen(
        command, env={**os.environ, 'TMPDIR': str(temporary)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    group = None
    try:
        deadline = time.monotonic() + 60
        while not (marks / 'started').exists():
            assert tool.poll() is None, 'the tool exited before the hanging test started its child'
            assert time.monotonic() < deadline, 'the hanging test never started its child'
            time.sleep(0.02)
        group = int((marks / 'started').read_text())
        os.killpg(tool.pid, signal.SIGKILL)
        tool.wait(timeout=10)
        # Only time can show that the child never acts.
        time.sleep(0.5)
        (marks / 'go').touch()
        time.sleep(0.5)
        assert not (marks / 'late').exists()
    finally:
        (marks / 'go').touch()
        if tool.poll() is None:
            os.killpg(tool.pid, signal.SIGKILL)
            tool.wait(timeout=10)
        if group is not None:  # stop the run that a broken stop leaked
            with contextlib.suppress(ProcessLookupError):
                os.killpg(group, signal.SIGKILL)


def test_mutate_runs_tests_under_xdist_workers(tmp_path, repo):
    """A focused run works with xdist workers via --workers, inside the run's process group."""
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py', '--workers', '2')
    assert status == 0
    assert "FOCUSED ['-n', '2', 'tests/test_calc.py']" in text
    assert 'exit=0 2 passed' in text
    assert "workers=['gw0', 'gw1']" in text


def test_mutate_workers_rejects_an_escaped_import_inside_a_worker(tmp_path, repo):
    """Under --workers, an application import outside the scratch copy in a worker invalidates the run."""
    outside = tmp_path / 'outside'
    (outside / 'sample_app').mkdir(parents=True)
    (outside / 'sample_app' / '__init__.py').write_text('', encoding='utf-8')
    (outside / 'sample_app' / 'escaped.py').write_text('VALUE = 1\n', encoding='utf-8')
    probe = tmp_path / 'test_escape.py'
    probe.write_text(
        'import importlib.util, sys\n'
        'from pathlib import Path\n\n\n'
        'def test_escaped():\n'
        f'    target = Path({str(outside / "sample_app/escaped.py")!r})\n'
        "    spec = importlib.util.spec_from_file_location('sample_app.escaped', target)\n"
        '    module = importlib.util.module_from_spec(spec)\n'
        "    sys.modules['sample_app.escaped'] = module\n"
        '    spec.loader.exec_module(module)\n'
        '    assert module.VALUE == 1\n',
        encoding='utf-8',
    )
    status, text = focused(
        tmp_path, repo, '--tests', 'tests/test_escape.py', '--workers', '2',
        '--add', f'{probe}=tests/test_escape.py',
    )
    assert status == 2
    assert 'provenance was not verified' in text


def test_mutate_workers_preserves_worker_failure_details(tmp_path, repo):
    """Under --workers, assertion details from failing worker tests reach the evidence file."""
    probe = tmp_path / 'test_fail.py'
    probe.write_text(
        'from sample_app.calc import add\n\n\n'
        'def test_fail():\n'
        '    assert add(1, 2) == 99\n',
        encoding='utf-8',
    )
    status, text = focused(
        tmp_path, repo, '--tests', 'tests/test_fail.py', '--workers', '2',
        '--add', f'{probe}=tests/test_fail.py',
    )
    assert status == 1
    assert 'FAILED tests/test_fail.py::test_fail' in text
    assert 'BEHAVIORAL tests/test_fail.py::test_fail:' in text
    assert 'AssertionError' in text
    assert "workers=['gw0', 'gw1']" in text


def test_mutate_workers_handles_abrupt_worker_exit_without_internal_error(tmp_path, repo):
    """An abruptly exiting xdist worker invalidates the run cleanly without raising AttributeError in the hook."""
    probe = tmp_path / 'test_crash.py'
    probe.write_text('import os\n\n\ndef test_crash():\n    os._exit(1)\n', encoding='utf-8')
    captured = []
    orig_communicate = subprocess.Popen.communicate

    def spy_communicate(self, *args, **kwargs):
        out, err = orig_communicate(self, *args, **kwargs)
        if isinstance(out, str):
            captured.append(out + (err or ''))
        return out, err

    with patch.object(subprocess.Popen, 'communicate', spy_communicate):
        status, text = focused(
            tmp_path, repo, '--tests', 'tests/test_crash.py', '--workers', '2',
            '--add', f'{probe}=tests/test_crash.py',
        )
    assert status == 2
    assert 'provenance was not verified' in text
    combined = '\n'.join(captured)
    assert 'AttributeError' not in combined
    assert 'INTERNALERROR' not in combined


@pytest.mark.parametrize(('extra', 'expected'), [
    (['mutants.py', '--workers', '2'], '--workers applies only with --tests'),
    (['--tests', 'tests/test_calc.py', '--workers', ''], '--workers expects a pytest-xdist worker count'),
    (['--tests', 'tests/test_calc.py', '--workers=-k'], '--workers expects a pytest-xdist worker count'),
])
def test_mutate_rejects_invalid_workers_option(tmp_path, extra, expected, capsys):
    """--workers is refused for mutant runs, blank values or option-like strings."""
    with pytest.raises(SystemExit) as raised:
        mutate.main([*extra, '--evidence', str(tmp_path / 'evidence.md')])
    assert raised.value.code == 2
    assert expected in capsys.readouterr().err


def test_mutate_counts_a_timeout_as_invalid(tmp_path, repo):
    """A mutant that hangs is reported rather than waited on; the batch carries on."""
    real = mutate.run_tests
    calls = []

    def run(*arguments, **keywords):
        calls.append(arguments)
        if len(calls) == 2:  # the baseline is the first
            return mutate.Run(None, 'timed out after 1 s', None, ())
        return real(*arguments, **keywords)

    with patch.object(mutate, 'run_tests', run):
        status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert '[INVALID]' in text
    assert 'timed out' in text


@pytest.mark.parametrize(('old', 'count'), [('absent text', 0), ('a', 3)])
def test_mutate_reports_a_stale_mutant_and_runs_the_rest(tmp_path, repo, old, count):
    """A mutant whose old text does not occur exactly once is STALE; the others run, and the batch fails."""
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'stale', CALC, old, 'x', TESTS), ('M2', 'adds', CALC, 'a + b', 'a - b', TESTS),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert f'M1 [STALE] stale\n  the old text occurs {count} times in {CALC}' in text
    assert 'M2 [KILLED] adds' in text
    assert text.index('M1 [STALE]') < text.index('M2 [KILLED]')


def test_a_stale_mutant_does_not_hide_a_runnable_one_of_the_same_name(tmp_path, repo):
    """Staleness belongs to an entry, not a name (review of T51, finding 4)."""
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'stale', CALC, 'absent text', 'x', TESTS), ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [STALE] stale' in text
    assert 'M1 [KILLED] adds' in text


def test_a_mutant_without_tests_still_runs_beside_a_stale_one(tmp_path, repo):
    """An empty selection lets pytest choose its tests, as before; it is no sign that every mutant is stale."""
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'stale', CALC, 'absent text', 'x', TESTS), ('M2', 'adds', CALC, 'a + b', 'a - b', []),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'every mutant is stale' not in text
    assert 'M2 [KILLED] adds' in text


def test_mutate_with_only_stale_mutants_runs_nothing_and_fails(tmp_path, repo):
    """With nothing to run there is no baseline, and every mutant counts as not killed."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'stale', CALC, 'absent text', 'x', TESTS))
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'BASELINE none: every mutant is stale' in text
    assert 'M1 [STALE] stale' in text


@pytest.mark.parametrize('kind', ['absolute', 'climbing', 'symlink', 'below a symlink'])
def test_mutate_refuses_a_mutant_that_could_change_a_file_outside_the_copy(tmp_path, repo, capsys, monkeypatch, kind):
    """A mutant path that leads out of the copy stops the batch before the outside file is read or written."""
    # The copy lives at <tempdir>/mutate-*/tree, so three levels up from it is tmp_path, which owns the sentinel.
    (tmp_path / 'scratch').mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'scratch'))
    outside = tmp_path / 'outside'
    outside.mkdir()
    sentinel = outside / 'calc.py'
    sentinel.write_text('def add(a, b):\n    return a + b\n', encoding='utf-8')
    if kind in ('symlink', 'below a symlink'):
        (repo / 'link').symlink_to(CALC if kind == 'symlink' else 'sample_app')
        git(repo, 'add', 'link')
        git(repo, 'commit', '-q', '-m', 'link')
    path = {
        'absolute': str(sentinel), 'climbing': '../../../outside/calc.py', 'symlink': 'link',
        'below a symlink': 'link/calc.py',
    }[kind]
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', path, 'a + b', 'a - b', TESTS))
    assert status == 2
    assert f'{path} is' in capsys.readouterr().err
    assert sentinel.read_text(encoding='utf-8') == 'def add(a, b):\n    return a + b\n'
    assert 'a + b' in (repo / CALC).read_text(encoding='utf-8')
    assert not evidence.exists()


SWAP_TEST = '''from pathlib import Path
import shutil

SENTINEL = Path({sentinel!r})


def test_swap():
    """Replace the mutated file, or its directory, with a link out of the copy once the mutant is in place."""
    calc = Path('sample_app/calc.py')
    if 'a - b' in calc.read_text(encoding='utf-8'):
        if {parent!r}:
            shutil.move('sample_app', 'moved')
            Path('sample_app').symlink_to(SENTINEL.parent)
        else:
            calc.unlink()
            calc.symlink_to(SENTINEL)
        assert False, 'mutated'
'''


@pytest.mark.parametrize('parent', [False, True], ids=['file', 'parent'])
def test_mutate_never_follows_a_link_that_a_test_put_in_place(tmp_path, repo, parent):
    """A test that swaps the mutated file or its directory for a link steers no later write out of the copy."""
    sentinel = tmp_path / 'outside' / 'calc.py'
    sentinel.parent.mkdir()
    sentinel.write_text('outside', encoding='utf-8')
    probe = tmp_path / 'test_swap.py'
    probe.write_text(SWAP_TEST.format(sentinel=str(sentinel), parent=parent), encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'swaps', CALC, 'a + b', 'a - b', ['tests/test_swap.py']),
        ('M2', 'equivalent', CALC, 'return a + b', 'return (a + b)', ['tests/test_swap.py']),
        extra=['--add', f'{probe}=tests/test_swap.py'],
    )
    text = evidence.read_text(encoding='utf-8')
    assert sentinel.read_text(encoding='utf-8') == 'outside'
    assert status == 1
    assert 'M1 [KILLED]' in text
    assert 'M2 [SURVIVED]' in text


HARD_LINK_TEST = '''import os
from pathlib import Path

SENTINEL = Path({sentinel!r})
LEAKED = Path({leaked!r})


def test_link():
    """At the named stage, replace the file with a hard link to a file outside the copy; fail on the mutant."""
    if 'a - b' in SENTINEL.read_text(encoding='utf-8'):
        LEAKED.touch()  # recorded now, because a later write through the link could hide it
    calc = Path('sample_app/calc.py')
    mutated = 'a - b' in calc.read_text(encoding='utf-8')
    if not calc.samefile(SENTINEL) and mutated == ({stage!r} == 'mutant'):
        calc.unlink()
        os.link(SENTINEL, calc)
    assert not mutated
'''


@pytest.mark.parametrize('stage', ['baseline', 'mutant'])
def test_mutate_never_writes_through_a_hard_link_that_a_test_made(tmp_path, repo, monkeypatch, stage):
    """A hard link made in the baseline's or the mutant's run carries no later write out of the copy."""
    # os.link needs the copy and the sentinel on one filesystem, so the copy goes below tmp_path.
    (tmp_path / 'scratch').mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'scratch'))
    # Linked in the baseline, the sentinel equals the candidate in text and mode, so a mutant written through the
    # link would show only as the leaked marker. Linked in the mutant's run, it differs, so any write would show.
    candidate = (repo / CALC).read_text(encoding='utf-8')
    outside = candidate if stage == 'baseline' else candidate + '# outside\n'
    sentinel, leaked = tmp_path / 'outside.py', tmp_path / 'leaked'
    sentinel.write_text(outside, encoding='utf-8')
    sentinel.chmod((repo / CALC).stat().st_mode & 0o777)
    probe = tmp_path / 'test_link.py'
    probe.write_text(HARD_LINK_TEST.format(sentinel=str(sentinel), leaked=str(leaked), stage=stage), encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'links', CALC, 'a + b', 'a - b', ['tests/test_link.py']),
        extra=['--add', f'{probe}=tests/test_link.py'],
    )
    assert sentinel.read_text(encoding='utf-8') == outside
    assert not leaked.exists()
    assert status == 0
    assert '[KILLED]' in evidence.read_text(encoding='utf-8')


REWRITE_TEST = '''from pathlib import Path

from sample_app.calc import add


def test_rewrite():
    """Pass on the imported code, then leave the mutation target changed in the copy."""
    assert add(1, 2) == 3
    calc = Path('sample_app/calc.py')
    if {change!r} == 'text':
        calc.write_text('def add(a, b):\\n    return 0\\n', encoding='utf-8')
    else:
        calc.chmod(0o755)
'''


@pytest.mark.parametrize('change', ['text', 'mode'])
def test_mutate_applies_each_mutant_to_the_candidate_after_a_test_changed_the_target(tmp_path, repo, change):
    """A mutant is applied only to the candidate's text and mode, so a test's own change never yields a kill."""
    probe = tmp_path / 'test_rewrite.py'
    probe.write_text(REWRITE_TEST.format(change=change), encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'equivalent', CALC, 'a + b', 'b + a', ['tests/test_rewrite.py']),
        ('M2', 'equivalent', CALC, 'return a + b', 'return (a + b)', ['tests/test_rewrite.py']),
        extra=['--add', f'{probe}=tests/test_rewrite.py'],
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [SURVIVED]' in text
    assert 'M2 [SURVIVED]' in text


LEFTOVER_TEST = '''import os
import tempfile
from pathlib import Path

from sample_app.calc import add

PLACES = {{
    'copy': Path('leftover'), 'home': Path.home() / 'leftover', 'temp': Path(tempfile.gettempdir()) / 'leftover',
}}


def test_leave():
    """Leave a file behind when the result is wrong."""
    result = add(1, 2)
    if result != 3:
        PLACES[{place!r}].touch()
    assert result == 3


def test_find():
    """Fail only on a file that an earlier run left behind."""
    assert add(1, 2) == 3
    assert not PLACES[{place!r}].exists()
'''


@pytest.mark.parametrize('place', ['copy', 'home', 'temp'])
def test_mutate_gives_each_mutant_a_new_copy_and_owned_directories(tmp_path, repo, place):
    """A file that one mutant's test leaves behind cannot kill a later, equivalent mutant."""
    probe = tmp_path / 'test_leftover.py'
    probe.write_text(LEFTOVER_TEST.format(place=place), encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_leftover.py::test_leave']),
        ('M2', 'equivalent', CALC, 'a + b', 'b + a', ['tests/test_leftover.py::test_find']),
        extra=['--add', f'{probe}=tests/test_leftover.py'],
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [KILLED]' in text
    assert 'M2 [SURVIVED]' in text


CRLF_TEST = '''from pathlib import Path

# The candidate and each mutant's exact bytes: a doubled or a lost carriage return matches none of them.
EXPECTED = {
    b'def add(a, b):\\r\\n    return a + b\\r\\n',
    b'def add(a, b):\\r\\n    return b + a\\r\\n',
    b'def add(a, b):\\r\\n    return (a + b)\\r\\n',
}


def test_crlf():
    """Fail unless the mutation target holds exactly the candidate's or a mutant's bytes."""
    assert Path('sample_app/calc.py').read_bytes() in EXPECTED
'''


def test_mutate_keeps_crlf_line_endings_in_each_mutant(tmp_path, repo):
    """Equivalent mutants of a CRLF file survive: no mutant's write changes line endings."""
    # Left uncommitted: the copy takes working-tree bytes, and core.autocrlf could normalize a commit.
    (repo / CALC).write_bytes(b'def add(a, b):\r\n    return a + b\r\n')
    probe = tmp_path / 'test_crlf.py'
    probe.write_text(CRLF_TEST, encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'equivalent', CALC, 'a + b', 'b + a', ['tests/test_crlf.py']),
        ('M2', 'equivalent', CALC, 'return a + b', 'return (a + b)', ['tests/test_crlf.py']),
        extra=['--add', f'{probe}=tests/test_crlf.py'],
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [SURVIVED]' in text
    assert 'M2 [SURVIVED]' in text


def test_mutate_refuses_a_target_that_is_not_a_regular_file(tmp_path, repo, capsys):
    """A mutant must name a file; a directory is refused before any run."""
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', 'sample_app', 'a + b', 'a - b', TESTS))
    assert status == 2
    assert 'sample_app is not a regular file' in capsys.readouterr().err
    assert not evidence.exists()


def test_mutate_never_writes_below_a_symlinked_parent(tmp_path):
    """The write refuses a path whose parent is a link, which could lead out of the copy."""
    tree, outside = tmp_path / 'tree', tmp_path / 'outside'
    tree.mkdir()
    outside.mkdir()
    (outside / 'mod.py').write_text('original', encoding='utf-8')
    (tree / 'pkg').symlink_to(outside)
    with pytest.raises(ValueError, match='lies below a symlink'):
        mutate.replace_text(tree, 'pkg/mod.py', 'mutated', 0o644)
    assert (outside / 'mod.py').read_text(encoding='utf-8') == 'original'
    assert sorted(path.name for path in outside.iterdir()) == ['mod.py']


def test_mutate_removes_its_new_file_when_it_cannot_replace_the_target(tmp_path):
    """A failed replacement leaves no stray temporary file in the copy and reports the error."""
    tree = tmp_path / 'tree'
    (tree / 'pkg' / 'mod.py').mkdir(parents=True)
    with pytest.raises(OSError):
        mutate.replace_text(tree, 'pkg/mod.py', 'text', 0o644)
    assert sorted(path.name for path in (tree / 'pkg').iterdir()) == ['mod.py']

MODE_TEST = '''import os
from pathlib import Path


def test_mode():
    """Require the file to stay executable, and swap it for a symlink while the first mutant is in place."""
    calc = Path('sample_app/calc.py')
    assert os.access(calc, os.X_OK)
    if 'b + a' in calc.read_text(encoding='utf-8'):
        content = calc.read_text(encoding='utf-8')
        Path('moved.py').write_text(content, encoding='utf-8')
        calc.unlink()
        calc.symlink_to('../moved.py')
'''


def test_mutate_starts_each_mutant_from_the_candidates_mode_after_a_test_replaced_the_file(tmp_path, repo):
    """After a test swaps an executable file for a link, the next mutant still starts from an executable file."""
    (repo / CALC).chmod(0o755)
    git(repo, 'add', CALC)
    git(repo, 'commit', '-q', '-m', 'executable')
    probe = tmp_path / 'test_mode.py'
    probe.write_text(MODE_TEST, encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'equivalent', CALC, 'a + b', 'b + a', ['tests/test_mode.py']),
        ('M2', 'equivalent', CALC, 'return a + b', 'return (a + b)', ['tests/test_mode.py']),
        extra=['--add', f'{probe}=tests/test_mode.py'],
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert 'M1 [SURVIVED]' in text
    assert 'M2 [SURVIVED]' in text


def test_mutate_refuses_a_failing_baseline(tmp_path, repo, capsys):
    """Kills mean nothing against a failing baseline."""
    (repo / CALC).write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    status, _ = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'return 0', 'return 1', TESTS))
    error = capsys.readouterr().err
    assert status == 2
    assert 'Baseline' in error
    assert 'advice: a selected test fails with no mutant' in error


@pytest.mark.parametrize(('run', 'reason'), [
    (mutate.Run(None, 'timed out after 5 s', None, ()), 'the run timed out'),
    (mutate.Run(0, '2 passed', None, ()), 'provenance was not verified'),
    (mutate.Run(4, 'no tests ran', 'seen', ()), 'pytest exited with status 4'),
])
def test_mutate_explains_a_baseline_that_is_not_evidence(tmp_path, repo, capsys, run, reason):
    """A baseline that timed out, lost its provenance or ran nothing stops the batch with the remedy."""
    with patch.object(mutate, 'run_tests', return_value=run):
        status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    assert status == 2
    assert f'advice: {reason}' in capsys.readouterr().err
    assert not evidence.exists()


def test_mutate_copies_only_existing_tracked_files(repo):
    """Untracked and deleted paths stay out of the copy, while tracked files stay in."""
    (repo / 'unrelated.txt').write_text('skip', encoding='utf-8')
    (repo / 'tests/test_calc.py').unlink()
    names = mutate.candidate_files(repo)
    assert CALC in names
    assert 'unrelated.txt' not in names
    assert 'tests/test_calc.py' not in names


def edit_unstaged(repo):
    """Change a tracked file that no mutant names."""
    (repo / '.gitignore').write_text('.env\n# edited\n', encoding='utf-8')


def edit_staged(repo):
    """Change the same file, and stage the change."""
    edit_unstaged(repo)
    git(repo, 'add', '.gitignore')


def delete_tracked(repo):
    """Delete the same file without staging the deletion."""
    (repo / '.gitignore').unlink()


@pytest.mark.parametrize('edit', [edit_unstaged, edit_staged, delete_tracked])
@pytest.mark.parametrize('mode', ['mutants', 'tests'])
def test_mutate_warns_of_uncommitted_edits_to_tracked_files(tmp_path, repo, capsys, edit, mode):
    """The run goes on, but its evidence and the standard error say that it describes no commit."""
    edit(repo)
    if mode == 'mutants':
        status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
        text = evidence.read_text(encoding='utf-8')
    else:
        status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py::test_add')
    warning = "WARNING uncommitted edits to tracked files: '.gitignore'. "
    assert status == 0
    assert text.splitlines()[1].startswith(warning)
    assert f'mutate: {warning}' in capsys.readouterr().err


def test_mutate_gives_no_warning_for_a_clean_tree_with_an_untracked_file(tmp_path, repo, capsys):
    """An untracked file never enters the copy. A new time stamp is no edit, and the check leaves the index alone."""
    (repo / 'notes.txt').write_text('mine', encoding='utf-8')
    os.utime(repo / CALC, (1, 1))
    index = (repo / '.git/index').read_bytes()
    status, text = focused(tmp_path, repo, '--tests', 'tests/test_calc.py')
    assert status == 0
    assert 'WARNING' not in text
    assert 'WARNING' not in capsys.readouterr().err
    assert (repo / '.git/index').read_bytes() == index


def test_uncommitted_warning_lists_eight_files_and_counts_the_rest(repo):
    """A tree with many edits keeps the warning short."""
    for number in range(10):
        (repo / f'new-{number}.txt').touch()
    git(repo, 'add', '.')
    warning = mutate.uncommitted_warning(repo)
    assert "'new-7.txt' and 2 more. " in warning
    assert 'new-8.txt' not in warning


def test_mutate_recreates_relative_symlinks(tmp_path, repo):
    """A repository-relative symlink stays a symlink in the copy."""
    (repo / 'link').symlink_to('sample_app')
    tree = tmp_path / 'tree'
    mutate.copy_candidate(repo, tree, ['link'])
    assert (tree / 'link').is_symlink()


def test_mutate_refuses_a_symlink_out_of_the_repository(tmp_path, repo):
    """A link leaving the repository would escape the copy."""
    (repo / 'link').symlink_to(tmp_path)
    with pytest.raises(ValueError, match='out of the repository'):
        mutate.copy_candidate(repo, tmp_path / 'tree', ['link'])


def test_mutate_refuses_an_absolute_symlink_even_into_the_repository(tmp_path, repo):
    """Writing through such a link in the copy would change the original."""
    (repo / 'link').symlink_to(repo / CALC)
    with pytest.raises(ValueError, match='out of the repository'):
        mutate.copy_candidate(repo, tmp_path / 'tree', ['link'])


def test_mutate_refuses_a_relative_symlink_that_leads_from_the_copy_back_to_the_original(tmp_path, repo):
    """Surplus ``..`` components stop at ``/`` in the repository, so only a check in the copy catches them."""
    (repo / 'link').symlink_to('../' * 64 + str(repo / CALC).lstrip('/'))
    assert (repo / 'link').resolve() == (repo / CALC).resolve()
    with pytest.raises(ValueError, match='out of the copy'):
        mutate.copy_candidate(repo, tmp_path / 'deeper/tree', ['link', CALC])


def test_mutate_refuses_a_relative_symlink_that_leaves_a_run_copy_at_another_depth(tmp_path, capsys):
    """A link that stays inside the candidate's copy but leaves a run's deeper copy stops the run."""
    # The scratch keeps the candidate in a directory named candidate, and each run's copy is one level deeper.
    repo = make_repo(tmp_path / 'candidate')
    (repo / 'link').symlink_to(f'../candidate/{CALC}')
    git(repo, 'add', 'link')
    git(repo, 'commit', '-q', '-m', 'link')
    status = mutate.main(['--tests', TESTS[0], '--evidence', str(tmp_path / 'evidence.txt'), '--repo', str(repo)])
    assert status == 2
    assert 'link is a symlink out of the copy' in capsys.readouterr().err
    assert not (tmp_path / 'evidence.txt').exists()


def test_mutate_refuses_a_path_below_a_symlink(tmp_path, repo):
    """A parent symlink would pull outside content into the copy."""
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'data').write_text('outside', encoding='utf-8')
    (repo / 'link').symlink_to(outside)
    with pytest.raises(ValueError, match='below a symlink'):
        mutate.copy_candidate(repo, tmp_path / 'tree', ['link/data'])
    assert not (tmp_path / 'tree/link/data').exists()


def test_mutate_refuses_an_unloadable_mutants_file(tmp_path):
    """A path Python cannot treat as a module is a clean error."""
    with pytest.raises(ValueError, match='Cannot load'):
        mutate.load_mutants(tmp_path / 'mutants.txt')


@pytest.mark.parametrize(('content', 'message'), [
    (None, 'is missing'),
    ('{', 'agent-workflow.json:'),
    ('[]', 'is not a JSON object'),
    ('{}', 'must name the package'),
    ('{"package": 1}', 'must name the package'),
    ('{"package": "sample-app"}', 'must name the package'),
], ids=['missing', 'not-json', 'not-an-object', 'no-package', 'not-a-string', 'not-an-identifier'])
def test_mutate_refuses_a_configuration_that_names_no_package(tmp_path, repo, capsys, content, message):
    """The package comes only from agent-workflow.json, so a missing or invalid one stops the run before a copy."""
    config = repo / 'agent-workflow.json'
    if content is None:
        config.unlink()
    else:
        config.write_text(content, encoding='utf-8')
    status, evidence = run_batch(tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS))
    assert status == 2
    assert message in capsys.readouterr().err
    assert not evidence.exists()


def test_mutate_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['mutate', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REFERENCES / 'mutate.py'), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out


def test_mutate_runs_mutants_in_parallel_and_keeps_mutant_order(tmp_path, repo, monkeypatch):
    """Workers overlap in distinct scratch copies, clean up afterwards, and still write evidence in mutant order."""
    real_run_tests = mutate.run_tests
    overlap = threading.Barrier(2)
    checked = threading.Barrier(2)
    second_done = threading.Event()
    run_paths = {}
    expressions = ('a - b', 'b + a')

    def observe(scratch, tree, owned, tests, timeout, *, exitfirst=False, mutated=''):
        content = (tree / CALC).read_text(encoding='utf-8')
        for index, expression in enumerate(expressions):
            if expression in content:
                run_paths[index] = (tree, owned)
                try:
                    overlap.wait(timeout=8)
                except threading.BrokenBarrierError:
                    pytest.fail('two selected mutants did not overlap')
                other_tree, other_owned = run_paths[1 - index]
                assert tree != other_tree and owned != other_owned
                assert expressions[1 - index] in (other_tree / CALC).read_text(encoding='utf-8')
                checked.wait(timeout=8)
                if index == 0:
                    assert second_done.wait(timeout=12)
                else:
                    result = real_run_tests(scratch, tree, owned, tests, timeout, exitfirst=exitfirst)
                    second_done.set()
                    return result
        return real_run_tests(scratch, tree, owned, tests, timeout, exitfirst=exitfirst)

    monkeypatch.setattr(mutate, 'run_tests', observe)
    status, evidence = run_batch(
        tmp_path, repo,
        ('M1', 'adds', CALC, 'a + b', 'a - b', TESTS),
        ('M2', 'equivalent', CALC, 'a + b', 'b + a', TESTS),
        extra=('--jobs', '2'),
    )
    text = evidence.read_text(encoding='utf-8')
    assert status == 1
    assert text.index('M1 [KILLED]') < text.index('M2 [SURVIVED]')
    assert not any(tree.exists() or owned.exists() for tree, owned in run_paths.values())


def test_mutate_rejects_non_positive_jobs(tmp_path, repo, capsys):
    """--jobs must be at least 1, both on the CLI and in run_mutants."""
    with pytest.raises(SystemExit) as raised:
        mutate.main(['mutants.py', '--evidence', str(tmp_path / 'e.txt'), '--jobs', '0'])
    assert raised.value.code == 2
    assert '--jobs must be at least 1' in capsys.readouterr().err
    with pytest.raises(ValueError, match='--jobs must be at least 1'):
        mutate.run_mutants([], repo, [], tmp_path / 'e.txt', 10.0, jobs=0)


def test_mutate_refuses_an_empty_mutants_list(tmp_path, repo, capsys):
    """A batch without a mutant shows nothing, so it is no success, and it leaves no evidence and makes no copy."""
    with patch.object(mutate, 'scratch_copy', wraps=mutate.scratch_copy) as copy:
        status, evidence = run_batch(tmp_path, repo)
    assert status == 2
    assert not evidence.exists()
    assert not copy.called
    output = capsys.readouterr()
    assert 'mutate: MUTANTS is empty' in output.err
    assert 'Not killed' not in output.out


def test_mutate_stops_on_first_failure_in_mutant_runs_but_not_focused_runs(tmp_path, repo):
    """Mutant runs pass -x so pytest stops at the first failure; focused runs report all failures."""
    markers = tmp_path / 'markers'
    markers.mkdir()
    probe = tmp_path / 'test_stop.py'
    probe.write_text(f'''from pathlib import Path

from sample_app.calc import add

MARKERS = Path({str(markers)!r})


def test_first():
    \"\"\"Record execution and assert add.\"\"\"
    if add(1, 2) != 3:
        (MARKERS / 'first').touch()
    assert add(1, 2) == 3


def test_second():
    \"\"\"Record execution and assert add.\"\"\"
    if add(1, 2) != 3:
        (MARKERS / 'second').touch()
    assert add(1, 2) == 3
''', encoding='utf-8')
    status, evidence = run_batch(
        tmp_path, repo, ('M1', 'adds', CALC, 'a + b', 'a - b', ['tests/test_stop.py']),
        extra=('--add', f'{probe}=tests/test_stop.py', '--jobs', '1'),
    )
    assert status == 0, evidence.read_text(encoding='utf-8')
    assert len(list(markers.iterdir())) == 1
    for path in markers.iterdir():
        path.unlink()
    (repo / CALC).write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    focused_status, _ = focused(tmp_path, repo, '--tests', 'tests/test_stop.py', '--add', f'{probe}=tests/test_stop.py')
    assert focused_status == 1
    assert sorted(p.name for p in markers.iterdir()) == ['first', 'second']


def test_copy_file_isolates_inodes_and_falls_back_when_reflink_is_unsupported(tmp_path, monkeypatch):
    """_copy_file keeps distinct inodes, skips Linux FICLONE on macOS, and falls back when FICLONE fails."""
    src = tmp_path / 'src.txt'
    src.write_bytes(b'original\n')
    src.chmod(0o755)
    dst1 = tmp_path / 'dst1.txt'
    mutate._copy_file(str(src), str(dst1))
    assert dst1.read_bytes() == b'original\n'
    assert dst1.stat().st_ino != src.stat().st_ino
    dst1.write_bytes(b'mutated\n')
    assert src.read_bytes() == b'original\n'
    monkeypatch.setattr(mutate.sys, 'platform', 'linux')
    dst2 = tmp_path / 'dst2.txt'
    with patch.object(mutate.fcntl, 'ioctl', side_effect=OSError('not supported')) as ioctl:
        mutate._copy_file(str(src), str(dst2))
    assert ioctl.call_count == 1
    assert dst2.read_bytes() == b'original\n'
    assert dst2.stat().st_mode & 0o777 == src.stat().st_mode & 0o777
    assert dst2.stat().st_ino != src.stat().st_ino
    # Exercise the Linux reflink success path on any filesystem or platform.
    dst3 = tmp_path / 'dst3.txt'
    with patch.object(mutate.fcntl, 'ioctl', return_value=0) as ioctl:
        mutate._copy_file(str(src), str(dst3))
    assert ioctl.call_count == 1
    assert dst3.stat().st_mode & 0o777 == src.stat().st_mode & 0o777
    # On macOS, the Linux FICLONE ioctl is never issued.
    monkeypatch.setattr(mutate.sys, 'platform', 'darwin')
    dst4 = tmp_path / 'dst4.txt'
    with patch.object(mutate.fcntl, 'ioctl', side_effect=AssertionError('FICLONE must not run on darwin')):
        mutate._copy_file(str(src), str(dst4))
    assert dst4.read_bytes() == b'original\n'
    assert dst4.stat().st_mode & 0o777 == src.stat().st_mode & 0o777
    assert dst4.stat().st_ino != src.stat().st_ino

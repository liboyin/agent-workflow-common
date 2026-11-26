"""Exercise worktree_gates.py with owned Git repositories and stub gates."""

import errno
import json
import os
import runpy
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from review_repo import CALC, REFERENCES, TEST_SOURCE, TESTS, git, load

worktree_gates = load('worktree_gates')


def test_git_isolation_hides_inherited_configuration_from_code_under_test(tmp_path, repo, monkeypatch, isolate_git):
    """Inherited ~/.gitconfig, global config and GIT_* overrides cannot reach git calls made by the review tools."""
    home = tmp_path / 'home'
    home.mkdir()
    (home / '.gitconfig').write_text('[audit]\n    home = inherited\n', encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('XDG_CONFIG_HOME', raising=False)
    monkeypatch.delenv('GIT_CONFIG_GLOBAL', raising=False)
    # Precondition: without isolation, the home configuration is visible to git.
    assert worktree_gates._git(repo, 'config', '--get', 'audit.home') == 'inherited\n'
    config = tmp_path / 'inherited.gitconfig'
    config.write_text('[audit]\n    marker = inherited\n', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_PARAMETERS', "'audit.parameter=inherited'")
    # Precondition: without isolation, the inherited settings are visible to git.
    assert worktree_gates._git(repo, 'config', '--get', 'audit.marker') == 'inherited\n'
    assert worktree_gates._git(repo, 'config', '--get', 'audit.parameter') == 'inherited\n'
    isolate_git(monkeypatch, tmp_path)
    for key in ('audit.home', 'audit.marker', 'audit.parameter'):
        with pytest.raises(subprocess.CalledProcessError):
            worktree_gates._git(repo, 'config', '--get', key)



def gate_stubs(repo, monkeypatch, tmp_path, *, coverage=0, mypy=0, sync=0):
    """Commit fake coverage and sync gates and put mypy and ruff stubs first on PATH; each records its run."""
    calls = tmp_path / 'calls'
    template = f'#!/bin/bash\necho "$0 $PWD $PYTHONPATH $*" >> {shlex.quote(str(calls))}\nexit %d\n'
    for name, status in (('check-coverage.sh', coverage), ('.agents/tools/sync.py', sync)):
        script = repo / name
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(template % status, encoding='utf-8')
        script.chmod(0o755)
        git(repo, 'add', name)
    git(repo, 'commit', '-q', '-m', 'gate')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    for name, status in (('mypy', mypy), ('ruff', 0)):
        (bin_dir / name).write_text(template % status, encoding='utf-8')
        (bin_dir / name).chmod(0o755)
    monkeypatch.setenv('PATH', str(bin_dir), prepend=':')
    return calls


def test_worktree_gates_freeze_the_candidate_and_run_each_gate_there(tmp_path, repo, monkeypatch, capsys):
    """Only the named files reach the worktree, deletions included, and gates see its PYTHONPATH."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
    (repo / 'tests/test_calc.py').write_text('changed but not named\n', encoding='utf-8')
    (repo / 'tests/new.txt').write_text('new', encoding='utf-8')
    (repo / '.gitignore').unlink()
    worktree = (tmp_path / 'wt').resolve()
    status = worktree_gates.main([str(worktree), CALC, 'tests/new.txt', '.gitignore', '--repo', str(repo)])
    assert status == 0
    assert 'b + a' in (worktree / CALC).read_text(encoding='utf-8')
    assert (worktree / 'tests/new.txt').exists()
    assert not (worktree / '.gitignore').exists()
    assert (worktree / 'tests/test_calc.py').read_text(encoding='utf-8') == TEST_SOURCE
    lines = calls.read_text(encoding='utf-8').splitlines()
    assert [line.split()[0] for line in lines] == [
        './check-coverage.sh', str(tmp_path / 'bin/mypy'), str(tmp_path / 'bin/ruff'), '.agents/tools/sync.py',
    ]
    assert [line.split()[3:] for line in lines] == [[], ['sample_app'], ['check', '.'], ['--check']]
    assert all(line.split()[1:3] == [str(worktree), str(worktree)] for line in lines)
    assert capsys.readouterr().out.count('PASSED') == 4


def test_worktree_gates_run_every_gate_and_report_a_failure(tmp_path, repo, monkeypatch, capsys):
    """One failing gate fails the run but does not hide the others."""
    calls = gate_stubs(repo, monkeypatch, tmp_path, mypy=1)
    assert worktree_gates.main([str(tmp_path / 'wt'), CALC, '--repo', str(repo)]) == 1
    assert len(calls.read_text(encoding='utf-8').splitlines()) == 4
    assert 'FAILED mypy sample_app' in capsys.readouterr().out


def test_worktree_gates_report_a_gate_that_cannot_start_as_failed(tmp_path, repo, monkeypatch, capsys):
    """A missing gate, such as sync.py in a project that has not installed a release, fails without hiding the rest."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    git(repo, 'rm', '-q', '.agents/tools/sync.py')
    git(repo, 'commit', '-q', '-m', 'no sync')
    assert worktree_gates.main([str(tmp_path / 'wt'), CALC, '--repo', str(repo)]) == 1
    assert len(calls.read_text(encoding='utf-8').splitlines()) == 3
    out = capsys.readouterr().out
    assert out.count('PASSED') == 3
    assert 'FAILED .agents/tools/sync.py --check: No such file or directory' in out


@pytest.mark.parametrize(('content', 'message'), [
    (None, 'is missing'),
    ('{', 'is not valid JSON'),
    ('[]', 'must name the package'),
    ('{"package": "sample-app"}', 'must name the package'),
], ids=['missing', 'not-json', 'not-an-object', 'not-an-identifier'])
def test_worktree_gates_refuse_a_configuration_that_names_no_package_before_freezing(
    tmp_path, repo, capsys, content, message,
):
    """The package comes only from agent-workflow.json; without a valid one, no worktree is made."""
    config = repo / 'agent-workflow.json'
    if content is None:
        config.unlink()
    else:
        config.write_text(content, encoding='utf-8')
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), CALC, '--repo', str(repo)]) == 2
    assert message in capsys.readouterr().err
    assert not worktree.exists()
    assert git(repo, 'worktree', 'list', '--porcelain').count('worktree ') == 1


@pytest.mark.parametrize('kind', ['climbing', 'absolute', 'root'])
def test_worktree_gates_refuse_paths_outside_the_repository(tmp_path, repo, monkeypatch, capsys, kind):
    """A candidate path must name a file inside the repository, and an owned file outside is left alone."""
    gate_stubs(repo, monkeypatch, tmp_path)
    sentinel = tmp_path / 'outside'
    sentinel.write_text('keep', encoding='utf-8')
    # '../outside' is relative to the worktree, tmp_path/wt; '.' names the whole tree, not a file in it.
    name = {'climbing': '../outside', 'absolute': str(sentinel), 'root': '.'}[kind]
    assert worktree_gates.main([str(tmp_path / 'wt'), name, '--repo', str(repo)]) == 2
    assert 'not a relative path' in capsys.readouterr().err
    assert sentinel.read_text(encoding='utf-8') == 'keep'
    assert not (tmp_path / 'wt').exists()


def test_worktree_gates_refuse_a_path_below_a_symlink_in_the_repository(tmp_path, repo, monkeypatch, capsys):
    """A symlinked parent must not redirect a removal outside the tree; the sentinel survives."""
    gate_stubs(repo, monkeypatch, tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'data').write_text('keep', encoding='utf-8')
    (repo / 'link').symlink_to(outside)
    assert worktree_gates.main([str(tmp_path / 'wt'), 'link/data', '--repo', str(repo)]) == 2
    assert 'below a symlink' in capsys.readouterr().err
    assert (outside / 'data').read_text(encoding='utf-8') == 'keep'
    assert not (tmp_path / 'wt').exists()


def test_worktree_gates_refuse_a_path_below_a_symlink_in_the_worktree(tmp_path, repo, monkeypatch, capsys):
    """A committed symlink, replaced by a directory in the repository, is caught in the new worktree."""
    gate_stubs(repo, monkeypatch, tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'data').write_text('keep', encoding='utf-8')
    (repo / 'link').symlink_to(outside)
    git(repo, 'add', 'link')
    git(repo, 'commit', '-q', '-m', 'link')
    (repo / 'link').unlink()
    (repo / 'link').mkdir()
    (repo / 'link/data').write_text('new', encoding='utf-8')
    assert worktree_gates.main([str(tmp_path / 'wt'), 'link/data', '--repo', str(repo)]) == 2
    assert 'below a symlink' in capsys.readouterr().err
    assert (outside / 'data').read_text(encoding='utf-8') == 'keep'
    assert not (tmp_path / 'wt').exists()


def test_worktree_gates_refuse_a_named_file_that_git_ignores(tmp_path, repo, monkeypatch, capsys):
    """An ignored file is in no reviewed tree, so its freeze is refused before a removal could delete its only copy."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    assert worktree_gates.main([str(tmp_path / 'wt'), CALC, '.env', '--repo', str(repo)]) == 2
    assert "['.env'] are ignored by git" in capsys.readouterr().err
    assert not calls.exists()
    assert not (tmp_path / 'wt').exists()
    assert (repo / '.env').read_text(encoding='utf-8') == 'SECRET=1\n'


@pytest.mark.parametrize(('source', 'target'), [
    ('named', 'absolute'), ('committed', 'absolute'), ('named', 'relative'), ('named', 'bridge back inside'),
    ('named', 'out and back'),
])
def test_worktree_gates_refuse_a_symlink_out_of_the_worktree(tmp_path, repo, monkeypatch, capsys, source, target):
    """No gate runs a test through a link whose resolution passes anything that can change after the freeze."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    outside = tmp_path / 'outside.py'
    outside.write_text('def test_outside():\n    pass\n', encoding='utf-8')
    # A link outside the tree that leads back into it; it could be repointed after the freeze.
    (tmp_path / 'bridge.py').symlink_to(tmp_path / 'wt/tests/test_calc.py')
    link = repo / 'tests/test_outside.py'
    # From tmp_path/wt/tests, as from tmp_path/repo/tests, ../../ leads out of the tree.
    link.symlink_to({
        'absolute': str(outside), 'relative': '../../outside.py', 'bridge back inside': '../../bridge.py',
        'out and back': '../../wt/tests/test_calc.py',
    }[target])
    names = [CALC]
    if source == 'committed':
        git(repo, 'add', 'tests/test_outside.py')
        git(repo, 'commit', '-q', '-m', 'link')
    else:
        names.append('tests/test_outside.py')
    assert worktree_gates.main([str(tmp_path / 'wt'), *names, '--repo', str(repo)]) == 2
    assert "['tests/test_outside.py'] are symlinks whose resolution leaves the worktree" in capsys.readouterr().err
    assert not calls.exists()
    assert not (tmp_path / 'wt').exists()


@pytest.mark.parametrize('kind', [
    'tracked file matching an ignore pattern', 'symlink inside the tree', 'symlink chain inside the tree',
    'path absent from the tree and HEAD',
])
def test_worktree_gates_accept_content_that_the_review_can_see(tmp_path, repo, monkeypatch, kind):
    """A tracked file matching a pattern, links inside the tree and a deletion of nothing are all reviewable."""
    gate_stubs(repo, monkeypatch, tmp_path)
    if kind == 'symlink inside the tree':
        name = 'alias.py'
        (repo / name).symlink_to(CALC)
    elif kind == 'symlink chain inside the tree':
        # tests/alias.py -> ../alias.py -> ./sample_app/../sample_app/calc.py, never leaving the tree.
        name = 'tests/alias.py'
        (repo / 'alias.py').symlink_to('./sample_app/../sample_app/calc.py')
        git(repo, 'add', 'alias.py')
        git(repo, 'commit', '-q', '-m', 'alias')
        (repo / name).symlink_to('../alias.py')
    elif kind == 'path absent from the tree and HEAD':
        name = 'never-existed.txt'
    else:
        name = 'config/.env'
        (repo / 'config').mkdir()
        (repo / name).write_text('A=1\n', encoding='utf-8')
        git(repo, 'add', '-f', name)
        git(repo, 'commit', '-q', '-m', 'tracked despite the pattern')
        (repo / name).write_text('A=2\n', encoding='utf-8')
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), name, '--repo', str(repo)]) == 0
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 0


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_refuse_an_unnamed_path_that_only_gits_view_changed(tmp_path, repo, monkeypatch, capsys, mode):
    """A named .gitattributes can make git see an unnamed file as changed though its bytes are not.

    The reviewed tree would then hold content that no reviewed file shows, so both modes refuse.
    """
    gate_stubs(repo, monkeypatch, tmp_path)
    (repo / 'data.txt').write_bytes(b'one\r\ntwo\r\n')
    git(repo, 'add', 'data.txt')
    git(repo, 'commit', '-q', '-m', 'CRLF data')
    (repo / '.gitattributes').write_text('data.txt text eol=lf\n', encoding='utf-8')
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), '.gitattributes', '--repo', str(repo)]) == 0
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert "changed after the freeze in ['data.txt']" in capsys.readouterr().err
    assert worktree.exists()


def test_worktree_gates_remove_a_worktree_whose_freeze_failed(tmp_path, repo, monkeypatch, capsys):
    """A copy that fails after another file was copied leaves no half-made worktree, on disk or registered."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    (repo / 'new-file.txt').write_text('copied before the error', encoding='utf-8')
    (repo / 'a-directory').mkdir()
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), 'new-file.txt', 'a-directory', '--repo', str(repo)]) == 2
    assert 'Is a directory' in capsys.readouterr().err
    assert not calls.exists()
    assert not worktree.exists()
    assert str(worktree) not in git(repo, 'worktree', 'list')


def test_worktree_gates_remove_a_worktree_whose_freeze_record_cannot_be_written(tmp_path, repo, monkeypatch, capsys):
    """A worktree without a usable freeze record is removed, not left registered."""
    calls = gate_stubs(repo, monkeypatch, tmp_path)
    write_text = Path.write_text

    def full_disk(path, *args, **kwargs):
        """Fail only the write of the freeze record."""
        if path.name == worktree_gates.MANIFEST:
            raise OSError(errno.ENOSPC, 'no space for the freeze record')
        return write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', full_disk)
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), CALC, '--repo', str(repo)]) == 2
    assert 'no space for the freeze record' in capsys.readouterr().err
    assert not calls.exists()
    assert not worktree.exists()
    assert str(worktree) not in git(repo, 'worktree', 'list')


def test_worktree_gates_freeze_without_running_the_repositorys_hooks(tmp_path, repo, monkeypatch):
    """A freeze is a copy: a post-checkout hook neither runs nor can fail it."""
    gate_stubs(repo, monkeypatch, tmp_path)
    marker = tmp_path / 'hook-ran'
    hook = repo / '.git/hooks/post-checkout'
    hook.write_text(f'#!/bin/sh\ntouch {shlex.quote(str(marker))}\nexit 1\n', encoding='utf-8')
    hook.chmod(0o755)
    assert worktree_gates.main([str(tmp_path / 'wt'), CALC, '--repo', str(repo)]) == 0
    assert not marker.exists()


@pytest.mark.parametrize('inner', ['.env', 'notes.txt'], ids=['ignored', 'not-ignored'])
@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_stage_nothing_from_a_named_file_replaced_by_a_directory(
    tmp_path, repo, monkeypatch, capsys, mode, inner,
):
    """The check refuses before staging, so no file in the directory, ignored or not, reaches the object store."""
    gate_stubs(repo, monkeypatch, tmp_path)
    name = 'reviewed.txt'
    (repo / name).write_text('reviewed', encoding='utf-8')
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), name, '--repo', str(repo)]) == 0
    (worktree / name).unlink()
    (worktree / name).mkdir()
    (worktree / name / inner).write_text('SECRET=only-in-the-worktree\n', encoding='utf-8')
    blob = git(worktree, 'hash-object', '--no-filters', f'{name}/{inner}').strip()
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, 'cat-file', '-e', blob)
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert f"changed after the freeze in ['{name}'" in capsys.readouterr().err
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, 'cat-file', '-e', blob)
    assert (worktree / name / inner).exists()


def test_worktree_gates_force_add_no_named_directory_to_the_reviewed_tree(tmp_path, repo, monkeypatch):
    """Even called directly, as after a change between the check and the staging, a named directory is not forced."""
    gate_stubs(repo, monkeypatch, tmp_path)
    worktree = tmp_path / 'wt'
    assert worktree_gates.main([str(worktree), CALC, '--repo', str(repo)]) == 0
    (worktree / 'named').mkdir()
    (worktree / 'named/.env').write_text('SECRET=only-in-the-worktree\n', encoding='utf-8')
    blob = git(worktree, 'hash-object', '--no-filters', 'named/.env').strip()
    worktree_gates.reviewed_content(worktree, [CALC, 'named'])
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, 'cat-file', '-e', blob)


def test_worktree_gates_report_a_worktree_that_cannot_be_made(tmp_path, repo, capsys):
    """An existing, non-empty destination is a clean error, and its contents are kept."""
    (tmp_path / 'wt').mkdir()
    (tmp_path / 'wt/keep').touch()
    assert worktree_gates.main([str(tmp_path / 'wt'), CALC, '--repo', str(repo)]) == 2
    assert 'worktree_gates:' in capsys.readouterr().err
    assert (tmp_path / 'wt/keep').exists()


NEW = 'tests/new.txt'


def frozen(tmp_path, repo, monkeypatch):
    """Freeze a candidate that changes a file, adds one and deletes one; return its worktree."""
    gate_stubs(repo, monkeypatch, tmp_path)
    (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
    (repo / NEW).write_text('new', encoding='utf-8')
    (repo / '.gitignore').unlink()
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), CALC, NEW, '.gitignore', '--repo', str(repo)]) == 0
    return worktree


def commit_candidate(repo):
    """Commit the candidate that ``frozen`` made, as the reviewed content."""
    git(repo, 'add', CALC, NEW)
    git(repo, 'rm', '-q', '--cached', '.gitignore')
    git(repo, 'commit', '-q', '-m', 'candidate')


def test_worktree_gates_compare_accepts_unchanged_working_files(tmp_path, repo, monkeypatch, capsys):
    """Working files that still match the reviewed ones compare equal, and unrelated changes do not count."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    (repo / 'tests/test_calc.py').write_text('unrelated work\n', encoding='utf-8')
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 0
    assert 'differ' not in capsys.readouterr().err


@pytest.mark.parametrize('change', ['content', 'mode', 'deleted', 'restored', 'link'])
def test_worktree_gates_compare_reports_a_working_file_that_changed_after_the_freeze(
    tmp_path, repo, monkeypatch, capsys, change,
):
    """A reviewed file whose content, mode, kind or existence changed is named, and nothing is removed."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    name = CALC
    if change == 'content':
        (repo / CALC).write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    elif change == 'mode':
        (repo / CALC).chmod(0o755)
    elif change == 'deleted':
        (repo / CALC).unlink()
    elif change == 'restored':
        name = '.gitignore'
        (repo / name).write_text('.env\n', encoding='utf-8')
    else:
        name = NEW
        (repo / name).unlink()
        (repo / name).symlink_to('test_calc.py')
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 1
    error = capsys.readouterr().err
    assert "the repository's working files differ" in error
    assert f"['{name}']" in error
    assert (worktree / NEW).exists()



def test_worktree_gates_compare_reports_a_named_file_that_matched_head_at_the_freeze(
    tmp_path, repo, monkeypatch, capsys,
):
    """A named file without changes is still reviewed content, so a later edit to it is reported."""
    gate_stubs(repo, monkeypatch, tmp_path)
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), TESTS[0], '--repo', str(repo)]) == 0
    (repo / TESTS[0]).write_text('edited after the review\n', encoding='utf-8')
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 1
    assert f"['{TESTS[0]}']" in capsys.readouterr().err

def test_worktree_gates_compare_refuses_a_reviewed_path_below_a_symlink(tmp_path, repo, monkeypatch, capsys):
    """A parent that became a symlink must not lead the comparison to read outside the repository."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    (repo / 'tests').rename(repo / 'moved')
    (repo / 'tests').symlink_to(tmp_path)
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 2
    assert 'below a symlink' in capsys.readouterr().err


def test_worktree_gates_remove_the_worktree_once_the_commit_holds_the_reviewed_content(tmp_path, repo, monkeypatch):
    """After the commit, which may hold other files too, the worktree and its registration are gone."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    (repo / 'other.txt').write_text('a completion record', encoding='utf-8')
    git(repo, 'add', 'other.txt')
    git(repo, 'commit', '-q', '-m', 'more')
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 0
    assert not worktree.exists()
    assert str(worktree) not in git(repo, 'worktree', 'list')


@pytest.mark.parametrize('state', [
    'uncommitted', 'changed', 'deletion uncommitted', 'new file uncommitted', 'new file ignored after the freeze',
])
def test_worktree_gates_keep_a_worktree_whose_reviewed_content_is_not_committed(
    tmp_path, repo, monkeypatch, capsys, state,
):
    """The forced removal would destroy the only copy of reviewed content, so it is refused and named."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    name = CALC
    if state == 'changed':
        (repo / CALC).write_text('def add(a, b):\n    return a + b + 0\n', encoding='utf-8')
        commit_candidate(repo)
    elif state == 'deletion uncommitted':
        name = '.gitignore'
        git(repo, 'add', CALC, NEW)
        git(repo, 'commit', '-q', '-m', 'partial')
    elif state in ('new file uncommitted', 'new file ignored after the freeze'):
        name = NEW
        if state == 'new file ignored after the freeze':
            # The exclude file is shared with the worktree, and the frozen copy becomes the only one.
            with (repo / '.git/info/exclude').open('a', encoding='utf-8') as handle:
                handle.write(f'\n{NEW}\n')
            (repo / NEW).unlink()
        git(repo, 'add', CALC)
        git(repo, 'rm', '-q', '--cached', '.gitignore')
        git(repo, 'commit', '-q', '-m', 'partial')
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 1
    error = capsys.readouterr().err
    assert 'the commit at HEAD differ' in error
    assert f"'{name}'" in error
    assert 'the worktree is kept' in error
    assert 'b + a' in (worktree / CALC).read_text(encoding='utf-8')
    assert (worktree / NEW).read_text(encoding='utf-8') == 'new'
    assert str(worktree) in git(repo, 'worktree', 'list')


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_see_a_mode_change_that_git_is_configured_to_ignore(tmp_path, repo, monkeypatch, capsys, mode):
    """With core.filemode off, a reviewed mode change still counts: it is compared, and never removed unseen."""
    gate_stubs(repo, monkeypatch, tmp_path)
    git(repo, 'config', 'core.filemode', 'false')
    (repo / CALC).chmod(0o755)
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), CALC, '--repo', str(repo)]) == 0
    (repo / CALC).chmod(0o644)
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 1
    assert f"['{CALC}']" in capsys.readouterr().err
    assert os.access(worktree / CALC, os.X_OK)


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('spelling', ['canonical', 'dotted'])
def test_worktree_gates_skip_only_the_files_named_as_changed(tmp_path, repo, monkeypatch, capsys, mode, spelling):
    """A file named as changed, in any spelling, may differ as a task record does; any other difference counts."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    (repo / NEW).write_text('results added after the review', encoding='utf-8')
    (repo / CALC).write_text('def add(a, b):\n    return a + b + 0\n', encoding='utf-8')
    commit_candidate(repo)
    arguments = [str(worktree), mode, '--repo', str(repo), '--changed', NEW if spelling == 'canonical' else f'./{NEW}']
    assert worktree_gates.main(arguments) == 1
    error = capsys.readouterr().err
    assert f"['{CALC}']" in error
    assert worktree.exists()
    (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
    git(repo, 'commit', '-q', '-am', 'the reviewed content')
    assert worktree_gates.main(arguments) == 0
    assert worktree.exists() == (mode == '--compare')


def test_worktree_gates_remove_leaves_the_worktree_index_alone(tmp_path, repo, monkeypatch):
    """Reading the reviewed content stages nothing in the worktree."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    before = git(worktree, 'status', '--porcelain')
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 1
    assert git(worktree, 'status', '--porcelain') == before
    assert '?? tests/new.txt' in before


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('change', ['restored', 'edited', 'deleted'])
def test_worktree_gates_refuse_a_frozen_worktree_that_changed_after_the_freeze(
    tmp_path, repo, monkeypatch, capsys, mode, change,
):
    """A reviewed file changed in the worktree, even back to HEAD's content, is named instead of compared away."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    if change == 'restored':
        git(worktree, 'checkout', '--', CALC)
    elif change == 'edited':
        (worktree / CALC).write_text('def add(a, b):\n    return 0\n', encoding='utf-8')
    else:
        (worktree / CALC).unlink()
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert f"changed after the freeze in ['{CALC}']" in capsys.readouterr().err
    assert str(worktree) in git(repo, 'worktree', 'list')


def test_worktree_gates_keep_a_worktree_whose_index_stages_a_change(tmp_path, repo, monkeypatch, capsys):
    """A blob staged in the worktree exists nowhere else, so the forced removal that would discard it is refused."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    reviewed = (worktree / CALC).read_text(encoding='utf-8')
    (worktree / CALC).write_text('staged only\n', encoding='utf-8')
    git(worktree, 'add', CALC)
    (worktree / CALC).write_text(reviewed, encoding='utf-8')
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 2
    assert f"the worktree index stages changes in ['{CALC}']" in capsys.readouterr().err
    assert git(worktree, 'show', f':{CALC}') == 'staged only\n'


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_refuse_a_worktree_without_a_freeze_record(tmp_path, repo, capsys, mode):
    """A worktree made by hand has no record of the reviewed paths, so neither mode trusts it."""
    worktree = (tmp_path / 'wt').resolve()
    git(repo, 'worktree', 'add', '-q', '--detach', str(worktree), 'HEAD')
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert 'has no freeze record' in capsys.readouterr().err
    assert worktree.exists()


@pytest.mark.parametrize('content', [
    '[]', '{"files": {}}', '{"head": "0"}', 'not json', '{"head": "%(head)s", "files": null}',
    '{"head": "%(head)s", "files": {}}', '{"head": "%(head)s", "files": null, "paths": {}}',
])
def test_worktree_gates_refuse_a_freeze_record_they_cannot_read(tmp_path, repo, monkeypatch, capsys, content):
    """A record from another version or a damaged one is a clean refusal, and the worktree is kept."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    head = git(worktree, 'rev-parse', 'HEAD').strip()
    (Path(git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / 'worktree-gates.json').write_text(
        content % {'head': head}, encoding='utf-8',
    )
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 2
    assert 'worktree_gates:' in capsys.readouterr().err
    assert worktree.exists()


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('field', ['files', 'paths'])
def test_worktree_gates_refuse_a_freeze_record_with_one_damaged_field(tmp_path, repo, monkeypatch, capsys, field, mode):
    """A record that is right but for one field is refused as a record, before any comparison could pass it."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    manifest = Path(git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / 'worktree-gates.json'
    record = json.loads(manifest.read_text(encoding='utf-8'))
    if field == 'files':
        record['files'] = []
    else:
        del record['paths']
    manifest.write_text(json.dumps(record), encoding='utf-8')
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert 'is not a freeze record of this tool' in capsys.readouterr().err
    assert worktree.exists()


@pytest.mark.parametrize('kind', ['absolute', 'climbing', 'dotted'])
def test_worktree_gates_refuse_a_freeze_record_that_names_a_path_in_another_spelling(
    tmp_path, repo, monkeypatch, capsys, kind,
):
    """A record key that is absolute, climbs or is not git's spelling is refused, even with a matching fingerprint."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    sentinel = tmp_path / 'outside'  # '../outside' from the worktree, tmp_path/wt, reaches it too
    sentinel.write_text('keep', encoding='utf-8')
    name, target = {
        'absolute': (str(sentinel), sentinel), 'climbing': ('../outside', sentinel),
        'dotted': (f'./{NEW}', worktree / NEW),
    }[kind]
    path = Path(git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / 'worktree-gates.json'
    record = json.loads(path.read_text(encoding='utf-8'))
    record['files'][name] = worktree_gates._recorded(target)
    path.write_text(json.dumps(record), encoding='utf-8')
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 2
    assert 'is not a freeze record of this tool' in capsys.readouterr().err
    assert sentinel.read_text(encoding='utf-8') == 'keep'


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_store_a_named_path_in_the_spelling_git_reports(tmp_path, repo, monkeypatch, mode):
    """A path named as ./path or with a doubled slash still matches git's view of the frozen worktree."""
    gate_stubs(repo, monkeypatch, tmp_path)
    (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
    (repo / NEW).write_text('new', encoding='utf-8')
    worktree = (tmp_path / 'wt').resolve()
    names = [f'./{CALC}', NEW.replace('/', '//')]
    assert worktree_gates.main([str(worktree), *names, '--repo', str(repo)]) == 0
    git(repo, 'add', CALC, NEW)
    git(repo, 'commit', '-q', '-m', 'candidate')
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 0
    assert worktree.exists() == (mode == '--compare')


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('change', ['commit', 'unnamed file'])
def test_worktree_gates_refuse_a_worktree_changed_outside_its_named_files(
    tmp_path, repo, monkeypatch, capsys, mode, change,
):
    """A commit in the worktree or a change to an unnamed path is outside the review, so neither mode accepts it."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    if change == 'commit':
        git(worktree, 'commit', '-q', '--allow-empty', '-m', 'only here')
        expected = "HEAD moved"
    else:
        for root in (repo, worktree):
            (root / 'tests/extra.txt').write_text('added after the freeze', encoding='utf-8')
        expected = "changed after the freeze in ['tests/extra.txt']"
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert expected in capsys.readouterr().err
    assert str(worktree) in git(repo, 'worktree', 'list')


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('named', [True, False], ids=['named', 'unnamed'])
@pytest.mark.parametrize('name', ['helper.sh', 'helper\r.sh'], ids=['plain', 'carriage-return'])
def test_worktree_gates_refuse_an_edit_that_git_normalizes_away(
    tmp_path, repo, monkeypatch, capsys, mode, named, name,
):
    """A CRLF edit to an LF script is a change on disk, though git's eol attribute maps it to the same blob.

    Git allows a carriage return in a path name, and the scan must still find that file.
    """
    script = b'#!/bin/bash\nexit 0\n'
    (repo / '.gitattributes').write_text('*.sh text eol=lf\n', encoding='utf-8')
    (repo / name).write_bytes(script)
    git(repo, 'add', '.gitattributes', name)
    git(repo, 'commit', '-q', '-m', 'Track the script with LF')
    gate_stubs(repo, monkeypatch, tmp_path)
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), CALC, *([name] if named else []), '--repo', str(repo)]) == 0
    (worktree / name).write_bytes(script.replace(b'\n', b'\r\n'))
    # Precondition: git sees no change, so only the working bytes can reveal the edit.
    assert git(worktree, 'hash-object', f'--path={name}', name) == git(worktree, 'rev-parse', f'HEAD:{name}')
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert f'changed after the freeze in {[name]!r}' in capsys.readouterr().err
    assert (worktree / name).read_bytes() == script.replace(b'\n', b'\r\n')


def test_worktree_gates_never_read_an_unnamed_path_through_a_symlinked_parent(tmp_path, repo, monkeypatch, capsys):
    """An unnamed directory swapped for a link to an identical copy outside is refused before anything is read."""
    gate_stubs(repo, monkeypatch, tmp_path)
    (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
    worktree = (tmp_path / 'wt').resolve()
    assert worktree_gates.main([str(worktree), CALC, '--repo', str(repo)]) == 0
    outside = tmp_path / 'outside-tests'
    shutil.copytree(worktree / 'tests', outside)
    shutil.rmtree(worktree / 'tests')
    (worktree / 'tests').symlink_to(outside)
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 2
    assert 'tests/test_calc.py lies below a symlink' in capsys.readouterr().err


def test_worktree_gates_report_a_path_that_is_not_a_worktree(tmp_path, repo, capsys):
    """A directory that git does not know is a clean error, and it is kept."""
    (tmp_path / 'plain').mkdir()
    (tmp_path / 'plain/keep').touch()
    assert worktree_gates.main([str(tmp_path / 'plain'), '--remove', '--repo', str(repo)]) == 2
    assert 'worktree_gates:' in capsys.readouterr().err
    assert (tmp_path / 'plain/keep').exists()


def test_worktree_gates_refuse_to_remove_the_main_working_tree(repo, capsys):
    """The repository itself is never removed, even when it is clean."""
    assert worktree_gates.main([str(repo), '--remove', '--repo', str(repo)]) == 2
    assert 'worktree_gates:' in capsys.readouterr().err
    assert (repo / CALC).exists()


@pytest.mark.parametrize('arguments', [['wt'], ['wt', 'file', '--remove'], ['wt', 'file', '--compare']])
def test_worktree_gates_require_files_only_to_freeze(arguments, capsys):
    """Freezing needs the candidate's files; comparing and removing take none."""
    with pytest.raises(SystemExit) as raised:
        worktree_gates.main(arguments)
    assert raised.value.code == 2
    assert 'name the files' in capsys.readouterr().err


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
@pytest.mark.parametrize('place', ['top', 'nested'])
def test_worktree_gates_refuse_a_special_file_that_git_cannot_see(tmp_path, repo, monkeypatch, capsys, mode, place):
    """A FIFO made in the worktree after the freeze is in no listing, so both modes refuse instead of deleting it."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    if mode == '--remove':
        commit_candidate(repo)
    name = 'pipe' if place == 'top' else 'tests/deeper/pipe'
    (worktree / name).parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(worktree / name)
    assert worktree_gates.main([str(worktree), mode, '--repo', str(repo)]) == 2
    assert f"['{name}'] are special files" in capsys.readouterr().err
    assert (worktree / name).exists()


@pytest.mark.parametrize('mode', ['--compare', '--remove'])
def test_worktree_gates_never_open_a_named_file_replaced_by_a_fifo(tmp_path, repo, monkeypatch, mode):
    """Reading a FIFO waits for a writer, so a named file replaced by one is refused without being opened.

    The tool runs in a child process with a timeout, so that a regression fails instead of hanging the suite.
    """
    worktree = frozen(tmp_path, repo, monkeypatch)
    (worktree / CALC).unlink()
    os.mkfifo(worktree / CALC)
    command = [sys.executable, str(REFERENCES / 'worktree_gates.py'), str(worktree), mode, '--repo', str(repo)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False)
    except subprocess.TimeoutExpired:
        pytest.fail('the check opened the FIFO and waited for a writer')
    assert done.returncode == 2
    assert 'worktree_gates:' in done.stderr
    assert (worktree / CALC).is_fifo()


def test_worktree_gates_fingerprint_a_special_file_by_its_kind_alone(tmp_path):
    """A FIFO has a kind of its own and no content, so it differs from any file and is never opened."""
    fifo = tmp_path / 'pipe'
    os.mkfifo(fifo)
    found = []
    reader = threading.Thread(target=lambda: found.append(worktree_gates._fingerprint(fifo)))
    reader.start()
    reader.join(timeout=20)
    if reader.is_alive():
        with fifo.open('wb'):  # a writer that closes at once ends the read, so the thread can finish
            pass
        reader.join()
        pytest.fail('the fingerprint opened the FIFO and waited for a writer')
    assert found == [('special', b'')]


def test_worktree_gates_allow_a_special_file_that_git_ignores(tmp_path, repo, monkeypatch):
    """A FIFO below an ignored path is ignored content, like a gate's cache, so the removal may delete it."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    commit_candidate(repo)
    # The candidate deletes .gitignore, so the rule goes where every worktree of the repository reads it.
    (repo / '.git/info/exclude').write_text('cache/\n', encoding='utf-8')
    (worktree / 'cache').mkdir()
    os.mkfifo(worktree / 'cache/pipe')
    assert worktree_gates.main([str(worktree), '--remove', '--repo', str(repo)]) == 0
    assert not worktree.exists()


def test_worktree_gates_report_a_failed_ignore_check(tmp_path, repo, monkeypatch, capsys):
    """If git cannot say whether a special file is ignored, the comparison stops instead of guessing."""
    worktree = frozen(tmp_path, repo, monkeypatch)
    os.mkfifo(worktree / 'pipe')
    real_run = subprocess.run

    def run(command, *args, **kwargs):
        """Fail only the ignore check, as git does for a broken repository."""
        if 'check-ignore' in command:
            return subprocess.CompletedProcess(command, 128, b'', b'fatal: broken')
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(worktree_gates.subprocess, 'run', run)
    assert worktree_gates.main([str(worktree), '--compare', '--repo', str(repo)]) == 2
    assert 'check-ignore' in capsys.readouterr().err


def test_worktree_gates_run_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['worktree_gates', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REFERENCES / 'worktree_gates.py'), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out

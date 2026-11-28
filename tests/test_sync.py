"""Exercise sync.py with owned release sources and projects, never the network or a real checkout."""

import hashlib
import importlib.util
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / '.agents' / 'tools' / 'sync.py'
SPEC = importlib.util.spec_from_file_location('sync', SCRIPT)
sync = importlib.util.module_from_spec(SPEC)
sys.modules['sync'] = sync  # Python 3.9's dataclasses look the module up by name.
SPEC.loader.exec_module(sync)

V1 = {
    'WORKFLOW.md': (b'# Workflow\n', 0o644),
    'tools/run.py': (b'#!/usr/bin/env python3\nprint(1)\n', 0o755),
    'docs/old.md': (b'old\n', 0o644),
}
LOCAL_CONFIG = {'check_docs': {'changed_lines_only': ['DESIGN.md']}, 'dispatch': {'model': 'm', 'effort': 'e'}}


def git(root, *args):
    """Run git in an owned repository with a fixed identity and return its output."""
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout


def commit_release(source, files, tag=None, listing=None, annotated=True, keep=('README.md',)):
    """Replace the source's published files with ``files``, commit them with ``release.json``, and tag it.

    Args:
        source: The owned source repository.
        files: Each path mapped to its content and its mode.
        tag: The tag to create, or None for no tag.
        listing: The content of ``release.json``, or None to list ``files``.
        annotated: Whether the tag is annotated.
        keep: The paths that stay in the source although no release lists them.
    """
    for name in git(source, 'ls-files').splitlines():
        if name not in keep:
            git(source, 'rm', '-q', name)
    for name, (content, mode) in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(mode)
        git(source, 'add', name)
    text = json.dumps({'files': sorted(files)} if listing is None else listing)
    (source / 'release.json').write_text(text, encoding='utf-8')
    git(source, 'add', 'release.json')
    git(source, 'commit', '-q', '--allow-empty', '-m', f'release {tag}')
    if tag is not None:
        git(source, 'tag', *(['-a', '-m', f'Release {tag}'] if annotated else []), tag)


@pytest.fixture
def source(tmp_path):
    """Provide an owned release source whose v1 tag publishes ``V1``."""
    root = tmp_path / 'source'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    (root / 'README.md').write_text('# Source\n', encoding='utf-8')
    git(root, 'add', 'README.md')
    commit_release(root, V1, 'v1')
    return root


@pytest.fixture
def project(tmp_path):
    """Provide an owned project with its own configuration and an unrelated file, committed."""
    root = tmp_path / 'project'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    (root / 'AGENTS.md').write_text('# Project\n', encoding='utf-8')
    (root / 'agent-workflow.json').write_text(json.dumps(LOCAL_CONFIG, indent=2) + '\n', encoding='utf-8')
    git(root, 'add', 'AGENTS.md', 'agent-workflow.json')
    git(root, 'commit', '-q', '-m', 'start')
    return root


def install(project, source, *extra):
    """Install from the owned source through the command line; return the exit status."""
    return sync.main([str(project), '--source', str(source), *extra])


def config(project):
    """Return the project's configuration."""
    return json.loads((project / 'agent-workflow.json').read_text(encoding='utf-8'))


def commit_all(project, message='sync'):
    """Commit every change in the project, as a user does after a sync."""
    git(project, 'add', '-A')
    git(project, 'commit', '-q', '-m', message)


def checkout_mode(executable=False):
    """Return the permission bits a Git checkout applies under the current umask, independent of sync.py."""
    mask = os.umask(0)
    os.umask(mask)
    return (0o777 if executable else 0o666) & ~mask


def test_install_writes_each_file_with_its_mode_and_records_the_manifest(source, project, capsys):
    """A release lands with its exact bytes and modes, and the manifest records the tag, each file and a digest."""
    assert install(project, source, '--ref', 'v1') == 0
    for name, (content, mode) in V1.items():
        assert (project / name).read_bytes() == content
        assert (project / name).stat().st_mode & 0o777 == checkout_mode(mode == 0o755)
    recorded = config(project)['sync']
    assert recorded['version'] == 'v1'
    assert recorded['files'] == {
        name: {'sha256': hashlib.sha256(content).hexdigest(), 'mode': f'{mode:o}'}
        for name, (content, mode) in V1.items()
    }
    assert recorded['digest'] == sync.digest('v1', recorded['files'])
    out = capsys.readouterr().out
    assert sorted(line for line in out.splitlines() if line.startswith('added ')) == [f'added {n}' for n in sorted(V1)]
    assert 'installed v1; 0 files unchanged' in out
    assert sync.main([str(project), '--check']) == 0


def test_install_keeps_the_projects_own_configuration_and_order(source, project):
    """The project's own objects keep their content and their order, and the manifest follows them."""
    assert install(project, source, '--ref', 'v1') == 0
    written = config(project)
    assert list(written) == ['check_docs', 'dispatch', 'sync']
    assert {key: written[key] for key in LOCAL_CONFIG} == LOCAL_CONFIG
    assert (project / 'agent-workflow.json').read_text(encoding='utf-8').endswith('}\n')


def test_install_creates_the_configuration_of_a_project_that_has_none(source, project):
    """A project without agent-workflow.json gains one that holds only the manifest."""
    git(project, 'rm', '-q', 'agent-workflow.json')
    git(project, 'commit', '-q', '-m', 'no configuration')
    assert install(project, source, '--ref', 'v1') == 0
    assert list(config(project)) == ['sync']
    assert (project / 'agent-workflow.json').stat().st_mode & 0o777 == checkout_mode()


def test_install_keeps_the_mode_of_an_existing_configuration(source, project):
    """The configuration keeps its own mode when the manifest is written into it."""
    (project / 'agent-workflow.json').chmod(0o755)
    commit_all(project, 'executable configuration')
    assert install(project, source, '--ref', 'v1') == 0
    assert (project / 'agent-workflow.json').stat().st_mode & 0o777 == 0o755


def test_install_replaces_a_tracked_unchanged_copy_and_keeps_an_identical_one(source, project, capsys):
    """At the first sync, a project's own tracked copies are replaced, and an identical one is unchanged."""
    (project / 'WORKFLOW.md').write_bytes(b'# An older copy\n')
    (project / 'docs').mkdir()
    (project / 'docs/old.md').write_bytes(V1['docs/old.md'][0])
    commit_all(project, 'old copies')
    assert install(project, source, '--ref', 'v1') == 0
    out = capsys.readouterr().out
    assert 'replaced WORKFLOW.md' in out
    assert 'docs/old.md' not in out
    assert 'added tools/run.py' in out
    assert '1 files unchanged' in out
    assert (project / 'WORKFLOW.md').read_bytes() == V1['WORKFLOW.md'][0]


def test_install_replaces_a_file_whose_mode_alone_differs(source, project, capsys):
    """A mode is part of a synced file, so an otherwise equal copy with another mode is replaced."""
    (project / 'tools').mkdir()
    (project / 'tools/run.py').write_bytes(V1['tools/run.py'][0])
    commit_all(project, 'copy without its mode')
    assert install(project, source, '--ref', 'v1') == 0
    assert 'replaced tools/run.py' in capsys.readouterr().out
    assert (project / 'tools/run.py').stat().st_mode & 0o777 == checkout_mode(executable=True)


def test_an_upgrade_replaces_changed_files_and_removes_dropped_ones(source, project, capsys):
    """A new release replaces what changed, removes what it dropped with its empty directory, and adds the rest."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    (project / 'docs/local.md').write_text('mine\n', encoding='utf-8')
    git(project, 'add', 'docs/local.md')
    git(project, 'commit', '-q', '-m', 'a local file beside a synced one')
    v2 = {
        'WORKFLOW.md': (b'# Workflow 2\n', 0o644), 'tools/run.py': V1['tools/run.py'],
        'new/added.md': (b'new\n', 0o644),
    }
    commit_release(source, v2, 'v2')
    capsys.readouterr()
    assert install(project, source, '--ref', 'v2') == 0
    out = capsys.readouterr().out.splitlines()
    assert sorted(line for line in out if not line.startswith('sync:')) == [
        'added new/added.md', 'removed docs/old.md', 'replaced WORKFLOW.md',
    ]
    assert not (project / 'docs/old.md').exists()
    assert (project / 'docs/local.md').read_text(encoding='utf-8') == 'mine\n'
    assert sorted(config(project)['sync']['files']) == sorted(v2)
    assert sync.main([str(project), '--check']) == 0


def test_an_upgrade_removes_the_empty_directories_of_a_dropped_file(source, project):
    """A dropped file's directories go too, while they are empty, but the project's root stays."""
    commit_release(source, {**V1, 'a/b/c.md': (b'c\n', 0o644)}, 'v2')
    assert install(project, source, '--ref', 'v2') == 0
    commit_all(project)
    commit_release(source, V1, 'v3')
    assert install(project, source, '--ref', 'v3') == 0
    assert not (project / 'a').exists()
    assert project.is_dir()


def test_an_upgrade_skips_a_dropped_file_that_is_already_gone(source, project, capsys):
    """A dropped file that the project already removed and committed is not reported as removed."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    git(project, 'rm', '-q', 'docs/old.md')
    git(project, 'commit', '-q', '-m', 'removed by hand')
    commit_release(source, {k: v for k, v in V1.items() if k != 'docs/old.md'}, 'v2')
    capsys.readouterr()
    assert install(project, source, '--ref', 'v2') == 0
    assert 'removed' not in capsys.readouterr().out


def test_install_never_touches_an_unmanaged_file(source, project):
    """Files outside the release and the manifest stay as they are, even with uncommitted changes."""
    (project / 'AGENTS.md').write_text('# Uncommitted edit\n', encoding='utf-8')
    (project / 'scratch.txt').write_text('untracked\n', encoding='utf-8')
    assert install(project, source, '--ref', 'v1') == 0
    assert (project / 'AGENTS.md').read_text(encoding='utf-8') == '# Uncommitted edit\n'
    assert (project / 'scratch.txt').read_text(encoding='utf-8') == 'untracked\n'


@pytest.mark.parametrize('change', ['edited', 'staged', 'deleted', 'mode'])
def test_install_refuses_uncommitted_changes_in_a_managed_path(source, project, capsys, change):
    """A change that Git holds no copy of stops the sync before it writes anything."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    path = project / 'WORKFLOW.md'
    if change == 'deleted':
        path.unlink()
    elif change == 'mode':
        git(project, 'config', 'core.filemode', 'true')
        path.chmod(0o755)
    else:
        path.write_text('# Local edit\n', encoding='utf-8')
        if change == 'staged':
            git(project, 'add', 'WORKFLOW.md')
    commit_release(source, {**V1, 'WORKFLOW.md': (b'# Workflow 2\n', 0o644)}, 'v2')
    before = (project / 'agent-workflow.json').read_bytes()
    kept = (path.read_bytes(), path.stat().st_mode) if path.exists() else None
    assert install(project, source, '--ref', 'v2') == 2
    assert "commit or discard the changes in these paths first: ['WORKFLOW.md']" in capsys.readouterr().err
    assert (project / 'agent-workflow.json').read_bytes() == before
    assert ((path.read_bytes(), path.stat().st_mode) if path.exists() else None) == kept


def test_install_refuses_an_uncommitted_change_in_a_dropped_path(source, project, capsys):
    """A file that the new release drops is removed only if Git holds its content."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    (project / 'docs/old.md').write_text('edited\n', encoding='utf-8')
    commit_release(source, {k: v for k, v in V1.items() if k != 'docs/old.md'}, 'v2')
    assert install(project, source, '--ref', 'v2') == 2
    assert "['docs/old.md']" in capsys.readouterr().err
    assert (project / 'docs/old.md').read_text(encoding='utf-8') == 'edited\n'


def test_install_refuses_an_uncommitted_change_to_the_configuration(source, project, capsys):
    """The sync rewrites agent-workflow.json, so an uncommitted edit of it stops the sync."""
    (project / 'agent-workflow.json').write_text('{"package": "x"}\n', encoding='utf-8')
    assert install(project, source, '--ref', 'v1') == 2
    assert "commit or discard the changes in these paths first: ['agent-workflow.json']" in capsys.readouterr().err
    assert (project / 'agent-workflow.json').read_text(encoding='utf-8') == '{"package": "x"}\n'
    assert not (project / 'WORKFLOW.md').exists()


@pytest.mark.parametrize('hidden', ['filemode', 'eol'])
def test_install_refuses_a_change_that_git_status_does_not_show(source, project, capsys, hidden):
    """Git can hide an edit or a mode change from its status, so each file must equal what a checkout writes."""
    path = project / 'WORKFLOW.md'
    path.write_bytes(b'# Local base\n')
    if hidden == 'eol':
        (project / '.gitattributes').write_text('WORKFLOW.md text eol=lf\n', encoding='utf-8')
    commit_all(project, 'a tracked copy')
    if hidden == 'filemode':
        git(project, 'config', 'core.filemode', 'false')
        path.chmod(0o755)
    else:
        path.write_bytes(b'# Local base\r\n')
        git(project, 'add', 'WORKFLOW.md')  # normalizes to the same blob, so the status becomes clean
    kept = path.read_bytes(), path.stat().st_mode
    assert git(project, 'status', '--porcelain') == ''
    assert install(project, source, '--ref', 'v1') == 2
    assert "these files differ from HEAD, though git status may not show it: ['WORKFLOW.md']" in (
        capsys.readouterr().err
    )
    assert (path.read_bytes(), path.stat().st_mode) == kept
    assert not (project / 'tools/run.py').exists()


@pytest.mark.parametrize('change', ['edited', 'deleted'])
@pytest.mark.parametrize('flag', ['assume-unchanged', 'skip-worktree'])
def test_install_refuses_a_path_whose_state_git_hides(source, project, capsys, flag, change):
    """Git status shows neither an edit nor a deletion under either flag, so the sync refuses the path."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    path = project / 'WORKFLOW.md'
    git(project, 'update-index', f'--{flag}', 'WORKFLOW.md')
    if change == 'edited':
        path.write_text('# Hidden edit\n', encoding='utf-8')
    else:
        path.unlink()
    assert git(project, 'status', '--porcelain') == ''
    commit_release(source, {**V1, 'WORKFLOW.md': (b'# Workflow 2\n', 0o644)}, 'v2')
    before = (project / 'agent-workflow.json').read_bytes()
    assert install(project, source, '--ref', 'v2') == 2
    assert "Git hides the working state of these paths" in capsys.readouterr().err
    assert (path.read_text(encoding='utf-8') if change == 'edited' else path.exists()) == (
        '# Hidden edit\n' if change == 'edited' else False
    )
    assert (project / 'agent-workflow.json').read_bytes() == before


def test_install_refuses_a_path_that_a_sparse_checkout_leaves_out(source, project, capsys):
    """A sparse checkout leaves a path out on purpose, so the sync does not bring it back or remove its entry."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    git(project, 'sparse-checkout', 'set', '--no-cone', '/*', '!/docs/')
    assert not (project / 'docs/old.md').exists()
    commit_release(source, {k: v for k, v in V1.items() if k != 'docs/old.md'}, 'v2')
    assert install(project, source, '--ref', 'v2') == 2
    assert "such as for a sparse checkout: ['docs/old.md']" in capsys.readouterr().err
    assert 'docs/old.md' in config(project)['sync']['files']


def loose_objects(project):
    """Return the paths of the project's loose Git objects."""
    return sorted(path.relative_to(project) for path in (project / '.git' / 'objects').rglob('*') if path.is_file())


CONVERSIONS = ['eol=crlf', 'autocrlf', 'crlf-content', 'masked-by-info', 'info-attributes', 'attributes-file',
               'relative-attributes-file', 'home-attributes-file', 'attributes-file-with-a-space',
               'attributes-file-from-the-release', 'from-the-release', 'filter-from-the-release']


@pytest.mark.parametrize('rule', CONVERSIONS)
def test_install_refuses_a_file_that_git_would_convert(source, project, tmp_path, capsys, monkeypatch, rule):
    """A checkout or a commit that changes a synced file's bytes, in this clone or a new one, breaks --check.

    The rule can come from the committed attributes, from this clone's own attributes and settings, or from the
    release. A rule in this clone that masks a committed one does not help a new clone.
    """
    ref = 'v1'
    if rule in ('eol=crlf', 'masked-by-info'):
        (project / '.gitattributes').write_text('*.md text eol=crlf\n', encoding='utf-8')
    elif rule in ('autocrlf', 'crlf-content'):
        (project / '.gitattributes').write_text('* text=auto\n', encoding='utf-8')
    if (project / '.gitattributes').exists():
        commit_all(project, 'attributes')
    info = project / '.git' / 'info' / 'attributes'
    info.parent.mkdir(exist_ok=True)
    if rule == 'masked-by-info':
        info.write_text('*.md -text\n', encoding='utf-8')
    elif rule == 'info-attributes':
        info.write_text('*.md text eol=crlf\n', encoding='utf-8')
    elif rule == 'attributes-file':
        (tmp_path / 'attributes').write_text('*.md text eol=crlf\n', encoding='utf-8')
        git(project, 'config', 'core.attributesFile', str(tmp_path / 'attributes'))
    elif rule == 'relative-attributes-file':
        (project / 'local-rules').write_text('*.md text eol=crlf\n', encoding='utf-8')
        git(project, 'config', 'core.attributesFile', 'local-rules')  # Git reads it from the root
    elif rule == 'attributes-file-with-a-space':
        (project / 'rules ').write_text('*.md text eol=crlf\n', encoding='utf-8')
        git(project, 'config', 'core.attributesFile', 'rules ')
    elif rule == 'attributes-file-from-the-release':
        git(project, 'config', 'core.attributesFile', 'rules')
        commit_release(source, {**V1, 'rules': (b'*.md text eol=crlf\n', 0o644)}, ref := 'rules')
    elif rule == 'home-attributes-file':
        monkeypatch.setenv('HOME', str(tmp_path))
        (tmp_path / 'rules').write_text('*.md text eol=crlf\n', encoding='utf-8')
        git(project, 'config', 'core.attributesFile', '~/rules')
    elif rule == 'autocrlf':
        git(project, 'config', 'core.autocrlf', 'true')
        git(project, 'rm', '-q', '--cached', '-r', '.')  # check the files out again, as a clone with this setting
        git(project, 'reset', '-q', '--hard')
        assert b'\r\n' in (project / 'agent-workflow.json').read_bytes()
    elif rule == 'crlf-content':
        commit_release(source, {**V1, 'WORKFLOW.md': (b'# Workflow\r\n', 0o644)}, ref := 'crlf')
    elif rule == 'from-the-release':
        commit_release(source, {**V1, '.gitattributes': (b'*.md text eol=crlf\n', 0o644)}, ref := 'attributes')
    elif rule == 'filter-from-the-release':
        commit_release(source, {**V1, '.gitattributes': (b'*.md filter=custom\n', 0o644)}, ref := 'filter')
    before, objects = (project / 'agent-workflow.json').read_bytes(), loose_objects(project)
    assert install(project, source, '--ref', ref) == 2
    err = capsys.readouterr().err
    assert 'Git would convert these files when it commits or checks them out' in err
    assert 'WORKFLOW.md' in err
    assert not (project / 'WORKFLOW.md').exists()
    assert (project / 'agent-workflow.json').read_bytes() == before
    assert loose_objects(project) == objects


@pytest.mark.parametrize('state', ['unstaged', 'staged', 'untracked', 'ignored'])
def test_install_refuses_an_attribute_file_that_is_not_committed(source, project, capsys, state):
    """Only committed attribute files reach a new clone, so another version of one in this clone stops the sync."""
    attributes = project / ('cache/.gitattributes' if state == 'ignored' else '.gitattributes')
    if state in ('unstaged', 'staged'):
        attributes.write_text('*.md text eol=crlf\n', encoding='utf-8')
        commit_all(project, 'a rule that converts')
        attributes.write_text('*.md -text\n', encoding='utf-8')
        if state == 'staged':
            git(project, 'add', '.gitattributes')
    else:
        if state == 'ignored':
            (project / '.gitignore').write_text('cache/\n', encoding='utf-8')
            commit_all(project, 'ignore the cache')
            attributes.parent.mkdir()
        attributes.write_text('*.md -text\n', encoding='utf-8')
    assert install(project, source, '--ref', 'v1') == 2
    assert 'commit or discard the changes to these attribute files first' in capsys.readouterr().err
    assert not (project / 'WORKFLOW.md').exists()


@pytest.mark.parametrize('flag', ['assume-unchanged', 'skip-worktree'])
def test_install_refuses_an_attribute_file_whose_state_git_hides(source, project, capsys, flag):
    """`git status` shows no edit to a flagged attribute file, though the edit decides what a commit stores."""
    attributes = project / '.gitattributes'
    attributes.write_text('*.md -text\n', encoding='utf-8')
    commit_all(project, 'attributes')
    git(project, 'update-index', f'--{flag}', '.gitattributes')
    attributes.write_text('*.md text eol=crlf\n', encoding='utf-8')
    assert git(project, 'status', '--porcelain') == ''
    assert install(project, source, '--ref', 'v1') == 2
    assert "with assume-unchanged or skip-worktree: ['.gitattributes']" in capsys.readouterr().err
    assert not (project / 'WORKFLOW.md').exists()


@pytest.mark.parametrize('where', ['managed-path', 'attribute-file'])
def test_install_refuses_a_filter_before_git_can_run_it(source, project, tmp_path, capsys, where):
    """A filter is a program, so the sync refuses it before git status or a checkout of HEAD runs it."""
    marker = tmp_path / 'filter-ran'
    rule = '/WORKFLOW.md filter=audit\n' if where == 'managed-path' else '/.gitattributes filter=audit\n'
    (project / '.gitattributes').write_text(rule, encoding='utf-8')
    (project / 'WORKFLOW.md').write_bytes(V1['WORKFLOW.md'][0])
    commit_all(project, 'a filtered path')
    for kind in ('clean', 'smudge'):
        git(project, 'config', f'filter.audit.{kind}', f'touch "{marker}"; cat')
    marker.unlink(missing_ok=True)
    for name in ('WORKFLOW.md', '.gitattributes'):  # a changed timestamp makes git status read the file again
        os.utime(project / name, (1, 1))
    assert install(project, source, '--ref', 'v1') == 2
    err = capsys.readouterr().err
    assert 'these paths have a filter attribute' in err
    assert ('WORKFLOW.md' if where == 'managed-path' else '.gitattributes') in err
    assert not marker.exists()


@pytest.mark.parametrize('driver', ['unset', 'unspecified'])
def test_install_refuses_a_filter_driver_named_like_no_filter(source, project, tmp_path, capsys, driver):
    """`git check-attr` prints such a driver's name as it prints no filter, so its configuration stops the sync."""
    marker = tmp_path / 'filter-ran'
    (project / '.gitattributes').write_text(f'/WORKFLOW.md filter={driver}\n', encoding='utf-8')
    (project / 'WORKFLOW.md').write_bytes(V1['WORKFLOW.md'][0])
    commit_all(project, 'a filtered path')
    git(project, 'config', f'filter.{driver}.smudge', f'touch "{marker}"; cat')
    assert install(project, source, '--ref', 'v1') == 2
    assert f"cannot tell from no filter: ['filter.{driver}.smudge']" in capsys.readouterr().err
    assert not marker.exists()


def test_the_repositories_of_the_sync_use_no_git_template(source, project, tmp_path, capsys, monkeypatch):
    """A template could give the sync's own repositories a filter driver or a hook, which would run a program."""
    commit_release(source, {**V1, '.gitattributes': (b'WORKFLOW.md filter=audit\n', 0o644)}, 'filter')
    template, filtered, hooked = tmp_path / 'template', tmp_path / 'filter-ran', tmp_path / 'hook-ran'
    (template / 'hooks').mkdir(parents=True)
    for kind in ('clean', 'smudge'):
        git(tmp_path, 'config', '--file', str(template / 'config'), f'filter.audit.{kind}', f'touch "{filtered}"; cat')
    hook = template / 'hooks' / 'reference-transaction'
    hook.write_text(f'#!/bin/sh\ntouch "{hooked}"\n', encoding='utf-8')
    hook.chmod(0o755)
    monkeypatch.setenv('GIT_TEMPLATE_DIR', str(template))
    assert install(project, source, '--ref', 'filter') == 2
    assert 'Git would convert these files' in capsys.readouterr().err
    assert not filtered.exists()
    assert not hooked.exists()


def test_the_fetch_runs_no_hook_of_the_callers_configuration(source, project, tmp_path, monkeypatch):
    """A hook of the caller's global configuration would run in the sync's own repository.

    Git 2.56 runs the reference-transaction hook when the init writes HEAD, and Git 2.43 runs it only when the
    fetch updates a tag. The configuration names a hooks directory, and also a hook by its command, which Git
    2.56 runs and Git 2.43 does not know.
    """
    hooks, marker = tmp_path / 'hooks', tmp_path / 'hook-ran'
    hooks.mkdir()
    hook = hooks / 'reference-transaction'
    hook.write_text(f'#!/bin/sh\ntouch "{marker}"\n', encoding='utf-8')
    hook.chmod(0o755)
    settings = tmp_path / 'gitconfig'
    git(tmp_path, 'config', '--file', str(settings), 'core.hooksPath', str(hooks))
    git(tmp_path, 'config', '--file', str(settings), 'hook.probe.command', f'touch "{marker}"')
    git(tmp_path, 'config', '--file', str(settings), 'hook.probe.event', 'reference-transaction')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(settings))
    assert install(project, source, '--ref', 'v1') == 0
    assert not marker.exists()


def test_a_command_in_the_syncs_own_repository_reads_no_system_or_global_configuration(tmp_path, monkeypatch):
    """Every git command there, the init included, reads only the repository's own configuration.

    Git 2.43 runs no hook during the init and knows no hook that the configuration defines, so there only the
    configuration that Git reads can show that no hook of the caller's would run.
    """
    for scope in ('system', 'global'):
        git(tmp_path, 'config', '--file', str(tmp_path / scope), 'core.hooksPath', str(tmp_path / 'hooks'))
    monkeypatch.delenv('GIT_CONFIG_NOSYSTEM')
    monkeypatch.setenv('GIT_CONFIG_SYSTEM', str(tmp_path / 'system'))
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(tmp_path / 'global'))
    git(tmp_path, 'init', '-q', '--bare', 'work')
    assert 'system\t' in git(tmp_path / 'work', 'config', '--list', '--show-scope')
    assert 'global\t' in git(tmp_path / 'work', 'config', '--list', '--show-scope')
    scopes = sync._git(tmp_path / 'work', 'config', '--list', '--show-scope', own=True).decode().splitlines()
    assert scopes and all(line.startswith('local\t') for line in scopes)


def test_no_command_in_the_syncs_own_repositories_reads_the_callers_global_configuration(
    source, project, tmp_path, monkeypatch,
):
    """Git reads ``trace2.eventTarget`` only from the system and global configuration.

    The trace then records the project's own commands, and none from the tag check to the conversion check.
    """
    trace, settings = tmp_path / 'trace', tmp_path / 'gitconfig'
    git(tmp_path, 'config', '--file', str(settings), 'trace2.eventTarget', str(trace))
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(settings))
    assert install(project, source, '--ref', 'v1') == 0
    events = [json.loads(line) for line in trace.read_text(encoding='utf-8').splitlines()]
    commands = [event['argv'] for event in events if event['event'] == 'start']
    assert any(str(project) in argv for argv in commands)
    assert not [argv for argv in commands if any(Path(part).name.startswith('sync-') for part in argv)]


def test_the_fetch_repository_copies_no_template_file(source, project, tmp_path, monkeypatch):
    """A template file in the sync's bare repository could carry configuration that the sync does not expect."""
    template = tmp_path / 'template'
    template.mkdir()
    (template / 'marker').write_text('from the template\n', encoding='utf-8')
    monkeypatch.setenv('GIT_TEMPLATE_DIR', str(template))
    created, run = [], sync._git

    def watch(directory, *arguments, **options):
        output = run(directory, *arguments, **options)
        if arguments[:1] == ('init',) and '--bare' in arguments:
            created.append((directory / 'marker').exists())
        return output

    monkeypatch.setattr(sync, '_git', watch)
    assert install(project, source, '--ref', 'v1') == 0
    assert created == [False]


def test_install_counts_an_attributes_file_that_it_removes_as_gone(source, project):
    """core.attributesFile may name a file that the sync removes, whose rules then no longer apply."""
    commit_release(source, {**V1, 'rules': (b'/new.md text eol=crlf\n', 0o644)}, 'rules')
    assert install(project, source, '--ref', 'rules') == 0
    commit_all(project, 'sync with the rules')
    git(project, 'config', 'core.attributesFile', 'rules')
    commit_release(source, {**V1, 'new.md': (b'# New\n', 0o644)}, 'new')  # the rules would convert new.md
    assert install(project, source, '--ref', 'new') == 0
    assert not (project / 'rules').exists()
    assert (project / 'new.md').read_bytes() == b'# New\n'


def test_install_writes_no_object_to_the_project_through_inherited_variables(source, project, capsys, monkeypatch):
    """A variable such as GIT_OBJECT_DIRECTORY would send the objects of the sync's own repositories elsewhere."""
    commit_release(source, {**V1, '.gitattributes': (b'*.md text eol=crlf\n', 0o644)}, 'attributes')
    objects = loose_objects(project)
    monkeypatch.setenv('GIT_OBJECT_DIRECTORY', str(project / '.git' / 'objects'))
    assert install(project, source, '--ref', 'attributes') == 2
    assert 'Git would convert these files' in capsys.readouterr().err
    assert loose_objects(project) == objects


def test_install_into_a_repository_without_a_commit(source, tmp_path):
    """A new repository has no attribute file and no tracked file yet, so the release installs."""
    fresh = tmp_path / 'fresh'
    fresh.mkdir()
    git(fresh, 'init', '-q', '-b', 'main')
    assert install(fresh, source, '--ref', 'v1') == 0
    assert (fresh / 'WORKFLOW.md').read_bytes() == V1['WORKFLOW.md'][0]
    assert sync.main([str(fresh), '--check']) == 0


def test_an_installed_release_passes_its_check_in_a_new_clone_and_installs_again_unchanged(
    source, project, tmp_path, capsys,
):
    """Text attributes that change nothing, such as text=auto on LF files, keep the bytes the same everywhere."""
    (project / '.gitattributes').write_text('* text=auto\n', encoding='utf-8')
    commit_all(project, 'attributes')
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    clone = tmp_path / 'clone'
    git(tmp_path, 'clone', '-q', str(project), str(clone))
    assert sync.main([str(clone), '--check']) == 0
    capsys.readouterr()
    assert install(project, source, '--ref', 'v1') == 0
    assert f'installed v1; {len(V1)} files unchanged' in capsys.readouterr().out
    assert git(project, 'status', '--porcelain') == ''


def test_install_refuses_a_hidden_change_to_the_configuration(source, project, capsys):
    """The configuration is rewritten too, so a hidden edit of it stops the sync."""
    git(project, 'update-index', '--assume-unchanged', 'agent-workflow.json')
    (project / 'agent-workflow.json').write_text('{"package": "hidden"}\n', encoding='utf-8')
    assert install(project, source, '--ref', 'v1') == 2
    assert "['agent-workflow.json']" in capsys.readouterr().err
    assert (project / 'agent-workflow.json').read_text(encoding='utf-8') == '{"package": "hidden"}\n'


@pytest.mark.parametrize('kind', ['submodule', 'nested-repository'])
def test_install_refuses_a_path_inside_another_repository(source, project, tmp_path, capsys, kind):
    """Git does not hold a submodule's files for the project, so the sync never writes inside one."""
    if kind == 'submodule':
        nested = tmp_path / 'nested'
        nested.mkdir()
        git(nested, 'init', '-q', '-b', 'main')
        (nested / 'run.py').write_text('base\n', encoding='utf-8')
        commit_all(nested, 'nested')
        git(project, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(nested), 'tools')
        commit_all(project, 'a submodule')
        (project / 'tools/run.py').write_text('local change in the submodule\n', encoding='utf-8')
    else:
        (project / 'tools').mkdir()
        git(project / 'tools', 'init', '-q', '-b', 'main')
    assert install(project, source, '--ref', 'v1') == 2
    assert 'tools/run.py: tools is another Git repository' in capsys.readouterr().err
    assert not (project / 'WORKFLOW.md').exists()
    if kind == 'submodule':
        assert (project / 'tools/run.py').read_text(encoding='utf-8') == 'local change in the submodule\n'
    else:
        assert not (project / 'tools/run.py').exists()


def test_install_refuses_a_manifest_that_does_not_match_its_digest(source, project, capsys):
    """A manifest that a merge or a hand edit changed cannot decide which files are removed."""
    assert install(project, source, '--ref', 'v1') == 0
    written = config(project)
    written['sync']['files']['AGENTS.md'] = written['sync']['files']['WORKFLOW.md']
    (project / 'agent-workflow.json').write_text(json.dumps(written), encoding='utf-8')
    commit_all(project, 'an inconsistent manifest')
    commit_release(source, V1, 'v2')
    assert install(project, source, '--ref', 'v2') == 2
    assert 'the sync manifest in agent-workflow.json does not match version v1' in capsys.readouterr().err
    assert (project / 'AGENTS.md').read_text(encoding='utf-8') == '# Project\n'


@pytest.mark.parametrize('kind', ['symlink', 'directory'])
@pytest.mark.parametrize('command', ['install', 'check'])
def test_the_configuration_must_be_the_projects_own_file(source, project, tmp_path, capsys, kind, command):
    """A configuration reached through a symlink, or not a file, is neither read nor replaced."""
    if command == 'check':
        assert install(project, source, '--ref', 'v1') == 0
        commit_all(project)
    path = project / 'agent-workflow.json'
    outside = tmp_path / 'outside.json'
    path.rename(outside)
    if kind == 'symlink':
        path.symlink_to(outside)
    else:
        path.mkdir()
    commit_all(project, kind)
    before = outside.read_bytes()
    arguments = ['--check'] if command == 'check' else ['--source', str(source), '--ref', 'v1']
    assert sync.main([str(project), *arguments]) == 2
    assert 'agent-workflow.json is a symlink or not a regular file' in capsys.readouterr().err
    assert outside.read_bytes() == before
    assert path.is_symlink() == (kind == 'symlink')


def test_install_keeps_the_permissions_of_a_private_configuration(source, project):
    """A configuration that only its owner may read stays private."""
    (project / 'agent-workflow.json').chmod(0o600)
    assert install(project, source, '--ref', 'v1') == 0
    assert (project / 'agent-workflow.json').stat().st_mode & 0o777 == 0o600


@pytest.fixture
def private_umask():
    """Run the test under the umask 077, as a checkout by a private user would."""
    previous = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(previous)


def test_install_writes_files_with_the_permissions_of_a_checkout(source, project, private_umask):
    """Like a Git checkout, the sync applies the umask, and records only the mode that Git tracks."""
    git(project, 'rm', '-q', 'agent-workflow.json')
    git(project, 'commit', '-q', '-m', 'no configuration')
    assert install(project, source, '--ref', 'v1') == 0
    assert (project / 'WORKFLOW.md').stat().st_mode & 0o777 == 0o600
    assert (project / 'tools/run.py').stat().st_mode & 0o777 == 0o700
    assert (project / 'agent-workflow.json').stat().st_mode & 0o777 == 0o600
    assert config(project)['sync']['files']['tools/run.py']['mode'] == '755'
    assert sync.main([str(project), '--check']) == 0


@pytest.mark.parametrize('kind', ['untracked', 'ignored'])
def test_install_refuses_an_unmanaged_file_at_a_managed_path(source, project, capsys, kind):
    """Git holds no copy of an untracked or ignored file, so the sync never replaces one."""
    (project / 'tools').mkdir()
    (project / 'tools/run.py').write_text('mine\n', encoding='utf-8')
    if kind == 'ignored':
        (project / '.gitignore').write_text('tools/\n', encoding='utf-8')
        commit_all(project, 'ignore tools')
    assert install(project, source, '--ref', 'v1') == 2
    err = capsys.readouterr().err
    assert 'untracked or ignored files stand at paths that the release manages' in err
    assert ("['tools/run.py']" if kind == 'untracked' else "['tools/']") in err
    assert (project / 'tools/run.py').read_text(encoding='utf-8') == 'mine\n'
    assert not (project / 'WORKFLOW.md').exists()


@pytest.mark.parametrize('kind', ['parent-symlink', 'parent-file', 'path-symlink', 'path-directory'])
def test_install_refuses_a_path_that_something_could_redirect(source, project, tmp_path, capsys, kind):
    """A symlink, a directory or a file in a managed path's way stops the sync before it writes."""
    outside = tmp_path / 'outside'
    outside.mkdir()
    if kind == 'parent-symlink':
        (project / 'tools').symlink_to(outside)
    elif kind == 'parent-file':
        (project / 'tools').write_text('a file\n', encoding='utf-8')
    elif kind == 'path-symlink':
        (project / 'tools').mkdir()
        (project / 'tools/run.py').symlink_to(outside / 'run.py')
    else:
        (project / 'tools/run.py').mkdir(parents=True)
        (project / 'tools/run.py/keep').write_text('kept\n', encoding='utf-8')
    commit_all(project, kind)
    assert install(project, source, '--ref', 'v1') == 2
    parent = kind.startswith('parent')
    message = ': tools is a symlink or not a directory' if parent else ' is a symlink or not a regular'
    assert f'sync: tools/run.py{message}' in capsys.readouterr().err
    assert list(outside.iterdir()) == []
    assert not (project / 'WORKFLOW.md').exists()


def test_install_refuses_a_dropped_path_below_a_symlink(source, project, tmp_path, capsys):
    """A dropped file is removed only inside the project, so a symlinked parent stops the removal."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'old.md').write_text('outside\n', encoding='utf-8')
    git(project, 'rm', '-q', '-r', 'docs')
    (project / 'docs').symlink_to(outside)
    commit_all(project, 'docs is a link')
    commit_release(source, {k: v for k, v in V1.items() if k != 'docs/old.md'}, 'v2')
    assert install(project, source, '--ref', 'v2') == 2
    assert 'sync: docs/old.md: docs is a symlink or not a directory' in capsys.readouterr().err
    assert (outside / 'old.md').read_text(encoding='utf-8') == 'outside\n'


def test_install_refuses_a_directory_that_is_not_a_working_tree_root(source, project, capsys):
    """The project must be named by its root, so that release paths are relative to it."""
    (project / 'sub').mkdir()
    assert install(project / 'sub', source, '--ref', 'v1') == 2
    assert 'is not the root of its Git working tree' in capsys.readouterr().err
    assert list((project / 'sub').iterdir()) == []


def test_install_refuses_a_project_outside_git(source, tmp_path, capsys):
    """Without Git, nothing could restore a replaced file, so the sync refuses."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert install(plain, source, '--ref', 'v1') == 2
    assert 'git rev-parse' in capsys.readouterr().err
    assert list(plain.iterdir()) == []


@pytest.mark.parametrize(('content', 'message'), [
    ('{', 'is not valid JSON'),
    (b'\xff', 'is not valid JSON'),
    ('[]', 'is not an object'),
    ('{"sync": 1}', 'is not a manifest that this tool wrote'),
    ('{"sync": {"version": "v1", "digest": "d", "files": []}}', 'is not a manifest'),
    ('{"sync": {"version": 1, "digest": "d", "files": {}}}', 'is not a manifest'),
    ('{"sync": {"version": "v1", "digest": "d", "files": {"../x": {"sha256": "s", "mode": "644"}}}}', 'not a manifest'),
    ('{"sync": {"version": "v1", "digest": "d", "files": {"x": {"sha256": "s"}}}}', 'is not a manifest'),
    ('{"sync": {"version": "v1", "digest": "d", "files": {"x": {"sha256": 1, "mode": "644"}}}}', 'not a manifest'),
], ids=['not-json', 'not-text', 'not-object', 'sync-not-object', 'files-not-object', 'version-not-string',
        'climbing-path', 'entry-without-mode', 'hash-not-string'])
def test_install_refuses_a_configuration_it_cannot_read(source, project, capsys, content, message):
    """A broken configuration or manifest stops the sync, because the old manifest decides what it removes."""
    path = project / 'agent-workflow.json'
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    commit_all(project, 'broken configuration')
    assert install(project, source, '--ref', 'v1') == 2
    assert message in capsys.readouterr().err
    assert not (project / 'WORKFLOW.md').exists()


@pytest.mark.parametrize(('listing', 'message'), [
    ('missing', 'git show'),
    ('{', 'invalid release.json'),
    ([], 'lists no files'),
    ({'files': []}, 'lists no files'),
    ({'files': ['../x']}, 'invalid or repeated paths'),
    ({'files': ['/etc/x']}, 'invalid or repeated paths'),
    ({'files': ['./WORKFLOW.md']}, 'invalid or repeated paths'),
    ({'files': ['a//b']}, 'invalid or repeated paths'),
    ({'files': ['a\\b']}, 'invalid or repeated paths'),
    ({'files': ['.git/hooks/x']}, 'invalid or repeated paths'),
    ({'files': ['agent-workflow.json']}, 'invalid or repeated paths'),
    ({'files': [3]}, 'invalid or repeated paths'),
    ({'files': ['']}, 'invalid or repeated paths'),
    ({'files': ['WORKFLOW.md', 'WORKFLOW.md']}, 'invalid or repeated paths'),
    ({'files': ['absent.md']}, 'absent.md, which is not a regular file'),
    ({'files': ['tools']}, 'tools, which is not a regular file'),
    ({'files': ['link']}, 'link, which is not a regular file'),
], ids=['missing', 'not-json', 'not-object', 'empty', 'climbing', 'absolute', 'dotted', 'doubled-slash', 'backslash',
        'git-directory', 'configuration', 'not-string', 'empty-path', 'repeated', 'absent', 'directory', 'symlink'])
def test_install_refuses_a_release_whose_file_list_is_invalid(source, project, capsys, listing, message):
    """Only a canonical, unique list of regular files in the release can be installed."""
    (source / 'link').symlink_to('WORKFLOW.md')
    git(source, 'add', 'link')
    commit_release(source, V1, listing={'files': sorted(V1)} if listing == 'missing' else listing,
                   keep=('README.md', 'link'))
    if listing == 'missing':
        git(source, 'rm', '-q', 'release.json')
        git(source, 'commit', '-q', '-m', 'no list')
    elif listing == '{':
        (source / 'release.json').write_text('{', encoding='utf-8')
        commit_all(source, 'broken list')
    git(source, 'tag', '-a', '-m', 'bad', 'bad')
    assert install(project, source, '--ref', 'bad') == 2
    assert message in capsys.readouterr().err
    assert not (project / 'WORKFLOW.md').exists()


def test_install_refuses_a_lightweight_tag(source, project, capsys):
    """Releases are annotated tags, so a lightweight tag is not installed."""
    commit_release(source, V1, 'light', annotated=False)
    assert install(project, source, '--ref', 'light') == 2
    assert 'light is not an annotated tag' in capsys.readouterr().err


@pytest.mark.parametrize('ref', ['v9', 'main'])
def test_install_refuses_a_ref_that_is_not_a_tag_of_the_source(source, project, capsys, ref):
    """Only a tag is a release: a missing tag or a branch name fails the fetch."""
    assert install(project, source, '--ref', ref) == 2
    assert 'git fetch' in capsys.readouterr().err


@pytest.mark.parametrize('ref', ['-v1', 'a..b', 'bad name'])
def test_install_refuses_a_malformed_tag_name(source, project, capsys, ref):
    """A name that git would not accept as a tag, or that looks like an option, never reaches git fetch."""
    with patch.object(sync, '_git', wraps=sync._git) as run:
        assert sync.main([str(project), '--source', str(source), f'--ref={ref}']) == 2
    assert f'{ref!r} is not a tag name' in capsys.readouterr().err
    assert all('fetch' not in call.args for call in run.call_args_list)


def test_install_from_a_local_checkout_takes_its_head(source, project, capsys):
    """Without --ref, a local checkout's HEAD is installed, and git describe names its version."""
    commit_release(source, {**V1, 'WORKFLOW.md': (b'# Unreleased\n', 0o644)})
    (source / 'README.md').write_text('# Edited, not committed\n', encoding='utf-8')
    assert install(project, source) == 0
    assert (project / 'WORKFLOW.md').read_bytes() == b'# Unreleased\n'
    version = config(project)['sync']['version']
    assert version.startswith('v1-1-g')
    assert 'uncommitted changes there are not installed' in capsys.readouterr().err


def test_install_from_a_tagged_local_checkout_records_its_tag(source, project):
    """A tagged HEAD is recorded by its tag."""
    assert install(project, source) == 0
    assert config(project)['sync']['version'] == 'v1'


def test_install_from_a_local_checkout_runs_no_filter_of_it(source, project, tmp_path):
    """`git status` in the checkout could run its clean filter, so the sync only says what it installs."""
    commit_release(source, {**V1, '.gitattributes': (b'WORKFLOW.md filter=audit\n', 0o644)}, 'filter')
    marker = tmp_path / 'filter-ran'
    git(source, 'config', 'filter.audit.clean', f'touch "{marker}"; cat')
    os.utime(source / 'WORKFLOW.md', (1, 1))  # a changed timestamp makes git status read the file again
    assert install(project, source) == 2
    assert not marker.exists()


def test_install_without_a_tag_needs_a_local_checkout(project, tmp_path, capsys):
    """A URL or a missing path names no HEAD to install, so --ref is required."""
    assert sync.main([str(project), '--source', str(tmp_path / 'absent')]) == 2
    assert 'is not a local checkout; name a release with --ref' in capsys.readouterr().err


def test_install_fetches_from_the_default_source_by_default(source, project, monkeypatch):
    """With --ref alone, the release comes from the default source."""
    monkeypatch.setattr(sync, 'DEFAULT_SOURCE', str(source))
    assert sync.main([str(project), '--ref', 'v1']) == 0
    assert config(project)['sync']['version'] == 'v1'


def test_install_reports_a_failed_write(source, project, capsys):
    """An error while writing is reported with exit status 2, and leaves no temporary file behind."""
    with patch.object(sync.os, 'replace', side_effect=OSError(28, 'No space left on device')):
        assert install(project, source, '--ref', 'v1') == 2
    assert 'No space left on device' in capsys.readouterr().err
    assert [path.name for path in project.rglob('.sync-*')] == []


@pytest.fixture
def synced(source, project):
    """Provide a project with v1 installed and committed."""
    assert install(project, source, '--ref', 'v1') == 0
    commit_all(project)
    return project


def test_check_passes_on_an_installed_release_without_git(synced, capsys, monkeypatch):
    """The check reads only the committed manifest, so it needs neither Git nor the network."""
    monkeypatch.setenv('PATH', '')
    monkeypatch.chdir(synced)
    with patch.object(sync.subprocess, 'run', side_effect=AssertionError('no process may run')):
        assert sync.main(['--check']) == 0
    assert 'every synced file matches its release' in capsys.readouterr().out


def test_check_passes_through_a_symlink_to_the_project(synced, tmp_path):
    """A project reached through a symlink is checked at its real path, so its own files do not lie below one."""
    (tmp_path / 'alias').symlink_to(synced)
    assert sync.main([str(tmp_path / 'alias'), '--check']) == 0


@pytest.mark.parametrize(('change', 'message'), [
    ('edited', 'WORKFLOW.md: edited; its content differs from version v1'),
    ('missing', 'WORKFLOW.md: missing'),
    ('mode', 'tools/run.py: mode 644, but version v1 has 755'),
    ('symlink', 'WORKFLOW.md: is not a regular file'),
    ('directory', 'WORKFLOW.md: is not a regular file'),
    ('parent-symlink', 'tools/run.py: lies below a symlink'),
], ids=['edited', 'missing', 'mode', 'symlink', 'directory', 'parent-symlink'])
def test_check_fails_on_a_synced_file_that_no_longer_matches(synced, tmp_path, capsys, change, message):
    """Each way that a synced file can differ from its release fails the check and names the file."""
    path = synced / ('tools/run.py' if change in ('mode', 'parent-symlink') else 'WORKFLOW.md')
    if change == 'edited':
        path.write_text('# Edited\n', encoding='utf-8')
    elif change == 'missing':
        path.unlink()
    elif change == 'mode':
        path.chmod(0o644)
    elif change == 'symlink':
        (tmp_path / 'copy.md').write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(tmp_path / 'copy.md')
    elif change == 'directory':
        path.unlink()
        path.mkdir()
    else:
        moved = tmp_path / 'moved'
        (synced / 'tools').rename(moved)
        (synced / 'tools').symlink_to(moved)
    assert sync.main([str(synced), '--check']) == 1
    assert f'sync: {message}' in capsys.readouterr().err


@pytest.mark.parametrize('field', ['version', 'files', 'digest'])
def test_check_fails_on_a_manifest_that_no_longer_matches_its_version(synced, capsys, field):
    """A version edited by hand, or a manifest that a merge mixed, no longer matches its digest."""
    written = config(synced)
    if field == 'version':
        written['sync']['version'] = 'v2'
    elif field == 'files':
        del written['sync']['files']['docs/old.md']
    else:
        written['sync']['digest'] = '0' * 64
    (synced / 'agent-workflow.json').write_text(json.dumps(written), encoding='utf-8')
    assert sync.main([str(synced), '--check']) == 1
    assert 'the sync manifest does not match version' in capsys.readouterr().err


@pytest.mark.parametrize(('content', 'message'), [
    (None, 'agent-workflow.json records no release'),
    ('{}', 'agent-workflow.json records no release'),
    ('{"sync": []}', 'is not a manifest that this tool wrote'),
], ids=['no-file', 'no-manifest', 'broken-manifest'])
def test_check_cannot_run_without_a_manifest(project, capsys, content, message):
    """A project without a release, or with a manifest that this tool did not write, cannot be checked."""
    path = project / 'agent-workflow.json'
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding='utf-8')
    assert sync.main([str(project), '--check']) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(('arguments', 'message'), [
    ([], 'name a release with --ref, or a local checkout with --source'),
    (['.', '--check', '--ref', 'v1'], '--check takes no --ref or --source'),
    (['.', '--check', '--source', '.'], '--check takes no --ref or --source'),
], ids=['no-mode', 'check-with-ref', 'check-with-source'])
def test_the_command_line_needs_one_mode(arguments, message, capsys):
    """An install names a release or a checkout, and a check takes neither."""
    with pytest.raises(SystemExit) as raised:
        sync.main(arguments)
    assert raised.value.code == 2
    assert message in capsys.readouterr().err


def test_sync_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['sync.py', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out


def test_git_runs_without_a_terminal_prompt(source, project):
    """A fetch that needs credentials fails instead of waiting for a password."""
    with patch.object(sync.subprocess, 'run', wraps=subprocess.run) as run:
        assert install(project, source, '--ref', 'v1') == 0
    calls = [call for call in run.call_args_list if 'fetch' in call.args[0]]
    assert calls
    assert all(call.kwargs['env']['GIT_TERMINAL_PROMPT'] == '0' for call in calls)
    assert all(call.kwargs['stdin'] is subprocess.DEVNULL for call in calls)

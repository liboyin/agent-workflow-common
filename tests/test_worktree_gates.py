"""Exercise worktree_gates.py with owned Git repositories and a stub of each project's scripts/run-gates.sh."""

import json
import runpy
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from review_repo import CALC, REFERENCES, git, load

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


class Work:
    """A repository whose main branch holds a stub gate script, and whose work branch holds two candidate commits.

    Attributes:
        repo: The source checkout, on the work branch.
        calls: The file to which each run of the stub appends its working directory and PYTHONPATH.
        base: The commit on main from which the work branch starts.
        reviewer: The path at which a test prepares the reviewer worktree.
    """

    def __init__(self, repo, tmp_path, gates):
        """Commit the stub and the two candidate commits."""
        self.repo, self.calls, self.reviewer = repo, tmp_path / 'calls', tmp_path / 'reviewer'
        script = repo / 'scripts/run-gates.sh'
        script.parent.mkdir()
        script.write_text(
            '#!/bin/bash\n'
            f'echo "$PWD|$PYTHONPATH" >> {shlex.quote(str(self.calls))}\n'
            # An ignored conftest.py that reached the gates would change what pytest collects.
            'if [ -e tests/conftest.py ]; then echo "conftest found"; exit 1; fi\n'
            f'{gates}\n',
            encoding='utf-8',
        )
        script.chmod(0o755)
        (repo / '.gitignore').write_text('.env\n__pycache__/\ntests/conftest.py\ncache/\n', encoding='utf-8')
        git(repo, 'add', 'scripts/run-gates.sh', '.gitignore')
        git(repo, 'commit', '-q', '-m', 'gates')
        self.base = git(repo, 'rev-parse', 'HEAD').strip()
        git(repo, 'switch', '-q', '-c', 'work')
        (repo / CALC).write_text('def add(a, b):\n    return b + a\n', encoding='utf-8')
        git(repo, 'commit', '-q', '-am', 'one')
        (repo / 'notes.txt').write_text('two\n', encoding='utf-8')
        git(repo, 'add', 'notes.txt')
        git(repo, 'commit', '-q', '-m', 'two')

    @property
    def tip(self):
        """Return the source checkout's HEAD."""
        return git(self.repo, 'rev-parse', 'HEAD').strip()

    def run(self, *arguments):
        """Run the tool on the source checkout and return its exit status."""
        return worktree_gates.main(['--repo', str(self.repo), *arguments])

    def prepare(self, *arguments):
        """Prepare the reviewer worktree and return the exit status."""
        return self.run('prepare', str(self.reviewer), *arguments)

    @property
    def prepared_base(self):
        """Return the base that the record of the reviewer worktree holds."""
        return record(self.reviewer)['base']

    def gate_runs(self):
        """Return the working directory and PYTHONPATH of each run of the stub."""
        if not self.calls.exists():
            return []
        return [line.split('|') for line in self.calls.read_text(encoding='utf-8').splitlines()]

    def worktrees(self):
        """Return the paths of every worktree that git has registered for the repository."""
        listing = git(self.repo, 'worktree', 'list', '--porcelain')
        return [line.split(' ', 1)[1] for line in listing.splitlines() if line.startswith('worktree ')]


@pytest.fixture
def work_factory(repo, tmp_path):
    """Provide a function that builds the work branch with the given lines at the end of the stub."""
    return lambda gates='exit 0': Work(repo, tmp_path, gates)


@pytest.fixture
def work(work_factory):
    """Provide the work branch with a stub that passes."""
    return work_factory()


def test_prepare_gates_the_tip_elsewhere_and_gives_the_reviewer_a_fresh_worktree(work, capsys):
    """The gates run once in a worktree of their own, which goes; the reviewer worktree is at the same tip."""
    assert work.prepare() == 0
    out = capsys.readouterr().out
    assert f'BASE {work.base}\nTIP {work.tip}\n' in out
    assert 'PASSED scripts/run-gates.sh' in out
    [(directory, pythonpath)] = work.gate_runs()
    # macOS reaches its temporary directory through the symlink /var, which only the shell's directory resolves.
    assert Path(pythonpath).resolve() == Path(directory).resolve()
    assert Path(directory) != work.reviewer.resolve()
    assert not Path(directory).exists()
    assert work.worktrees() == [str(work.repo), str(work.reviewer.resolve())]
    assert git(work.reviewer, 'rev-parse', 'HEAD').strip() == work.tip
    assert (work.reviewer / 'notes.txt').read_text(encoding='utf-8') == 'two\n'
    assert git(work.reviewer, 'status', '--porcelain') == ''


def test_prepare_names_a_range_that_holds_both_candidate_commits(work, capsys):
    """The default base is the merge base with main, so the range diff holds the first commit too."""
    assert work.prepare() == 0
    out = capsys.readouterr().out
    base = out.split('BASE ')[1].split()[0]
    tip = out.split('TIP ')[1].split()[0]
    assert git(work.repo, 'diff', '--name-only', base, tip).split() == ['notes.txt', CALC]


@pytest.mark.parametrize('change', ['edited', 'untracked', 'staged'])
def test_prepare_refuses_an_uncommitted_change_before_any_gate(work, capsys, change):
    """A forgotten commit or a forgotten new file stops the preparation, and no worktree is made."""
    if change == 'edited':
        (work.repo / CALC).write_text('changed\n', encoding='utf-8')
    elif change == 'untracked':
        (work.repo / 'tests/new_test.py').write_text('\n', encoding='utf-8')
    else:
        (work.repo / 'staged.txt').write_text('\n', encoding='utf-8')
        git(work.repo, 'add', 'staged.txt')
    assert work.prepare() == 2
    assert 'are not committed; commit them, or declare a local-only path' in capsys.readouterr().err
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]


def test_prepare_accepts_and_prints_a_change_in_a_declared_local_path(work, capsys):
    """A declared path (with or without a trailing slash) and paths below it may differ; the rest stays guarded."""
    config = {'package': 'sample_app', 'worktree_gates': {'local_only': ['.devcontainer/', 'local.txt', '/']}}
    (work.repo / 'agent-workflow.json').write_text(json.dumps(config), encoding='utf-8')
    (work.repo / '.devcontainer').mkdir()
    (work.repo / '.devcontainer/compose.yaml').write_text('a\n', encoding='utf-8')
    (work.repo / 'local.txt').write_text('a\n', encoding='utf-8')
    git(work.repo, 'add', 'agent-workflow.json', '.devcontainer', 'local.txt')
    git(work.repo, 'commit', '-q', '-m', 'local')
    (work.repo / '.devcontainer/compose.yaml').write_text('wsl only\n', encoding='utf-8')
    (work.repo / '.devcontainer/new.env').write_text('wsl only\n', encoding='utf-8')
    (work.repo / 'local.txt').write_text('changed\n', encoding='utf-8')
    assert work.prepare() == 0
    out = capsys.readouterr().out
    for name in ('.devcontainer/compose.yaml', '.devcontainer/new.env', 'local.txt'):
        assert f'the local change in {name} stays out of the review' in out
    assert (work.reviewer / '.devcontainer/compose.yaml').read_text(encoding='utf-8') == 'a\n'
    (work.repo / 'local.txt.bak').write_text('a\n', encoding='utf-8')
    work.reviewer = work.reviewer.with_name('second')
    assert work.prepare() == 2
    assert "['local.txt.bak'] are not committed" in capsys.readouterr().err


@pytest.mark.parametrize('location', ['inside', 'same', 'parent', 'from-subdir'])
def test_prepare_refuses_a_reviewer_worktree_inside_or_containing_the_repository(work, capsys, location):
    """A reviewer worktree must lie outside the Git checkout root, checked before any gate runs."""
    repo_arg = work.repo / 'scripts' if location == 'from-subdir' else work.repo
    target = {
        'inside': work.repo / 'review',
        'same': work.repo,
        'parent': work.repo.parent,
        'from-subdir': work.repo / 'review',
    }[location]
    assert worktree_gates.main(['--repo', str(repo_arg), 'prepare', str(target)]) == 2
    assert 'must lie outside the repository' in capsys.readouterr().err
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]
    assert git(work.repo, 'status', '--porcelain', '--untracked-files=all') == ''


@pytest.mark.parametrize('kind', ['file', 'directory'])
def test_prepare_refuses_an_occupied_path_before_any_gate(work, capsys, kind):
    """Git would refuse the path only after the gates, so a forgotten worktree would cost a whole run."""
    if kind == 'file':
        work.reviewer.write_text('mine\n', encoding='utf-8')
    else:
        work.reviewer.mkdir()
        (work.reviewer / 'mine.txt').write_text('mine\n', encoding='utf-8')
    assert work.prepare() == 2
    assert 'already exists; name a new path' in capsys.readouterr().err
    assert work.gate_runs() == []


def test_prepare_accepts_an_empty_directory(work):
    """Git creates a worktree in an empty directory, such as one that mktemp made."""
    work.reviewer.mkdir()
    assert work.prepare() == 0


def test_prepare_needs_no_configuration(work):
    """A project without agent-workflow.json declares no local path."""
    git(work.repo, 'rm', '-q', 'agent-workflow.json')
    git(work.repo, 'commit', '-q', '-m', 'no config')
    assert work.prepare() == 0


@pytest.mark.parametrize('content', [
    b'{',
    b'\xff',
    b'[]',
    b'{"worktree_gates": null}',
    b'{"worktree_gates": {"local_only": "local.txt"}}',
    b'{"worktree_gates": {"local_only": [1]}}',
], ids=['invalid-json', 'not-utf-8', 'not-object', 'section-null', 'string-not-list', 'non-string-item'])
def test_prepare_refuses_malformed_local_only_configuration(work, capsys, content):
    """A malformed agent-workflow.json stops preparation cleanly with exit 2."""
    (work.repo / 'agent-workflow.json').write_bytes(content)
    assert work.prepare() == 2
    assert 'agent-workflow.json' in capsys.readouterr().err
    assert work.gate_runs() == []


def test_an_ignored_file_in_the_source_checkout_never_reaches_the_gates(work):
    """An ignored conftest.py that would fail the suite stays in the source checkout."""
    (work.repo / 'tests/conftest.py').write_text('raise SystemExit(1)\n', encoding='utf-8')
    assert work.prepare() == 0
    assert len(work.gate_runs()) == 1


def test_an_ignored_file_that_a_gate_leaves_never_reaches_the_reviewer(work_factory):
    """A passing gate may leave ignored outputs; the reviewer worktree is a different checkout without them."""
    work = work_factory('mkdir -p cache && touch cache/output tests/conftest.py')
    assert work.prepare() == 0
    [(directory, _)] = work.gate_runs()
    assert Path(directory) != work.reviewer.resolve()
    assert not (work.reviewer / 'tests/conftest.py').exists()
    assert not (work.reviewer / 'cache').exists()


def test_the_gates_measure_the_package_of_the_gate_worktree(work_factory, tmp_path, monkeypatch):
    """PYTHONPATH names the gate worktree, so a package elsewhere, such as an editable install's, is not imported."""
    found = tmp_path / 'found'
    work = work_factory(
        f'python3 -c "import sample_app, os; print(os.path.dirname(sample_app.__file__))" > {shlex.quote(str(found))}',
    )
    other = tmp_path / 'other'
    (other / 'sample_app').mkdir(parents=True)
    (other / 'sample_app/__init__.py').touch()
    monkeypatch.setenv('PYTHONPATH', str(other))
    assert work.prepare() == 0
    [(directory, _)] = work.gate_runs()
    assert found.read_text(encoding='utf-8').strip() == str(Path(directory) / 'sample_app')


CHECK_DOCS = Path(__file__).resolve().parents[1] / '.agents/tools/check_docs.py'


@pytest.mark.parametrize(('committed', 'status'), [('Committed; bad.', 1), ('Committed and good.', 0)])
def test_the_gates_style_check_every_line_that_the_range_commits(repo, work_factory, capfd, committed, status):
    """CHECK_DOCS_BASE carries the base into check_docs.py, so a clean tip still has its committed lines checked.

    The legacy line on main stays out of scope, because ``changed_lines_only`` names its file.
    """
    (repo / 'agent-workflow.json').write_text(
        json.dumps({'package': 'sample_app', 'check_docs': {'changed_lines_only': ['DESIGN.md']}}), encoding='utf-8',
    )
    (repo / 'DESIGN.md').write_text('# Design\n\nLegacy; text.\n', encoding='utf-8')
    git(repo, 'add', 'agent-workflow.json', 'DESIGN.md')
    git(repo, 'commit', '-q', '-m', 'legacy')
    work = work_factory(f'{shlex.quote(sys.executable)} {shlex.quote(str(CHECK_DOCS))}')
    (repo / 'DESIGN.md').write_text(f'# Design\n\nLegacy; text.\n\n{committed}\n', encoding='utf-8')
    git(repo, 'commit', '-q', '-am', 'three')
    assert work.prepare() == status
    out = capfd.readouterr().out
    assert ('DESIGN.md:5: semicolon' in out) == (status == 1)
    assert 'DESIGN.md:3' not in out


@pytest.mark.parametrize('target', ['../outside/calc.py', '/etc/hostname'])
def test_a_symlink_that_leaves_the_tree_stops_the_preparation_before_any_gate(work, capsys, target):
    """A link out of the tree, absolute or relative, stops the gates."""
    (work.repo / 'link').symlink_to(target)
    git(work.repo, 'add', 'link')
    git(work.repo, 'commit', '-q', '-m', 'link')
    assert work.prepare() == 2
    assert "['link'] are symlinks that resolve outside the worktree" in capsys.readouterr().err
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]


@pytest.mark.parametrize('target', [CALC, 'sample_app/../notes.txt', 'tests/../sample_app'])
def test_a_symlink_that_stays_inside_the_tree_is_accepted(work, target):
    """A relative link that resolves inside the tree is ordinary content."""
    (work.repo / 'link').symlink_to(target)
    git(work.repo, 'add', 'link')
    git(work.repo, 'commit', '-q', '-m', 'link')
    assert work.prepare() == 0


def test_a_gitlink_stops_the_preparation_before_any_gate(work, capsys):
    """A submodule's content is in no reviewed tree, so the preparation refuses it."""
    git(work.repo, 'update-index', '--add', '--cacheinfo', f'160000,{work.base},vendor/lib')
    # An unpopulated submodule is an empty directory, which git status reports as clean.
    (work.repo / 'vendor/lib').mkdir(parents=True)
    git(work.repo, 'commit', '-q', '-m', 'gitlink')
    assert work.prepare() == 2
    assert "['vendor/lib'] are gitlinks" in capsys.readouterr().err
    assert work.gate_runs() == []


@pytest.mark.parametrize('gates', [
    'echo changed > notes.txt',
    'chmod +x notes.txt',
    'git config core.filemode false && chmod +x notes.txt',
    'rm notes.txt',
    'touch new.txt',
    'git -c core.hooksPath=/dev/null checkout -q --detach HEAD~1',
    # A new commit with the same tree moves HEAD and changes no file.
    'git -c core.hooksPath=/dev/null -c user.name=gate -c user.email=gate@example.com commit -q --allow-empty -m gate',
], ids=['rewritten', 'mode', 'hidden-mode', 'deleted', 'new-file', 'moved-head', 'new-commit'])
def test_a_gate_that_passes_after_changing_its_worktree_fails_the_preparation(work_factory, capsys, gates):
    """A change to a path that git does not ignore, or to HEAD, makes the gated tree another tree."""
    work = work_factory(f'{gates}\nexit 0')
    assert work.prepare() == 1
    assert 'the gates changed the gate worktree' in capsys.readouterr().err
    assert work.worktrees() == [str(work.repo)]


def test_a_failing_gate_fails_the_preparation_and_leaves_no_worktree(work_factory, capsys):
    """The gate worktree goes on every path, and no reviewer worktree is made."""
    work = work_factory('exit 3')
    assert work.prepare() == 1
    assert 'FAILED scripts/run-gates.sh' in capsys.readouterr().out
    assert work.worktrees() == [str(work.repo)]
    assert not work.reviewer.exists()


@pytest.mark.parametrize('old_place', [True, False], ids=['moved', 'missing'])
def test_a_tip_without_the_gate_script_stops_the_preparation(work, capsys, old_place):
    """A project whose gate command is still at the root learns where it moved, and no worktree stays."""
    if old_place:
        git(work.repo, 'mv', 'scripts/run-gates.sh', 'run-gates.sh')
    else:
        git(work.repo, 'rm', '-q', 'scripts/run-gates.sh')
    git(work.repo, 'commit', '-q', '-m', 'old layout')
    assert work.prepare() == 2
    err = capsys.readouterr().err
    assert 'the tip has no scripts/run-gates.sh' in err
    assert ('the gate command moved there from the root' in err) == old_place
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]


def test_neither_worktree_runs_a_hook_of_the_repository_or_global_config(work, tmp_path, monkeypatch):
    """Repository hooks and system or global Git hook configuration never run during prepare or land."""
    record_path = work.repo / 'tasks/closed/T1.md'
    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text('# T1: test\n', encoding='utf-8')
    (work.repo / '.agents/tools').mkdir(parents=True)
    for tool in ('check_docs.py', 'common.py'):
        shutil.copy2(CHECK_DOCS.parent / tool, work.repo / '.agents/tools' / tool)
    git(work.repo, 'add', 'tasks/closed/T1.md', '.agents')
    git(work.repo, 'commit', '-q', '-m', 'add record')
    hook = work.repo / '.git/hooks/post-checkout'
    marker = work.repo.parent / 'hook-ran'
    hook.write_text(f'#!/bin/bash\ntouch {shlex.quote(str(marker))}\n', encoding='utf-8')
    hook.chmod(0o755)
    hooks_dir = tmp_path / 'global-hooks'
    hooks_dir.mkdir()
    ref_hook = hooks_dir / 'reference-transaction'
    ref_hook.write_text(f'#!/bin/bash\ntouch {shlex.quote(str(marker))}\n', encoding='utf-8')
    ref_hook.chmod(0o755)
    trace = tmp_path / 'trace.jsonl'
    system_trace = tmp_path / 'system-trace.jsonl'
    global_config = tmp_path / 'gitconfig'
    global_config.write_text(
        f'[core]\n\thooksPath = {hooks_dir}\n'
        f'[hook "ref"]\n\tevent = reference-transaction\n\tcommand = touch {shlex.quote(str(marker))}\n'
        f'[trace2]\n\teventTarget = {trace}\n',
        encoding='utf-8',
    )
    system_config = tmp_path / 'system-gitconfig'
    system_config.write_text(f'[trace2]\n\teventTarget = {system_trace}\n', encoding='utf-8')
    monkeypatch.delenv('GIT_CONFIG_NOSYSTEM', raising=False)
    monkeypatch.setenv('GIT_CONFIG_SYSTEM', str(system_config))
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(global_config))
    assert work.prepare() == 0
    assert not marker.exists()
    assert work.run('start', str(work.reviewer)) == 0
    assert finish(work) == 0
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(tmp_path / 'absent-global'))
    with record_path.open('a', encoding='utf-8') as handle:
        handle.write('\n## Verdict\n\nClean.\n')
    git(work.repo, 'add', 'tasks/closed/T1.md')
    git(work.repo, 'commit', '-q', '-m', 'evidence')
    monkeypatch.delenv('GIT_CONFIG_NOSYSTEM')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(global_config))
    assert work.run('land', str(work.reviewer), work.tip, '--record', 'tasks/closed/T1.md') == 0
    assert not marker.exists()
    for path in (trace, system_trace):
        traced = path.read_text(encoding='utf-8') if path.exists() else ''
        for command in ('"worktree"', '"read-tree"', '"branch"'):
            assert f'"name":{command}' not in traced


@pytest.mark.parametrize(('arguments', 'message'), [
    (['--base', 'HEAD'], 'is empty; commit the candidate on a work branch'),
    (['--base', 'nothing'], 'nothing names no commit'),
], ids=['empty', 'unknown'])
def test_prepare_refuses_an_unusable_base(work, capsys, arguments, message):
    """An empty range, or a base that names no commit, stops the preparation before any gate."""
    assert work.prepare(*arguments) == 2
    assert message in capsys.readouterr().err
    assert work.gate_runs() == []


def test_prepare_refuses_a_base_that_is_not_an_ancestor_of_the_tip(work, capsys):
    """A base on another branch would narrow or widen the review, so it is refused."""
    git(work.repo, 'switch', '-q', 'main')
    git(work.repo, 'commit', '-q', '--allow-empty', '-m', 'elsewhere')
    elsewhere = git(work.repo, 'rev-parse', 'HEAD').strip()
    git(work.repo, 'switch', '-q', 'work')
    assert work.prepare('--base', elsewhere) == 2
    assert f'the base {elsewhere} is not an ancestor of the tip' in capsys.readouterr().err


def test_prepare_refuses_an_empty_range_on_main(work, capsys):
    """A checkout of main itself has no candidate commits."""
    git(work.repo, 'switch', '-q', 'main')
    assert work.prepare() == 2
    assert 'is empty' in capsys.readouterr().err


def test_prepare_takes_the_base_of_a_stacked_branch(work, capsys):
    """--base names the tip of the branch below, so the review covers only the stacked commit."""
    git(work.repo, 'commit', '-q', '--allow-empty', '-m', 'stacked')
    below = git(work.repo, 'rev-parse', 'HEAD~1').strip()
    assert work.prepare('--base', 'HEAD~1') == 0
    assert f'BASE {below}\n' in capsys.readouterr().out


def test_prepare_needs_a_merge_base_with_main(work, capsys):
    """A repository without main has no default base."""
    git(work.repo, 'branch', '-q', '-m', 'main', 'trunk')
    assert work.prepare() == 2
    assert 'no merge base with main; name the base with --base' in capsys.readouterr().err


def lines(root, base, tip, previous=None):
    """Return what verify, start and finish print for a reviewer worktree."""
    return f'ROOT {root}\nBASE {base}\nTIP {tip}\n' + ('' if previous is None else f'PREVIOUS {previous}\n')


def record(worktree):
    """Return the record that the preparation wrote in the reviewer worktree's Git directory."""
    path = Path(git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD
    return json.loads(path.read_text(encoding='utf-8'))


def review(work, *arguments):
    """Prepare a reviewer worktree at the tip, start it and finish it, as a completed review does; return its path."""
    assert work.prepare(*arguments) == 0
    assert work.run('start', str(work.reviewer)) == 0
    assert finish(work) == 0
    return work.reviewer


def finish(work, base=None, tip=None, root=None):
    """Run finish on the reviewer worktree, by default with the base and the tip of its record; return the status."""
    root = str(work.reviewer.resolve()) if root is None else root
    arguments = ['--root', root, '--base', base or work.prepared_base, '--tip', tip or work.tip]
    return work.run('finish', str(work.reviewer), *arguments)


def test_verify_prints_the_identity_of_an_untouched_reviewer_worktree(work, capsys):
    """Both reviewer paths read the root, the base and the tip from the record of the reviewer worktree."""
    assert work.prepare() == 0
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 0
    assert capsys.readouterr().out == lines(work.reviewer.resolve(), work.base, work.tip)


def test_verify_resolves_a_subdirectory_to_the_root_of_the_reviewer_worktree(work, capsys):
    """A path below the root names the same worktree, and the printed root is the worktree's own."""
    assert work.prepare() == 0
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer / 'sample_app')) == 0
    assert capsys.readouterr().out == lines(work.reviewer.resolve(), work.base, work.tip)


def test_verify_refuses_a_reviewer_worktree_that_moved(work, tmp_path, capsys):
    """A worktree that is no longer at the root that the preparation recorded is not the prepared one."""
    assert work.prepare() == 0
    moved = tmp_path / 'moved'
    git(work.repo, 'worktree', 'move', str(work.reviewer), str(moved))
    capsys.readouterr()
    assert work.run('verify', str(moved)) == 1
    assert f'the reviewer worktree was prepared at {work.reviewer.resolve()}, not at {moved}' in capsys.readouterr().err


@pytest.mark.parametrize(
    'change', ['edited', 'mode', 'hidden-mode', 'deleted', 'directory', 'untracked', 'moved-head', 'commit'],
)
def test_verify_refuses_a_reviewer_worktree_that_changed(work, capsys, change):
    """A change to the reviewed commit or its bytes in the reviewer worktree stops the reviewer from starting."""
    assert work.prepare() == 0
    reviewer = work.reviewer
    if change == 'edited':
        (reviewer / 'notes.txt').write_text('edited\n', encoding='utf-8')
    elif change == 'mode':
        (reviewer / 'notes.txt').chmod(0o755)
    elif change == 'hidden-mode':
        # git status hides a mode change when core.filemode is off, as on some filesystems.
        git(work.repo, 'config', 'core.filemode', 'false')
        (reviewer / 'notes.txt').chmod(0o755)
    elif change == 'deleted':
        (reviewer / 'notes.txt').unlink()
    elif change == 'directory':
        (reviewer / 'notes.txt').unlink()
        (reviewer / 'notes.txt').mkdir()
        (reviewer / 'notes.txt/inner').touch()
    elif change == 'untracked':
        (reviewer / 'new.txt').touch()
    elif change == 'moved-head':
        git(reviewer, '-c', 'core.hooksPath=/dev/null', 'checkout', '-q', '--detach', 'HEAD~1')
    else:
        git(reviewer, 'commit', '-q', '--allow-empty', '-m', 'later')
    capsys.readouterr()
    tip = work.tip
    for command in ('verify', 'start', 'finish'):
        given = ['--root', str(reviewer.resolve()), '--base', work.base, '--tip', tip]
        arguments = given if command == 'finish' else []
        assert work.run(command, str(reviewer), *arguments) == 1
        assert 'worktree_gates: the reviewer worktree changed after the preparation' in capsys.readouterr().err
    assert 'started' not in record(reviewer)


def test_verify_refuses_a_worktree_without_a_record(work, capsys):
    """Only a worktree that prepare made is a review target."""
    assert work.prepare() == 0
    (Path(git(work.reviewer, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD).unlink()
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err


@pytest.mark.parametrize('content', [
    b'{not json', b'[]', b'{}', b'{"root": "/r", "base": "b"}', b'{"root": "/r", "base": "b", "tip": 1}',
    b'{"root": "/r", "base": "b", "tip": "t", "previous": 2}', b'{"root": "\xff"}',
], ids=['garbled', 'list', 'empty', 'no-tip', 'tip-not-text', 'previous-not-text', 'not-utf-8'])
def test_a_damaged_record_is_refused_and_the_worktree_kept(work, capsys, content):
    """Both verify and remove name the damaged record and stop cleanly, and the worktree stays for its owner."""
    assert work.prepare() == 0
    record_path = Path(git(work.reviewer, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD
    record_path.write_bytes(content)
    capsys.readouterr()
    for command in ('verify', 'remove'):
        assert work.run(command, str(work.reviewer)) == 2
        assert f'{record_path} is damaged; prepare a fresh reviewer worktree' in capsys.readouterr().err
    assert work.reviewer.exists()


def test_verify_refuses_a_path_that_is_no_worktree(work, tmp_path, capsys):
    """A directory outside every repository is no review target."""
    assert work.run('verify', str(tmp_path / 'nowhere')) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err


def test_start_and_finish_print_the_identity_and_mark_the_review(work, capsys):
    """The start marks the worktree before the reviewer starts, and finish marks it as reviewed after the report."""
    assert work.prepare() == 0
    expected = lines(work.reviewer.resolve(), work.base, work.tip)
    assert not {'started', 'reviewed'} & set(record(work.reviewer))
    capsys.readouterr()
    assert work.run('start', str(work.reviewer)) == 0
    assert capsys.readouterr().out == expected
    assert record(work.reviewer)['started'] is True
    assert 'reviewed' not in record(work.reviewer)
    assert finish(work) == 0
    assert capsys.readouterr().out == expected
    original = record(work.reviewer)
    assert original['reviewed'] is True
    assert work.run('verify', str(work.reviewer)) == 0
    assert work.run('verify', '--unfinished', str(work.reviewer)) == 1
    assert 'already holds a finished review' in capsys.readouterr().err
    assert work.run('start', str(work.reviewer)) == 1
    assert record(work.reviewer) == original


@pytest.mark.parametrize('given', ['base', 'tip'])
def test_finish_refuses_a_worktree_that_holds_another_candidate_than_the_reviewer_was_given(work, capsys, given):
    """A base or a tip other than the reviewer's means the verdict is about another candidate, so nothing is marked."""
    assert work.prepare() == 0
    assert work.run('start', str(work.reviewer)) == 0
    capsys.readouterr()
    other = git(work.repo, 'rev-parse', 'HEAD~1').strip()
    assert finish(work, **{given: other}) == 1
    assert f'the reviewer worktree holds the candidate from {work.base} to {work.tip}, not the one from' in (
        capsys.readouterr().err
    )
    assert 'reviewed' not in record(work.reviewer)


def test_finish_refuses_another_started_worktree_of_the_same_candidate(work, capsys):
    """The root that start printed names the worktree that the reviewer read, so a twin at another path is refused."""
    assert work.prepare() == 0
    first = work.reviewer
    assert work.run('start', str(first)) == 0
    work.reviewer = first.with_name('twin')
    assert work.prepare() == 0
    assert work.run('start', str(work.reviewer)) == 0
    capsys.readouterr()
    assert finish(work, root=str(first.resolve())) == 1
    assert f'the reviewer worktree is at {work.reviewer.resolve()}, not at {first.resolve()}' in capsys.readouterr().err
    assert 'reviewed' not in record(work.reviewer)


def test_finish_refuses_a_worktree_that_no_reviewer_started(work, capsys):
    """A worktree that was prepared at the same path after the dispatch is not the one the reviewer read."""
    assert work.prepare() == 0
    assert work.run('start', str(work.reviewer)) == 0
    git(work.repo, 'worktree', 'remove', str(work.reviewer))
    assert work.prepare() == 0
    capsys.readouterr()
    assert finish(work) == 1
    assert 'was never started, so no reviewer assessed it' in capsys.readouterr().err
    assert 'reviewed' not in record(work.reviewer)


class FollowUp:
    """A reviewed first assessment, and a fix commit after it, for a follow-up preparation.

    Attributes:
        work: The work branch.
        earlier: The reviewer worktree of the first assessment.
        earlier_tip: The tip that the first assessment reviewed.
    """

    def __init__(self, work):
        """Review the current tip, and commit two fixes after it."""
        self.work = work
        self.earlier = review(work)
        self.earlier_tip = work.tip
        work.reviewer = work.reviewer.with_name('follow-up')
        for name in ('fix-one.txt', 'fix-two.txt'):
            (work.repo / name).write_text('fix\n', encoding='utf-8')
            git(work.repo, 'add', name)
            git(work.repo, 'commit', '-q', '-m', name)


@pytest.fixture
def follow_up(work):
    """Provide the reviewed first assessment and the fixes after it."""
    return FollowUp(work)


def test_prepare_records_the_previous_tip_of_a_follow_up(follow_up, capsys):
    """The new record holds the tip of the previous assessment, which every printed identity names."""
    work = follow_up.work
    capsys.readouterr()
    assert work.prepare('--previous', str(follow_up.earlier)) == 0
    expected = lines(work.reviewer.resolve(), work.base, work.tip, follow_up.earlier_tip)
    reviewer = work.reviewer.resolve()
    assert capsys.readouterr().out == f'PASSED scripts/run-gates.sh\n{expected}REVIEWER WORKTREE {reviewer}\n'
    assert work.run('verify', str(work.reviewer)) == 0
    assert capsys.readouterr().out == expected
    delta = git(work.repo, 'diff', '--name-only', follow_up.earlier_tip, work.tip).split()
    assert delta == ['fix-one.txt', 'fix-two.txt']


def test_prepare_refuses_a_previous_tip_equal_to_the_tip(work, capsys):
    """A follow-up from the tip itself has an empty delta, which Git would show without an error."""
    earlier = review(work)
    work.reviewer = work.reviewer.with_name('follow-up')
    calls = len(work.gate_runs())
    assert work.prepare('--previous', str(earlier)) == 2
    assert f'the previous tip {work.tip} is not a strict ancestor of the tip' in capsys.readouterr().err
    assert len(work.gate_runs()) == calls
    assert not work.reviewer.exists()


def test_prepare_refuses_a_previous_tip_off_the_branch(work, capsys):
    """A reviewed tip on another branch is not where this candidate's reviewer stopped."""
    git(work.repo, 'switch', '-q', '-c', 'other', 'main')
    git(work.repo, 'commit', '-q', '--allow-empty', '-m', 'other')
    other = review(work)
    git(work.repo, 'switch', '-q', 'work')
    work.reviewer = work.reviewer.with_name('follow-up')
    assert work.prepare('--previous', str(other)) == 2
    assert 'is not a strict ancestor of the tip' in capsys.readouterr().err
    assert not work.reviewer.exists()


@pytest.mark.parametrize('marks', [(), ('start',)], ids=['prepared', 'started'])
def test_prepare_refuses_a_previous_worktree_that_no_reviewer_assessed(follow_up, capsys, marks):
    """An intermediate tip that no review finished would narrow the delta to changes after it."""
    work = follow_up.work
    intermediate = work.reviewer.with_name('intermediate')
    work.reviewer = intermediate
    assert work.prepare() == 0
    for mark in marks:
        assert work.run(mark, str(intermediate)) == 0
    (work.repo / 'fix-three.txt').write_text('fix\n', encoding='utf-8')
    git(work.repo, 'add', 'fix-three.txt')
    git(work.repo, 'commit', '-q', '-m', 'three')
    work.reviewer = intermediate.with_name('follow-up')
    capsys.readouterr()
    assert work.prepare('--previous', str(intermediate)) == 2
    assert f'no reviewer assessed the reviewer worktree at {intermediate.resolve()}' in capsys.readouterr().err
    assert not work.reviewer.exists()


def test_prepare_refuses_a_follow_up_whose_base_lies_below_the_previous_base(work, capsys):
    """Commits below the first review's base are in neither the earlier range nor the delta, so they stay out."""
    lower = work.tip
    git(work.repo, 'switch', '-q', '-c', 'upper')
    git(work.repo, 'commit', '-q', '--allow-empty', '-m', 'upper')
    earlier = review(work, '--base', lower)
    git(work.repo, 'commit', '-q', '--allow-empty', '-m', 'fix')
    work.reviewer = work.reviewer.with_name('follow-up')
    capsys.readouterr()
    assert work.prepare('--previous', str(earlier)) == 2
    assert f'the base changed from {lower} to {work.base}' in capsys.readouterr().err
    assert not work.reviewer.exists()
    # The same base permits a delta assessment.
    assert work.prepare('--base', lower, '--previous', str(earlier)) == 0


def test_prepare_refuses_a_previous_worktree_that_changed(follow_up, capsys):
    """The previous tip comes only from a worktree that is still a clean checkout of it."""
    (follow_up.earlier / 'notes.txt').write_text('edited\n', encoding='utf-8')
    assert follow_up.work.prepare('--previous', str(follow_up.earlier)) == 1
    assert 'the reviewer worktree changed after the preparation' in capsys.readouterr().err
    assert not follow_up.work.reviewer.exists()


def test_remove_removes_a_reviewer_worktree(work):
    """The reviewer worktree goes once the review is over."""
    assert work.prepare() == 0
    assert work.run('remove', str(work.reviewer)) == 0
    assert not work.reviewer.exists()
    assert work.worktrees() == [str(work.repo)]


@pytest.mark.parametrize(('change', 'message'), [
    ('untracked', 'the reviewer worktree changed after the preparation'),
    ('staged', 'the reviewer worktree changed after the preparation'),
    ('hidden-mode', 'the reviewer worktree changed after the preparation'),
    ('ignored', "holds the ignored files ['cache/settings.txt'], which git would delete"),
])
def test_remove_keeps_a_reviewer_worktree_that_holds_work(work, capsys, change, message):
    """A new or ignored file, a staged change or a mode change that git hides could be someone's work."""
    assert work.prepare() == 0
    if change == 'untracked':
        (work.reviewer / 'notes-of-mine.txt').write_text('mine\n', encoding='utf-8')
    elif change == 'ignored':
        (work.reviewer / 'cache').mkdir()
        (work.reviewer / 'cache/settings.txt').write_text('only copy\n', encoding='utf-8')
    elif change == 'hidden-mode':
        git(work.repo, 'config', 'core.filemode', 'false')
        (work.reviewer / 'notes.txt').chmod(0o755)
    elif change == 'staged':
        (work.reviewer / 'notes.txt').write_text('staged\n', encoding='utf-8')
        git(work.reviewer, 'add', 'notes.txt')
        (work.reviewer / 'notes.txt').write_text('two\n', encoding='utf-8')
    capsys.readouterr()
    assert work.run('remove', str(work.reviewer)) == 1
    assert message in capsys.readouterr().err
    assert work.reviewer.exists()


def test_remove_refuses_a_worktree_that_prepare_did_not_make(work, capsys):
    """The source checkout itself is never removed."""
    assert work.run('remove', str(work.repo)) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err
    assert (work.repo / CALC).exists()


class Group:
    """A reviewed tip on the work branch that closes two tasks with the verdict pending, as WORKFLOW.md requires.

    Attributes:
        work: The work branch.
        reviewed: The reviewed tip.
        reviewer: The reviewer worktree of the final review, which ``review`` prepares.
    """

    RECORDS = ('tasks/closed/T1.md', 'tasks/closed/T2.md')

    def __init__(self, work):
        """Commit both records and TODO with the verdict pending."""
        self.work = work
        (work.repo / 'tasks/closed').mkdir(parents=True)
        for name in self.RECORDS:
            (work.repo / name).write_text(
                f'# {Path(name).stem}: Record\n\n- Criterion: the gate fails.\n\n## Review\n\nPending.\n',
            )
        (work.repo / 'tasks/TODO.md').write_text('# TODO\n', encoding='utf-8')
        # Land runs the evidence commit's own check_docs.py, so the group holds this repository's copy.
        (work.repo / '.agents/tools').mkdir(parents=True)
        for tool in ('check_docs.py', 'common.py'):
            shutil.copy2(CHECK_DOCS.parent / tool, work.repo / '.agents/tools' / tool)
        git(work.repo, 'add', 'tasks', '.agents')
        git(work.repo, 'commit', '-q', '-m', 'close')
        self.reviewed = self.reviewer = None

    def review(self, *arguments):
        """Prepare, start and finish a review of the current tip, which becomes the reviewed tip."""
        self.reviewed = self.work.tip
        self.reviewer = review(self.work, *arguments)

    def evidence(self, *names):
        """Append a verdict to each named record and commit it on the reviewed tip; return the commit."""
        for name in names:
            with (self.work.repo / name).open('a', encoding='utf-8') as file:
                file.write('\nNo blocking findings.\n')
        git(self.work.repo, 'commit', '-q', '-am', 'evidence')
        return self.work.tip

    def land(self, commit, *records, branch='main'):
        """Run land on the reviewer worktree of the final review and return its status."""
        names = [argument for name in records for argument in ('--record', name)]
        return self.work.run('land', str(self.reviewer), commit, *names, f'--branch={branch}')

    def main(self):
        """Return the commit of main."""
        return git(self.work.repo, 'rev-parse', 'main').strip()


@pytest.fixture
def group(work):
    """Provide the reviewed tip of a two-task group."""
    reviewed = Group(work)
    reviewed.review()
    return reviewed


def test_land_fast_forwards_main_to_the_evidence_commit_on_the_reviewed_tip(group, capsys):
    """Both records gain their evidence, and main then ends at exactly the checked commit, above the reviewed tip."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 0
    assert capsys.readouterr().out == f'LANDED main {commit}\n'
    assert group.main() == commit
    assert git(group.work.repo, 'rev-parse', 'main~1').strip() == group.reviewed


def test_land_of_the_same_evidence_commit_is_idempotent(group):
    """A retry after a successful landing leaves the destination at the verified evidence commit."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 0
    assert group.land(commit, *Group.RECORDS) == 0
    assert group.main() == commit


def test_integration_that_discards_a_destination_file_needs_a_full_review(group):
    """An empty delta can conceal a deletion from the destination, so recheck the full range before landing."""
    work = group.work
    previous = group.reviewer
    git(work.repo, 'switch', '-q', 'main')
    (work.repo / 'destination.txt').write_text('keep this change\n')
    git(work.repo, 'add', 'destination.txt')
    git(work.repo, 'commit', '-qm', 'advance destination')
    destination = group.main()
    git(work.repo, 'switch', '-q', 'work')
    git(work.repo, 'merge', '-q', '-s', 'ours', '--no-edit', 'main')
    assert git(work.repo, 'diff', '--name-only', group.reviewed, 'HEAD') == ''
    assert 'destination.txt' in git(work.repo, 'diff', '--name-only', destination, 'HEAD').splitlines()

    work.reviewer = previous.with_name('follow-up')
    assert work.prepare('--previous', str(previous)) == 2
    assert not work.reviewer.exists()
    group.review('--base', work.base, '--previous', str(previous))
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 1
    assert group.main() == destination

    # Reassess the integration commit itself, then land the evidence already appended to it.
    git(work.repo, 'switch', '--detach', group.reviewed)
    work.reviewer = previous.with_name('full-review')
    group.review()
    assert record(group.reviewer)['base'] == destination
    assert record(group.reviewer)['previous'] is None
    assert group.land(commit, *Group.RECORDS) == 0
    assert group.main() == commit


def test_land_refuses_an_upper_task_until_main_contains_its_base(work, capsys):
    """A task prepared against a lower branch would bring the lower, unreviewed commits along."""
    lower = work.tip
    git(work.repo, 'switch', '-q', '-c', 'upper')
    upper = Group(work)
    upper.review('--base', lower)
    commit = upper.evidence(*Group.RECORDS)
    assert upper.land(commit, *Group.RECORDS) == 1
    err = capsys.readouterr().err
    assert f'main is at {work.base}, not the reviewed base {lower}' in err
    assert 'land the prerequisite change below it first' in err
    assert 'integrate the destination' not in err
    assert upper.main() == work.base
    # Once the lower change is on main, the upper one lands by a fast-forward.
    git(work.repo, 'branch', '--force', 'main', lower)
    assert upper.land(commit, *Group.RECORDS) == 0
    assert upper.main() == commit


def rewrite_tip(group):
    """Rewrite the reviewed tip into another commit with the same tree."""
    git(group.work.repo, 'commit', '-q', '--amend', '-m', 'rewritten')


def test_land_refuses_evidence_on_a_rewritten_tip_with_the_reviewed_tree(group, capsys):
    """Only the reviewed commit itself may be the parent, even when a rewrite left the tree the same."""
    rewrite_tip(group)
    rewritten = group.work.tip
    assert git(group.work.repo, 'rev-parse', f'{rewritten}^{{tree}}') == git(
        group.work.repo, 'rev-parse', f'{group.reviewed}^{{tree}}',
    )
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 1
    assert f"has the parents ['{rewritten}']; the evidence commit needs the reviewed tip" in capsys.readouterr().err
    assert group.main() == group.work.base


def test_land_refuses_a_merge_evidence_commit(group, capsys):
    """A merge with the reviewed tree and evidence could bring, or revert, a commit that no review assessed."""
    repo = group.work.repo
    git(repo, 'switch', '-q', 'main')
    (repo / 'independent.txt').write_text('elsewhere\n', encoding='utf-8')
    git(repo, 'add', 'independent.txt')
    git(repo, 'commit', '-q', '-m', 'independent')
    moved = group.main()
    git(repo, 'switch', '-q', 'work')
    evidence = group.evidence(*Group.RECORDS)
    tree = git(repo, 'rev-parse', f'{evidence}^{{tree}}').strip()
    merge = git(repo, 'commit-tree', tree, '-p', group.reviewed, '-p', moved, '-m', 'merge').strip()
    assert group.land(merge, *Group.RECORDS) == 1
    assert f"has the parents ['{group.reviewed}', '{moved}']" in capsys.readouterr().err
    assert group.main() == moved


@pytest.mark.parametrize('marks', [(), ('start',)], ids=['prepared', 'started'])
def test_land_refuses_a_worktree_that_no_reviewer_assessed(work, capsys, marks):
    """A tip that was prepared but never reviewed cannot land, whatever evidence the commit holds."""
    group = Group(work)
    assert work.prepare() == 0
    for mark in marks:
        assert work.run(mark, str(work.reviewer)) == 0
    group.reviewed, group.reviewer = work.tip, work.reviewer
    commit = group.evidence(*Group.RECORDS)
    capsys.readouterr()
    assert group.land(commit, *Group.RECORDS) == 2
    assert 'no reviewer assessed the reviewer worktree' in capsys.readouterr().err
    assert group.main() == work.base


def test_land_never_changes_a_checkout_of_the_branch(work, capsys):
    """Landing refuses a branch that a worktree has checked out, so an ignored file there, maybe one copy, stays."""
    group = Group(work)
    (work.repo / 'local.env').write_text('reviewed default\n', encoding='utf-8')
    git(work.repo, 'add', 'local.env')
    git(work.repo, 'commit', '-q', '-m', 'track the default')
    group.review()
    commit = group.evidence(*Group.RECORDS)
    holder = work.repo.parent / 'main-checkout'
    git(work.repo, 'worktree', 'add', '-q', str(holder), 'main')
    (holder / '.gitignore').write_text('local.env\n', encoding='utf-8')
    (holder / 'local.env').write_text('only copy\n', encoding='utf-8')
    assert group.land(commit, *Group.RECORDS) == 1
    err = capsys.readouterr().err
    assert f'main is checked out in {holder}; switch that checkout to another branch' in err
    assert group.main() == work.base
    assert (holder / 'local.env').read_text(encoding='utf-8') == 'only copy\n'


def change_criterion(group):
    """Rewrite an acceptance criterion and append evidence after it."""
    path = group.work.repo / Group.RECORDS[0]
    path.write_text(path.read_text(encoding='utf-8').replace('the gate fails', 'the gate passes'), encoding='utf-8')


def remove_record(group):
    """Remove a named record."""
    git(group.work.repo, 'rm', '-q', Group.RECORDS[0])


def change_mode(group):
    """Make a named record executable."""
    (group.work.repo / Group.RECORDS[0]).chmod(0o755)


def edit_todo(group):
    """Edit TODO after the review."""
    (group.work.repo / 'tasks/TODO.md').write_text('# TODO\n\n- Later.\n', encoding='utf-8')


def edit_source(group):
    """Change a reviewed source file after the review."""
    (group.work.repo / CALC).write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')


@pytest.mark.parametrize(('change', 'message'), [
    (change_criterion, 'tasks/closed/T1.md does not keep its reviewed bytes'),
    (remove_record, 'tasks/closed/T1.md is not the same regular file'),
    (change_mode, 'tasks/closed/T1.md is not the same regular file'),
    (edit_todo, 'tasks/TODO.md differs from the reviewed tip'),
    (edit_source, f'{CALC} differs from the reviewed tip'),
], ids=['rewritten-criterion', 'removed-record', 'mode-change', 'todo-edit', 'source-edit'])
def test_land_refuses_a_commit_that_changes_more_than_the_evidence(group, capsys, change, message):
    """Only an append to a named record may differ from the reviewed tip; main does not move otherwise."""
    change(group)
    git(group.work.repo, 'add', '-A', 'tasks', CALC)
    commit = group.evidence(Group.RECORDS[1])
    assert group.land(commit, *Group.RECORDS) == 1
    assert message in capsys.readouterr().err
    assert group.main() == group.work.base


def test_land_refuses_a_record_without_a_verdict(group, capsys):
    """Each named record must gain its verdict and evidence."""
    commit = group.evidence(Group.RECORDS[0])
    assert group.land(commit, *Group.RECORDS) == 1
    assert 'tasks/closed/T2.md gains no verdict or evidence' in capsys.readouterr().err
    assert group.main() == group.work.base


@pytest.mark.parametrize(
    'example', ['', '\n```markdown\n> ```\n> example\n> ```\n```\n'], ids=['plain', 'after-example'],
)
def test_land_refuses_evidence_that_fails_check_docs_and_leaves_no_worktree(group, capsys, example):
    """The gates never saw the appended text, so land checks it before main moves, also after a code example."""
    with (group.work.repo / Group.RECORDS[0]).open('a', encoding='utf-8') as file:
        file.write(example + '\n' + ' '.join(['word'] * 36) + '.\n')
    commit = group.evidence(*Group.RECORDS)
    before = group.work.worktrees()
    assert group.land(commit, *Group.RECORDS) == 1
    err = capsys.readouterr().err
    assert f'.agents/tools/check_docs.py fails on {commit}; fix the record and amend the evidence commit' in err
    assert 'tasks/closed/T1.md:' in err and '36 words in one sentence' in err
    assert group.main() == group.work.base
    assert group.work.worktrees() == before


def test_land_refuses_evidence_without_check_docs(group, capsys, monkeypatch):
    """A commit without the checker cannot show that its evidence passes."""
    monkeypatch.setattr(worktree_gates, 'CHECK_DOCS', '.agents/tools/missing.py')
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 1
    assert f'{commit} has no .agents/tools/missing.py, which checks the appended evidence' in capsys.readouterr().err
    assert group.main() == group.work.base


def test_land_refuses_a_branch_that_moved_and_keeps_both_tips(group, capsys):
    """An independent edit on main after the check stops the landing, even though Git could merge it cleanly."""
    commit = group.evidence(*Group.RECORDS)
    git(group.work.repo, 'switch', '-q', 'main')
    (group.work.repo / 'independent.txt').write_text('elsewhere\n', encoding='utf-8')
    git(group.work.repo, 'add', 'independent.txt')
    git(group.work.repo, 'commit', '-q', '-m', 'independent')
    moved = git(group.work.repo, 'rev-parse', 'HEAD').strip()
    git(group.work.repo, 'switch', '-q', 'work')
    assert group.land(commit, *Group.RECORDS) == 1
    assert f'main moved to {moved}, which {commit} does not contain' in capsys.readouterr().err
    assert group.main() == moved
    assert git(group.work.repo, 'rev-parse', 'work').strip() == commit


@pytest.mark.parametrize('record_name', ['notes.txt', 'tasks/TODO.md', 'tasks/closed/deeper/T1.md'])
def test_land_exempts_only_completion_records(group, capsys, record_name):
    """Only a completion record may gain an append, so naming a source file cannot land an unreviewed change."""
    (group.work.repo / record_name).parent.mkdir(parents=True, exist_ok=True)
    with (group.work.repo / record_name).open('a', encoding='utf-8') as file:
        file.write('unreviewed\n')
    git(group.work.repo, 'add', '-f', record_name)
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS, record_name) == 2
    assert 'are no completion records; a record is tasks/closed/<ID>.md' in capsys.readouterr().err
    assert group.main() == group.work.base


def test_land_needs_a_record(group, capsys):
    """Without a record, nothing shows that the verdict was appended, so the landing refuses."""
    with pytest.raises(ValueError, match='name the completion record'):
        worktree_gates.land(group.work.repo, group.reviewer, group.reviewed, [], 'main')
    with pytest.raises(SystemExit):
        group.work.run('land', str(group.reviewer), group.reviewed)
    assert 'the following arguments are required: --record' in capsys.readouterr().err
    assert group.main() == group.work.base


def test_the_tool_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['worktree_gates', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REFERENCES / 'worktree_gates.py'), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out


def test_land_with_remove_lands_and_removes_the_reviewer_worktree(group, capsys):
    """--remove fast-forwards main and removes the final reviewer worktree in one step."""
    commit = group.evidence(*Group.RECORDS)
    args = ['land', str(group.reviewer), commit, '--remove']
    for name in Group.RECORDS:
        args += ['--record', name]
    assert group.work.run(*args) == 0
    assert f'LANDED main {commit}' in capsys.readouterr().out
    assert group.main() == commit
    assert not group.reviewer.exists()


def test_land_with_remove_refuses_an_ignored_file_before_moving_main(group, capsys):
    """An ignored file in the reviewer worktree stops land --remove before main moves."""
    commit = group.evidence(*Group.RECORDS)
    ignored = group.reviewer / 'cache' / 'settings.txt'
    ignored.parent.mkdir(parents=True, exist_ok=True)
    ignored.write_text('keep\n', encoding='utf-8')
    args = ['land', str(group.reviewer), commit, '--remove']
    for name in Group.RECORDS:
        args += ['--record', name]
    assert group.work.run(*args) == 1
    assert "holds the ignored files ['cache/settings.txt']" in capsys.readouterr().err
    assert group.main() == group.work.base
    assert ignored.read_text(encoding='utf-8') == 'keep\n'


def test_land_with_remove_keeps_worktree_when_landing_is_refused(group, capsys):
    """A refused evidence commit neither moves main nor removes the reviewer worktree."""
    commit = group.evidence(Group.RECORDS[0])
    args = ['land', str(group.reviewer), commit, '--remove']
    for name in Group.RECORDS:
        args += ['--record', name]
    assert group.work.run(*args) == 1
    assert 'gains no verdict or evidence' in capsys.readouterr().err
    assert group.main() == group.work.base
    assert group.reviewer.exists()


def test_land_with_remove_removes_worktree_on_idempotent_retry(group, capsys):
    """Retrying land --remove after an earlier land without --remove cleans up the worktree."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 0
    assert group.main() == commit
    assert group.reviewer.exists()
    args = ['land', str(group.reviewer), commit, '--remove']
    for name in Group.RECORDS:
        args += ['--record', name]
    assert group.work.run(*args) == 0
    assert f'LANDED main {commit}' in capsys.readouterr().out
    assert not group.reviewer.exists()

"""Exercise worktree_gates.py with owned Git repositories and a stub of each project's run-gates.sh."""

import json
import runpy
import shlex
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
    """A repository whose main branch holds a stub run-gates.sh, and whose work branch holds two candidate commits.

    Attributes:
        repo: The source checkout, on the work branch.
        calls: The file to which each run of the stub appends its working directory and PYTHONPATH.
        base: The commit on main from which the work branch starts.
        reviewer: The path at which a test prepares the reviewer worktree.
    """

    def __init__(self, repo, tmp_path, gates):
        """Commit the stub and the two candidate commits."""
        self.repo, self.calls, self.reviewer = repo, tmp_path / 'calls', tmp_path / 'reviewer'
        script = repo / 'run-gates.sh'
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
        git(repo, 'add', 'run-gates.sh', '.gitignore')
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
    assert 'PASSED ./run-gates.sh' in out
    [(directory, pythonpath)] = work.gate_runs()
    assert pythonpath == directory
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
    """A declared path and the paths below it may differ; the preparation names each one, and the rest stays guarded."""
    config = {'package': 'sample_app', 'worktree_gates': {'local_only': ['.devcontainer', 'local.txt']}}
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


def test_prepare_needs_no_configuration(work):
    """A project without agent-workflow.json declares no local path."""
    git(work.repo, 'rm', '-q', 'agent-workflow.json')
    git(work.repo, 'commit', '-q', '-m', 'no config')
    assert work.prepare() == 0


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
    'rm notes.txt',
    'touch new.txt',
    'git -c core.hooksPath=/dev/null checkout -q --detach HEAD~1',
    # A new commit with the same tree moves HEAD and changes no file.
    'git -c core.hooksPath=/dev/null -c user.name=gate -c user.email=gate@example.com commit -q --allow-empty -m gate',
], ids=['rewritten', 'mode', 'deleted', 'new-file', 'moved-head', 'new-commit'])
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
    assert 'FAILED ./run-gates.sh' in capsys.readouterr().out
    assert work.worktrees() == [str(work.repo)]
    assert not work.reviewer.exists()


def test_neither_worktree_runs_a_hook_of_the_repository(work):
    """A post-checkout hook in the repository never runs, in the gate worktree or the reviewer worktree."""
    hook = work.repo / '.git/hooks/post-checkout'
    marker = work.repo.parent / 'hook-ran'
    hook.write_text(f'#!/bin/bash\ntouch {shlex.quote(str(marker))}\n', encoding='utf-8')
    hook.chmod(0o755)
    assert work.prepare() == 0
    assert not marker.exists()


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


def test_verify_prints_the_range_of_an_untouched_reviewer_worktree(work, capsys):
    """Both reviewer paths read the base and the tip from the record of the reviewer worktree."""
    assert work.prepare() == 0
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 0
    assert capsys.readouterr().out == f'BASE {work.base}\nTIP {work.tip}\n'


@pytest.mark.parametrize('change', ['edited', 'mode', 'deleted', 'directory', 'untracked', 'moved-head', 'commit'])
def test_verify_refuses_a_reviewer_worktree_that_changed(work, capsys, change):
    """A change to the reviewed commit or its bytes in the reviewer worktree stops the reviewer from starting."""
    assert work.prepare() == 0
    reviewer = work.reviewer
    if change == 'edited':
        (reviewer / 'notes.txt').write_text('edited\n', encoding='utf-8')
    elif change == 'mode':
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
    assert work.run('verify', str(reviewer)) == 1
    assert 'worktree_gates: the reviewer worktree' in capsys.readouterr().err


def test_verify_refuses_a_worktree_without_a_record(work, capsys):
    """Only a worktree that prepare made is a review target."""
    assert work.prepare() == 0
    (Path(git(work.reviewer, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD).unlink()
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err


def test_verify_refuses_a_path_that_is_no_worktree(work, tmp_path, capsys):
    """A directory outside every repository is no review target."""
    assert work.run('verify', str(tmp_path / 'nowhere')) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err


def test_remove_removes_a_reviewer_worktree(work):
    """The reviewer worktree goes once the review is over."""
    assert work.prepare() == 0
    assert work.run('remove', str(work.reviewer)) == 0
    assert not work.reviewer.exists()
    assert work.worktrees() == [str(work.repo)]


@pytest.mark.parametrize(('change', 'message'), [
    ('untracked', 'the reviewer worktree changed after the preparation'),
    ('staged', 'the reviewer worktree changed after the preparation'),
    ('ignored', "holds the ignored files ['cache/settings.txt'], which git would delete"),
])
def test_remove_keeps_a_reviewer_worktree_that_holds_work(work, capsys, change, message):
    """A new or ignored file, or a staged change, could be someone's work."""
    assert work.prepare() == 0
    if change == 'untracked':
        (work.reviewer / 'notes-of-mine.txt').write_text('mine\n', encoding='utf-8')
    elif change == 'ignored':
        (work.reviewer / 'cache').mkdir()
        (work.reviewer / 'cache/settings.txt').write_text('only copy\n', encoding='utf-8')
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
    """

    RECORDS = ('tasks/closed/T1.md', 'tasks/closed/T2.md')

    def __init__(self, work):
        """Commit both records and TODO with the verdict pending."""
        self.work = work
        (work.repo / 'tasks/closed').mkdir(parents=True)
        for name in self.RECORDS:
            (work.repo / name).write_text('# Record\n\n- Criterion: the gate fails.\n\n## Review\n\nPending.\n')
        (work.repo / 'tasks/TODO.md').write_text('# TODO\n', encoding='utf-8')
        git(work.repo, 'add', 'tasks')
        git(work.repo, 'commit', '-q', '-m', 'close')
        self.reviewed = work.tip

    def evidence(self, *names):
        """Append a verdict to each named record and commit it; return the commit."""
        for name in names:
            with (self.work.repo / name).open('a', encoding='utf-8') as record:
                record.write('\nNo blocking findings.\n')
        git(self.work.repo, 'commit', '-q', '-am', 'evidence')
        return self.work.tip

    def land(self, commit, *records, branch='main'):
        """Run land and return its status."""
        names = [argument for name in records for argument in ('--record', name)]
        return self.work.run('land', self.reviewed, commit, *names, f'--branch={branch}')


@pytest.fixture
def group(work):
    """Provide the reviewed tip of a two-task group."""
    return Group(work)


def test_land_fast_forwards_main_to_the_checked_commit(group, capsys):
    """Both records gain their evidence, and main then ends at exactly the checked commit."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS) == 0
    assert capsys.readouterr().out == f'LANDED main {commit}\n'
    assert git(group.work.repo, 'rev-parse', 'main').strip() == commit


def test_land_never_changes_a_checkout_of_the_branch(group, capsys):
    """Git refuses a branch that a worktree has checked out, so an ignored file there, maybe the only copy, stays."""
    (group.work.repo / 'local.env').write_text('reviewed default\n', encoding='utf-8')
    git(group.work.repo, 'add', 'local.env')
    git(group.work.repo, 'commit', '-q', '-m', 'track the default')
    group.reviewed = group.work.tip
    commit = group.evidence(*Group.RECORDS)
    holder = group.work.repo.parent / 'main-checkout'
    git(group.work.repo, 'worktree', 'add', '-q', str(holder), 'main')
    (holder / '.gitignore').write_text('local.env\n', encoding='utf-8')
    (holder / 'local.env').write_text('only copy\n', encoding='utf-8')
    assert group.land(commit, *Group.RECORDS) == 2
    err = capsys.readouterr().err
    assert f"cannot force update the branch 'main' used by worktree at '{holder}'" in err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base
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


@pytest.mark.parametrize(('change', 'message'), [
    (change_criterion, 'tasks/closed/T1.md does not keep its reviewed bytes'),
    (remove_record, 'tasks/closed/T1.md is not the same regular file'),
    (change_mode, 'tasks/closed/T1.md is not the same regular file'),
    (edit_todo, 'tasks/TODO.md differs from the reviewed tip'),
], ids=['rewritten-criterion', 'removed-record', 'mode-change', 'todo-edit'])
def test_land_refuses_a_commit_that_changes_more_than_the_evidence(group, capsys, change, message):
    """Only an append to a named record may differ from the reviewed tip; main does not move otherwise."""
    change(group)
    git(group.work.repo, 'add', '-A', 'tasks')
    commit = group.evidence(Group.RECORDS[1])
    assert group.land(commit, *Group.RECORDS) == 1
    assert message in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_land_refuses_a_record_without_a_verdict(group, capsys):
    """Each named record must gain its verdict and evidence."""
    commit = group.evidence(Group.RECORDS[0])
    assert group.land(commit, *Group.RECORDS) == 1
    assert 'tasks/closed/T2.md gains no verdict or evidence' in capsys.readouterr().err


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
    assert git(group.work.repo, 'rev-parse', 'main').strip() == moved
    assert git(group.work.repo, 'rev-parse', 'work').strip() == commit


@pytest.mark.parametrize('record', ['notes.txt', 'tasks/TODO.md', 'tasks/closed/deeper/T1.md'])
def test_land_exempts_only_completion_records(group, capsys, record):
    """Only a completion record may gain an append, so naming a source file cannot land an unreviewed change."""
    (group.work.repo / record).parent.mkdir(parents=True, exist_ok=True)
    with (group.work.repo / record).open('a', encoding='utf-8') as file:
        file.write('unreviewed\n')
    git(group.work.repo, 'add', '-f', record)
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS, record) == 2
    assert 'are no completion records; a record is tasks/closed/<ID>.md' in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_land_needs_a_record(group, capsys):
    """Without a record, nothing shows that the verdict was appended, so the landing refuses."""
    with pytest.raises(ValueError, match='name the completion record'):
        worktree_gates.land(group.work.repo, group.reviewed, group.reviewed, [], 'main')
    with pytest.raises(SystemExit):
        group.work.run('land', group.reviewed, group.reviewed)
    assert 'the following arguments are required: --record' in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_the_tool_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['worktree_gates', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REFERENCES / 'worktree_gates.py'), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out

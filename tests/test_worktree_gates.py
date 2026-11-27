"""Exercise worktree_gates.py with owned Git repositories and a stub of each project's run-gates.sh."""

import json
import os
import runpy
import shlex
import subprocess
import sys
import threading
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
    config = {'package': 'sample_app', 'worktree_gates': {'local_only': ['./.devcontainer', 'local.txt']}}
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


@pytest.mark.parametrize(('content', 'message'), [
    ('{', 'agent-workflow.json: '),
    ('[]', 'the file or worktree_gates is not an object'),
    ('{"worktree_gates": []}', 'the file or worktree_gates is not an object'),
    ('{"worktree_gates": {"local": []}}', 'unknown key worktree_gates.local'),
    ('{"worktree_gates": {"local_only": "a"}}', 'worktree_gates.local_only must be a list of paths'),
    ('{"worktree_gates": {"local_only": [1]}}', 'worktree_gates.local_only must be a list of paths'),
    ('{"worktree_gates": {"local_only": ["../a"]}}', 'is not a relative path inside the repository'),
], ids=['invalid', 'not-an-object', 'table-not-an-object', 'unknown-key', 'not-a-list', 'not-text', 'climbing'])
def test_prepare_refuses_an_unusable_configuration(work, capsys, content, message):
    """The local paths come from the configuration, so a configuration that cannot name them stops the preparation."""
    (work.repo / 'agent-workflow.json').write_text(content, encoding='utf-8')
    git(work.repo, 'commit', '-q', '-am', 'config')
    assert work.prepare() == 2
    assert message in capsys.readouterr().err
    assert work.gate_runs() == []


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


@pytest.mark.parametrize('target', ['../outside/calc.py', '/etc/hostname', 'hop'])
def test_a_symlink_that_leaves_the_tree_stops_the_preparation_before_any_gate(work, capsys, target):
    """A link out of the tree, absolute or relative, and a chain through a link outside it, stop the gates."""
    if target == 'hop':
        # The gate worktree is the directory gates in its own temporary directory. This link leaves it and comes
        # back in by that name, so it reads the right file there, but a check of only its end would accept it.
        target = '../gates/notes.txt'
    (work.repo / 'link').symlink_to(target)
    git(work.repo, 'add', 'link')
    git(work.repo, 'commit', '-q', '-m', 'link')
    assert work.prepare() == 2
    assert "['link'] are symlinks whose resolution leaves the worktree" in capsys.readouterr().err
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]


@pytest.mark.parametrize('target', [CALC, 'sample_app/../notes.txt', 'tests/../sample_app'])
def test_a_symlink_that_stays_inside_the_tree_is_accepted(work, target):
    """A relative link whose every step stays inside the tree is ordinary content."""
    (work.repo / 'link').symlink_to(target)
    git(work.repo, 'add', 'link')
    git(work.repo, 'commit', '-q', '-m', 'link')
    assert work.prepare() == 0


def test_a_chain_of_more_than_forty_links_is_refused(tmp_path):
    """The walk stops where the kernel would, so a loop of links cannot run forever."""
    (tmp_path / 'a').symlink_to('b')
    (tmp_path / 'b').symlink_to('a')
    assert not worktree_gates._stays_inside(tmp_path, 'a')
    assert not worktree_gates._stays_inside(tmp_path, '..')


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
    assert 'in the gate worktree' in capsys.readouterr().err
    assert work.worktrees() == [str(work.repo)]


def test_a_failing_gate_fails_the_preparation_and_leaves_no_worktree(work_factory, capsys):
    """The gate worktree goes on every path, and no reviewer worktree is made."""
    work = work_factory('exit 3')
    assert work.prepare() == 1
    assert 'FAILED ./run-gates.sh' in capsys.readouterr().out
    assert work.worktrees() == [str(work.repo)]
    assert not work.reviewer.exists()


def test_a_project_without_run_gates_fails_the_preparation(work, capsys):
    """A script that cannot start fails like a failing gate."""
    git(work.repo, 'rm', '-q', 'run-gates.sh')
    git(work.repo, 'commit', '-q', '-m', 'no gates')
    assert work.prepare() == 1
    assert 'FAILED ./run-gates.sh: No such file or directory' in capsys.readouterr().out


def test_neither_worktree_runs_a_hook_of_the_repository(work):
    """A post-checkout hook in the repository never runs, in the gate worktree or the reviewer worktree."""
    hook = work.repo / '.git/hooks/post-checkout'
    marker = work.repo.parent / 'hook-ran'
    hook.write_text(f'#!/bin/bash\ntouch {shlex.quote(str(marker))}\n', encoding='utf-8')
    hook.chmod(0o755)
    assert work.prepare() == 0
    assert not marker.exists()


def test_a_reviewer_worktree_that_differs_from_the_gated_one_is_refused(work, capsys):
    """A smudge filter that writes other bytes in each checkout makes the two worktrees differ at one commit."""
    counter = work.repo.parent / 'counter'
    git(work.repo, 'config', 'filter.stamp.smudge', f'cat; echo $$ >> {shlex.quote(str(counter))}; cat {counter}')
    git(work.repo, 'config', 'filter.stamp.clean', 'cat')
    (work.repo / '.gitattributes').write_text('notes.txt filter=stamp\n', encoding='utf-8')
    git(work.repo, 'add', '.gitattributes')
    git(work.repo, 'commit', '-q', '-m', 'filter')
    assert work.prepare() == 1
    assert 'the reviewer worktree differs from the gated worktree' in capsys.readouterr().err
    assert work.worktrees() == [str(work.repo)]


def test_a_reviewer_worktree_whose_record_cannot_be_written_is_removed(work, monkeypatch, capsys):
    """A preparation that fails after git made the reviewer worktree leaves nothing registered."""
    real = Path.write_text

    def full_disk(path, *args, **kwargs):
        """Fail only the record's write."""
        if path.name == worktree_gates.RECORD:
            raise OSError(28, 'No space left on device')
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', full_disk)
    assert work.prepare() == 2
    assert 'No space left on device' in capsys.readouterr().err
    assert work.worktrees() == [str(work.repo)]


def test_a_worktree_that_git_cannot_fill_is_removed(work, monkeypatch, capsys):
    """A failed read-tree after git registered the worktree leaves nothing registered."""
    real = worktree_gates._git

    def failing(root, *arguments):
        """Fail only the read-tree that fills a new worktree."""
        if 'read-tree' in arguments:
            raise subprocess.CalledProcessError(128, ['git', 'read-tree'])
        return real(root, *arguments)

    monkeypatch.setattr(worktree_gates, '_git', failing)
    assert work.prepare() == 2
    assert 'read-tree' in capsys.readouterr().err
    assert work.worktrees() == [str(work.repo)]


@pytest.mark.parametrize(('arguments', 'message'), [
    (['--base', 'HEAD'], 'is empty; commit the candidate on a work branch'),
    (['--base', 'nothing'], 'nothing names no commit'),
    (['--base=--all'], "'--all' is not a revision"),
], ids=['empty', 'unknown', 'option'])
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


def test_prepare_takes_the_branch_main_not_a_tag_of_that_name(work, capsys):
    """A tag called main on the first candidate commit would narrow the range; the base is the branch's merge base."""
    git(work.repo, 'tag', 'main', 'work~1')
    assert work.prepare() == 0
    assert f'BASE {work.base}\n' in capsys.readouterr().out


def test_a_sparse_checkout_leaves_no_tracked_path_out_of_the_review(work):
    """A sparse pattern of the repository does not reach either worktree, so the reviewer sees every tracked path."""
    git(work.repo, 'config', 'core.sparseCheckout', 'true')
    git(work.repo, 'config', 'core.sparseCheckoutCone', 'false')
    (work.repo / '.git/info').mkdir(exist_ok=True)
    (work.repo / '.git/info/sparse-checkout').write_text('/run-gates.sh\n/.gitignore\n', encoding='utf-8')
    git(work.repo, 'read-tree', '-mu', 'HEAD')
    assert not (work.repo / CALC).exists()
    assert work.prepare() == 0
    assert (work.reviewer / CALC).read_text(encoding='utf-8') == 'def add(a, b):\n    return b + a\n'


def test_a_checkout_that_lacks_a_tracked_path_stops_the_preparation(work, monkeypatch, capsys):
    """If git leaves a tracked path out of the gate worktree anyway, no gate runs on the incomplete tree."""
    real = worktree_gates._add_worktree

    def incomplete(repo, worktree, tip):
        """Fill the worktree, then lose a tracked file, as a checkout that git left partial would."""
        real(repo, worktree, tip)
        (worktree / 'notes.txt').unlink()

    monkeypatch.setattr(worktree_gates, '_add_worktree', incomplete)
    assert work.prepare() == 2
    assert "the checkout of the tip lacks ['notes.txt']" in capsys.readouterr().err
    assert work.gate_runs() == []
    assert work.worktrees() == [str(work.repo)]


def normalize_line_endings(work, name):
    """Commit a text file under an attribute that maps CRLF to LF, so git sees a CRLF copy as unchanged."""
    (work.repo / name).write_bytes(b'text\n')
    (work.repo / '.gitattributes').write_text('*.txt text eol=lf\n', encoding='utf-8')
    git(work.repo, 'add', '.gitattributes', name)
    git(work.repo, 'commit', '-q', '-m', 'normalize')


@pytest.mark.parametrize('name', ['plain.txt', 'carriage\r.txt'])
def test_verify_sees_a_change_that_git_normalizes_away(work, capsys, name):
    """The fingerprint reads the bytes on disk, which git's own view maps to the unchanged blob."""
    normalize_line_endings(work, name)
    assert work.prepare() == 0
    (work.reviewer / name).write_bytes(b'text\r\n')
    assert git(work.reviewer, 'hash-object', f'--path={name}', name) == git(work.reviewer, 'rev-parse', f'HEAD:{name}')
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 1
    assert 'the reviewer worktree changed after the preparation' in capsys.readouterr().err


def test_a_gate_change_that_git_normalizes_away_fails_the_preparation(work_factory, capsys):
    """A gate that rewrites line endings leaves git's view unchanged, but not the bytes that the reviewer would read."""
    work = work_factory("printf 'text\\r\\n' > plain.txt\nexit 0")
    normalize_line_endings(work, 'plain.txt')
    assert work.prepare() == 1
    assert 'the gates changed' in capsys.readouterr().err


def test_prepare_needs_a_merge_base_with_main(work, capsys):
    """A repository without main has no default base."""
    git(work.repo, 'branch', '-q', '-m', 'main', 'trunk')
    assert work.prepare() == 2
    assert 'no merge base with main; name the base with --base' in capsys.readouterr().err


def test_prepare_refuses_a_reviewer_worktree_inside_the_repository(work, capsys):
    """A worktree inside the source checkout would be an untracked path of it."""
    work.reviewer = work.repo / 'review'
    assert work.prepare() == 2
    assert 'lies inside the repository' in capsys.readouterr().err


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


@pytest.mark.parametrize('target', ['/etc', 'hop'])
def test_verify_refuses_a_symlink_that_leaves_the_reviewer_worktree(work, tmp_path, capsys, target):
    """Containment is checked again, so a link made after the preparation stops the reviewer."""
    assert work.prepare() == 0
    if target == 'hop':
        # The chain leaves the worktree through an outer link and comes back: the outer link can change.
        (tmp_path / 'outside').mkdir()
        (tmp_path / 'outside/back').symlink_to(work.reviewer)
        target = '../outside/back/notes.txt'
        assert (work.reviewer / 'out').parent.joinpath(target).resolve() == (work.reviewer / 'notes.txt').resolve()
    (work.reviewer / 'out').symlink_to(target)
    assert work.run('verify', str(work.reviewer)) == 2
    assert "['out'] are symlinks whose resolution leaves the worktree" in capsys.readouterr().err


@pytest.mark.parametrize('place', ['top', 'nested'])
def test_verify_refuses_a_special_file_that_git_cannot_see(work, capsys, place):
    """A FIFO is in no listing, so no fingerprint covers it, and the check refuses it."""
    assert work.prepare() == 0
    name = 'pipe' if place == 'top' else 'tests/deeper/pipe'
    (work.reviewer / name).parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(work.reviewer / name)
    assert work.run('verify', str(work.reviewer)) == 2
    assert f"['{name}'] are special files" in capsys.readouterr().err


def test_verify_allows_a_special_file_that_git_ignores(work):
    """A FIFO below an ignored path is ignored content, like a cache."""
    assert work.prepare() == 0
    (work.reviewer / 'cache').mkdir()
    os.mkfifo(work.reviewer / 'cache/pipe')
    assert work.run('verify', str(work.reviewer)) == 0


def test_verify_reports_a_failed_ignore_check(work, monkeypatch, capsys):
    """If git cannot say whether a special file is ignored, the check stops instead of guessing."""
    assert work.prepare() == 0
    os.mkfifo(work.reviewer / 'pipe')
    real_run = subprocess.run

    def run(command, *args, **kwargs):
        """Fail only the ignore check, as git does for a broken repository."""
        if 'check-ignore' in command:
            return subprocess.CompletedProcess(command, 128, b'', b'fatal: broken')
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(worktree_gates.subprocess, 'run', run)
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'check-ignore' in capsys.readouterr().err


def test_a_path_below_a_symlink_is_never_read(work, tmp_path, capsys):
    """A tracked path whose parent became a symlink could be read from outside, so the check refuses it."""
    assert work.prepare() == 0
    (tmp_path / 'elsewhere').mkdir()
    os.rename(work.reviewer / 'tests', tmp_path / 'elsewhere/tests')
    (work.reviewer / 'tests').symlink_to(tmp_path / 'elsewhere/tests')
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'tests/test_calc.py lies below a symlink' in capsys.readouterr().err


def test_a_fingerprint_never_opens_a_fifo(tmp_path):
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


@pytest.mark.parametrize('record', [
    None, '{', '[]', '{"base": "x", "tip": "y", "paths": {}}', '{"base": "%s", "tip": "%s", "paths": []}',
], ids=['missing', 'invalid', 'not-an-object', 'not-hashes', 'paths-not-an-object'])
def test_verify_refuses_a_worktree_without_a_usable_record(work, capsys, record):
    """Only a worktree that prepare made, with its record intact, is a review target."""
    assert work.prepare() == 0
    path = Path(git(work.reviewer, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD
    if record is None:
        path.unlink()
    else:
        path.write_text(record.replace('%s', work.tip), encoding='utf-8')
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'worktree_gates:' in capsys.readouterr().err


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
    ('staged', 'git keeps the reviewer worktree'),
    ('ignored', "holds ['cache/settings.txt'], which git status does not show and git would delete"),
    ('fifo', "holds ['cache/pipe'], which git status does not show and git would delete"),
    ('nested', "holds ['tests/.git'], which git status does not show and git would delete"),
])
def test_remove_keeps_a_reviewer_worktree_that_holds_work(work, capsys, change, message):
    """A new, ignored or special file, a nested repository or a staged change could be someone's work."""
    assert work.prepare() == 0
    if change == 'untracked':
        (work.reviewer / 'notes-of-mine.txt').write_text('mine\n', encoding='utf-8')
    elif change == 'nested':
        # A repository in a tracked directory, with the only copy of a commit; git status stays clean.
        git(work.reviewer / 'tests', 'init', '-q')
        git(work.reviewer / 'tests', 'add', '.')
        git(work.reviewer / 'tests', 'commit', '-q', '-m', 'only copy')
        assert git(work.reviewer, 'status', '--porcelain', '--ignored') == ''
    elif change == 'fifo':
        # git status lists no FIFO, even an ignored one, but git would delete it with the worktree.
        (work.reviewer / 'cache').mkdir()
        os.mkfifo(work.reviewer / 'cache/pipe')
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


def test_land_refuses_a_branch_that_a_paused_rebase_holds(group, capsys):
    """A rebasing worktree's HEAD is detached, but git still counts the branch as used, so the landing refuses it."""
    commit = group.evidence(*Group.RECORDS)
    holder = group.work.repo.parent / 'main-checkout'
    git(group.work.repo, 'worktree', 'add', '-q', str(holder), 'main')
    paused = subprocess.run(
        ['git', '-C', str(holder), '-c', 'core.hooksPath=/dev/null', 'rebase', '-q', '--force-rebase',
         '--exec', 'false', 'HEAD~1'], capture_output=True, check=False,
    )
    assert paused.returncode != 0
    assert 'detached' in git(group.work.repo, 'worktree', 'list', '--porcelain')
    assert group.land(commit, *Group.RECORDS) == 2
    assert f"used by worktree at '{holder}'" in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_land_reports_an_update_that_git_refuses(group, capsys):
    """A lock that a crashed git left stops the update; the branch stays, and git's reason is shown."""
    commit = group.evidence(*Group.RECORDS)
    lock = group.work.repo / '.git/refs/heads/main.lock'
    lock.touch()
    assert group.land(commit, *Group.RECORDS) == 2
    assert 'git could not fast-forward main' in capsys.readouterr().err
    lock.unlink()
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


@pytest.mark.parametrize('branch', ['-main', 'no..branch'])
def test_land_refuses_an_invalid_branch_name(group, capsys, branch):
    """A branch name that git rejects, or that git would read as an option, is refused."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *Group.RECORDS, branch=branch) == 2
    assert 'is not a branch name' in capsys.readouterr().err


def test_the_record_paths_are_spelled_as_git_spells_them(group):
    """A record named with './' still matches the path that git reports."""
    commit = group.evidence(*Group.RECORDS)
    assert group.land(commit, *[f'./{name}' for name in Group.RECORDS]) == 0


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


def test_land_refuses_a_symbolic_branch(group, capsys):
    """A symbolic main would make the fetch move the branch that it names, which a worktree may have checked out."""
    commit = group.evidence(*Group.RECORDS)
    repo = group.work.repo
    git(repo, 'branch', '-q', 'side', 'main')
    git(repo, 'symbolic-ref', 'refs/heads/main', 'refs/heads/side')
    assert group.land(commit, *Group.RECORDS) == 2
    assert 'main is a symbolic ref' in capsys.readouterr().err
    assert git(repo, 'rev-parse', 'refs/heads/side').strip() == group.work.base


def test_land_prints_the_commit_that_it_landed(group, capsys):
    """A reflog name resolves to another commit after the branch moved; the message names the landed one."""
    commit = group.evidence(*Group.RECORDS)
    repo = group.work.repo
    git(repo, 'update-ref', 'refs/heads/main', commit)
    git(repo, 'update-ref', 'refs/heads/main', group.work.base)
    assert git(repo, 'rev-parse', 'main@{1}').strip() == commit
    assert group.land('main@{1}', *Group.RECORDS) == 0
    assert capsys.readouterr().out == f'LANDED main {commit}\n'
    assert git(repo, 'rev-parse', 'main').strip() == commit


def test_land_needs_a_record(group, capsys):
    """Without a record, nothing shows that the verdict was appended, so the landing refuses."""
    with pytest.raises(ValueError, match='name the completion record'):
        worktree_gates.land(group.work.repo, group.reviewed, group.reviewed, [], 'main')
    with pytest.raises(SystemExit):
        group.work.run('land', group.reviewed, group.reviewed)
    assert 'the following arguments are required: --record' in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_a_replacement_ref_stops_the_preparation_the_verification_and_the_landing(group, capsys):
    """A replacement could show the reviewer an empty diff, or the check an evidence-only tree, for a larger commit."""
    work = group.work
    good = group.evidence(*Group.RECORDS)
    git(work.repo, 'switch', '-q', '-c', 'other', group.reviewed)
    (work.repo / 'notes.txt').write_text('unreviewed\n', encoding='utf-8')
    bad = group.evidence(*Group.RECORDS)
    git(work.repo, 'replace', bad, good)
    assert group.land(bad, *Group.RECORDS) == 2
    assert 'the repository has replacement refs under refs/replace/' in capsys.readouterr().err
    assert git(work.repo, '--no-replace-objects', 'rev-parse', 'main').strip() == work.base
    assert work.prepare() == 2
    assert 'replacement refs' in capsys.readouterr().err
    assert work.gate_runs() == []
    git(work.repo, 'replace', '-d', bad)
    assert work.prepare() == 0
    git(work.repo, 'replace', bad, good)
    capsys.readouterr()
    assert work.run('verify', str(work.reviewer)) == 2
    assert 'replacement refs' in capsys.readouterr().err


def test_land_refuses_a_repository_with_grafts(group, capsys):
    """A graft can make a commit look like a descendant of the branch, so the landing refuses one."""
    commit = group.evidence(*Group.RECORDS)
    grafts = group.work.repo / git(group.work.repo, 'rev-parse', '--git-path', 'info/grafts').strip()
    grafts.parent.mkdir(exist_ok=True)
    grafts.write_text(f'{commit}\n', encoding='utf-8')
    assert group.land(commit, *Group.RECORDS) == 2
    assert 'the repository has grafts' in capsys.readouterr().err
    assert git(group.work.repo, 'rev-parse', 'main').strip() == group.work.base


def test_land_finds_a_graft_file_whose_name_ends_with_a_space(group, monkeypatch, capsys):
    """The path that git prints keeps its trailing space, so the check looks at the file that git reads."""
    commit = group.evidence(*Group.RECORDS)
    grafts = group.work.repo.parent / 'grafts '
    grafts.write_text(f'{commit}\n', encoding='utf-8')
    monkeypatch.setenv('GIT_GRAFT_FILE', str(grafts))
    assert group.land(commit, *Group.RECORDS) == 2
    assert 'the repository has grafts' in capsys.readouterr().err


def test_a_committed_symlink_is_a_link_whatever_the_configuration_says(work, capsys):
    """With core.symlinks false, git would write a link as a plain file, which no containment check would see.

    A branch-specific include can set it only for the source checkout, so the fill turns symlinks on itself.
    """
    (work.repo / 'link').symlink_to('/etc/hostname')
    git(work.repo, 'add', 'link')
    git(work.repo, 'commit', '-q', '-m', 'link')
    include = work.repo.parent / 'symlinks.gitconfig'
    include.write_text('[core]\n    symlinks = true\n', encoding='utf-8')
    git(work.repo, 'config', 'core.symlinks', 'false')
    git(work.repo, 'config', 'includeIf.onbranch:work.path', str(include))
    assert work.prepare() == 2
    assert "['link'] are symlinks whose resolution leaves the worktree" in capsys.readouterr().err
    assert work.gate_runs() == []


def test_the_tool_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['worktree_gates', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REFERENCES / 'worktree_gates.py'), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out

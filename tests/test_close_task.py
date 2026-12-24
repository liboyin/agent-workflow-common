"""Exercise close_task.py with owned Git repositories."""

import importlib.util
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / '.agents' / 'tools'
SCRIPT = TOOLS / 'close_task.py'
SPEC = importlib.util.spec_from_file_location('close_task', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
testee = importlib.util.module_from_spec(SPEC)
sys.modules['close_task'] = testee
SPEC.loader.exec_module(testee)
check_docs = testee.check_docs


class Repo:
    """An owned repository with a task backlog."""

    def __init__(self, root):
        """Create the repository with an index, two open tasks, a closed one and a document that links to them."""
        self.root = root
        root.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Close test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.write('tasks/TODO.md', (
            '# TODO\n\n## Open tasks\n\n- [T1](open/T1.md) — High. First.\n- [T2](open/T2.md) — Low. Second.\n'
        ))
        self.write('tasks/open/T1.md', (
            '# T1: First\n\n**Priority:** High.\n\n'
            'See [T2](T2.md#origin), [T0](../closed/T0.md), [the design](../../DESIGN.md) and [a site](https://example.com).\n'
            '\n```text\n[not a link](T2.md)\n```\n\nIn code: `[T2](T2.md)`.\n\n[defined]: T2.md\n'
        ))
        self.write('tasks/open/T2.md', '# T2: Second\n\n**Priority:** Low.\n\n## Origin\n\nAfter [T1](T1.md).\n')
        self.write('tasks/closed/T0.md', '# T0: Zero\n\n**Outcome:** done. Led to [T1](../open/T1.md).\n')
        self.write('DESIGN.md', '# Design\n\n[T1](tasks/open/T1.md) and [T1 again](<tasks/open/T1.md#t1-first>).\n')
        self.write('README.md', '# Readme\n\nNothing about tasks.\n')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'state')

    def git(self, *arguments):
        """Run git in this repository and return its output."""
        return subprocess.run(['git', *arguments], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        """Write a file, creating its directories."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def read(self, name):
        """Read a file."""
        return (self.root / name).read_text(encoding='utf-8')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Provide an owned repository under a Git configuration that reads nothing from the host."""
    for name in tuple(os.environ):
        if name.startswith('GIT_'):
            monkeypatch.delenv(name)
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path))
    return Repo(tmp_path / 'repo')


def test_close_moves_the_file_drops_its_index_line_and_fixes_every_link(repo, capsys):
    """After the move, every link resolves again, and check_docs finds nothing broken."""
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    out = capsys.readouterr().out
    assert not (repo.root / 'tasks/open/T1.md').exists()
    assert repo.read('tasks/TODO.md') == '# TODO\n\n## Open tasks\n\n- [T2](open/T2.md) — Low. Second.\n'
    record = repo.read('tasks/closed/T1.md')
    assert '[T2](../open/T2.md#origin), [T0](T0.md), [the design](../../DESIGN.md)' in record
    assert '[a site](https://example.com)' in record
    assert '[not a link](T2.md)' in record and '`[T2](T2.md)`' in record
    assert '[defined]: ../open/T2.md' in record
    assert repo.read('tasks/open/T2.md').endswith('After [T1](../closed/T1.md).\n')
    assert repo.read('tasks/closed/T0.md').endswith('Led to [T1](T1.md).\n')
    assert repo.read('DESIGN.md') == (
        '# Design\n\n[T1](tasks/closed/T1.md) and [T1 again](<tasks/closed/T1.md#t1-first>).\n'
    )
    assert repo.read('README.md') == '# Readme\n\nNothing about tasks.\n'
    assert 'removed the index line from tasks/TODO.md' in out
    assert 'rewrote 3 links in tasks/closed/T1.md' in out
    assert 'rewrote 2 links in DESIGN.md' in out
    assert 'left to you: replace the priority line' in out
    problems = check_docs.check_links(check_docs._Cache(repo.root), check_docs.markdown_files(repo.root))
    assert problems == []


def test_an_encoded_destination_stays_encoded(repo):
    """A percent-encoded link keeps its encoding when it is rewritten."""
    repo.write('tasks/open/T2.md', '# T2: Second\n\nSee [the note](my%20note.md).\n')
    repo.write('tasks/open/my note.md', '# Note\n')
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'note')
    assert testee.main(['T2', '--repo', str(repo.root)]) == 0
    assert repo.read('tasks/closed/T2.md').endswith('See [the note](../open/my%20note.md).\n')


def test_the_index_stays_as_it_was_and_the_named_paths_hold_the_whole_closing(repo, capsys):
    """The tool stages none of its edits, so another commit cannot take a part of the closing along (T77)."""
    # DESIGN.md holds an earlier staged edit and an earlier unstaged one, and the tool rewrites its links.
    repo.write('DESIGN.md', repo.read('DESIGN.md') + '\nStaged earlier.\n')
    repo.git('add', 'DESIGN.md')
    repo.write('DESIGN.md', repo.read('DESIGN.md') + '\nNot staged earlier.\n')
    before = repo.git('ls-files', '--stage')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert repo.git('ls-files', '--stage') == before
    assert '[T1](tasks/closed/T1.md)' in repo.read('DESIGN.md')
    assert repo.read('DESIGN.md').endswith('Staged earlier.\n\nNot staged earlier.\n')
    out = capsys.readouterr().out
    assert 'stage both paths of the move and each file named above' in out
    named = [
        'DESIGN.md', 'tasks/TODO.md',
        'tasks/closed/T0.md', 'tasks/closed/T1.md', 'tasks/open/T1.md', 'tasks/open/T2.md',
    ]
    assert all(name in out for name in named)
    repo.git('add', '--', *named)
    assert repo.git('diff', '--cached', '--name-only', '--no-renames').splitlines() == named
    assert repo.git('diff', '--name-only') == repo.git('ls-files', '--others') == ''


def test_an_ignored_closed_directory_does_not_hide_the_record(repo):
    """The record's links are fixed even if Git does not list the moved file (review of T77, finding 1)."""
    repo.write('.git/info/exclude', 'tasks/closed/\n')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert '[T2](../open/T2.md#origin), [T0](T0.md)' in repo.read('tasks/closed/T1.md')


def test_a_task_file_that_git_does_not_track_is_refused(repo, capsys):
    """Git's own checks of a move still run, and a refusal moves and edits nothing."""
    repo.write('tasks/open/T3.md', '# T3: Third\n')
    before = {path: path.read_bytes() for path in repo.root.rglob('*.md')}
    assert testee.main(['T3', '--repo', str(repo.root)]) == 2
    assert 'close_task: fatal: not under version control' in capsys.readouterr().err
    assert {path: path.read_bytes() for path in repo.root.rglob('*.md')} == before


def test_a_missing_closed_directory_is_reported_and_edits_nothing(repo, capsys):
    """Git's checks do not cover the target directory, so the move itself reports it."""
    repo.git('rm', '-q', '-r', 'tasks/closed')
    before = {path: path.read_bytes() for path in repo.root.rglob('*.md')}
    assert testee.main(['T1', '--repo', str(repo.root)]) == 2
    assert 'close_task: ' in capsys.readouterr().err
    assert {path: path.read_bytes() for path in repo.root.rglob('*.md')} == before


@pytest.mark.parametrize(('task', 'arrange', 'message'), [
    ('X1', None, 'X1 is not a task ID'),
    ('T9', None, 'tasks/open/T9.md does not exist'),
    ('T1', 'closed', 'tasks/closed/T1.md already exists'),
])
def test_close_refuses_and_changes_nothing(repo, capsys, task, arrange, message):
    """A refusal leaves every file as it was."""
    if arrange == 'closed':
        repo.write('tasks/closed/T1.md', '# T1: First\n')
    before = {path: path.read_bytes() for path in repo.root.rglob('*.md')}
    assert testee.main([task, '--repo', str(repo.root)]) == 2
    assert message in capsys.readouterr().err
    assert {path: path.read_bytes() for path in repo.root.rglob('*.md')} == before


def test_a_failed_move_is_reported_and_edits_nothing(repo, capsys, monkeypatch):
    """Git's own message names the cause, and uncommitted text in the index survives (review of T49, finding 1)."""
    repo.write('tasks/TODO.md', repo.read('tasks/TODO.md') + '- [T3](open/T3.md) — Low. Drafted, not yet added.\n')
    before = repo.read('tasks/TODO.md')
    real_git = check_docs.git

    def git(root, *arguments):
        if arguments[0] == 'mv':
            raise subprocess.CalledProcessError(128, 'git', stderr=b'fatal: bad source')
        return real_git(root, *arguments)

    monkeypatch.setattr(check_docs, 'git', git)
    assert testee.main(['T1', '--repo', str(repo.root)]) == 2
    assert 'close_task: fatal: bad source' in capsys.readouterr().err
    assert repo.read('tasks/TODO.md') == before


def test_an_index_behind_a_symlink_is_refused_before_anything_moves(repo, capsys, tmp_path):
    """An index shared through a link could lose a line that this checkout cannot restore (finding 2)."""
    shared = tmp_path / 'shared-TODO.md'
    shared.write_text(repo.read('tasks/TODO.md'), encoding='utf-8')
    (repo.root / 'tasks/TODO.md').unlink()
    (repo.root / 'tasks/TODO.md').symlink_to(shared)
    assert testee.main(['T1', '--repo', str(repo.root)]) == 2
    assert 'tasks/TODO.md is a symlink or lies below one' in capsys.readouterr().err
    assert (repo.root / 'tasks/open/T1.md').exists()
    assert '- [T1](open/T1.md)' in shared.read_text(encoding='utf-8')


def test_a_link_whose_label_holds_code_is_rewritten(repo):
    """Code in a label does not hide the link, while a link inside code stays as it is (finding 3)."""
    repo.write('README.md', (
        '# Readme\n\nSee [`T1`](tasks/open/T1.md), not `[T1](tasks/open/T1.md)` '
        'or ``[`T1`](tasks/open/T1.md)``, or ```a``[T1](tasks/open/T1.md)```.\n'
        '\nAn unmatched ``` run, then [T1](tasks/open/T1.md).\n'
        '\nSample: ``Use ``` for a fence, ` for inline code, and [T1](tasks/open/T1.md) for a link``.\n'
    ))
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'code label')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert repo.read('README.md') == (
        '# Readme\n\nSee [`T1`](tasks/closed/T1.md), not `[T1](tasks/open/T1.md)` '
        'or ``[`T1`](tasks/open/T1.md)``, or ```a``[T1](tasks/open/T1.md)```.\n'
        '\nAn unmatched ``` run, then [T1](tasks/closed/T1.md).\n'
        '\nSample: ``Use ``` for a fence, ` for inline code, and [T1](tasks/open/T1.md) for a link``.\n'
    )


def test_a_link_in_indented_code_or_in_a_quoted_fence_stays_as_it_is(repo):
    """Indented code and a fence inside a block quote are code too (review of youtube-collector's T72, finding 1)."""
    code = (
        'Example:\n\n    See [T1](tasks/open/T1.md).\n\n> A quote:\n>\n> ```text\n> [T1](tasks/open/T1.md)\n> ```\n'
    )
    repo.write('README.md', f'# Readme\n\nSee [T1](tasks/open/T1.md).\n\n{code}')
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'code examples')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert repo.read('README.md') == f'# Readme\n\nSee [T1](tasks/closed/T1.md).\n\n{code}'


OPEN_LINK = '[T1](tasks/open/T1.md)'


@pytest.mark.parametrize('block', [
    pytest.param(f'```markdown\n> ```\n> {OPEN_LINK}\n> ```\n```\n', id='quoted-fence-in-a-fence'),
    pytest.param(f'> ```markdown\n> > ```\n> > {OPEN_LINK}\n> > ```\n> ```\n', id='nested-quote-in-a-quoted-fence'),
    pytest.param(f'-     {OPEN_LINK}\n', id='code-on-a-list-marker-line'),
    pytest.param(f'- Item.\n# Heading\n    {OPEN_LINK}\n', id='code-after-a-heading-that-ends-a-list'),
    pytest.param(f'10. Item.\n\n    > ```\n    > {OPEN_LINK}\n    > ```\n', id='quoted-fence-in-a-list-item'),
    pytest.param(f'- Item.\n\n  > Quote.\n  >\n  >     {OPEN_LINK}\n', id='indented-code-in-a-quote-in-a-list-item'),
    pytest.param(f'- > ```\n  > {OPEN_LINK}\n  > ```\n', id='quoted-fence-on-a-list-marker-line'),
    pytest.param(
        f'- Outer.\n  - Inner.\n\n    ### Example\n        {OPEN_LINK}\n', id='code-after-a-heading-in-a-nested-item',
    ),
    pytest.param(f'- Item.\n\n  > ### Example\n  >     {OPEN_LINK}\n', id='code-after-a-heading-in-a-quote-in-an-item'),
])
def test_code_examples_keep_their_links_and_the_link_after_them_is_rewritten(repo, block):
    """A quote marker inside a fence is text, and list items bound code (review of v5.3.1, findings 1 and 2)."""
    repo.write('README.md', f'# Readme\n\n{block}\nSee {OPEN_LINK}.\n')
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'examples')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert repo.read('README.md') == f'# Readme\n\n{block}\nSee [T1](tasks/closed/T1.md).\n'


def test_a_lazy_continuation_of_a_quote_is_rewritten(repo):
    """An indented line that continues a quoted paragraph is prose, not code (review of v5.3.1, finding 3)."""
    repo.write('README.md', f'# Readme\n\n> See this task.\n    See {OPEN_LINK}.\n')
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'quote')
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert repo.read('README.md').endswith('    See [T1](tasks/closed/T1.md).\n')


def test_a_file_below_a_symlink_is_skipped(repo, capsys, tmp_path, monkeypatch):
    """An edit through a linked directory could reach a file outside the checkout."""
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'notes.md').write_text('[T1](../tasks/open/T1.md)\n', encoding='utf-8')
    (repo.root / 'linked').symlink_to(outside)
    repo.git('add', 'linked')
    repo.git('commit', '-q', '-m', 'link')
    listed = check_docs.markdown_files
    # Git lists no file below a tracked symlink, so the test adds one, as another listing could.
    monkeypatch.setattr(check_docs, 'markdown_files', lambda root: [*listed(root), 'linked/notes.md'])
    assert testee.main(['T1', '--repo', str(repo.root)]) == 0
    assert 'skipped linked/notes.md, which lies below a symlink' in capsys.readouterr().out
    assert (outside / 'notes.md').read_text(encoding='utf-8') == '[T1](../tasks/open/T1.md)\n'


def test_a_task_without_an_index_line_still_closes(repo, capsys):
    """The index line is removed only if it is there."""
    repo.write('tasks/TODO.md', '# TODO\n')
    repo.git('add', '.')
    repo.git('commit', '-q', '-m', 'no index')
    assert testee.main(['T2', '--repo', str(repo.root)]) == 0
    assert 'index line' not in capsys.readouterr().out
    assert repo.read('tasks/TODO.md') == '# TODO\n'


def test_close_task_runs_as_a_program(repo, capsys, monkeypatch):
    """The script's entry point closes a task too."""
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), 'T2', '--repo', str(repo.root)])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert raised.value.code == 0

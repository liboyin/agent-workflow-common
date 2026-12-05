"""Exercise relink.py with owned Git repositories."""

import importlib.util
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / '.agents' / 'tools'
SCRIPT = TOOLS / 'relink.py'
SPEC = importlib.util.spec_from_file_location('relink', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
testee = importlib.util.module_from_spec(SPEC)
sys.modules['relink'] = testee
SPEC.loader.exec_module(testee)

README = (
    '# Readme\n\nRead [AGENTS.md](AGENTS.md#tests), [`AGENTS.md`](AGENTS.md#tests) and [the rules](AGENTS.md#tests).\n'
    'Keep [AGENTS.md](AGENTS.md#safety), [the file](AGENTS.md) and [a site](https://example.com/AGENTS.md#tests).\n'
    '\n```text\n[in a fence](AGENTS.md#tests)\n```\n\n'
    'In code: `[AGENTS.md](AGENTS.md#tests)`.\n\n[tests]: AGENTS.md#tests\n'
)


@pytest.fixture
def repo(tmp_path):
    """Provide an owned repository whose Markdown files link to AGENTS.md from two directories."""
    root = tmp_path / 'repo'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=root, check=True)
    (root / 'AGENTS.md').write_text('# Agents\n\n## Tests\n\n## Safety\n', encoding='utf-8')
    (root / 'WORKFLOW.md').write_text('# Workflow\n\n## Tests\n', encoding='utf-8')
    (root / 'README.md').write_text(README, encoding='utf-8')
    (root / 'docs').mkdir()
    (root / 'docs/notes.md').write_text('See [AGENTS.md](../AGENTS.md#tests) and [x](<../AGENTS.md#tests>).\n',
                                        encoding='utf-8')
    return root


def test_a_heading_moves_with_its_links_and_file_name_labels(repo):
    """Each link to the heading is repointed from its own directory; a label that names the old file follows."""
    changes = testee.relink(repo, 'AGENTS.md#tests', 'WORKFLOW.md#tests')
    assert changes == ['rewrote 4 links in README.md', 'rewrote 2 links in docs/notes.md']
    readme = (repo / 'README.md').read_text(encoding='utf-8')
    assert readme.startswith(
        '# Readme\n\nRead [WORKFLOW.md](WORKFLOW.md#tests), [`WORKFLOW.md`](WORKFLOW.md#tests) and '
        '[the rules](WORKFLOW.md#tests).\nKeep [AGENTS.md](AGENTS.md#safety), [the file](AGENTS.md) and '
        '[a site](https://example.com/AGENTS.md#tests).\n',
    )
    assert '[in a fence](AGENTS.md#tests)' in readme
    assert '`[AGENTS.md](AGENTS.md#tests)`' in readme
    assert readme.endswith('[tests]: WORKFLOW.md#tests\n')
    assert (repo / 'docs/notes.md').read_text(encoding='utf-8') == (
        'See [WORKFLOW.md](../WORKFLOW.md#tests) and [x](<../WORKFLOW.md#tests>).\n')


def test_a_moved_file_keeps_each_links_fragment(repo):
    """Without a fragment, every link to the file is repointed, and each keeps its own fragment."""
    testee.relink(repo, 'AGENTS.md', 'docs/AGENTS.md')
    notes = (repo / 'docs/notes.md').read_text(encoding='utf-8')
    assert notes == 'See [AGENTS.md](AGENTS.md#tests) and [x](<AGENTS.md#tests>).\n'
    readme = (repo / 'README.md').read_text(encoding='utf-8')
    assert '[AGENTS.md](docs/AGENTS.md#safety), [the file](docs/AGENTS.md)' in readme


def test_a_link_to_another_fragment_or_file_is_left_alone(repo):
    """Only the named heading moves: a link without the fragment or to another heading keeps its target."""
    testee.relink(repo, 'AGENTS.md#safety', 'WORKFLOW.md#safety')
    readme = (repo / 'README.md').read_text(encoding='utf-8')
    assert '[AGENTS.md](AGENTS.md#tests)' in readme
    assert '[WORKFLOW.md](WORKFLOW.md#safety), [the file](AGENTS.md)' in readme


def test_a_heading_renamed_within_its_file_keeps_the_label(repo):
    """A label that names the file stays when the file stays."""
    testee.relink(repo, 'AGENTS.md#tests', 'AGENTS.md#testing')
    assert '[AGENTS.md](AGENTS.md#testing)' in (repo / 'README.md').read_text(encoding='utf-8')


def test_a_percent_encoded_destination_stays_encoded(repo):
    """An encoded destination is rewritten in the same encoding."""
    (repo / 'README.md').write_text('[x](my%20file.md#a)\n', encoding='utf-8')
    testee.relink(repo, 'my file.md#a', 'new file.md#a')
    assert (repo / 'README.md').read_text(encoding='utf-8') == '[x](new%20file.md#a)\n'


def test_a_file_below_a_symlink_is_skipped(repo, tmp_path):
    """A link could carry the edit outside the repository, so a tracked file below a symlink is not edited."""
    subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
    outside = tmp_path / 'outside'
    (repo / 'docs').rename(outside)
    (repo / 'docs').symlink_to(outside)
    changes = testee.relink(repo, 'AGENTS.md#tests', 'WORKFLOW.md#tests')
    assert 'skipped docs/notes.md, which lies below a symlink' in changes
    assert '../AGENTS.md#tests' in (outside / 'notes.md').read_text(encoding='utf-8')


@pytest.mark.parametrize(('old', 'new', 'message'), [
    ('../x.md', 'y.md', 'is not a path inside the repository'),
    ('/x.md', 'y.md', 'is not a path inside the repository'),
    ('#tests', 'y.md', 'is not a path inside the repository'),
    ('x.md', 'y.md#tests', 'name a fragment in OLD too'),
], ids=['climbing', 'absolute', 'fragment-only', 'file-to-heading'])
def test_invalid_arguments_change_nothing(repo, capsys, old, new, message):
    """An argument outside the repository, or a file moved to a heading, is refused with status 2."""
    assert testee.main([old, new, '--repo', str(repo)]) == 2
    assert message in capsys.readouterr().err
    assert (repo / 'README.md').read_text(encoding='utf-8') == README


def test_the_tool_runs_as_a_program(repo, monkeypatch, capsys):
    """The script prints each changed file and its summary, and exits 0."""
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), 'AGENTS.md#tests', 'WORKFLOW.md#tests', '--repo', str(repo)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.endswith('relink: 2 files changed; run .agents/tools/check_docs.py\n')

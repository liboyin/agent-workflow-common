"""Exercise the reviewer dispatch with owned Git repositories and a stub of the Codex CLI."""

import importlib.util
import json
import runpy
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from review_repo import load

# The tool is a standalone script, so the tests load it by file path.
SCRIPT = Path(__file__).resolve().parents[1] / '.agents' / 'tools' / 'dispatch.py'
SPEC = importlib.util.spec_from_file_location('dispatch', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
dispatch = importlib.util.module_from_spec(SPEC)
sys.modules['dispatch'] = dispatch  # dataclasses resolve annotations through the module table
SPEC.loader.exec_module(dispatch)


def git(root, *args):
    """Run git in an owned repository with a fixed identity and return its output."""
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout


CONFIG = {'dispatch': {'model': 'gpt-6.2-sol', 'effort': 'high'}}


BASE, TIP = '1' * 40, '2' * 40
worktree_gates = load('worktree_gates')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Provide a directory whose configuration names the reviewer, with the range of its preparation stubbed.

    The tests of the configuration, the login check and the CLI's status need no Git history, so the
    verification of the reviewer worktree is replaced by a fixed range.
    """
    root = tmp_path / 'repo'
    root.mkdir()
    (root / 'agent-workflow.json').write_text(json.dumps(CONFIG), encoding='utf-8')
    monkeypatch.setattr(dispatch, 'reviewed_range', lambda target: (BASE, TIP))
    return root


class Source:
    """A source checkout whose work branch holds two candidate commits after main, and a run-gates.sh that passes."""

    def __init__(self, root):
        """Create the checkout."""
        self.root = root
        root.mkdir()
        (root / 'agent-workflow.json').write_text(json.dumps(CONFIG), encoding='utf-8')
        (root / 'run-gates.sh').write_text('#!/bin/bash\nexit 0\n', encoding='utf-8')
        (root / 'run-gates.sh').chmod(0o755)
        git(root, 'init', '-q', '-b', 'main')
        git(root, 'add', '.')
        git(root, 'commit', '-q', '-m', 'start')
        self.base = self.head()
        git(root, 'switch', '-q', '-c', 'work')
        self.commit('one.txt', 'one\n')
        self.commit('two.txt', 'two\n')

    def head(self):
        """Return the checkout's HEAD."""
        return git(self.root, 'rev-parse', 'HEAD').strip()

    def commit(self, name, content):
        """Commit a file with the given content and return the new HEAD."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        git(self.root, 'add', name)
        git(self.root, 'commit', '-q', '-m', name)
        return self.head()

    def prepare(self, worktree):
        """Prepare a reviewer worktree at the current tip and return its path."""
        assert worktree_gates.main(['--repo', str(self.root), 'prepare', str(worktree)]) == 0
        return worktree


@pytest.fixture
def source(tmp_path):
    """Provide the source checkout."""
    return Source(tmp_path / 'source')


@pytest.fixture(autouse=True)
def no_real_codex(tmp_path, monkeypatch):
    """Keep the real Codex CLI off PATH, so that no test can reach it or the user's login."""
    tools = tmp_path / 'tools-only'
    tools.mkdir()
    for name in ('git', 'bash'):
        found = subprocess.run(['which', name], check=True, capture_output=True, text=True).stdout.strip()
        (tools / name).symlink_to(found)
    monkeypatch.setenv('PATH', str(tools))


def stub_codex(tmp_path, monkeypatch, *events, status=0, login=0):
    """Put a ``codex`` stub first on PATH that answers the login check and records its other arguments."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    record = tmp_path / 'codex-args'
    output = '\n'.join(json.dumps(event) for event in events) + '\nnot json\n'
    stub = bin_dir / 'codex'
    stub.write_text(
        '#!/bin/bash\n'
        f'if [ "$1" = login ]; then echo "login state {login}"; exit {login}; fi\n'
        f'printf "%s\\n" "$@" > {shlex.quote(str(record))}\n'
        f'printf "%s\\n" "$PWD" > {shlex.quote(str(record.with_name("codex-cwd")))}\n'
        f'printf "%s" {shlex.quote(output)}\n'
        f'exit {status}\n',
        encoding='utf-8',
    )
    stub.chmod(0o755)
    monkeypatch.setenv('PATH', str(bin_dir), prepend=':')
    return record


STARTED = {'type': 'thread.started', 'thread_id': 'abc'}
REPORT = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'No blocking findings.'}}
FIRST = ['--record', 'rec.md', '--boundary', 'tasks/open/T1.md', '--purpose', 'Do a thing.']


def test_dispatch_names_the_range_of_the_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """On a clean branch with two candidate commits, the prompt names a range whose diff holds both."""
    target = source.prepare(tmp_path / 'reviewer')
    capsys.readouterr()
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    log = tmp_path / 'log.jsonl'
    with patch.object(dispatch.subprocess, 'run', wraps=subprocess.run) as run:
        status = dispatch.main([*FIRST, '--target', str(target), '--log', str(log)])
    # An open non-terminal stdin makes the CLI wait for more prompt text instead of starting.
    assert run.call_args_list[-1].kwargs['stdin'] is subprocess.DEVNULL
    arguments = record.read_text(encoding='utf-8')
    tip = source.head()
    assert status == 0
    assert f'Repository: the reviewer worktree {target}, a fresh checkout of the tip.\n' in arguments
    base = source.base
    diff = f'git diff {base} {tip}'
    candidate = f'Candidate: the commits from base {base} to tip {tip}, the diff of {diff}.'
    assert candidate in arguments
    assert git(target, 'diff', '--name-only', source.base, tip).split() == ['one.txt', 'two.txt']
    assert 'In-scope paths: every path that the range changes.\n' in arguments
    assert 'gpt-6.2-sol' in arguments
    assert 'model_reasoning_effort="high"' in arguments
    assert f'Read {target}/.agents/skills/adversarial-review/SKILL.md and perform step 3' in arguments
    assert "under the skill's rules.\n" in arguments
    assert 'Accepted boundary: tasks/open/T1.md\n' in arguments
    output = capsys.readouterr()
    assert output.out == 'SESSION abc\nNo blocking findings.\n'
    assert 'compare it with the one taken before this dispatch' in output.err
    assert 'thread.started' in log.read_text(encoding='utf-8')


def test_dispatch_reads_the_tip_not_the_source_checkout(tmp_path, source, monkeypatch):
    """After the preparation the source moves on, but the configuration and the boundary come from the tip."""
    source.commit('agent-workflow.json', json.dumps({'dispatch': {'model': 'model-tip', 'effort': 'low'}}))
    source.commit('tasks/open/T1.md', 'tip version\n')
    target = source.prepare(tmp_path / 'reviewer')
    tip = source.head()
    source.commit('agent-workflow.json', json.dumps({'dispatch': {'model': 'model-later', 'effort': 'low'}}))
    source.commit('tasks/open/T1.md', 'later version\n')
    # A scratch copy made from the source checkout would hold the later version.
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 0
    arguments = record.read_text(encoding='utf-8')
    assert '--model\nmodel-tip\n' in arguments
    assert 'model-later' not in arguments
    assert f'tip {tip}' in arguments
    # The reviewer starts in the reviewer worktree, so its relative reads are of the tip.
    assert record.with_name('codex-cwd').read_text(encoding='utf-8') == f'{target}\n'
    assert (target / 'tasks/open/T1.md').read_text(encoding='utf-8') == 'tip version\n'


def test_dispatch_stops_on_a_target_that_is_no_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """The source checkout itself is not a review target, so nothing is sent."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(source.root), '--log', str(tmp_path / 'log')]) == 2
    assert 'is not a reviewer worktree that this tool prepared' in capsys.readouterr().err
    assert not record.exists()


def test_dispatch_refuses_a_log_inside_the_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """The log is written after the verification, so a log path inside the worktree would change what it read."""
    target = source.prepare(tmp_path / 'reviewer')
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(target / 'one.txt')]) == 2
    assert 'lies inside the reviewer worktree' in capsys.readouterr().err
    assert (target / 'one.txt').read_text(encoding='utf-8') == git(target, 'show', 'HEAD:one.txt')
    assert not record.exists()


@pytest.mark.parametrize('change', ['edited', 'commit'])
def test_dispatch_stops_on_a_reviewer_worktree_that_changed(tmp_path, source, monkeypatch, capsys, change):
    """A change to the reviewed commit or its tracked bytes after the preparation stops the reviewer from starting."""
    target = source.prepare(tmp_path / 'reviewer')
    if change == 'edited':
        (target / 'one.txt').write_text('edited\n', encoding='utf-8')
    else:
        git(target, 'commit', '-q', '--allow-empty', '-m', 'later')
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 2
    assert 'dispatch: worktree_gates: the reviewer worktree' in capsys.readouterr().err
    assert not record.exists()


@pytest.mark.parametrize(('printed', 'message'), [
    ('', 'worktree_gates.py verify exited with 0'),
    ('BASE x\nTIP y', 'worktree_gates.py verify printed no range'),
    (f'TIP {TIP}\nBASE {BASE}', 'worktree_gates.py verify printed no range'),
], ids=['nothing', 'not-hashes', 'wrong-order'])
def test_dispatch_stops_when_the_verification_prints_no_range(tmp_path, monkeypatch, capsys, printed, message):
    """Only a verification that exits 0 and prints a base and a tip lets the prompt name a range."""
    script = tmp_path / 'verify.py'
    script.write_text(f'print({printed!r})\n' if printed else '', encoding='utf-8')
    monkeypatch.setattr(dispatch, 'WORKTREE_GATES', script)
    with pytest.raises(ValueError, match=message):
        dispatch.reviewed_range(tmp_path)


def test_dispatch_names_every_boundary_of_a_task_group(tmp_path, repo, monkeypatch):
    """A group passes --boundary once per task, and the prompt names each accepted boundary."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    status = dispatch.main([
        *FIRST, '--boundary', 'tasks/open/T2.md', '--target', str(repo), '--log', str(tmp_path / 'log'),
    ])
    assert status == 0
    assert 'Accepted boundaries: tasks/open/T1.md, tasks/open/T2.md\n' in record.read_text(encoding='utf-8')


def test_dispatch_uses_the_settings_of_the_target(tmp_path, repo, monkeypatch):
    """The model, the effort, the skill and the safety rule come from the target's configuration."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    (repo / 'agent-workflow.json').write_text(
        json.dumps({
            'check_docs': {'another': 'tool reads this object'},
            'dispatch': {
                'model': 'model-x', 'effort': 'high', 'skill': 'docs/REVIEW.md', 'safety': 'Never call the bank.',
            },
        }),
        encoding='utf-8',
    )
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 0
    arguments = record.read_text(encoding='utf-8')
    assert '--model\nmodel-x\n' in arguments
    assert 'model_reasoning_effort="high"' in arguments
    assert f'Read {repo}/docs/REVIEW.md and perform step 3' in arguments
    assert "under the skill's rules. Never call the bank.\n" in arguments
    assert 'the dispatch arguments are model-x and high' in arguments
    assert 'untracked' not in arguments
    assert 'Unrelated paths' not in arguments
    assert 'gpt-6.2-sol' not in arguments


def test_dispatch_resumes_the_recorded_reviewer_on_the_new_tip(tmp_path, source, monkeypatch):
    """A follow-up continues the named session and names the base, the earlier tip and the new tip."""
    source.prepare(tmp_path / 'first')
    earlier = source.head()
    tip = source.commit('fix.txt', 'fix\n')
    target = source.prepare(tmp_path / 'second')
    record = stub_codex(tmp_path, monkeypatch, REPORT)
    status = dispatch.main([
        '--record', 'rec.md', '--target', str(target), '--log', str(tmp_path / 'log'),
        '--resume', 'abc', '--since', earlier[:12], '--delta', 'A fix.',
    ])
    lines = record.read_text(encoding='utf-8').splitlines()
    assert status == 0
    assert lines[:2] == ['exec', 'resume']
    assert 'abc' in lines
    assert 'gpt-6.2-sol' in lines
    prompt = '\n'.join(lines)
    assert f'the commits from base {source.base} to tip {tip}, in the reviewer worktree {target}.' in prompt
    assert f'the diff of git diff {earlier} {tip}: A fix.' in prompt


@pytest.mark.parametrize(('since', 'message'), [
    ('HEAD', 'is not an earlier tip of'),
    ('main~0', 'is not an earlier tip of'),
    ('nothing', 'names no commit'),
    ('--all', 'is not a revision'),
], ids=['the-tip', 'not-an-earlier-tip', 'unknown', 'option'])
def test_dispatch_refuses_a_follow_up_without_an_earlier_tip(tmp_path, source, monkeypatch, capsys, since, message):
    """The delta is the diff between two tips, so --since must name an ancestor of the tip other than itself."""
    git(source.root, 'branch', '-q', 'side', 'main')
    git(source.root, 'switch', '-q', 'side')
    source.commit('side.txt', 'side\n')
    side = source.head()
    git(source.root, 'switch', '-q', 'work')
    target = source.prepare(tmp_path / 'reviewer')
    record = stub_codex(tmp_path, monkeypatch, REPORT)
    since = side if since == 'main~0' else since
    status = dispatch.main([
        '--record', 'rec.md', '--target', str(target), '--log', str(tmp_path / 'log'),
        '--resume', 'abc', f'--since={since}', '--delta', 'A fix.',
    ])
    assert status == 2
    assert message in capsys.readouterr().err
    assert not record.exists()


@pytest.mark.parametrize(('text', 'message'), [
    ('{"dispatch"', 'agent-workflow.json: '),
    ('{"dispatch": 1}', 'agent-workflow.json: the file or dispatch is not an object'),
    ('[]', 'agent-workflow.json: the file or dispatch is not an object'),
    ('{"dispatch": {"modle": "x"}}', 'agent-workflow.json: unknown key dispatch.modle'),
    ('{"dispatch": {"effort": 3}}', 'agent-workflow.json: dispatch.effort is not a string'),
    ('{}', 'agent-workflow.json: dispatch.model and dispatch.effort must name the reviewer'),
    ('{"dispatch": {"model": "m"}}', 'agent-workflow.json: dispatch.effort must name the reviewer'),
    ('{"dispatch": {"effort": "e"}}', 'agent-workflow.json: dispatch.model must name the reviewer'),
    ('{"dispatch": {"model": "", "effort": "e"}}', 'agent-workflow.json: dispatch.model must name the reviewer'),
    ('{"dispatch": {"model": "m", "effort": " "}}', 'agent-workflow.json: dispatch.effort must name the reviewer'),
])
def test_dispatch_stops_on_an_invalid_configuration(tmp_path, repo, monkeypatch, capsys, text, message):
    """A file that is not JSON, an unknown key and a value that is no string stop the dispatch unsent."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    (repo / 'agent-workflow.json').write_text(text, encoding='utf-8')
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    assert f'dispatch: {message}' in capsys.readouterr().err
    assert not record.exists()


def test_dispatch_stops_without_a_configuration(tmp_path, repo, monkeypatch, capsys):
    """No tool or skill names a model, so a target without a configuration cannot be dispatched."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    (repo / 'agent-workflow.json').unlink()
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    assert "dispatch: agent-workflow.json is missing; its dispatch object names the reviewer's model" in (
        capsys.readouterr().err
    )
    assert not record.exists()


def test_dispatch_stops_on_a_configuration_that_is_not_text(tmp_path, repo, monkeypatch, capsys):
    """A configuration file that is not UTF-8 is reported instead of raising."""
    stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    (repo / 'agent-workflow.json').write_bytes(b'\xff\xfe')
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    assert 'dispatch: agent-workflow.json: ' in capsys.readouterr().err


def test_dispatch_propagates_the_cli_status(tmp_path, repo, monkeypatch):
    """A failed CLI run is a failed dispatch, even with a partial report."""
    stub_codex(tmp_path, monkeypatch, REPORT, status=3)
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 3


def test_dispatch_gives_no_snapshot_reminder_for_a_failed_run_without_a_report(tmp_path, repo, monkeypatch, capsys):
    """A CLI failure that returned no report propagates its status without the reminder that follows a review."""
    stub_codex(tmp_path, monkeypatch, STARTED, status=3)
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 3
    assert 'snapshot' not in capsys.readouterr().err


def test_dispatch_fails_without_a_report(tmp_path, repo, monkeypatch, capsys):
    """A successful exit with no report is not a review."""
    stub_codex(tmp_path, monkeypatch, STARTED)
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 1
    error = capsys.readouterr().err
    assert 'no report' in error
    assert 'snapshot' not in error


def test_dispatch_stops_when_the_cli_is_not_logged_in(tmp_path, repo, monkeypatch, capsys):
    """A failed login check is a blocker: nothing is sent, and the message forbids a substitute."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    error = capsys.readouterr().err
    assert 'codex login status exited with 1: login state 1' in error
    assert 'This blocks the review' in error
    assert 'do not use another reviewer or model' in error
    assert not record.exists()
    assert not (tmp_path / 'log').exists()


def test_dispatch_stops_when_the_cli_is_missing(tmp_path, repo, capsys):
    """Without a codex command the dispatch reports the blocker instead of raising."""
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    error = capsys.readouterr().err
    assert 'the codex command cannot run' in error
    assert 'This blocks the review' in error


@pytest.mark.parametrize('arguments', [
    ['--record', 'r', '--log', 'l'], ['--record', 'r', '--log', 'l', '--resume', 'abc'],
    ['--record', 'r', '--log', 'l', '--boundary', 'b'], ['--record', 'r', '--log', 'l', '--purpose', 'p'],
])
def test_dispatch_requires_the_right_arguments_for_its_mode(tmp_path, monkeypatch, arguments, capsys):
    """A first assessment needs its boundary and purpose, and a follow-up its delta, before the CLI is asked."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    with pytest.raises(SystemExit) as raised:
        dispatch.main(arguments)
    assert raised.value.code == 2
    error = capsys.readouterr().err
    assert 'needs' in error
    assert 'login state' not in error
    assert not record.exists()


def test_the_script_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['dispatch', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out

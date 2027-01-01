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
    """Provide a directory whose configuration names the reviewer, with the checks of its worktree stubbed.

    The tests of the configuration, the login check and the CLI's status need no Git history, so each check of
    the reviewer worktree returns a fixed identity at this directory.
    """
    root = tmp_path / 'repo'
    root.mkdir()
    (root / 'agent-workflow.json').write_text(json.dumps(CONFIG), encoding='utf-8')
    identity = {'ROOT': str(root), 'BASE': BASE, 'TIP': TIP}
    monkeypatch.setattr(dispatch, 'worktree_gates', lambda command, target, *arguments: identity)
    return root


class Source:
    """A source checkout whose work branch holds two candidate commits after main, and a gate script that passes."""

    def __init__(self, root):
        """Create the checkout."""
        self.root = root
        root.mkdir()
        (root / 'agent-workflow.json').write_text(json.dumps(CONFIG), encoding='utf-8')
        (root / 'scripts').mkdir()
        (root / 'scripts/run-gates.sh').write_text('#!/bin/bash\nexit 0\n', encoding='utf-8')
        (root / 'scripts/run-gates.sh').chmod(0o755)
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

    def run(self, *arguments):
        """Run worktree_gates.py on the checkout and return its exit status."""
        return worktree_gates.main(['--repo', str(self.root), *arguments])

    def prepare(self, worktree, *arguments):
        """Prepare a reviewer worktree at the current tip and return its path."""
        assert self.run('prepare', str(worktree), *arguments) == 0
        return worktree

    def review(self, worktree, *arguments):
        """Prepare, start and finish a reviewer worktree, as a completed assessment does; return its path."""
        self.prepare(worktree, *arguments)
        assert self.run('start', str(worktree)) == 0
        identity = record(worktree)
        arguments = ['--root', identity['root'], '--base', identity['base'], '--tip', identity['tip']]
        assert self.run('finish', str(worktree), *arguments) == 0
        return worktree


def record(worktree):
    """Return the record that the preparation wrote in the reviewer worktree's Git directory."""
    path = Path(git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / worktree_gates.RECORD
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.fixture
def source(tmp_path):
    """Provide the source checkout."""
    return Source(tmp_path / 'source')


@pytest.fixture(autouse=True)
def no_real_codex(tmp_path, monkeypatch):
    """Keep the real Codex CLI off PATH, so that no test can reach it or the user's login."""
    tools = tmp_path / 'tools-only'
    tools.mkdir()
    # The stubs of a reviewer that changes its checkout use mv and sed.
    for name in ('git', 'bash', 'mv', 'sed'):
        found = subprocess.run(['which', name], check=True, capture_output=True, text=True).stdout.strip()
        (tools / name).symlink_to(found)
    monkeypatch.setenv('PATH', str(tools))


def stub_codex(tmp_path, monkeypatch, *events, status=0, login=0, review=''):
    """Put a ``codex`` stub first on PATH that answers the login check and records its other arguments.

    ``review`` is a shell fragment that the stub runs in its working directory before it prints the events, as a
    reviewer that changes the checkout would.
    """
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    record = tmp_path / 'codex-args'
    output = '\n'.join(json.dumps(event, ensure_ascii=False) for event in events) + '\nnot json\n'
    stub = bin_dir / 'codex'
    stub.write_text(
        '#!/bin/bash\n'
        f'if [ "$1" = login ]; then echo "login state {login}"; exit {login}; fi\n'
        f'printf "%s\\n" "$@" > {shlex.quote(str(record))}\n'
        f'printf "%s\\n" "$PWD" > {shlex.quote(str(record.with_name("codex-cwd")))}\n'
        f'{review}\n'
        f'printf "%s" {shlex.quote(output)}\n'
        f'exit {status}\n',
        encoding='utf-8',
    )
    stub.chmod(0o755)
    monkeypatch.setenv('PATH', str(bin_dir), prepend=':')
    return record


STARTED = {'type': 'thread.started', 'thread_id': 'abc'}
VERDICT = '## Adversarial Review Report\n\n### Verdict\n\nNo blocking findings'


def report(text):
    """Return the event of the reviewer's final message."""
    return {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}}


REPORT = report(VERDICT)
RECONNECTING = {'type': 'error', 'message': 'Reconnecting... 1/5 (stream disconnected before completion)'}


def finish(output):
    """Run the finish command of the dispatch's ``FINISH`` line, as the main agent does after a verdict."""
    [line] = [line for line in output.splitlines() if line.startswith('FINISH ')]
    return subprocess.run(shlex.split(line)[1:], capture_output=True, text=True, check=False)


def finished(output, target):
    """Assert that the dispatch left the worktree unmarked, and that its finish command then marks it."""
    assert 'reviewed' not in record(target)
    done = finish(output)
    assert done.returncode == 0, done.stderr
    assert record(target)['reviewed'] is True
FIRST = ['--record', 'rec.md', '--boundary', 'tasks/open/T1.md', '--purpose', 'Do a thing.']


def test_dispatch_names_the_range_of_the_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """On a clean branch with two candidate commits, the prompt names a range whose diff holds both."""
    target = source.prepare(tmp_path / 'reviewer')
    capsys.readouterr()
    arguments_file = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    log = tmp_path / 'log.jsonl'
    with patch.object(dispatch.subprocess, 'run', wraps=subprocess.run) as run:
        status = dispatch.main([*FIRST, '--target', str(target), '--log', str(log)])
    # An open non-terminal stdin makes the CLI wait for more prompt text instead of starting.
    [cli] = [call for call in run.call_args_list if call.args[0][:2] == ['codex', 'exec']]
    assert cli.kwargs['stdin'] is subprocess.DEVNULL
    arguments = arguments_file.read_text(encoding='utf-8')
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
    assert '--effort\nhigh\n' in arguments
    assert f'Read {target}/.agents/skills/adversarial-review/SKILL.md and perform step 3' in arguments
    assert "under the skill's rules.\n" in arguments
    assert 'Do not rerun passing gates or hash-matched mutation evidence' in arguments
    assert 'Accepted boundary: tasks/open/T1.md\n' in arguments
    output = capsys.readouterr()
    assert output.out.startswith(f'REVIEWER gpt-6.2-sol high\nSESSION abc\n{VERDICT}\nFINISH ')
    assert output.err == ''
    assert 'thread.started' in log.read_text(encoding='utf-8')
    # The worktree was started before the CLI ran, and only the main agent's finish marks it.
    assert record(target)['started'] is True
    finished(output.out, target)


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
    assert '--effort\nhigh\n' in arguments
    assert f'Read {repo}/docs/REVIEW.md and perform step 3' in arguments
    assert "under the skill's rules. Never call the bank.\n" in arguments
    assert 'the dispatch arguments are model-x and high' in arguments
    assert 'untracked' not in arguments
    assert 'Unrelated paths' not in arguments
    assert 'gpt-6.2-sol' not in arguments


def test_dispatch_resumes_the_recorded_reviewer_from_the_previously_reviewed_tip(
    tmp_path, source, monkeypatch, capsys,
):
    """After several fix commits, the follow-up names the entire delta from the tip that the reviewer assessed."""
    first = source.review(tmp_path / 'first')
    earlier = source.head()
    source.commit('fix-one.txt', 'fix\n')
    tip = source.commit('fix-two.txt', 'fix\n')
    target = source.prepare(tmp_path / 'second', '--previous', str(first))
    record_file = stub_codex(tmp_path, monkeypatch, REPORT)
    status = dispatch.main([
        '--record', 'rec.md', '--target', str(target), '--log', str(tmp_path / 'log'),
        '--resume', 'abc', '--delta', 'Two fixes.',
    ])
    lines = record_file.read_text(encoding='utf-8').splitlines()
    assert status == 0
    assert lines[:2] == ['exec', 'resume']
    assert 'abc' in lines
    assert 'gpt-6.2-sol' in lines
    prompt = '\n'.join(lines)
    assert f'the commits from base {source.base} to tip {tip}, in the reviewer worktree {target}.' in prompt
    assert f'the diff of git diff {earlier} {tip}: Two fixes.' in prompt
    assert 'Do not rerun passing gates or hash-matched mutation evidence' in prompt
    assert git(target, 'diff', '--name-only', earlier, tip).split() == ['fix-one.txt', 'fix-two.txt']
    finished(capsys.readouterr().out, target)


def test_dispatch_refuses_a_follow_up_without_a_previous_tip(tmp_path, source, monkeypatch, capsys):
    """A worktree prepared without --previous gives the follow-up no tip to start the delta from."""
    target = source.prepare(tmp_path / 'reviewer')
    record_file = stub_codex(tmp_path, monkeypatch, REPORT)
    status = dispatch.main([
        '--record', 'rec.md', '--target', str(target), '--log', str(tmp_path / 'log'), '--resume', 'abc',
        '--delta', 'A fix.',
    ])
    assert status == 2
    assert 'holds no previous tip; prepare the follow-up with worktree_gates.py prepare --previous' in (
        capsys.readouterr().err
    )
    assert not record_file.exists()
    assert 'started' not in record(target)


def equal_tip(source, tmp_path):
    """Review the tip, and name it as the previous tip of a follow-up at the same tip."""
    return source.review(tmp_path / 'first')


def unrelated_tip(source, tmp_path):
    """Review a tip on another branch from main."""
    git(source.root, 'switch', '-q', '-c', 'other', 'main')
    source.commit('other.txt', 'other\n')
    other = source.review(tmp_path / 'first')
    git(source.root, 'switch', '-q', 'work')
    return other


def unreviewed_intermediate_tip(source, tmp_path):
    """Review the tip, add a fix, and prepare and start a worktree at the fix that no review finished."""
    source.review(tmp_path / 'first')
    source.commit('fix-one.txt', 'fix\n')
    intermediate = source.prepare(tmp_path / 'intermediate')
    assert source.run('start', str(intermediate)) == 0
    source.commit('fix-two.txt', 'fix\n')
    return intermediate


@pytest.mark.parametrize(('previous', 'message'), [
    (equal_tip, 'is not a strict ancestor of the tip'),
    (unrelated_tip, 'is not a strict ancestor of the tip'),
    (unreviewed_intermediate_tip, 'no reviewer assessed the reviewer worktree at'),
], ids=['equal', 'unrelated', 'intermediate'])
def test_a_wrong_previous_tip_stops_the_follow_up_before_any_dispatch(
    tmp_path, source, monkeypatch, capsys, previous, message,
):
    """Each wrong previous tip is refused by the preparation, so no reviewer worktree exists and nothing is sent."""
    earlier = previous(source, tmp_path)
    capsys.readouterr()
    target = tmp_path / 'second'
    assert source.run('prepare', str(target), '--previous', str(earlier)) == 2
    assert message in capsys.readouterr().err
    assert not target.exists()
    record_file = stub_codex(tmp_path, monkeypatch, REPORT)
    status = dispatch.main([
        '--record', 'rec.md', '--target', str(target), '--log', str(tmp_path / 'log'), '--resume', 'abc',
        '--delta', 'A fix.',
    ])
    assert status == 2
    assert not record_file.exists()


def test_dispatch_uses_the_root_of_a_subdirectory_target(tmp_path, source, monkeypatch, capsys):
    """A subdirectory with its own configuration still dispatches with the root's configuration, at the root."""
    source.commit('sub/agent-workflow.json', json.dumps({'dispatch': {'model': 'model-sub', 'effort': 'low'}}))
    target = source.prepare(tmp_path / 'reviewer')
    record_file = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(target / 'sub'), '--log', str(tmp_path / 'log')]) == 0
    arguments = record_file.read_text(encoding='utf-8')
    assert '--model\ngpt-6.2-sol\n' in arguments
    assert 'model-sub' not in arguments
    assert f'Repository: the reviewer worktree {target}, a fresh checkout of the tip.\n' in arguments
    assert f'Read {target}/.agents/skills/adversarial-review/SKILL.md' in arguments
    assert record_file.with_name('codex-cwd').read_text(encoding='utf-8') == f'{target}\n'
    finished(capsys.readouterr().out, target)


def substitute(source, tmp_path):
    """Prepare a second clean worktree at a later tip, which the reviewer then moves into the target's place."""
    source.commit('later.txt', 'later\n')
    other = source.prepare(tmp_path / 'other')
    return f'mv "$PWD" "$PWD.gone" && mv {shlex.quote(str(other))} "$PWD.gone/../reviewer"'


def change_base(source, tmp_path):
    """Rewrite the base of the record, as a substituted worktree with another base at the same tip would hold."""
    # The attached suffix is the one in-place form that both GNU sed and the BSD sed of macOS accept.
    return f'sed -i.bak "s/{source.base}/{"0" * 40}/" "$(git rev-parse --absolute-git-dir)/{worktree_gates.RECORD}"'


def move_tip(source, tmp_path):
    """Commit in the reviewer worktree."""
    return 'git -c user.name=r -c user.email=r@example.invalid commit -q --allow-empty -m reviewer'


def dirty(source, tmp_path):
    """Edit a tracked file of the reviewer worktree."""
    return 'echo edited > one.txt'


@pytest.mark.parametrize(('review', 'message'), [
    (substitute, 'the reviewer worktree was prepared at'),
    (change_base, f'holds the candidate from {"0" * 40} to'),
    (move_tip, 'the reviewer worktree changed after the preparation'),
    (dirty, 'the reviewer worktree changed after the preparation'),
], ids=['substituted', 'changed-base', 'moved-tip', 'dirty'])
def test_dispatch_refuses_a_verdict_on_another_candidate(tmp_path, source, monkeypatch, capsys, review, message):
    """A report on a worktree that is no longer the prepared candidate is not accepted, and it is not marked."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, STARTED, REPORT, review=review(source, tmp_path))
    capsys.readouterr()
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 1
    output = capsys.readouterr()
    assert output.out == f'REVIEWER gpt-6.2-sol high\nSESSION abc\n{VERDICT}\n'
    assert message in output.err
    assert 'The report is not a verdict on the prepared candidate. Do not accept it' in output.err
    assert not record(target).get('reviewed')


@pytest.mark.parametrize('text', [
    '### Verdict\n\nNo blocking findings',
    '### Verdict\n\nReview blocked: the scratch copy could not be made',
    'Review blocked: no copy.\n\n```\n### Verdict\n\nNo blocking findings',
], ids=['clean', 'blocked', 'unclosed-fence'])
def test_dispatch_never_marks_the_worktree_whatever_the_report_says(tmp_path, source, monkeypatch, capsys, text):
    """Only the main agent reads the verdict, so no report can make a worktree start the delta of a follow-up."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, STARTED, report(text))
    capsys.readouterr()
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 0
    assert capsys.readouterr().err == ''
    assert record(target)['started'] is True
    assert 'reviewed' not in record(target)
    assert source.run('prepare', str(tmp_path / 'follow-up'), '--previous', str(target)) == 2


@pytest.mark.parametrize(('options', 'model', 'effort'), [
    (['--model', 'other-model', '--effort', 'medium'], 'other-model', 'medium'),
    (['--model', 'other-model'], 'other-model', 'high'),
    (['--effort', 'medium'], 'gpt-6.2-sol', 'medium'),
], ids=['both', 'model', 'effort'])
def test_the_user_can_select_another_reviewer_for_one_run(
    tmp_path, source, monkeypatch, capsys, options, model, effort,
):
    """An option replaces its configured value in the command, the prompt and the report, and changes no file."""
    target = source.prepare(tmp_path / 'reviewer')
    calls = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    capsys.readouterr()
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log'), *options]) == 0
    assert capsys.readouterr().out.startswith(f'REVIEWER {model} {effort}\nSESSION abc\n')
    arguments = calls.read_text(encoding='utf-8').splitlines()
    assert arguments[arguments.index('--model') + 1] == model
    assert arguments[arguments.index('--effort') + 1] == effort
    assert f'the dispatch arguments are {model} and {effort}.' in calls.read_text(encoding='utf-8')
    assert dispatch.load_config(target) == dispatch.Config('gpt-6.2-sol', 'high')


def test_a_follow_up_uses_the_selected_reviewer(tmp_path, source, monkeypatch, capsys):
    """A resumed session takes the options too, because each run reads the configuration again."""
    previous = source.review(tmp_path / 'previous')
    source.commit('three.txt', 'three\n')
    target = source.prepare(tmp_path / 'follow-up', '--previous', str(previous))
    calls = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    capsys.readouterr()
    assert dispatch.main([
        '--record', 'rec.md', '--resume', 'abc', '--delta', 'A fix.', '--target', str(target),
        '--log', str(tmp_path / 'log'), '--model', 'other-model', '--effort', 'medium',
    ]) == 0
    arguments = calls.read_text(encoding='utf-8').splitlines()
    assert arguments[:2] == ['exec', 'resume']
    assert arguments[arguments.index('--model') + 1] == 'other-model'
    assert arguments[arguments.index('--effort') + 1] == 'medium'


@pytest.mark.parametrize('option', ['--model', '--effort'])
def test_a_blank_reviewer_option_is_refused(tmp_path, source, monkeypatch, capsys, option):
    """A blank value, such as from an unset shell variable, never reaches the CLI."""
    target = source.prepare(tmp_path / 'reviewer')
    calls = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    with pytest.raises(SystemExit) as stop:
        dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log'), option, ' '])
    assert stop.value.code == 2
    assert f'{option} must not be blank' in capsys.readouterr().err
    assert not calls.exists()


def test_retry_requires_a_fresh_worktree_after_a_finished_review(tmp_path, source, monkeypatch):
    """A retry cannot inherit a prior verdict, even if the new reviewer returns a blocked report."""
    previous = source.review(tmp_path / 'previous')
    original = record(previous)
    calls = stub_codex(tmp_path, monkeypatch, STARTED, report('### Verdict\nReview blocked'))
    log = str(tmp_path / 'events')
    assert dispatch.main([*FIRST, '--target', str(previous), '--log', log]) == 2
    assert not calls.exists()
    assert record(previous) == original

    fresh = source.prepare(tmp_path / 'fresh')
    assert dispatch.main([*FIRST, '--target', str(fresh), '--log', log]) == 0
    assert calls.exists()
    assert not record(fresh).get('reviewed')


def test_dispatch_stops_when_the_start_fails(tmp_path, repo, monkeypatch, capsys):
    """A worktree that start refuses is never handed to the CLI."""
    def check(command, target, *arguments):
        if command == 'start':
            raise ValueError('worktree_gates: start refused')
        return {'ROOT': str(repo), 'BASE': BASE, 'TIP': TIP}

    monkeypatch.setattr(dispatch, 'worktree_gates', check)
    record_file = stub_codex(tmp_path, monkeypatch, STARTED, REPORT)
    assert dispatch.main([*FIRST, '--target', str(repo), '--log', str(tmp_path / 'log')]) == 2
    assert 'dispatch: worktree_gates: start refused' in capsys.readouterr().err
    assert not record_file.exists()


@pytest.mark.parametrize(('text', 'message'), [
    ('{"dispatch"', 'agent-workflow.json: '),
    ('{"dispatch": 1}', 'agent-workflow.json: the file or dispatch is not an object'),
    ('[]', 'agent-workflow.json is not a JSON object'),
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


@pytest.mark.parametrize('events', [(STARTED,), (STARTED, REPORT)], ids=['no-report', 'partial-report'])
def test_a_failed_run_is_never_finished(tmp_path, source, monkeypatch, events):
    """A failed CLI run assessed nothing, so the worktree is not marked as reviewed."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, *events, status=3)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 3
    assert record(target)['started'] is True
    assert 'reviewed' not in record(target)


@pytest.mark.parametrize(('events', 'status', 'expected', 'cause'), [
    ((RECONNECTING, {'type': 'turn.failed', 'error': {'message': 'blocked by policy'}}), 1, 1, 'blocked by policy'),
    (({'type': 'turn.failed', 'error': {'message': 'blocked by policy'}},), 0, 1, 'blocked by policy'),
    (({'type': 'turn.failed', 'error': {'message': 'blocked\u2028by policy'}},), 0, 1, 'blocked\u2028by policy'),
    (({'type': 'turn.failed', 'error': None},), 0, 1, 'none given'),
    (({'type': 'error', 'message': 'no such thread'},), 3, 3, 'no such thread'),
    ((), 3, 3, 'none given'),
], ids=[
    'failed-turn', 'failed-turn-exit-0', 'failed-turn-line-separator', 'failed-turn-no-message', 'failed-cli',
    'failed-cli-no-message',
])
def test_dispatch_names_the_cause_of_a_failed_review(
    tmp_path, source, monkeypatch, capsys, events, status, expected, cause,
):
    """A failed turn or CLI gives no verdict: the cause is named, and no interim remark stands in for a report."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, STARTED, report('I am still reading.'), *events, status=status)
    log = tmp_path / 'log'
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(log)]) == expected
    output = capsys.readouterr()
    assert output.out.splitlines()[-1] == 'SESSION abc'  # neither the remark nor a FINISH line follows
    assert 'the review gave no verdict' in output.err
    assert f'Cause: {cause}\n' in output.err
    assert str(log) in output.err
    assert 'ask for direction' in output.err
    assert 'reviewed' not in record(target)


def test_dispatch_accepts_a_report_after_a_reconnection(tmp_path, source, monkeypatch, capsys):
    """The CLI reports a reconnection as an error event, which does not fail a turn that then succeeds."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, STARTED, RECONNECTING, REPORT)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 0
    output = capsys.readouterr()
    assert VERDICT in output.out
    assert output.err == ''
    finished(output.out, target)


def test_dispatch_fails_without_a_report(tmp_path, source, monkeypatch, capsys):
    """A successful exit with no report is not a review, so the worktree is not marked as reviewed."""
    target = source.prepare(tmp_path / 'reviewer')
    stub_codex(tmp_path, monkeypatch, STARTED)
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 1
    assert 'dispatch: the reviewer returned no report' in capsys.readouterr().err
    assert 'reviewed' not in record(target)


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


def dry_run(target, *arguments):
    """Run ``--dry-run`` on the target, and return its status and the ``codex`` commands that it started.

    The test's ``codex`` stub fails its login check, so a dry run that asked the CLI anything could not succeed.
    """
    with patch.object(dispatch.subprocess, 'run', wraps=subprocess.run) as run:
        status = dispatch.main([*arguments, '--target', str(target), '--dry-run'])
    return status, [call.args[0] for call in run.call_args_list if call.args[0][0] == 'codex']


def sent_prompt(arguments_file):
    """Return the prompt of the recorded CLI run, which is its last argument and may span several lines."""
    lines = arguments_file.read_text(encoding='utf-8').splitlines()
    return '\n'.join(lines[lines.index('--json') + 1:])


def test_dry_run_prints_the_first_prompt_without_the_cli_or_a_start(tmp_path, source, monkeypatch, capsys):
    """The dry run prints the prompt that a dispatch then sends. It runs no CLI command and starts no worktree."""
    target = source.prepare(tmp_path / 'reviewer')
    capsys.readouterr()
    arguments_file = stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    status, codex = dry_run(target, *FIRST)
    output = capsys.readouterr()
    assert (status, codex, output.err) == (0, [], '')
    assert f'Candidate: the commits from base {source.base} to tip {source.head()}' in output.out
    assert not arguments_file.exists()
    assert 'started' not in record(target)
    # Once the login passes, the real dispatch of the same worktree sends exactly the printed prompt.
    stub = tmp_path / 'bin' / 'codex'
    stub.write_text(stub.read_text(encoding='utf-8').replace('exit 1; fi', 'exit 0; fi', 1), encoding='utf-8')
    assert dispatch.main([*FIRST, '--target', str(target), '--log', str(tmp_path / 'log')]) == 0
    assert sent_prompt(arguments_file) + '\n' == output.out
    assert record(target)['started'] is True


def test_dry_run_prints_the_follow_up_prompt_from_the_previous_tip(tmp_path, source, monkeypatch, capsys):
    """A follow-up's dry run names the delta from the previous tip that the preparation recorded."""
    first = source.review(tmp_path / 'first')
    earlier = source.head()
    tip = source.commit('fix.txt', 'fix\n')
    target = source.prepare(tmp_path / 'second', '--previous', str(first))
    capsys.readouterr()
    stub_codex(tmp_path, monkeypatch, REPORT, login=1)
    status, codex = dry_run(target, '--record', 'rec.md', '--resume', 'abc', '--delta', 'A fix.')
    expected = dispatch.follow_up_prompt(target, source.base, tip, earlier, 'rec.md', 'A fix.')
    assert (status, codex, capsys.readouterr().out) == (0, [], expected + '\n')
    assert f'git diff {earlier} {tip}: A fix.' in expected
    assert 'started' not in record(target)


def test_dry_run_stops_on_a_target_that_is_no_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """The dry run checks the worktree as a dispatch does, and prints no prompt for an unprepared checkout."""
    stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    status, codex = dry_run(source.root, *FIRST)
    output = capsys.readouterr()
    assert (status, codex, output.out) == (2, [], '')
    assert 'is not a reviewer worktree that this tool prepared' in output.err


def test_dry_run_stops_on_an_invalid_configuration(tmp_path, repo, monkeypatch, capsys):
    """A configuration that a dispatch refuses also stops the dry run before any prompt."""
    (repo / 'agent-workflow.json').write_text('{"dispatch": {"model": "m"}}', encoding='utf-8')
    status, codex = dry_run(repo, *FIRST)
    output = capsys.readouterr()
    assert (status, codex, output.out) == (2, [], '')
    assert 'dispatch.effort must name the reviewer' in output.err


def test_dry_run_stops_on_a_finished_reviewer_worktree(tmp_path, source, monkeypatch, capsys):
    """A finished reviewer worktree is refused by --dry-run just as a real dispatch refuses it."""
    finished = source.review(tmp_path / 'finished')
    capsys.readouterr()
    stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    status, codex = dry_run(finished, *FIRST)
    output = capsys.readouterr()
    assert (status, codex, output.out) == (2, [], '')
    assert 'already holds a finished review' in output.err


@pytest.mark.parametrize('arguments', [
    ['--record', 'r', '--log', 'l'],
    ['--record', 'r', '--log', 'l', '--resume', 'abc'],
    ['--record', 'r', '--log', 'l', '--boundary', 'b'],
    ['--record', 'r', '--log', 'l', '--purpose', 'p'],
    ['--record', 'r', '--boundary', 'b', '--purpose', 'p'],
    ['--record', 'r', '--log', 'l', '--resume', 'abc', '--delta', 'd', '--boundary', 'b'],
    ['--record', 'r', '--log', 'l', '--resume', 'abc', '--delta', 'd', '--purpose', 'p'],
    ['--record', 'r', '--log', 'l', '--resume', 'abc', '--delta', 'd', '--scope', 's'],
    ['--record', 'r', '--log', 'l', '--boundary', 'b', '--purpose', 'p', '--delta', 'd'],
])
def test_dispatch_requires_the_right_arguments_for_its_mode(tmp_path, monkeypatch, arguments, capsys):
    """A first assessment and a follow-up reject missing or conflicting flags before the CLI is asked."""
    record = stub_codex(tmp_path, monkeypatch, STARTED, REPORT, login=1)
    with pytest.raises(SystemExit) as raised:
        dispatch.main(arguments)
    assert raised.value.code == 2
    error = capsys.readouterr().err
    assert 'needs' in error or 'takes no' in error
    assert 'login state' not in error
    assert not record.exists()


def test_the_script_runs_as_a_program(monkeypatch, capsys):
    """The entry point runs the command line; --help exits cleanly."""
    monkeypatch.setattr(sys, 'argv', ['dispatch', '--help'])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert raised.value.code == 0
    assert 'usage' in capsys.readouterr().out

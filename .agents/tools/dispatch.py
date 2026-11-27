#!/usr/bin/env python3
"""Dispatch the adversarial reviewer through the Codex CLI, or continue a recorded one.

The target is a reviewer worktree that ``worktree_gates.py prepare`` made. Before anything is sent, the
tool runs ``worktree_gates.py verify`` on it, and the prompt names the base and the tip that its record
holds. A follow-up names the earlier tip with ``--since``, which must be an ancestor of the tip, so the
delta is the diff between the two tips. Standard input is closed, because the CLI otherwise waits for
more prompt text. The raw event stream goes to
``--log``; the session ID and the reviewer's report are printed, followed by a reminder on standard
error to compare integrity snapshots before any edit. A missing CLI or login stops the dispatch
before anything is sent. A task group passes ``--boundary`` once for each task.

Configuration: the ``dispatch`` object of ``agent-workflow.json`` at the root of the target. Every
value is a string.

    {"dispatch": {
        "model": "gpt-6.2-sol",
        "effort": "high",
        "skill": ".agents/skills/adversarial-review/SKILL.md",
        "safety": "Never contact the live service."
    }}

``model`` and ``effort`` name the reviewer's model and reasoning effort. They are required, because the
configuration is the only place that names them. ``skill`` is the path of the review skill, and the
example shows its default. ``safety`` is a project rule that the first prompt states, and its default
is none.

The tool needs Python 3.9 or later, Git and the Codex CLI. It uses only the standard library.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

CONFIG_FILE = 'agent-workflow.json'
# The installed copy beside this tool: both are synced to the same place in every project.
WORKTREE_GATES = Path(__file__).resolve().parents[1] / 'skills/adversarial-review/references/worktree_gates.py'
_COMMIT = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')
_RULES = (
    'The repository is read-only for you; run anything that needs writable state in a disposable scratch copy '
    "under the skill's rules."
)


_COMPARE_FIRST = (
    'Next, before you edit anything: take a new integrity snapshot and compare it with the one taken before this '
    'dispatch. An edit made first hides any change the reviewer made.'
)


_BLOCKED = (
    'This blocks the review. Report it to the user and ask for direction. Do not install a plugin, do not use '
    'another reviewer or model, and do not claim a verdict.'
)


@dataclass(frozen=True)
class Config:
    """The settings of one target.

    Attributes:
        model: The reviewer's model.
        effort: The reviewer's reasoning effort.
        skill: The path of the review skill, relative to the target.
        safety: A project rule that every prompt for a first assessment states, or an empty string.
    """

    model: str
    effort: str
    skill: str = '.agents/skills/adversarial-review/SKILL.md'
    safety: str = ''


def load_config(target: Path) -> Config:
    """Return the settings in the target's configuration file.

    The other objects of the file belong to other tools, and they are not read.

    Raises:
        ValueError: If the file is missing or is not valid JSON, a key is unknown or is not a string, or the
            model or the effort is missing or blank.
    """
    path = target / CONFIG_FILE
    if not path.is_file():
        raise ValueError(f'{CONFIG_FILE} is missing; its dispatch object names the reviewer\'s model and effort')
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f'{CONFIG_FILE}: {error}') from error
    table = document.get('dispatch', {}) if isinstance(document, dict) else None
    if not isinstance(table, dict):
        raise ValueError(f'{CONFIG_FILE}: the file or dispatch is not an object')
    known = {field.name for field in dataclasses.fields(Config)}
    for key, value in table.items():
        if key not in known:
            raise ValueError(f'{CONFIG_FILE}: unknown key dispatch.{key}')
        if not isinstance(value, str):
            raise ValueError(f'{CONFIG_FILE}: dispatch.{key} is not a string')
    missing = [key for key in ('model', 'effort') if not table.get(key, '').strip()]
    if missing:
        raise ValueError(f'{CONFIG_FILE}: dispatch.{" and dispatch.".join(missing)} must name the reviewer')
    return Config(**table)


def login_problem() -> str | None:
    """Return why the Codex CLI cannot be used, or None when it is installed and logged in."""
    try:
        done = subprocess.run(['codex', 'login', 'status'], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError as error:
        return f'the codex command cannot run ({error.strerror})'
    if done.returncode != 0:
        return f'codex login status exited with {done.returncode}: {(done.stdout + done.stderr).strip()}'
    return None


def reviewed_range(target: Path) -> tuple[str, str]:
    """Return the base and the tip of a reviewer worktree, after ``worktree_gates.py verify`` checked it.

    Raises:
        ValueError: If the target is not a prepared reviewer worktree, or it changed after the preparation.
    """
    done = subprocess.run(
        [sys.executable, str(WORKTREE_GATES), 'verify', str(target)], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, check=False,
    )
    lines = done.stdout.splitlines()
    if done.returncode != 0 or len(lines) != 2:
        raise ValueError(done.stderr.strip() or f'worktree_gates.py verify exited with {done.returncode}')
    found = [line.split(' ', 1) for line in lines]
    if [label for label, _ in found] != ['BASE', 'TIP'] or not all(_COMMIT.fullmatch(value) for _, value in found):
        raise ValueError(f'worktree_gates.py verify printed no range: {done.stdout!r}')
    return found[0][1], found[1][1]


def earlier_tip(target: Path, since: str, tip: str) -> str:
    """Return the full hash of the earlier tip of a follow-up, which must precede the current tip.

    Raises:
        ValueError: If ``since`` names no commit, is the tip itself, or is not an ancestor of the tip.
    """
    if since.startswith('-'):
        raise ValueError(f'--since {since!r} is not a revision')
    done = subprocess.run(
        ['git', '-C', str(target), 'rev-parse', '--verify', '--quiet', f'{since}^{{commit}}'],
        capture_output=True, text=True, check=False,
    )
    earlier = done.stdout.strip()
    if done.returncode != 0:
        raise ValueError(f'--since {since} names no commit')
    ancestor = subprocess.run(
        ['git', '-C', str(target), 'merge-base', '--is-ancestor', earlier, tip], capture_output=True, check=False,
    )
    if earlier == tip or ancestor.returncode != 0:
        raise ValueError(f'--since {since} is not an earlier tip of {tip}; a fix is a new commit on the branch')
    return earlier


def first_prompt(
    target: Path, base: str, tip: str, boundaries: list[str], record: str, purpose: str, scope: str,
    config: Config,
) -> str:
    """Return the prompt for a first assessment, supplying only what the review skill allows.

    A task group has one accepted boundary for each task, and the prompt names them all.
    """
    label = 'Accepted boundary' if len(boundaries) == 1 else 'Accepted boundaries'
    accepted = ', '.join(boundaries)
    rules = f'{_RULES} {config.safety}'.rstrip()
    identity = (
        'Your CLI cannot observe its own model or effort; the dispatch arguments are '
        f"{config.model} and {config.effort}. Return the skill's report as your final message."
    )
    return (
        f'Read {target / config.skill} and perform step 3 (Investigate and report) as the independent reviewer. '
        f'{rules}\n\n'
        f'Repository: the reviewer worktree {target}, a fresh checkout of the tip.\n'
        f'Candidate: the commits from base {base} to tip {tip}, the diff of git diff {base} {tip}.\n'
        f'In-scope paths: {scope}.\nPurpose: {purpose}\n{label}: {accepted}\n'
        f'Working record with the gate results and mutation evidence: {record}\n\n{identity}'
    )


def follow_up_prompt(target: Path, base: str, tip: str, since: str, record: str, delta: str) -> str:
    """Return the prompt for a follow-up on a recorded reviewer's earlier assessment of the tip ``since``."""
    return (
        f'Follow-up on the same rules. The candidate is now the commits from base {base} to tip {tip}, in the '
        f'reviewer worktree {target}. The delta since your last assessment is the diff of git diff {since} {tip}: '
        f'{delta}\nEvidence: {record}\n'
        'Assess the delta and your earlier findings, and return an updated report and verdict.'
    )


def codex_command(prompt: str, session: str | None, config: Config) -> list[str]:
    """Return the Codex CLI command for a first assessment, or for resuming ``session``."""
    options = [
        '--dangerously-bypass-approvals-and-sandbox', '--model', config.model,
        '-c', f'model_reasoning_effort="{config.effort}"', '--json',
    ]
    if session is None:
        return ['codex', 'exec', *options, prompt]
    return ['codex', 'exec', 'resume', *options, session, prompt]


def parse_events(lines: list[str]) -> tuple[str | None, str | None]:
    """Return the session ID and the last agent message from the CLI's JSON event lines."""
    session = report = None
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get('type') == 'thread.started':
            session = event.get('thread_id')
        item = event.get('item') or {}
        if item.get('type') == 'agent_message':
            report = item.get('text')
    return session, report


def main(argv: list[str] | None = None) -> int:
    """Dispatch the reviewer and print its session ID and report.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        The CLI's exit status, one if it succeeded without returning a report, or two if the target is not
        an unchanged reviewer worktree, the CLI is missing or not logged in, or the configuration is invalid.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        '--target', type=Path, default=Path.cwd(), help='the reviewer worktree that worktree_gates.py prepare made',
    )
    parser.add_argument('--record', required=True, help='the working record holding the evidence')
    parser.add_argument('--log', type=Path, required=True, help="where to write the CLI's raw events")
    parser.add_argument(
        '--boundary', action='append', default=[],
        help="an accepted boundary; required for a first assessment; repeat it for each task of a group",
    )
    parser.add_argument('--purpose', help='the purpose in a few sentences; required for a first assessment')
    parser.add_argument('--scope', default='every path that the range changes', help='the in-scope paths')
    parser.add_argument('--resume', metavar='SESSION', help='continue this recorded reviewer')
    parser.add_argument('--since', metavar='TIP', help='the tip of the earlier assessment; required with --resume')
    parser.add_argument('--delta', help='what changed; required with --resume')
    args = parser.parse_args(argv)
    # The arguments are checked first, so that a wrong command line never reaches the CLI.
    if args.resume and not (args.delta and args.since):
        parser.error('--resume needs --since and --delta')
    if not args.resume and not (args.boundary and args.purpose):
        parser.error('a first assessment needs --boundary and --purpose')
    target = args.target.resolve()
    try:
        if args.log.resolve().is_relative_to(target):
            # Writing the log would change the reviewer worktree after its verification.
            raise ValueError(f'--log {args.log} lies inside the reviewer worktree; name a path outside it')
        base, tip = reviewed_range(target)
        since = earlier_tip(target, args.since, tip) if args.resume else ''
        config = load_config(target)
    except ValueError as error:
        print(f'dispatch: {error}', file=sys.stderr)
        return 2
    problem = login_problem()
    if problem is not None:
        print(f'dispatch: {problem}. {_BLOCKED}', file=sys.stderr)
        return 2
    if args.resume:
        prompt = follow_up_prompt(target, base, tip, since, args.record, args.delta)
    else:
        prompt = first_prompt(target, base, tip, args.boundary, args.record, args.purpose, args.scope, config)
    with args.log.open('w', encoding='utf-8') as log:
        status = subprocess.run(
            codex_command(prompt, args.resume, config), cwd=target, stdin=subprocess.DEVNULL, stdout=log,
        ).returncode
    session, report = parse_events(args.log.read_text(encoding='utf-8').splitlines())
    print(f'SESSION {session}')
    print(report)
    if status == 0 and report is None:
        print('dispatch: the reviewer returned no report', file=sys.stderr)
        return 1
    if report is not None:
        print(f'dispatch: {_COMPARE_FIRST}', file=sys.stderr)
    return status


if __name__ == '__main__':
    sys.exit(main())

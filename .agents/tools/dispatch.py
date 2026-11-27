#!/usr/bin/env python3
"""Dispatch the adversarial reviewer through the Codex CLI, or continue a recorded one.

The target is a reviewer worktree that ``worktree_gates.py prepare`` made. Before anything is sent, the
tool runs ``worktree_gates.py verify`` on it. The configuration, the prompt's paths and the reviewer's working
directory all use the root that it prints, and the prompt names the base and the tip of the record. A follow-up
needs a worktree that ``prepare --previous`` made, and its delta is the diff from the previous tip that the
record holds to the new tip.

``worktree_gates.py start`` runs immediately before the CLI. After a report whose verdict assesses the
candidate, ``worktree_gates.py finish`` checks the worktree against the root, the base and the tip of the
prompt. If it fails, the verdict belongs to no verified candidate, and the tool says so and exits 1. A report
whose verdict is ``Review blocked``, or that has no single ``### Verdict`` heading line outside its code fences,
assessed nothing: the tool exits 1 and leaves the worktree unmarked, so it cannot start the delta of a
follow-up. Standard input is closed, because the CLI otherwise waits for more prompt text. The raw event stream
goes to ``--log``, and the session ID and the reviewer's report are printed. A missing CLI or login stops the
dispatch before anything is sent. A task group passes ``--boundary`` once for each task.

Configuration: the ``dispatch`` object of ``agent-workflow.json`` at the root of the reviewer worktree. Every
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
_RULES = (
    'The repository is read-only for you; run anything that needs writable state in a disposable scratch copy '
    "under the skill's rules."
)



_NOT_ACCEPTED = (
    'The report is not a verdict on the prepared candidate. Do not accept it: prepare a new reviewer worktree and '
    'dispatch again.'
)


# The verdicts of the review skill's report that assess the candidate. "Review blocked" is the third.
_ASSESSED = re.compile(r'(?:No blocking findings|\d+ blocking findings?)\b')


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


def worktree_gates(command: str, target: Path, *arguments: str) -> dict[str, str]:
    """Run ``worktree_gates.py`` ``verify``, ``start`` or ``finish`` on the target and return the printed fields.

    The fields are ``ROOT``, ``BASE``, ``TIP`` and, for a follow-up, ``PREVIOUS``.

    Raises:
        ValueError: If the target is not a prepared reviewer worktree, it changed after the preparation, or
            ``finish`` found another candidate or a worktree that was never started.
    """
    done = subprocess.run(
        [sys.executable, str(WORKTREE_GATES), command, str(target), *arguments], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, check=False,
    )
    if done.returncode != 0:
        raise ValueError(done.stderr.strip() or f'worktree_gates.py {command} exited with {done.returncode}')
    return dict(line.split(' ', 1) for line in done.stdout.splitlines())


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


def follow_up_prompt(target: Path, base: str, tip: str, previous: str, record: str, delta: str) -> str:
    """Return the prompt for a follow-up on a recorded reviewer's assessment of the tip ``previous``."""
    return (
        f'Follow-up on the same rules. The candidate is now the commits from base {base} to tip {tip}, in the '
        f'reviewer worktree {target}. The delta since your last assessment is the diff of git diff {previous} {tip}: '
        f'{delta}\nEvidence: {record}\n'
        'Assess the delta and your earlier findings, and return an updated report and verdict.'
    )


def assessed(report: str) -> bool:
    """Return whether the report's verdict assesses the candidate.

    The verdict is the first non-blank line after the report's one ``### Verdict`` heading line. A heading inside a
    code fence, or the words inside a sentence, are quotations and do not count. A ``Review blocked`` verdict, a
    report without the heading and a report with two such headings are no assessment of the candidate.
    """
    headings, fenced = [], False
    lines = report.splitlines()
    for number, line in enumerate(lines):
        if line.lstrip().startswith(('```', '~~~')):
            fenced = not fenced
        elif not fenced and line.strip() == '### Verdict':
            headings.append(number)
    if len(headings) != 1:
        return False
    verdict = [line.strip() for line in lines[headings[0] + 1:] if line.strip()]
    return bool(verdict and _ASSESSED.match(verdict[0]))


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
        The CLI's exit status. One if it succeeded without a report, or if the reviewer worktree failed its check
        after the report. Two if the target is not an unchanged reviewer worktree, a follow-up's worktree holds no
        previous tip, the CLI is missing or not logged in, or the configuration is invalid.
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
    parser.add_argument(
        '--resume', metavar='SESSION',
        help='continue this recorded reviewer, on a worktree that worktree_gates.py prepare --previous made',
    )
    parser.add_argument('--delta', help='what changed; required with --resume')
    args = parser.parse_args(argv)
    # The arguments are checked first, so that a wrong command line never reaches the CLI.
    if args.resume and not args.delta:
        parser.error('--resume needs --delta')
    if not args.resume and not (args.boundary and args.purpose):
        parser.error('a first assessment needs --boundary and --purpose')
    target = args.target.resolve()
    try:
        review = worktree_gates('verify', target)
        if args.resume and 'PREVIOUS' not in review:
            raise ValueError(
                f'{review["ROOT"]} holds no previous tip; prepare the follow-up with worktree_gates.py prepare '
                '--previous and the reviewer worktree of the previous assessment',
            )
        root = Path(review['ROOT'])
        config = load_config(root)
    except ValueError as error:
        print(f'dispatch: {error}', file=sys.stderr)
        return 2
    problem = login_problem()
    if problem is not None:
        print(f'dispatch: {problem}. {_BLOCKED}', file=sys.stderr)
        return 2
    base, tip = review['BASE'], review['TIP']
    if args.resume:
        prompt = follow_up_prompt(root, base, tip, review['PREVIOUS'], args.record, args.delta)
    else:
        prompt = first_prompt(root, base, tip, args.boundary, args.record, args.purpose, args.scope, config)
    try:
        worktree_gates('start', target)
    except ValueError as error:
        print(f'dispatch: {error}', file=sys.stderr)
        return 2
    with args.log.open('w', encoding='utf-8') as log:
        status = subprocess.run(
            codex_command(prompt, args.resume, config), cwd=root, stdin=subprocess.DEVNULL, stdout=log,
        ).returncode
    session, report = parse_events(args.log.read_text(encoding='utf-8').splitlines())
    print(f'SESSION {session}')
    print(report)
    if status != 0:
        return status
    if report is None:
        print('dispatch: the reviewer returned no report', file=sys.stderr)
        return 1
    if not assessed(report):
        print(
            'dispatch: the report holds no verdict that assesses the candidate, such as after Review blocked, so '
            'the reviewer worktree stays unmarked. Report the verdict to the user before any follow-up.',
            file=sys.stderr,
        )
        return 1
    try:
        worktree_gates('finish', target, '--root', review['ROOT'], '--base', base, '--tip', tip)
    except ValueError as error:
        print(f'dispatch: {error}. {_NOT_ACCEPTED}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

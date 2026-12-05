"""Check that a project's own files meet the requirements of the installed release.

``sync.py --check`` runs these rules after it checks the synced files. Each rule checks one requirement on the
end state of a project's own files, so a project that skipped releases needs no history to find what it lacks.
Each problem names its rule and its fix. A project skips a rule only through the ``conformance`` object of
``agent-workflow.json``, with a reason::

    {"conformance": {"skip": {"todo-sections": "This project keeps its tasks in an issue tracker."}}}

The rules read only the files that they name, and run no Git command. A file that is a symlink, or lies below
one, counts as missing. Neither code in Markdown, nor a comment, quoted text, an argument or a here-document in
the gate script, counts. The
checklist of requirements that need judgment is in ``.agents/README.md``, under "Conform to the release".

The module runs on Python 3.9 or later using only the standard library, on POSIX platforms (Linux and macOS).
"""

from __future__ import annotations

import os
import posixpath
import re
import shlex
import stat
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
# Write no bytecode beside the tools, as check_docs.py explains (T29).
_WROTE_BYTECODE, sys.dont_write_bytecode = sys.dont_write_bytecode, True
try:
    import check_docs  # noqa: E402
    import common  # noqa: E402
finally:
    sys.dont_write_bytecode = _WROTE_BYTECODE

GATE_SCRIPT = 'scripts/run-gates.sh'
SYNC_CHECK = '.agents/tools/sync.py --check'
TODO_FILE = 'tasks/TODO.md'
TODO_SECTIONS = ('## Open tasks', '## Deferred findings')
AGENTS_FILE = 'AGENTS.md'
WORKFLOW_FILE = 'WORKFLOW.md'
# The start of a here-document: ``<<`` or ``<<-``, then its delimiter, plain or quoted.
_HERE_DOCUMENT = re.compile(r'<<(-?)\s*([\'"]?)(\w+)\2')
# The words before the sync script that still run it: assignments, ``exec``, ``env``, ``uv run``, a Python launcher,
# their options, and the shell words that start a command, such as ``then``.
_LAUNCHERS = frozenset({'exec', 'env', 'python', 'python3', 'uv', 'run', 'then', 'do', 'else', '!', '{', 'time',
                        'command'})
_SYNC_SCRIPTS = frozenset({'.agents/tools/sync.py', './.agents/tools/sync.py'})
# Files that name commands and paths for people and builds. Completion records are history, so they are left out.
REFERENCE_FILES = ('AGENTS.md', 'README.md', '.dockerignore', 'Dockerfile')
WORKFLOW_DIRECTORY = '.github/workflows'
# Each retired path, the pattern that finds a mention of it, and where it lives now.
RETIRED_PATHS = (
    ('run-gates.sh at the root', re.compile(r'(?<![\w./-])(?:\./)?run-gates\.sh'), GATE_SCRIPT),
    ('update-dependencies.sh at the root', re.compile(r'(?<![\w./-])(?:\./)?update-dependencies\.sh'),
     'scripts/update-dependencies.sh'),
    ('check-coverage.sh', re.compile(r'check-coverage\.sh'), '.agents/tools/check_coverage.py'),
    ('the tools of an agent-workflow-common checkout', re.compile(r'agent-workflow-common/tools/'),
     '.agents/tools/ in the project'),
)

Rule = Callable[[Path, dict[str, object]], list[str]]


def _text(project: Path, name: str) -> str | None:
    """Return the UTF-8 text of a regular file below ``project``, or None if it is missing or not a regular file.

    A file that is a symlink, or lies below one, counts as missing, so no rule reads outside the project.
    """
    path = project / name
    if common.has_symlink_parent(project, name) or path.is_symlink() or not path.is_file():
        return None
    return path.read_text(encoding='utf-8', errors='replace')


def gate_script(project: Path, config: dict[str, object]) -> list[str]:
    """Require the one gate command, executable, and running the check of the synced files as a command."""
    path = project / GATE_SCRIPT
    text = _text(project, GATE_SCRIPT)
    if text is None:
        return [f'{GATE_SCRIPT} is missing; write it from the default script in .agents/README.md']
    problems = []
    if not os.stat(path).st_mode & stat.S_IXUSR:
        problems.append(f'{GATE_SCRIPT} is not executable; run chmod +x {GATE_SCRIPT}')
    if not any(_runs_sync_check(command) for command in _commands(text)):
        problems.append(f'{GATE_SCRIPT} does not run {SYNC_CHECK}; add it as the first gate')
    return problems


def _without_here_documents(text: str) -> str:
    """Return a shell text with the body of each here-document removed, because a body is data."""
    kept: list[str] = []
    delimiters: list[tuple[bool, str]] = []
    for line in text.splitlines():
        if delimiters:
            strip_tabs, delimiter = delimiters[0]
            if (line.lstrip('\t') if strip_tabs else line) == delimiter:
                delimiters.pop(0)
            continue
        kept.append(line)
        delimiters = [(bool(dash), word) for dash, _, word in _HERE_DOCUMENT.findall(line)]
    return '\n'.join(kept)


def _commands(text: str) -> list[list[str]]:
    """Return the words of each simple command of a shell text, split as the shell splits them.

    A quoted string is one word, a comment and a here-document body are no words, and a newline, ``;``, ``&``,
    ``|`` or a parenthesis ends a command. A text that does not tokenize, such as one with an unclosed quote,
    has no commands, so the rule fails closed.
    """
    lexer = shlex.shlex(_without_here_documents(text), posix=True, punctuation_chars=';&|()<>\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    commands: list[list[str]] = [[]]
    try:
        for token in lexer:
            if token and set(token) <= set(';&|()\n'):
                commands.append([])
            else:
                commands[-1].append(token)
    except ValueError:
        return []
    return [command for command in commands if command]


def _runs_sync_check(words: list[str]) -> bool:
    """Return whether a simple command runs the sync script with ``--check``, not merely names it."""
    index = 0
    while index < len(words) and (re.fullmatch(r'\w+=.*', words[index]) or words[index] in _LAUNCHERS
                                  or (index > 0 and words[index].startswith('-'))):
        index += 1
    return index < len(words) - 1 and words[index] in _SYNC_SCRIPTS and words[index + 1] == '--check'


def todo_sections(project: Path, config: dict[str, object]) -> list[str]:
    """Require the two indexes of ``tasks/TODO.md``, the open tasks and the deferred findings, outside code."""
    text = _text(project, TODO_FILE)
    if text is None:
        return [f'{TODO_FILE} is missing; create it from the template of agent-workflow-common']
    headings = {line.rstrip() for _, kind, line in check_docs.classify(text) if kind != 'skip'}
    return [f'{TODO_FILE} lacks the heading "{section}"; add the section, as tasks/README.md describes'
            for section in TODO_SECTIONS if section not in headings]


def agents_link(project: Path, config: dict[str, object]) -> list[str]:
    """Require AGENTS.md to link to WORKFLOW.md, which every agent must read, in a link outside code."""
    text = _text(project, AGENTS_FILE)
    if text is None:
        return [f'{AGENTS_FILE} is missing; create it from the template of agent-workflow-common']
    if not any(_names_workflow(value) for _, kind, value in check_docs.links(text) if kind in ('inline', 'reference')):
        return [f'{AGENTS_FILE} does not link to WORKFLOW.md; add the template\'s first bullet, which tells '
                'every agent to read it']
    return []


def _names_workflow(destination: str) -> bool:
    """Return whether a link destination of AGENTS.md at the root names WORKFLOW.md at the root."""
    value = destination[1:-1] if destination.startswith('<') and destination.endswith('>') else destination
    path = value.partition('#')[0]
    return bool(path) and posixpath.normpath(unquote(path)) == WORKFLOW_FILE


def retired_paths(project: Path, config: dict[str, object]) -> list[str]:
    """Report each mention of a retired path in the files that name commands and paths."""
    names = list(REFERENCE_FILES)
    workflows = project / WORKFLOW_DIRECTORY
    if workflows.is_dir() and not workflows.is_symlink() and not common.has_symlink_parent(project, WORKFLOW_DIRECTORY):
        names += sorted(f'{WORKFLOW_DIRECTORY}/{path.name}' for path in workflows.iterdir()
                        if path.suffix in ('.yml', '.yaml'))
    problems = []
    for name in names:
        text = _text(project, name)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for what, pattern, now in RETIRED_PATHS:
                if pattern.search(line):
                    problems.append(f'{name}:{number} names {what}; it is {now} now')
    return problems


RULES: dict[str, Rule] = {
    'gate-script': gate_script,
    'todo-sections': todo_sections,
    'agents-link': agents_link,
    'retired-paths': retired_paths,
}


def skipped(config: dict[str, object]) -> tuple[dict[str, str], list[str]]:
    """Return the rules that the configuration skips, with their reasons, and a problem for each invalid entry."""
    table = config.get('conformance', {})
    if not isinstance(table, dict) or set(table) - {'skip'}:
        return {}, ['agent-workflow.json: conformance must be an object with only a skip object']
    skip = table.get('skip', {})
    if not isinstance(skip, dict):
        return {}, ['agent-workflow.json: conformance.skip must map each rule to its reason']
    valid: dict[str, str] = {}
    problems = []
    for rule, reason in skip.items():
        if rule not in RULES:
            problems.append(f'agent-workflow.json: conformance.skip names {rule!r}, which is no rule; '
                            f'the rules are {", ".join(RULES)}')
        elif not isinstance(reason, str) or not reason.strip():
            problems.append(f'agent-workflow.json: conformance.skip gives {rule} no reason; state why it is skipped')
        else:
            valid[rule] = reason
    return valid, problems


def check(project: Path, config: dict[str, object]) -> list[str]:
    """Return a problem for each rule that the project fails, each prefixed with the rule's name."""
    skip, problems = skipped(config)
    for name, rule in RULES.items():
        if name not in skip:
            problems += [f'{name}: {problem}' for problem in rule(project, config)]
    return problems

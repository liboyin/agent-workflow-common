"""Exercise the conformance rules of sync.py --check on owned projects, never a real checkout."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / '.agents' / 'tools'
SPEC = importlib.util.spec_from_file_location('conformance', TOOLS / 'conformance.py')
conformance = importlib.util.module_from_spec(SPEC)
sys.modules['conformance'] = conformance
SPEC.loader.exec_module(conformance)

AGENTS = '# Project\n\n- All agents MUST read [WORKFLOW.md](WORKFLOW.md).\n'
TODO = '# TODO\n\n## Open tasks\n\n## Deferred findings\n'
GATES = '#! /bin/bash\nset -euo pipefail\n.agents/tools/sync.py --check\nruff check .\n'


@pytest.fixture
def project(tmp_path):
    """Provide an owned project whose own files meet every rule."""
    root = tmp_path / 'project'
    (root / 'scripts').mkdir(parents=True)
    (root / 'tasks').mkdir()
    (root / 'AGENTS.md').write_text(AGENTS, encoding='utf-8')
    (root / 'tasks/TODO.md').write_text(TODO, encoding='utf-8')
    gates = root / 'scripts/run-gates.sh'
    gates.write_text(GATES, encoding='utf-8')
    gates.chmod(0o755)
    (root / 'README.md').write_text('Run `scripts/run-gates.sh` and `scripts/update-dependencies.sh`.\n',
                                    encoding='utf-8')
    return root


def test_a_conforming_project_has_no_problem(project):
    """A project that meets every rule passes, so each problem below comes from its one change."""
    assert conformance.check(project, {}) == []


DEFAULT_GATES = (ROOT / 'templates/scripts/run-gates.sh').read_text(encoding='utf-8')


@pytest.mark.parametrize(('change', 'expected'), [
    ('missing', 'is missing; write it from the default script'),
    ('symlink', 'is missing; write it from the default script'),
    ('symlinked-directory', 'is missing; write it from the default script'),
    ('not-executable', 'is not executable; run chmod +x'),
], ids=['missing', 'symlink', 'symlinked-directory', 'not-executable'])
def test_the_gate_script_must_be_a_regular_executable_file(project, tmp_path, change, expected):
    """The one gate command is a regular executable file inside the project."""
    gates = project / 'scripts/run-gates.sh'
    if change == 'missing':
        gates.unlink()
    elif change == 'symlink':
        (tmp_path / 'elsewhere.sh').write_text(GATES, encoding='utf-8')
        gates.unlink()
        gates.symlink_to(tmp_path / 'elsewhere.sh')
    elif change == 'symlinked-directory':
        (project / 'scripts').rename(tmp_path / 'scripts')
        (project / 'scripts').symlink_to(tmp_path / 'scripts')
    else:
        gates.chmod(0o644)
    problems = conformance.check(project, {})
    assert len(problems) == 1
    assert problems[0].startswith(f'gate-script: scripts/run-gates.sh {expected}')


@pytest.mark.parametrize('text', [
    DEFAULT_GATES,
    '#!/usr/bin/env bash\n\n# Gates.\nset -euo pipefail\n# The release.\n'
    '.agents/tools/sync.py --check  # the release\nruff check .\n',
    '#!/bin/bash\nset -euo pipefail\n./.agents/tools/sync.py --check\n',
], ids=['default-script', 'preamble-variants', 'dot-slash'])
def test_the_sync_check_as_the_first_command_passes(project, text):
    """The sync check passes on a line of its own after the default script's preamble."""
    (project / 'scripts/run-gates.sh').write_text(text, encoding='utf-8')
    assert conformance.check(project, {}) == []


@pytest.mark.parametrize('text', [
    GATES.replace('.agents/tools/sync.py --check\n', ''),
    GATES.replace('.agents/tools/sync.py', '# .agents/tools/sync.py'),
    GATES.replace('.agents/tools/sync.py --check', 'echo running .agents/tools/sync.py --check'),
    GATES.replace('.agents/tools/sync.py --check', 'printf "usage | .agents/tools/sync.py --check"'),
    GATES.replace('.agents/tools/sync.py --check', "cat <<'GATE-HELP'\n.agents/tools/sync.py --check\nGATE-HELP"),
    GATES.replace('.agents/tools/sync.py --check', 'python3 --version .agents/tools/sync.py --check'),
    GATES.replace('.agents/tools/sync.py --check', 'true && .agents/tools/sync.py --check'),
    GATES.replace('.agents/tools/sync.py --check', 'if false; then\n.agents/tools/sync.py --check\nfi'),
    GATES.replace('.agents/tools/sync.py --check', 'echo "start\n.agents/tools/sync.py --check\n"'),
    GATES.replace('.agents/tools/sync.py --check', '.agents/tools/sync.py --check || true'),
    'ruff check .\n.agents/tools/sync.py --check\n',
    "#! /bin/bash\nset -e; cat <<'HELP'\n.agents/tools/sync.py --check\nHELP\n",
    GATES.replace('#! /bin/bash', '#!/bin/bash -n'),
    GATES.replace('#! /bin/bash\n', ''),
    GATES.replace('set -euo pipefail', 'set -euo pipefail\nset -n'),
    GATES.replace('set -euo pipefail', 'set -euo pipefail\nset +e'),
    GATES.replace('set -euo pipefail', 'set -o noexec'),
    GATES.replace('set -euo pipefail\n', ''),
    GATES.replace('set -euo pipefail\n', '') + 'set -euo pipefail\n',
    GATES.replace('.agents/tools/sync.py --check', '# the release\u2028.agents/tools/sync.py --check'),
    GATES.replace('.agents/tools/sync.py --check', '# the release\r.agents/tools/sync.py --check'),
    GATES.replace('\n', '\r\n'),
    GATES.replace('set -euo pipefail\n', 'set -euo pipefail\r\n'),
    GATES.replace('.agents/tools/sync.py --check', '.agents/tools/sync.py --check\r# note'),
], ids=['absent', 'commented', 'printed', 'quoted-pipe', 'here-document', 'argument', 'after-another', 'in-a-branch',
        'in-a-string', 'ignored-failure', 'not-first', 'set-line-with-a-command', 'no-exec-shebang', 'no-shebang',
        'no-exec-set', 'no-stop-on-failure', 'noexec-instead', 'no-set-line', 'set-line-too-late',
        'unicode-line-separator-in-a-comment', 'carriage-return-in-a-comment', 'crlf-line-endings',
        'crlf-set-line', 'carriage-return-before-a-comment'])
def test_a_sync_check_that_is_not_the_first_command_on_its_own_line_fails(project, text):
    """A static reading cannot tell whether other forms run, so only the first command on its own line counts."""
    (project / 'scripts/run-gates.sh').write_bytes(text.encode('utf-8'))
    problems = conformance.check(project, {})
    assert len(problems) == 1
    assert problems[0].startswith('gate-script: scripts/run-gates.sh does not run .agents/tools/sync.py --check as its '
                                  'first command')


@pytest.mark.parametrize(('text', 'missing'), [
    (None, ['tasks/TODO.md is missing']),
    ('# TODO\n\n## Open tasks\n', ['lacks the heading "## Deferred findings"']),
    ('# TODO\n\n## Deferred findings\n', ['lacks the heading "## Open tasks"']),
    ('# TODO\n\n### Open tasks\n\n## Deferred findings later\n',
     ['lacks the heading "## Open tasks"', 'lacks the heading "## Deferred findings"']),
    ('# TODO\n\n## Open tasks\n\n```markdown\n## Deferred findings\n```\n',
     ['lacks the heading "## Deferred findings"']),
    ('# TODO\n\n## Open tasks\n\n> ## Deferred findings\n', ['lacks the heading "## Deferred findings"']),
], ids=['missing', 'no-deferred-findings', 'no-open-tasks', 'near-misses', 'fenced', 'quoted'])
def test_the_todo_index_must_hold_both_sections(project, text, missing):
    """TODO holds the index of open tasks and the index of deferred findings, each under its exact heading."""
    path = project / 'tasks/TODO.md'
    if text is None:
        path.unlink()
    else:
        path.write_text(text, encoding='utf-8')
    problems = conformance.check(project, {})
    assert len(problems) == len(missing)
    assert all(problem.startswith('todo-sections: ') and part in problem for problem, part in zip(problems, missing))


def test_a_trailing_space_after_a_todo_heading_still_counts(project):
    """Trailing whitespace does not change a Markdown heading, so it does not fail the rule."""
    (project / 'tasks/TODO.md').write_text('## Open tasks  \n## Deferred findings\t\n', encoding='utf-8')
    assert conformance.check(project, {}) == []


@pytest.mark.parametrize('text', [
    None, '# Project\n\nRead WORKFLOW.md.\n', '[rules](docs/WORKFLOW.md)\n',
    '# Project\n\n```markdown\nRead [WORKFLOW.md](WORKFLOW.md).\n```\n', 'Write `[WORKFLOW.md](WORKFLOW.md)`.\n',
    '[rules][missing]\n', '# Project\n\n[workflow]: WORKFLOW.md\n',
], ids=['missing', 'no-link', 'other-file', 'fenced', 'inline-code', 'undefined-reference', 'unused-definition'])
def test_agents_md_must_link_to_workflow_md(project, text):
    """AGENTS.md tells every agent to read WORKFLOW.md, through a link that the documentation check resolves."""
    path = project / 'AGENTS.md'
    if text is None:
        path.unlink()
    else:
        path.write_text(text, encoding='utf-8')
    problems = conformance.check(project, {})
    assert len(problems) == 1
    assert problems[0].startswith('agents-link: AGENTS.md')


@pytest.mark.parametrize('text', [
    'Read [the rules](WORKFLOW.md#scope-and-decisions).\n', 'Read [the rules](./WORKFLOW.md).\n',
    'Read [the rules](<WORKFLOW.md>).\n', 'Read [the rules][w].\n\n[w]: WORKFLOW.md\n',
], ids=['heading', 'dot-slash', 'bracketed', 'reference'])
def test_each_form_of_a_link_to_workflow_md_counts(project, text):
    """A link to WORKFLOW.md counts in each form that the documentation check resolves, and with a heading."""
    (project / 'AGENTS.md').write_text(text, encoding='utf-8')
    assert conformance.check(project, {}) == []


@pytest.mark.parametrize(('name', 'line', 'what'), [
    ('README.md', 'Run ./run-gates.sh first.', 'run-gates.sh at the root'),
    ('.dockerignore', 'run-gates.sh', 'run-gates.sh at the root'),
    ('Dockerfile', '# uv sync (update-dependencies.sh)', 'update-dependencies.sh at the root'),
    ('AGENTS.md', 'The gate is `./check-coverage.sh`.', 'check-coverage.sh'),
    ('README.md', 'Run ../agent-workflow-common/tools/check_docs.py.', 'the tools of an agent-workflow-common'),
    ('.github/workflows/ci.yml', '      - run: ./run-gates.sh', 'run-gates.sh at the root'),
    ('.devcontainer/postCreateCommand.sh', '# a deliberate ./update-dependencies.sh',
     'update-dependencies.sh at the root'),
    ('.devcontainer/setup-agent-tools.sh',
     '    git clone https://github.com/liboyin/agent-workflow-common.git "$checkout"',
     'a clone of agent-workflow-common'),
], ids=['readme', 'dockerignore', 'dockerfile', 'agents', 'clone-tools', 'ci', 'devcontainer', 'clone'])
def test_a_retired_path_is_reported_with_its_line_and_its_new_place(project, name, line, what):
    """A file that names commands or paths for people and builds must not name a path that a release retired."""
    path = project / name
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = path.read_text(encoding='utf-8') if path.exists() else ''
    path.write_text(previous + line + '\n', encoding='utf-8')
    number = len((previous + line).splitlines())
    problems = conformance.check(project, {})
    assert len(problems) == 1
    assert problems[0].startswith(f'retired-paths: {name}:{number} names {what}')
    assert '; it is ' in problems[0]


def test_a_reference_file_below_a_symlinked_directory_is_not_read(project, tmp_path, monkeypatch):
    """A rule never reads outside the project, so a workflow behind a symlinked directory counts as absent."""
    outside = tmp_path / 'outside/workflows'
    outside.mkdir(parents=True)
    (outside / 'ci.yml').write_text('      - run: ./run-gates.sh\n', encoding='utf-8')
    (project / '.github').mkdir()
    (project / '.github/workflows').symlink_to(outside)
    assert conformance.check(project, {}) == []
    (project / '.github/workflows').unlink()
    (project / '.github').rmdir()
    (project / '.github').symlink_to(tmp_path / 'outside')
    listed = []
    real_iterdir = Path.iterdir
    monkeypatch.setattr(Path, 'iterdir', lambda path: listed.append(path) or real_iterdir(path))
    assert conformance.check(project, {}) == []
    assert listed == []


def test_a_symlinked_dev_container_directory_is_not_listed(project, tmp_path, monkeypatch):
    """The rule never lists a symlinked dev container directory, so its files count as absent."""
    outside = tmp_path / 'outside-devcontainer'
    outside.mkdir()
    (outside / 'postCreateCommand.sh').write_text('./update-dependencies.sh\n', encoding='utf-8')
    (project / '.devcontainer').symlink_to(outside)
    listed = []
    real_iterdir = Path.iterdir
    monkeypatch.setattr(Path, 'iterdir', lambda path: listed.append(path) or real_iterdir(path))
    assert conformance.check(project, {}) == []
    assert project / '.devcontainer' not in listed


@pytest.mark.parametrize('name', ['.env', '.env.local', 'dev.env', '.ENV', '.Env.local', 'dev.ENV'])
def test_an_environment_file_in_the_dev_container_is_never_opened(project, monkeypatch, name):
    """An environment file can hold secrets, so the rule never opens one, whatever it would name."""
    (project / '.devcontainer').mkdir()
    (project / '.devcontainer' / name).write_text('./run-gates.sh\n', encoding='utf-8')
    (project / '.devcontainer/postCreateCommand.sh').write_text('./run-gates.sh\n', encoding='utf-8')
    opened = []
    real_open = Path.open
    monkeypatch.setattr(
        Path, 'open', lambda path, *args, **kwargs: opened.append(path.name) or real_open(path, *args, **kwargs),
    )
    problems = conformance.check(project, {})
    assert name not in opened
    assert [problem.split(':')[1].strip() for problem in problems] == ['.devcontainer/postCreateCommand.sh']


def test_current_paths_and_other_files_are_not_reported(project):
    """The current paths are no retired ones, and a file outside the reference files is not read."""
    (project / 'README.md').write_text(
        'scripts/run-gates.sh, scripts/update-dependencies.sh, my-run-gates.sh and .agents/tools/check_coverage.py\n',
        encoding='utf-8',
    )
    (project / 'tasks/closed').mkdir()
    (project / 'tasks/closed/T1.md').write_text('We ran ./check-coverage.sh.\n', encoding='utf-8')
    (project / '.github/workflows').mkdir(parents=True)
    (project / '.github/workflows/notes.txt').write_text('./run-gates.sh\n', encoding='utf-8')
    (project / '.devcontainer/hooks').mkdir(parents=True)
    (project / '.devcontainer/hooks/old.sh').write_text('./run-gates.sh\n', encoding='utf-8')
    (project / '.devcontainer/postCreateCommand.sh').write_text(
        '# Updates install https://github.com/liboyin/agent-workflow-common by its tag.\n'
        'git clone https://github.com/liboyin/agent-workflow-common-examples.git examples\n'
        'git clone https://github.com/liboyin/my-agent-workflow-common.git mine\n', encoding='utf-8',
    )
    assert conformance.check(project, {}) == []


def test_a_skipped_rule_does_not_run(project):
    """A rule that the configuration skips, with a reason, reports nothing."""
    (project / 'tasks/TODO.md').unlink()
    config = {'conformance': {'skip': {'todo-sections': 'Tasks live in an issue tracker.'}}}
    assert conformance.check(project, config) == []


@pytest.mark.parametrize(('table', 'message'), [
    ([], 'conformance must be an object with only a skip object'),
    ({'skip': {}, 'extra': 1}, 'conformance must be an object with only a skip object'),
    ({'skip': ['todo-sections']}, 'conformance.skip must map each rule to its reason'),
    ({'skip': {'no-such-rule': 'why'}}, "conformance.skip names 'no-such-rule', which is no rule"),
    ({'skip': {'todo-sections': ' '}}, 'conformance.skip gives todo-sections no reason'),
    ({'skip': {'todo-sections': None}}, 'conformance.skip gives todo-sections no reason'),
], ids=['not-object', 'extra-key', 'skip-list', 'unknown-rule', 'blank-reason', 'no-reason'])
def test_an_invalid_skip_is_a_problem_and_skips_nothing(project, table, message):
    """A skip without a reason, or of a rule that does not exist, fails, and the rules still run."""
    (project / 'tasks/TODO.md').unlink()
    problems = conformance.check(project, {'conformance': table})
    assert any(message in problem for problem in problems)
    assert any(problem.startswith('todo-sections: ') for problem in problems)


def test_a_swift_project_may_name_its_own_coverage_script(project):
    """A Swift project's active gate may be check-coverage.sh, and every other retired path still fails."""
    (project / 'README.md').write_text(
        'Run `scripts/check-coverage.sh`.\nRun ../agent-workflow-common/tools/check_docs.py.\nRun ./run-gates.sh.\n',
        encoding='utf-8',
    )
    problems = conformance.check(project, {'languages': ['swift']})
    assert [problem.split(' names ')[0] for problem in problems] == [
        'retired-paths: README.md:2', 'retired-paths: README.md:3',
    ]
    assert conformance.check(project, {'languages': ['typescript', 'swift']}) == problems


@pytest.mark.parametrize('config', [
    {}, {'languages': ['python']}, {'languages': ['typescript']}, {'languages': ['python', 'typescript']},
], ids=['default', 'python', 'typescript', 'hybrid'])
def test_the_old_coverage_script_stays_retired_without_swift(project, config):
    """A project without Swift has no gate of that name, so a mention of it is a leftover of an old release."""
    (project / 'README.md').write_text('Run ./check-coverage.sh.\n', encoding='utf-8')
    problems = conformance.check(project, config)
    assert len(problems) == 1
    assert problems[0].startswith('retired-paths: README.md:1 names check-coverage.sh')


@pytest.mark.parametrize('value', [
    'swift', [], {}, None, ['swift', 'rust'], ['swift', 'swift'], ['swift', 1], ['Swift'], ['swift', ['python']],
], ids=['string', 'empty', 'object', 'null', 'unknown', 'repeated', 'number', 'wrong-case', 'nested'])
def test_an_invalid_language_list_is_one_problem_and_exempts_nothing(project, value):
    """A list that the tools cannot trust fails the check, and no language in it relaxes a rule."""
    (project / 'README.md').write_text('Run ./check-coverage.sh.\n', encoding='utf-8')
    problems = conformance.check(project, {'languages': value})
    assert len(problems) == 2
    assert problems[0].startswith('agent-workflow.json: languages must list one or more of python, swift, typescript')
    assert problems[1].startswith('retired-paths: README.md:1 names check-coverage.sh')


def test_each_language_has_a_published_guide():
    """Every language that a project can list has a guide in the release, and the release has no other guide."""
    published = json.loads((ROOT / 'release.json').read_text(encoding='utf-8'))['files']
    guides = {name for name in published if name.startswith('.agents/languages/')}
    assert guides == {f'.agents/languages/{language}.md' for language in conformance.LANGUAGES}
    assert all((ROOT / guide).is_file() for guide in guides)


def test_an_unknown_top_level_key_is_reported(project):
    """A misspelled key would otherwise leave its setting at the default without a word."""
    problems = conformance.check(project, {'langauges': ['swift'], 'package': 'app', 'extra': 1})
    assert problems == [
        f'agent-workflow.json: unknown key {key!r}; the keys are check_docs, conformance, dispatch, languages, '
        'package, sync, worktree_gates' for key in ('extra', 'langauges')
    ]


def test_every_documented_key_is_known(project):
    """The example configuration of the tool reference uses each key that a project may set."""
    reference = (ROOT / '.agents/README.md').read_text(encoding='utf-8')
    example = json.loads(reference.split('```json\n')[1].split('```')[0])
    assert set(example) | {'sync'} == set(conformance.CONFIG_KEYS)

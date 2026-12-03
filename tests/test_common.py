"""Exercise the shared helpers in .agents/tools/common.py."""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / '.agents' / 'tools' / 'common.py'
SPEC = importlib.util.spec_from_file_location('common', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
common = importlib.util.module_from_spec(SPEC)
sys.modules['common'] = common
SPEC.loader.exec_module(common)


def test_load_json_object_reads_valid_objects_and_handles_missing(tmp_path):
    """Valid JSON objects load cleanly, and missing files either return empty or fail as requested."""
    path = tmp_path / 'agent-workflow.json'
    assert common.load_json_object(path, missing_ok=True) == {}
    with pytest.raises(ValueError, match='is missing'):
        common.load_json_object(path)
    path.write_text('{"package": "my_app"}\n', encoding='utf-8')
    assert common.load_json_object(path, refuse_symlink=True) == {'package': 'my_app'}


@pytest.mark.parametrize(('content', 'message'), [
    (b'{', 'agent-workflow.json:'),
    (b'\xff', 'agent-workflow.json:'),
    (b'[]', 'not a JSON object'),
], ids=['invalid-json', 'not-utf-8', 'not-object'])
def test_load_json_object_rejects_invalid_content(tmp_path, content, message):
    """Malformed JSON, non-UTF-8 bytes and non-object JSON documents raise ValueError."""
    path = tmp_path / 'agent-workflow.json'
    path.write_bytes(content)
    with pytest.raises(ValueError, match=message):
        common.load_json_object(path)


def test_load_json_object_refuses_symlinks_and_directories_when_requested(tmp_path):
    """With refuse_symlink=True, a symlink or directory is rejected before reading."""
    outside = tmp_path / 'outside.json'
    outside.write_text('{}', encoding='utf-8')
    link = tmp_path / 'agent-workflow.json'
    link.symlink_to(outside)
    with pytest.raises(ValueError, match='symlink or not a regular file'):
        common.load_json_object(link, refuse_symlink=True)
    directory = tmp_path / 'dir'
    directory.mkdir()
    with pytest.raises(ValueError, match='symlink or not a regular file'):
        common.load_json_object(directory, refuse_symlink=True)


def test_has_symlink_parent_detects_only_parents_below_root(tmp_path):
    """A symlinked parent below root is detected, while a symlinked root or regular dirs are not."""
    real = tmp_path / 'real'
    (real / 'dir').mkdir(parents=True)
    root_link = tmp_path / 'root-link'
    root_link.symlink_to(real)
    assert not common.has_symlink_parent(root_link, 'dir/file.txt')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (real / 'link').symlink_to(outside)
    assert common.has_symlink_parent(real, 'link/file.txt')


def test_write_atomic_writes_content_mode_and_cleans_up_on_failure(tmp_path):
    """Atomic writes apply content and mode, and leave no stray temp file if replacement fails."""
    target = tmp_path / 'sub' / 'file.txt'
    common.write_atomic(target, b'hello\n', 0o755, prefix='.test-')
    assert target.read_bytes() == b'hello\n'
    assert target.stat().st_mode & 0o777 == 0o755
    directory = tmp_path / 'sub' / 'blocked'
    directory.mkdir()
    with pytest.raises(OSError):
        common.write_atomic(directory, b'fail\n', 0o644, prefix='.test-')
    assert sorted(p.name for p in (tmp_path / 'sub').iterdir()) == ['blocked', 'file.txt']


def test_checkout_permissions_respects_umask():
    """checkout_permissions applies the process's current umask to 644 and 755 modes."""
    mask = os.umask(0)
    os.umask(mask)
    assert common.umask() == mask
    assert common.checkout_permissions('644') == 0o666 & ~mask
    assert common.checkout_permissions('755') == 0o777 & ~mask


def test_utf8_locale_selects_platform_locale():
    """Darwin uses en_US.UTF-8 while Linux uses C.UTF-8, and the default matches sys.platform."""
    assert common.utf8_locale('darwin') == 'en_US.UTF-8'
    assert common.utf8_locale('linux') == 'C.UTF-8'
    assert common.utf8_locale() == ('en_US.UTF-8' if sys.platform == 'darwin' else 'C.UTF-8')


def test_run_git_supports_data_and_flags(tmp_path):
    """run_git executes git with optional stdin, no_global and no_prompt."""
    assert common.run_git(tmp_path, 'init', '-q', no_global=True, no_prompt=True).returncode == 0
    hashed = common.run_git(tmp_path, 'hash-object', '--stdin', data=b'hello\n', no_global=True)
    assert len(hashed.stdout.strip()) == 40


ROOT = Path(__file__).resolve().parents[1]
TOOLS_THAT_IMPORT_COMMON = [
    '.agents/tools/sync.py',
    '.agents/tools/check_docs.py',
    '.agents/tools/dispatch.py',
    '.agents/tools/check_coverage.py',
    '.agents/skills/adversarial-review/references/worktree_gates.py',
    '.agents/skills/adversarial-review/references/mutate.py',
]
NEEDS_PYTHON_3_11 = {'check_coverage.py', 'mutate.py'}


@pytest.mark.parametrize('tool', TOOLS_THAT_IMPORT_COMMON, ids=lambda tool: Path(tool).name)
def test_a_tool_writes_no_bytecode_beside_the_tools(tmp_path, tool):
    """Running a tool leaves no __pycache__ under .agents, which would make a reviewer worktree unremovable."""
    if Path(tool).name in NEEDS_PYTHON_3_11 and sys.version_info < (3, 11):
        pytest.skip('the tool needs Python 3.11, and stops before it imports common')
    copy = tmp_path / 'copy'
    shutil.copytree(ROOT / '.agents', copy / '.agents', ignore=shutil.ignore_patterns('__pycache__'))
    # Bytecode is allowed for the child, so only the tool's own setting can keep it away.
    hidden = ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')
    env = {key: value for key, value in os.environ.items() if key not in hidden}
    result = subprocess.run(
        [sys.executable, str(copy / tool), '--help'], cwd=tmp_path, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, check=False, timeout=60,
    )
    if Path(tool).name == 'check_coverage.py':
        # It has no --help, and stops at the missing .python-version only after its import of common.
        assert 'cannot read .python-version' in result.stderr, result.stderr
    else:
        assert result.returncode == 0, result.stderr
    assert sorted(copy.rglob('__pycache__')) == []


def test_the_import_of_common_restores_the_bytecode_setting(tmp_path, monkeypatch):
    """A tool's import of common leaves the interpreter's bytecode setting as it found it."""
    # A copy of the tools keeps any bytecode that this test allows inside tmp_path.
    shutil.copytree(ROOT / '.agents/tools', tmp_path / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
    monkeypatch.setattr(sys, 'dont_write_bytecode', False)
    monkeypatch.setattr(sys, 'pycache_prefix', None)  # a PYTHONPYCACHEPREFIX would move the bytecode out of tmp_path
    monkeypatch.delitem(sys.modules, 'common', raising=False)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    spec = importlib.util.spec_from_file_location('sync_probe', tmp_path / 'tools/sync.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, 'sync_probe', module)
    spec.loader.exec_module(module)
    assert sys.dont_write_bytecode is False


def _summary(statements, covered_lines, branches, covered_branches):
    """Return a coverage.py summary with the four counters that the shared calculation reads."""
    return {
        'num_statements': statements, 'covered_lines': covered_lines,
        'num_branches': branches, 'covered_branches': covered_branches,
    }


def _report(files, totals):
    """Return a coverage.py JSON report of ``files`` (path to summary) and ``totals``."""
    return {'files': {path: {'summary': summary} for path, summary in files.items()}, 'totals': totals}


@pytest.mark.parametrize(('file', 'short'), [
    (_summary(10, 9, 10, 9), False),
    (_summary(100, 89, 10, 10), True),
    (_summary(10, 10, 100, 89), True),
    (_summary(10, 10, 0, 0), False),
    (_summary(100, 89, 0, 0), True),
    (_summary(0, 0, 0, 0), False),
], ids=['both-at-threshold', 'statement-below', 'branch-below', 'no-branches', 'no-branches-statement-below',
        'nothing-measured'])
def test_coverage_shortfalls_applies_the_threshold_to_each_file(file, short):
    """A file falls short when either measured metric is below the threshold; an unmeasured metric never does."""
    failures, total = common.coverage_shortfalls(_report({'a.py': file}, _summary(1, 1, 1, 1)), 90.0)

    assert [row[0] for row in failures] == (['a.py'] if short else [])
    assert total == ('TOTAL', 100.0, 100.0)


@pytest.mark.parametrize(('totals', 'expected'), [
    (_summary(10, 9, 10, 9), []),
    (_summary(100, 89, 10, 10), [('TOTAL', 89.0, 100.0)]),
    (_summary(10, 10, 100, 89), [('TOTAL', 100.0, 89.0)]),
    (_summary(10, 10, 0, 0), []),
], ids=['both-at-threshold', 'statement-below', 'branch-below', 'no-branches'])
def test_coverage_shortfalls_applies_the_threshold_to_the_total(totals, expected):
    """The total falls short on its own, even when every file reaches the threshold."""
    report = _report({'b.py': _summary(1, 1, 1, 1), 'a.py': _summary(1, 1, 0, 0)}, totals)

    failures, _total = common.coverage_shortfalls(report, 90.0)

    assert failures == expected


def test_coverage_shortfalls_lists_files_in_path_order_before_the_total():
    """Rows come in path order, then TOTAL, and a missing metric is None."""
    report = _report({'b.py': _summary(10, 5, 0, 0), 'a.py': _summary(10, 10, 4, 2)}, _summary(20, 15, 4, 2))

    failures, total = common.coverage_shortfalls(report, 90.0)

    assert failures == [('a.py', 100.0, 50.0), ('b.py', 50.0, None), ('TOTAL', 75.0, 50.0)]
    assert total == ('TOTAL', 75.0, 50.0)
    assert [common.format_percent(value) for value in (None, 89.04)] == ['n/a', '89.0%']


@pytest.mark.parametrize(('report', 'message'), [
    ({}, 'coverage report lacks totals or files'),
    ({'files': {}, 'totals': {'num_statements': 1, 'covered_lines': 1}}, 'no branch data'),
    ({'files': {'a.py': {}}, 'totals': _summary(1, 1, 1, 1)}, "entry 'a.py' lacks a summary"),
    (_report({'a.py': {'num_statements': 1}}, _summary(1, 1, 1, 1)), "invalid coverage report field 'covered_lines'"),
    (_report({}, {**_summary(1, 1, 1, 1), 'covered_branches': True}), "field 'covered_branches'"),
], ids=['no-totals', 'no-branch-data', 'no-summary', 'missing-counter', 'boolean-counter'])
def test_coverage_shortfalls_rejects_a_malformed_report(report, message):
    """A malformed report raises ValueError, which each gate reports as its own failure."""
    with pytest.raises(ValueError, match=message):
        common.coverage_shortfalls(report, 90.0)

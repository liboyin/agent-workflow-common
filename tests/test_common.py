"""Exercise the shared helpers in .agents/tools/common.py."""

import importlib.util
import os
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


def test_run_git_supports_data_and_flags(tmp_path):
    """run_git executes git with optional stdin, no_global and no_prompt."""
    assert common.run_git(tmp_path, 'init', '-q', no_global=True, no_prompt=True).returncode == 0
    hashed = common.run_git(tmp_path, 'hash-object', '--stdin', data=b'hello\n', no_global=True)
    assert len(hashed.stdout.strip()) == 40

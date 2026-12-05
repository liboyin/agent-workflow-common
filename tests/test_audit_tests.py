"""Exercise scripts/audit_tests.py and keep tests/lineage.json true to this repository's tests."""

import importlib.util
import json
import re
import runpy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/audit_tests.py'
SPEC = importlib.util.spec_from_file_location('audit_tests', SCRIPT)
audit_tests = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = audit_tests
SPEC.loader.exec_module(audit_tests)


def test_test_names_reads_functions_and_test_class_methods_but_not_probe_sources():
    """A test is a module-level function or a method of a test class; a function inside a string is a probe."""
    source = (
        'def test_a():\n    pass\n\n\nasync def test_b():\n    pass\n\n\ndef helper():\n    pass\n\n\n'
        'class TestThing:\n    def test_c(self):\n        pass\n\n    def helper(self):\n        pass\n\n\n'
        'class Other:\n    def test_d(self):\n        pass\n\n\nPROBE = """\ndef test_e():\n    pass\n"""\n'
    )
    assert audit_tests.test_names(source) == {'test_a', 'test_b', 'test_c'}
    assert audit_tests.test_ids('tests/test_x.py', source) == {
        'tests/test_x.py::test_a', 'tests/test_x.py::test_b', 'tests/test_x.py::TestThing::test_c'}


def test_classify_sorts_each_old_test_by_what_the_release_holds():
    """A test is the same, renamed with its counterparts, retired with its reason, ambiguous or unmatched."""
    lineage = {
        'test_old': {'since': 'v3.0.0', 'now': ['test_new', 'test_other'], 'note': 'Each run has a new copy.'},
        'tests/test_x.py::test_gone': {'since': 'v3.0.0', 'now': [], 'note': 'Retired: the flag was removed.'},
        'tests/test_x.py::test_twice': {'since': 'v3.0.0', 'now': [], 'note': 'Retired.'},
        'tests/test_y.py::test_twice': {'since': 'v3.0.0', 'now': [], 'note': 'Retired.'},
        'tests/test_y.py::test_kept': {'since': 'v3.0.0', 'now': [], 'note': 'Retired.'},
    }
    current = {'test_same': ['tests/test_x.py::test_same'], 'test_new': ['tests/test_x.py::test_new'],
               'test_shared': ['tests/test_x.py::test_shared', 'tests/test_y.py::TestY::test_shared'],
               'test_kept': ['tests/test_x.py::test_kept'], 'test_cli': ['tests/test_x.py::test_cli']}
    old = {'a.py::test_same', 'a.py::test_old', 'a.py::test_gone', 'a.py::test_lost', 'a.py::test_shared',
           'a.py::test_twice', 'a.py::test_kept', 'a.py::test_cli', 'b.py::TestB::test_cli'}
    reading = "; read the old test to find its tool's"
    assert audit_tests.classify(old, current, lineage) == [
        ('a.py::test_cli', 'AMBIGUOUS', 'another old test has its name; matches tests/test_x.py::test_cli' + reading),
        ('a.py::test_gone', 'RETIRED', '(v3.0.0: Retired: the flag was removed.)'),
        ('a.py::test_kept', 'AMBIGUOUS', 'matches tests/test_x.py::test_kept, lineage tests/test_y.py::test_kept'
         + reading),
        ('a.py::test_lost', 'UNMATCHED', 'probe the release for the guard that it protects'),
        ('a.py::test_old', 'RENAMED', '-> test_new, test_other (v3.0.0: Each run has a new copy.)'),
        ('a.py::test_same', 'SAME', 'in tests/test_x.py::test_same'),
        ('a.py::test_shared', 'AMBIGUOUS', 'matches tests/test_x.py::test_shared, tests/test_y.py::TestY::test_shared'
         + reading),
        ('a.py::test_twice', 'AMBIGUOUS',
         'matches lineage tests/test_x.py::test_twice, lineage tests/test_y.py::test_twice' + reading),
        ('b.py::TestB::test_cli', 'AMBIGUOUS',
         'another old test has its name; matches tests/test_x.py::test_cli' + reading),
    ]


def test_two_old_tests_of_one_name_with_no_match_are_both_unmatched():
    """Each old test keeps a row of its own, and one with no candidate needs a probe, not a choice."""
    rows = audit_tests.classify({'a.py::test_x', 'b.py::test_x'}, {}, {})
    assert rows == [('a.py::test_x', 'UNMATCHED', 'probe the release for the guard that it protects'),
                    ('b.py::test_x', 'UNMATCHED', 'probe the release for the guard that it protects')]


@pytest.mark.parametrize(('source', 'status', 'summary'), [
    ('def test_classify_sorts_each_old_test_by_what_the_release_holds():\n    pass\n', 0,
     '1 same, 0 renamed, 0 retired, 0 ambiguous, 0 unmatched'),
    ('class TestOld:\n    def test_classify_sorts_each_old_test_by_what_the_release_holds(self):\n        pass\n\n\n'
     'def test_classify_sorts_each_old_test_by_what_the_release_holds():\n    pass\n', 1,
     '0 same, 0 renamed, 0 retired, 2 ambiguous, 0 unmatched'),
    ('def test_the_tool_runs_as_a_program():\n    pass\n', 1, '0 same, 0 renamed, 0 retired, 1 ambiguous, 0 unmatched'),
    ('def test_never_existed_anywhere():\n    pass\n', 1, '0 same, 0 renamed, 0 retired, 0 ambiguous, 1 unmatched'),
], ids=['matched', 'namesakes-in-the-input', 'ambiguous', 'unmatched'])
def test_the_script_exits_1_for_an_ambiguous_or_unmatched_test(tmp_path, monkeypatch, capsys, source, status, summary):
    """The audit of an owned old test file against this checkout prints each test and a summary."""
    old = tmp_path / 'test_old.py'
    old.write_text(source, encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), str(old)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(SCRIPT), run_name='__main__')
    assert exit_info.value.code == status
    assert capsys.readouterr().out.endswith(f'audit_tests: {summary}\n')


@pytest.mark.parametrize('content', [None, 'def broken(:\n'], ids=['missing', 'syntax'])
def test_an_unreadable_file_exits_2(tmp_path, capsys, content):
    """A file that cannot be read or parsed stops the audit with status 2."""
    old = tmp_path / 'test_old.py'
    if content is not None:
        old.write_text(content, encoding='utf-8')
    assert audit_tests.main([str(old)]) == 2
    assert capsys.readouterr().err.startswith('audit_tests: ')


def test_a_lineage_without_a_tests_object_is_refused(tmp_path):
    """A lineage file of another shape cannot answer for any test."""
    (tmp_path / 'tests').mkdir()
    (tmp_path / audit_tests.LINEAGE).write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError, match='has no tests object'):
        audit_tests.load_lineage(tmp_path)


def test_the_lineage_names_only_old_tests_and_current_counterparts():
    """Each entry is a test that no longer exists, and each counterpart that it names exists now.

    A key with a file is a test that this repository removed, so no current test has its ID. A bare key is a
    test of a project's own copies, so no current test has its name. A rename of a counterpart without an
    update of the lineage fails here, so the map stays true.
    """
    current = audit_tests.release_tests(ROOT)
    ids = {test_id for found in current.values() for test_id in found}
    lineage = json.loads((ROOT / audit_tests.LINEAGE).read_text(encoding='utf-8'))['tests']
    assert sorted(key for key in lineage if key in ids or key in current) == []
    named = {re.sub(r'\[.*\]$', '', now) for entry in lineage.values() for now in entry['now']}
    assert sorted(name for name in named if name not in ids and name not in current) == []
    assert all(re.fullmatch(r'v\d+\.\d+\.\d+', entry['since']) and entry['note'] for entry in lineage.values())

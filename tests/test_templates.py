"""Build a new project from the unpublished templates, install this tree's release, and check its documentation."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'templates'
SUFFIX = '.template'


def load(name):
    """Load a tool of ``.agents/tools`` by its file path, because the tools are not a package."""
    spec = importlib.util.spec_from_file_location(name, ROOT / '.agents' / 'tools' / f'{name}.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # Python 3.9's dataclasses look the module up by name.
    spec.loader.exec_module(module)
    return module


sync, check_docs, dispatch = load('sync'), load('check_docs'), load('dispatch')


def git(root, *args):
    """Run git in an owned repository with a fixed identity and return its output."""
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout


def project_path(template):
    """Return the path in a project of a template file: its path below ``templates/``, without ``.template``."""
    relative = template.relative_to(TEMPLATES).as_posix()
    return relative[:-len(SUFFIX)] if relative.endswith(SUFFIX) else relative


def templates():
    """Return every template file, sorted."""
    return sorted(path for path in TEMPLATES.rglob('*') if path.is_file())


@pytest.fixture
def release(tmp_path):
    """Provide an owned release source that holds this tree's published files at one commit."""
    source = tmp_path / 'source'
    source.mkdir()
    names = json.loads((ROOT / 'release.json').read_text(encoding='utf-8'))['files']
    for name in [*names, 'release.json']:
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, source / name)
    git(source, 'init', '-q', '-b', 'main')
    git(source, 'add', '.')
    git(source, 'commit', '-q', '-m', 'release')
    return source


def test_a_project_built_from_the_templates_passes_the_documentation_check(tmp_path, release, monkeypatch, capsys):
    """The templates hold every local file that the synced documents link to, so the new project has no problem."""
    project = tmp_path / 'project'
    project.mkdir()
    git(project, 'init', '-q', '-b', 'main')
    for template in templates():
        target = project / project_path(template)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(template, target)
    git(project, 'add', '.')
    git(project, 'commit', '-q', '-m', 'local files')
    assert sync.main([str(project), '--source', str(release)]) == 0
    git(project, 'add', '.')
    git(project, 'commit', '-q', '-m', 'install')
    capsys.readouterr()

    assert check_docs.main(['--repo', str(project)]) == 0, capsys.readouterr().out
    monkeypatch.chdir(project)
    assert sync.main(['--check']) == 0
    # The install kept the template's own keys, and the reviewer's settings load.
    configuration = json.loads((project / 'agent-workflow.json').read_text(encoding='utf-8'))
    assert configuration['package'] == 'my_app'
    assert dispatch.load_config(project).model == 'gpt-6.2-sol'


def test_the_templates_create_each_local_file_and_no_synced_file():
    """A sync never touches a local file, so no template may sit at a path that the release publishes."""
    published = set(json.loads((ROOT / 'release.json').read_text(encoding='utf-8'))['files'])
    paths = {project_path(template) for template in templates()}
    assert paths == {
        'AGENTS.md', 'DESIGN.md', 'tests/README.md', '.agents/review-profile.md', 'tasks/TODO.md',
        'tasks/open/.gitkeep', 'tasks/closed/.gitkeep', 'scripts/run-gates.sh', 'agent-workflow.json',
    }
    assert not paths & published


def test_the_template_gate_script_is_the_default_of_the_tool_reference():
    """The tool reference shows the default scripts/run-gates.sh, and the template must not drift from it."""
    reference = (ROOT / '.agents' / 'README.md').read_text(encoding='utf-8')
    [script] = re.findall(r'```sh\n(#! /bin/bash\n.*?)```', reference, flags=re.DOTALL)
    template = TEMPLATES / 'scripts/run-gates.sh'
    assert template.read_text(encoding='utf-8') == script.replace('<package>', 'my_app')
    assert template.stat().st_mode & 0o111

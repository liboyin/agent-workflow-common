"""Build the owned repositories and load the scripts that the tests of the review tools share."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REFERENCES = Path(__file__).resolve().parents[1] / '.agents/skills/adversarial-review/references'
PACKAGE = 'sample_app'
CALC = f'{PACKAGE}/calc.py'
TESTS = ['tests/test_calc.py']


def load(name):
    """Load a standalone review script by file path, because the scripts are not a package.

    The module is registered before it runs, as an import would register it: ``dataclass`` looks up the module
    of the class that it decorates in ``sys.modules``, which Python 3.11 to 3.14 need.
    """
    spec = importlib.util.spec_from_file_location(f'review_{name}', REFERENCES / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEST_SOURCE = '''from pathlib import Path

from sample_app.calc import add


def test_add():
    """Add adds."""
    assert add(1, 2) == 3


def test_ignored_files_are_not_copied():
    """The copy holds no ignored content."""
    assert not Path('.env').exists()
'''


def git(root, *args):
    """Run git in an owned repository with a fixed identity and return its output."""
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout


def make_repo(root):
    """Create a repository with a small package, its test, its configuration and an ignored file, committed."""
    (root / PACKAGE).mkdir(parents=True)
    (root / 'tests').mkdir()
    (root / PACKAGE / '__init__.py').touch()
    (root / CALC).write_text('def add(a, b):\n    return a + b\n', encoding='utf-8')
    (root / 'tests/test_calc.py').write_text(TEST_SOURCE, encoding='utf-8')
    (root / 'agent-workflow.json').write_text(json.dumps({'package': PACKAGE}), encoding='utf-8')
    (root / '.gitignore').write_text('.env\n', encoding='utf-8')
    (root / '.env').write_text('SECRET=1\n', encoding='utf-8')
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'add', '.gitignore', 'agent-workflow.json', PACKAGE, 'tests')
    git(root, 'commit', '-q', '-m', 'start')
    return root

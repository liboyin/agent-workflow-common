"""Provide owned shell runs, Git isolation and owned repositories to every test."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from review_repo import make_repo

SCRIPT_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class ShellScriptRunner:
    """Run a shell script under an environment built from scratch rather than inherited.

    Attributes:
        cwd: Working directory of every run; the test's ``tmp_path``.
        home: Owned ``HOME`` directory.
        temp: Owned ``TMPDIR`` directory, separate from ``home`` so tests can assert it is left empty.
    """

    cwd: Path
    home: Path
    temp: Path

    def __call__(self, script, *args, path_dirs=(), env=None, text=True):
        """Run ``bash script *args`` and return the completed process without raising on failure.

        The child sees only ``PATH``, ``HOME``, ``TMPDIR``, ``LC_ALL`` and ``env``. Its stdin is closed
        so an unexpected read ends at EOF instead of waiting on the terminal under ``pytest -s``.

        Args:
            script: Path of the script to run.
            *args: Arguments passed to the script.
            path_dirs: Directories searched before ``os.defpath``, for example a stub directory.
            env: Additional environment variables for the child.
            text: Decode output as text when true; return bytes otherwise.

        Returns:
            The completed process with captured stdout and stderr.
        """
        bash = shutil.which('bash')
        assert bash is not None, 'bash is required to run repository shell scripts'
        child_env = {
            'PATH': os.pathsep.join([*map(str, path_dirs), os.defpath]),
            'HOME': str(self.home),
            'TMPDIR': str(self.temp),
            'LC_ALL': 'en_US.UTF-8' if sys.platform == 'darwin' else 'C.UTF-8',
            **(env or {}),
        }
        return subprocess.run(
            [bash, str(script), *args], cwd=self.cwd, env=child_env, stdin=subprocess.DEVNULL, check=False,
            capture_output=True, text=text, timeout=SCRIPT_TIMEOUT_SECONDS,
        )


def apply_git_isolation(monkeypatch, root):
    """Hide inherited Git configuration from this process and every git child it starts.

    Removes every inherited ``GIT_*`` variable, such as ``GIT_DIR`` or ``GIT_CONFIG_PARAMETERS``, ignores the
    system configuration, and points the global configuration at an absent file under ``root``. The user's
    ``~/.gitconfig``, mounted in the dev container, can then set no signing, hooks or other behavior.

    Args:
        monkeypatch: The test's monkeypatch, which restores the environment afterwards.
        root: A test-owned directory for the absent global configuration path.
    """
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        monkeypatch.delenv(name)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(root / 'absent-global-config'))


@pytest.fixture
def isolate_git():
    """Provide the Git isolation step, for tests that check it."""
    return apply_git_isolation


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch, tmp_path):
    """Run every tooling test, and the code under test, without inherited Git configuration or a gate's base.

    ``worktree_gates.py prepare`` sets ``CHECK_DOCS_BASE`` for this repository's own gates. It names a commit of
    this repository, which no owned test repository holds.
    """
    apply_git_isolation(monkeypatch, tmp_path)
    monkeypatch.delenv('CHECK_DOCS_BASE', raising=False)


@pytest.fixture
def run_shell_script(tmp_path):
    """Provide a runner whose working, home and temporary directories all live under ``tmp_path``."""
    home = tmp_path / 'home'
    temp = tmp_path / 'tmp'
    home.mkdir()
    temp.mkdir()
    return ShellScriptRunner(cwd=tmp_path, home=home, temp=temp)


@pytest.fixture
def repo(tmp_path):
    """Provide an owned repository with the sample package, for the tests of the review tools."""
    return make_repo(tmp_path / 'repo')

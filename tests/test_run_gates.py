"""Exercise scripts/run-gates.sh with an owned uv stub to protect venv isolation and fail-fast behavior."""

import shlex
import shutil
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/run-gates.sh'


def run_gates_with_stub(runner, *, env=None, fail_on=None, fail_status=1, relative=False, setup=None):
    """Run a copy of ``run-gates.sh`` in an owned directory with a stub ``uv`` first on ``PATH``.

    Args:
        runner: The shared shell-script runner; its working directory holds the copy, stub and log.
        env: Optional extra environment variables passed to the script.
        fail_on: Optional 1-based invocation number on which the stub exits with ``fail_status``.
        fail_status: Exit status returned when ``fail_on`` is reached.
        relative: Whether to name the script by a path relative to the runner's directory.
        setup: Optional callable receiving the copied ``repo`` directory before running the script.

    Returns:
        The completed process, the copied repository directory, and parsed invocation tuples
        ``(cwd, virtual_env, uv_project_env, args)``.
    """
    repo = runner.cwd / 'repo'
    repo.mkdir()
    script = repo / 'scripts' / SCRIPT.name
    script.parent.mkdir(parents=True)
    shutil.copy2(SCRIPT, script)
    if setup is not None:
        setup(repo)
    stub_dir = runner.cwd / 'bin'
    stub_dir.mkdir()
    log = runner.cwd / 'uv-invocations'
    counter = runner.cwd / 'uv-count'
    stub = stub_dir / 'uv'
    fail_block = (
        f'count=$(( $(cat {shlex.quote(str(counter))} 2>/dev/null || echo 0) + 1 ))\n'
        f'echo "$count" > {shlex.quote(str(counter))}\n'
        f'if [ "$count" -eq {fail_on} ]; then exit {fail_status}; fi\n'
        if fail_on is not None
        else ''
    )
    stub.write_text(
        '#!/bin/bash\n'
        # %q keeps the boundary of each argument, so an empty one survives shlex.split as ''.
        'printf -v args "%q " "$@"\n'
        'printf "%s|%s|%s|%s\\n" "$PWD" "${VIRTUAL_ENV-<unset>}" "${UV_PROJECT_ENVIRONMENT-<unset>}" "$args" '
        f'>> {shlex.quote(str(log))}\n'
        f'{fail_block}',
        encoding='utf-8',
    )
    stub.chmod(0o755)
    result = runner(script.relative_to(runner.cwd) if relative else script, path_dirs=(stub_dir,), env=env)
    lines = log.read_text(encoding='utf-8').splitlines() if log.exists() else []
    recorded = [tuple(line.split('|', 3)) for line in lines]
    return result, repo, recorded


def _python_selector(args):
    """Return the version passed to ``--python`` in ``args``, or ``None`` if absent."""
    tokens = shlex.split(args)
    for index, token in enumerate(tokens):
        if token == '--python' and index + 1 < len(tokens):
            return tokens[index + 1]
        if token.startswith('--python='):
            return token.split('=', 1)[1]
    return None


def test_run_gates_isolates_virtual_environments_from_caller(run_shell_script):
    """Ambient venv settings never leak into uv runs, and each pinned Python maps to its own venv."""
    result, repo, recorded = run_gates_with_stub(
        run_shell_script,
        env={'VIRTUAL_ENV': '/other/project/.venv', 'UV_PROJECT_ENVIRONMENT': '/opt/venv'},
    )

    assert result.returncode == 0, result.stderr
    assert 'run-gates: every gate passed' in result.stdout
    assert len(recorded) >= 2
    env_by_python = {}
    for cwd, virtual_env, uv_env, args in recorded:
        assert cwd == str(repo)
        assert virtual_env == '<unset>'
        assert uv_env in {'.venv', '.venv-newest'}
        python = _python_selector(args)
        assert python, f'missing --python selector in uv args: {args}'
        assert env_by_python.setdefault(python, uv_env) == uv_env
    assert len(env_by_python) == 2
    # .venv belongs to the default Python of .python-version, and .venv-newest to the other one.
    default = (SCRIPT.parents[1] / '.python-version').read_text(encoding='utf-8').strip()
    assert env_by_python[default] == '.venv'
    assert set(env_by_python.values()) == {'.venv', '.venv-newest'}


def test_run_gates_stops_immediately_when_a_gate_fails(run_shell_script):
    """A failing gate ends the script with that gate's status and runs no later gates."""
    result, _, recorded = run_gates_with_stub(run_shell_script, fail_on=2, fail_status=4)

    assert result.returncode == 4
    assert len(recorded) == 2
    assert 'run-gates: every gate passed' not in result.stdout


def test_an_exported_cdpath_never_moves_the_gates_to_another_checkout(run_shell_script):
    """Named by a relative path, scripts/.. is relative, and CDPATH would resolve it in a decoy checkout."""
    decoy = run_shell_script.cwd / 'decoy'
    (decoy / 'repo/scripts').mkdir(parents=True)
    result, repo, recorded = run_gates_with_stub(run_shell_script, env={'CDPATH': str(decoy)}, relative=True)
    assert result.returncode == 0, result.stderr
    assert recorded
    assert {cwd for cwd, *_ in recorded} == {str(repo)}


def test_fast_static_checks_run_before_pytest(run_shell_script):
    """Lint, docs and type checks run before the test suites so quick failures stop early."""
    result, _, recorded = run_gates_with_stub(run_shell_script)
    assert result.returncode == 0, result.stderr
    commands = [args for *_, args in recorded]
    pytest_indices = [index for index, args in enumerate(commands) if 'check_repo_coverage.py' in args]
    static_indices = [index for index, args in enumerate(commands) if 'check_repo_coverage.py' not in args]
    assert pytest_indices and static_indices
    assert max(static_indices) < min(pytest_indices)


def test_linked_worktree_caches_venvs_by_uv_lock_hash(run_shell_script):
    """In a linked worktree (.git file + uv.lock), venvs live under XDG_CACHE_HOME keyed by uv.lock's SHA-256."""
    cache = run_shell_script.cwd / 'cache'

    def linked(lock_text):
        def prepare_repo(repo):
            (repo / '.git').write_text('gitdir: /tmp/fake-worktree\n', encoding='utf-8')
            (repo / 'uv.lock').write_text(lock_text, encoding='utf-8')
        return prepare_repo

    result1, _, recorded1 = run_gates_with_stub(
        run_shell_script, env={'XDG_CACHE_HOME': str(cache)}, setup=linked('version = 1\n'),
    )
    assert result1.returncode == 0, result1.stderr
    envs1 = {uv_env for _, _, uv_env, _ in recorded1}
    assert len(envs1) == 2
    assert all(env.startswith(f'{cache}/agent-workflow-common/venvs/') for env in envs1)

    # A changed uv.lock produces a distinct cache key.
    shutil.rmtree(run_shell_script.cwd / 'repo')
    shutil.rmtree(run_shell_script.cwd / 'bin')
    (run_shell_script.cwd / 'uv-invocations').unlink()
    result2, _, recorded2 = run_gates_with_stub(
        run_shell_script, env={'XDG_CACHE_HOME': str(cache)}, setup=linked('version = 2\n'),
    )
    assert result2.returncode == 0, result2.stderr
    envs2 = {uv_env for _, _, uv_env, _ in recorded2}
    assert len(envs2) == 2
    assert envs1.isdisjoint(envs2)


def test_linked_worktree_falls_back_to_local_venvs_when_cache_is_unwritable(run_shell_script):
    """When XDG_CACHE_HOME cannot be created, a linked worktree falls back cleanly to .venv and .venv-newest."""
    blocker = run_shell_script.cwd / 'not-a-dir'
    blocker.write_text('file\n', encoding='utf-8')

    def prepare_repo(repo):
        (repo / '.git').write_text('gitdir: /tmp/fake-worktree\n', encoding='utf-8')
        (repo / 'uv.lock').write_text('version = 1\n', encoding='utf-8')

    result, _, recorded = run_gates_with_stub(
        run_shell_script, env={'XDG_CACHE_HOME': str(blocker)}, setup=prepare_repo,
    )
    assert result.returncode == 0, result.stderr
    assert {uv_env for _, _, uv_env, _ in recorded} == {'.venv', '.venv-newest'}

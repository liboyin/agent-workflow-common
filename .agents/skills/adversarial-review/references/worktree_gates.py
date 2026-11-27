#!/usr/bin/env python3
"""Prepare a committed candidate for review, check a reviewer worktree, and land the reviewed commit.

The candidate is the range of commits from a base to a tip. ``prepare`` runs the gates on the tip and
gives the reviewer a fresh worktree at the same commit:

1. It refuses a source checkout with an uncommitted change or a new file that Git does not ignore, unless
   the path is one that ``worktree_gates.local_only`` declares. The tip is the checkout's ``HEAD``, and the
   base is its merge base with ``main`` unless ``--base`` names it. The base must be an ancestor of the tip,
   and the range must not be empty.
2. It creates a gate worktree at the tip in a temporary directory. It refuses a gitlink and a symlink that
   resolves outside the worktree, before any gate runs.
3. It runs ``./run-gates.sh`` there, with ``PYTHONPATH`` set to the worktree, so ``check-coverage.sh``
   measures that checkout. A gate that moves ``HEAD`` or leaves a change that ``git status`` shows fails
   the preparation, even when it exits 0. The gate worktree is then removed, with every ignored output.
4. It creates the reviewer worktree at the tip. Its record, in the worktree's own Git directory, holds the
   base and the tip.

Neither worktree runs a hook: each is created without a checkout and filled by ``git read-tree``.

``verify`` checks that a reviewer worktree is still a clean checkout of its tip, and prints the base and the
tip. Both reviewer paths run it immediately before the reviewer starts. ``remove`` removes a reviewer worktree
that passes ``verify``. It refuses one with an ignored file, which could be someone's only copy.

``land`` brings the reviewed change to a branch. It checks that the tree of the commit equals the reviewed
tip's tree, apart from an append to each named completion record, ``tasks/closed/<ID>.md``, which keeps its
mode and its reviewed bytes, and it needs at least one record. It then fast-forwards the branch to exactly that
commit, and refuses if the branch moved to a commit that the candidate does not contain. It moves only the branch,
never a checkout, and git refuses a branch that a worktree uses.

Configuration: the optional ``worktree_gates`` object of ``agent-workflow.json`` in the source checkout.

    {"worktree_gates": {"local_only": [".devcontainer/docker-compose.devcontainer.yaml"]}}

``local_only`` lists root-relative paths whose local changes the preparation expects and prints. An entry
also covers every path below it. The default is none.

Agentic operations are sequential, as WORKFLOW.md requires, and the tool assumes an ordinary repository. It
refuses only mistakes whose result a restore from Git cannot repair, and a Git error stops it with Git's message.

The tool needs Python 3.9 or later and Git. It uses only the standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CONFIG_FILE = 'agent-workflow.json'
RECORD = 'worktree-gates.json'
NO_HOOKS = ('-c', 'core.hooksPath=/dev/null')


class Changed(ValueError):
    """A worktree or a candidate that no longer matches what was gated or reviewed."""


def _git(root: Path, *arguments: str) -> str:
    """Return the output of a git command run in ``root``."""
    return os.fsdecode(_git_bytes(root, *arguments))


def _git_bytes(root: Path, *arguments: str) -> bytes:
    """Return the raw output of a git command run in ``root``."""
    return subprocess.run(['git', '-C', str(root), *arguments], check=True, capture_output=True).stdout


def _is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """Return whether ``ancestor`` is an ancestor of ``descendant``, or the same commit."""
    command = ['git', '-C', str(root), 'merge-base', '--is-ancestor', ancestor, descendant]
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


def _commit(root: Path, name: str) -> str:
    """Return the full hash of the commit that ``name`` names.

    Raises:
        ValueError: If ``name`` names no commit.
    """
    try:
        return _git(root, 'rev-parse', '--verify', '--quiet', f'{name}^{{commit}}').strip()
    except subprocess.CalledProcessError:
        raise ValueError(f'{name} names no commit') from None


def check_contained(worktree: Path, tip: str) -> None:
    """Raise ValueError if the tip holds a gitlink, or a symlink that resolves outside the worktree.

    A submodule's content is in no reviewed tree, and a link out of the tree lets a gate or the reviewer read
    files that no review sees.
    """
    entries = [entry.split('\t', 1) for entry in _git(worktree, 'ls-tree', '-r', '-z', tip).split('\0') if entry]
    gitlinks = [name for meta, name in entries if meta.startswith('160000 ')]
    if gitlinks:
        raise ValueError(f'{gitlinks} are gitlinks, such as submodules, whose content the review cannot see')
    root = worktree.resolve()
    escaping = [
        name for meta, name in entries
        if meta.startswith('120000 ') and not (worktree / name).resolve().is_relative_to(root)
    ]
    if escaping:
        raise ValueError(f'{escaping} are symlinks that resolve outside the worktree')


def changes(worktree: Path, tip: str) -> str:
    """Return how the worktree differs from a clean checkout of ``tip``, as git status shows it; empty if not."""
    moved = '' if _commit(worktree, 'HEAD') == tip else f'HEAD moved from {tip}\n'
    return moved + _git(worktree, 'status', '--porcelain', '--untracked-files=all')


def load_local_only(repo: Path) -> list[str]:
    """Return the paths that ``worktree_gates.local_only`` declares in the source checkout's configuration."""
    path = repo / CONFIG_FILE
    if not path.is_file():
        return []
    config = json.loads(path.read_text(encoding='utf-8'))
    return list(config.get('worktree_gates', {}).get('local_only', []))


def dirty_paths(repo: Path) -> list[str]:
    """Return every path of the source checkout that differs from ``HEAD`` or is new and not ignored."""
    status = _git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')
    # Each entry is two status letters, a space and the path.
    return sorted(entry[3:] for entry in status.split('\0') if entry)


def _is_local(name: str, local_only: list[str]) -> bool:
    """Return whether ``name`` is a declared local path or lies below one."""
    return any(name == path or name.startswith(f'{path}/') for path in local_only)


def resolve_range(repo: Path, base: str | None) -> tuple[str, str]:
    """Return the full hashes of the base and the tip, the source checkout's ``HEAD``.

    Raises:
        ValueError: If no base can be found, the base is not an ancestor of the tip, or the range is empty.
    """
    tip = _commit(repo, 'HEAD')
    if base is None:
        try:
            # The branch, not a tag that is also called main.
            base = _git(repo, 'merge-base', 'refs/heads/main', tip).strip()
        except subprocess.CalledProcessError:
            raise ValueError('the tip has no merge base with main; name the base with --base') from None
    else:
        base = _commit(repo, base)
    if not _is_ancestor(repo, base, tip):
        raise ValueError(f'the base {base} is not an ancestor of the tip {tip}')
    if base == tip:
        raise ValueError(f'the range from the base to the tip {tip} is empty; commit the candidate on a work branch')
    return base, tip


def _add_worktree(repo: Path, worktree: Path, tip: str) -> None:
    """Create a detached worktree at ``tip`` without running any hook.

    ``git worktree add`` runs the post-checkout hook only when it checks files out, and ``git read-tree``
    runs none, so no hook of the repository, wherever it is configured, runs in either worktree.
    """
    _git(repo, *NO_HOOKS, 'worktree', 'add', '--detach', '--no-checkout', str(worktree), tip)
    _git(worktree, *NO_HOOKS, 'read-tree', '--reset', '-u', tip)


def _record_path(worktree: Path) -> Path:
    """Return where the record of a reviewer worktree lives: its own git directory, outside its files."""
    return Path(_git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / RECORD


def run_gates(worktree: Path) -> bool:
    """Run ``./run-gates.sh`` in the worktree, with ``PYTHONPATH`` set to it; return whether it passed."""
    env = {**os.environ, 'PYTHONPATH': str(worktree)}
    status = subprocess.run(['./run-gates.sh'], cwd=worktree, env=env, stdin=subprocess.DEVNULL).returncode
    print(f"{'PASSED' if status == 0 else 'FAILED'} ./run-gates.sh", flush=True)
    return status == 0


def gate(repo: Path, tip: str) -> bool:
    """Run the gates in a temporary worktree at ``tip``, which is then removed; return whether they passed.

    Raises:
        ValueError: If the worktree is not contained, as ``check_contained`` checks.
        Changed: If the gates moved ``HEAD`` or left a change that git status shows.
    """
    with tempfile.TemporaryDirectory(prefix='worktree-gates-') as parent:
        worktree = Path(parent) / 'gates'
        _add_worktree(repo, worktree, tip)
        try:
            check_contained(worktree, tip)
            if not run_gates(worktree):
                return False
            changed = changes(worktree, tip)
            if changed:
                raise Changed(f'the gates changed the gate worktree:\n{changed}')
            return True
        finally:
            # Nothing that the gates leave is reviewed, so the worktree goes with every ignored file.
            _git(repo, 'worktree', 'remove', '--force', str(worktree))


def prepare(repo: Path, worktree: Path, base: str | None) -> tuple[str, str] | None:
    """Gate the candidate and create the reviewer worktree; return the base and the tip, or None on a failed gate.

    Raises:
        ValueError: If the source checkout is dirty outside its declared local paths, the range is unusable,
            or the gate worktree is not contained.
        Changed: If the gates changed their worktree.
    """
    local_only = load_local_only(repo)
    dirty = dirty_paths(repo)
    forgotten = [name for name in dirty if not _is_local(name, local_only)]
    if forgotten:
        raise ValueError(f'{forgotten} are not committed; commit them, or declare a local-only path')
    for name in dirty:
        print(f'worktree_gates: the local change in {name} stays out of the review, as local_only declares')
    base, tip = resolve_range(repo, base)
    if not gate(repo, tip):
        return None
    _add_worktree(repo, worktree, tip)
    _record_path(worktree).write_text(json.dumps({'base': base, 'tip': tip}), encoding='utf-8')
    return base, tip


def verify(worktree: Path) -> tuple[str, str]:
    """Return the base and the tip of a reviewer worktree, after checking that it is a clean checkout of the tip.

    Raises:
        ValueError: If the worktree has no record of this tool.
        Changed: If its ``HEAD`` moved, or git status shows a change.
    """
    try:
        record = json.loads(_record_path(worktree).read_text(encoding='utf-8'))
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(f'{worktree} is not a reviewer worktree that this tool prepared') from None
    changed = changes(worktree, record['tip'])
    if changed:
        raise Changed(f'the reviewer worktree changed after the preparation:\n{changed}')
    return record['base'], record['tip']


def remove(repo: Path, worktree: Path) -> None:
    """Remove a reviewer worktree that passes ``verify`` and holds no ignored file, which git would delete.

    Raises:
        ValueError: If the worktree has no record of this tool.
        Changed: If it changed after the preparation, or holds an ignored file.
    """
    verify(worktree)
    status = _git(worktree, 'status', '--porcelain=v1', '-z', '--ignored', '--untracked-files=all')
    ignored = sorted(entry[3:] for entry in status.split('\0') if entry.startswith('!! '))
    if ignored:
        raise Changed(f'the reviewer worktree holds the ignored files {ignored}, which git would delete')
    _git(repo, 'worktree', 'remove', str(worktree))


def merge_problems(repo: Path, reviewed: str, commit: str, records: list[str]) -> list[str]:
    """Return why ``commit`` holds more than the reviewed tip plus an append to each named record.

    Each named record must be a regular file in both trees, with the same mode, whose reviewed bytes are
    a strict prefix of its new bytes. Every other path must be identical, so a removed or renamed record,
    a rewritten acceptance criterion and any other edit are reported.
    """
    problems = []
    raw = _git(repo, 'diff-tree', '-r', '-z', '--no-renames', reviewed, commit)
    fields = [field for field in raw.split('\0') if field]
    # Each change is a header ':old-mode new-mode old-blob new-blob status' and a path.
    changed = {name: header[1:].split(' ') for header, name in zip(fields[0::2], fields[1::2])}
    for name, (old_mode, new_mode, old_blob, new_blob, status) in sorted(changed.items()):
        if name not in records:
            problems.append(f'{name} differs from the reviewed tip')
        elif status != 'M' or old_mode != new_mode or old_mode not in ('100644', '100755'):
            problems.append(f'{name} is not the same regular file, with the same mode, as at the reviewed tip')
        elif not _git_bytes(repo, 'cat-file', 'blob', new_blob).startswith(
            _git_bytes(repo, 'cat-file', 'blob', old_blob),
        ):
            problems.append(f'{name} does not keep its reviewed bytes; only an append is allowed')
    problems += [f'{name} gains no verdict or evidence' for name in records if name not in changed]
    return problems


def land(repo: Path, reviewed: str, commit: str, records: list[str], branch: str) -> list[str]:
    """Fast-forward ``branch`` to ``commit`` once it holds only the reviewed tip and the appended evidence.

    Returns:
        The problems that stopped the landing; the branch moved only if there are none.

    Raises:
        ValueError: If no record is named, a name is not a completion record, or a revision names no commit.
    """
    if not records:
        raise ValueError('name the completion record of each task with --record; each one gains the verdict')
    others = [name for name in records if not re.fullmatch(r'tasks/closed/[^/]+\.md', name)]
    if others:
        raise ValueError(f'{others} are no completion records; a record is tasks/closed/<ID>.md')
    reviewed, commit = _commit(repo, reviewed), _commit(repo, commit)
    problems = merge_problems(repo, reviewed, commit, records)
    if problems:
        return problems
    old = _commit(repo, f'refs/heads/{branch}')
    if not _is_ancestor(repo, old, commit):
        return [
            f'{branch} moved to {old}, which {commit} does not contain; integrate it into the candidate, '
            'run the gates again and obtain a follow-up review',
        ]
    # git branch refuses a branch that a worktree uses, so no checkout changes. It moves only the ref.
    _git(repo, *NO_HOOKS, 'branch', '--force', branch, commit)
    return []


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero on success. One when a gate failed, a worktree or a candidate changed, or the landing was refused.
        Two when the command could not run, such as for a dirty checkout, an unusable range or a git error.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        '--repo', type=Path, default=Path.cwd(), help='the source checkout; default: the working directory',
    )
    commands = parser.add_subparsers(dest='command', required=True)
    preparing = commands.add_parser('prepare', help='gate the tip and create the reviewer worktree')
    preparing.add_argument('worktree', type=Path, help='a new path outside the repository, for the reviewer worktree')
    preparing.add_argument('--base', help="the base commit; default: the merge base of main and the tip")
    verifying = commands.add_parser('verify', help='check a reviewer worktree and print its base and tip')
    verifying.add_argument('worktree', type=Path)
    removing = commands.add_parser('remove', help='remove a reviewer worktree that prepare made')
    removing.add_argument('worktree', type=Path)
    landing = commands.add_parser('land', help='check the commit for the branch and fast-forward the branch to it')
    landing.add_argument('reviewed', help='the reviewed tip')
    landing.add_argument('commit', help='the commit for the branch: the reviewed tree plus the appended evidence')
    landing.add_argument(
        '--record', action='append', required=True, help='a completion record that gains evidence; repeatable',
    )
    landing.add_argument('--branch', default='main', help='the branch to fast-forward; default: main')
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        if args.command == 'prepare':
            prepared = prepare(repo, args.worktree.resolve(), args.base)
            if prepared is None:
                return 1
            print(f'BASE {prepared[0]}\nTIP {prepared[1]}\nREVIEWER WORKTREE {args.worktree.resolve()}')
        elif args.command == 'verify':
            base, tip = verify(args.worktree.resolve())
            print(f'BASE {base}\nTIP {tip}')
        elif args.command == 'remove':
            remove(repo, args.worktree.resolve())
        else:
            commit = _commit(repo, args.commit)
            problems = land(repo, args.reviewed, commit, args.record, args.branch)
            for problem in problems:
                print(f'worktree_gates: {problem}', file=sys.stderr)
            if problems:
                return 1
            print(f'LANDED {args.branch} {commit}')
    except Changed as error:
        print(f'worktree_gates: {error}', file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f'worktree_gates: {os.fsdecode(error.stderr or b"").strip() or error}', file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f'worktree_gates: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

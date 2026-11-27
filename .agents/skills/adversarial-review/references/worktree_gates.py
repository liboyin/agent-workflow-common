#!/usr/bin/env python3
"""Prepare a committed candidate for review, check a reviewer worktree, and land the reviewed commit.

The candidate is the range of commits from a base to a tip. ``prepare`` runs the gates on the tip and
gives the reviewer a fresh worktree at the same commit:

1. It refuses a source checkout with an uncommitted change or a new file that Git does not ignore, unless
   the path is one that ``worktree_gates.local_only`` declares. The tip is the checkout's ``HEAD``, and the
   base is its merge base with ``main`` unless ``--base`` names it. The base must be an ancestor of the tip,
   and the range must not be empty.
2. It creates a gate worktree at the tip in a temporary directory. It refuses a gitlink, a special file and
   a symlink whose resolution leaves the worktree at any step, before any gate runs. It then fingerprints
   the working bytes of every path that Git does not ignore.
3. It runs ``./run-gates.sh`` there, with ``PYTHONPATH`` set to the worktree, so ``check-coverage.sh``
   measures that checkout. A gate that moves ``HEAD`` or changes a path that Git does not ignore fails the
   preparation, even when it exits 0. The gate worktree is then removed, with every ignored output.
4. It creates the reviewer worktree at the tip, checks it the same way and requires the gated fingerprint.
   Its record, in the worktree's own Git directory, holds the base, the tip and the fingerprint.

Neither worktree runs a hook: each is created without a checkout and filled by ``git read-tree``, with
sparse checkout off and symlinks on, so every tracked path of the tip is there as committed. ``prepare``,
``verify`` and ``land`` refuse a repository with replacement refs or grafts, which would show the gates, the
reviewer's diff or the landing check other objects than those that a branch publishes.

``verify`` checks a reviewer worktree against its record and prints the base and the tip. Both reviewer
paths run it immediately before the reviewer starts. ``remove`` removes a reviewer worktree that still
matches its record. It refuses one with an ignored file, which could be someone's only copy, and ``git worktree
remove``, which it runs, refuses one with a staged, modified or untracked path at the removal itself.

``land`` brings the reviewed change to a branch. It checks that the tree of the commit equals the reviewed
tip's tree, apart from an append to each named completion record, ``tasks/closed/<ID>.md``, which keeps its
mode and its reviewed bytes, and it needs at least one record. It then fast-forwards the branch to exactly that
commit, and refuses if the branch moved to a commit that the candidate does not contain. It moves only the branch,
never a checkout: git refuses a branch that a worktree uses, and ``land`` refuses a symbolic one.

Configuration: the optional ``worktree_gates`` object of ``agent-workflow.json`` in the source checkout.

    {"worktree_gates": {"local_only": [".devcontainer/docker-compose.devcontainer.yaml"]}}

``local_only`` lists root-relative paths whose local changes the preparation expects and prints. An entry
also covers every path below it. The default is none.

Agentic operations are sequential, as WORKFLOW.md requires, so nothing else changes the repository, a branch or a
worktree while a command runs. The tool guards against mistakes and the states that git leaves, not against such
a concurrent change.

The tool needs Python 3.9 or later and Git. It uses only the standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

CONFIG_FILE = 'agent-workflow.json'
RECORD = 'worktree-gates.json'
NO_HOOKS = ('-c', 'core.hooksPath=/dev/null')
# Every tracked path of the tip, and every symlink as a link, which the containment check then sees.
FILL = ('-c', 'core.sparseCheckout=false', '-c', 'index.sparse=false', '-c', 'core.symlinks=true')
COMMIT = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')


class Changed(ValueError):
    """A worktree or a candidate that no longer matches what was gated or reviewed."""


def _relative(name: str) -> str:
    """Return a path as git spells it, without ``.`` or empty components.

    Raises:
        ValueError: If the path is empty, absolute or climbs with ``..``, so it could leave the tree.
    """
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'{name!r} is not a relative path inside the repository')
    return path.as_posix()


def _git(root: Path, *arguments: str) -> str:
    """Return the output of a git command run in ``root``; pathspecs are taken literally.

    The output is decoded from bytes, not read as text: text mode translates a carriage return, which git
    allows in a path name, into a newline, and the path would then name no file.
    """
    return os.fsdecode(_git_bytes(root, *arguments))


def _git_bytes(root: Path, *arguments: str) -> bytes:
    """Return the raw output of a git command run in ``root``, without optional locks.

    Optional locks are off, so that ``git status`` does not rewrite the index of the checkout it reads.
    """
    command = ['git', '--no-optional-locks', '--literal-pathspecs', '-C', str(root), *arguments]
    return subprocess.run(command, check=True, capture_output=True).stdout


def _is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """Return whether ``ancestor`` is an ancestor of ``descendant``, or the same commit."""
    command = ['git', '-C', str(root), 'merge-base', '--is-ancestor', ancestor, descendant]
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


def _git_path(root: Path, *arguments: str) -> Path:
    """Return the path that a git command prints, without its final newline; a path may end with a space."""
    return root / _git(root, *arguments)[:-1]


def _commit(root: Path, name: str) -> str:
    """Return the full hash of the commit that ``name`` names.

    Raises:
        ValueError: If ``name`` names no commit, or starts with a dash, which git would read as an option.
    """
    if name.startswith('-'):
        raise ValueError(f'{name!r} is not a revision')
    try:
        return _git(root, 'rev-parse', '--verify', '--quiet', f'{name}^{{commit}}').strip()
    except subprocess.CalledProcessError:
        raise ValueError(f'{name} names no commit') from None


def _refuse_rewritten_objects(repo: Path) -> None:
    """Raise ValueError if replacement refs or grafts could make git show other objects than a branch publishes.

    A replacement can give the reviewer an empty diff, or the landing check an evidence-only tree, for a commit
    that holds more. A graft changes the ancestry that the base and the fast-forward rely on.
    """
    base = os.environ.get('GIT_REPLACE_REF_BASE', 'refs/replace/')
    if _git(repo, 'for-each-ref', '--format=%(refname)', base).strip():
        raise ValueError(f'the repository has replacement refs under {base}; remove them with git replace -d')
    if _git_path(repo, 'rev-parse', '--git-path', 'info/grafts').exists():
        raise ValueError('the repository has grafts, which change the ancestry that the review and landing rely on')


def _refuse_symlinked_parents(root: Path, files: list[str]) -> None:
    """Raise ValueError if a file lies below a symlink under ``root``."""
    for name in files:
        if any((root / parent).is_symlink() for parent in PurePosixPath(name).parents):
            raise ValueError(f'{name} lies below a symlink in {root}')


def _stays_inside(root: Path, name: str) -> bool:
    """Return whether resolving ``name`` below ``root`` never leaves ``root``, at any step of any link it follows.

    Checking only where a link ends is not enough: a chain that passes through a link outside the tree and
    comes back in reads the same file today, but that outer link can be repointed later without changing any
    fingerprint. The walk follows each component as the kernel does, and refuses an absolute target, a ``..``
    above ``root`` and a chain longer than the kernel's limit of 40 links.

    Args:
        root: The resolved worktree.
        name: A root-relative path whose parents are not symlinks.
    """
    current, pending, links = root, list(PurePosixPath(name).parts), 0
    while pending:
        # PurePosixPath drops every '.' component, so a part is a name or '..'.
        part = pending.pop(0)
        if part == '..':
            if current == root:
                return False
            current = current.parent
            continue
        step = current / part
        if not step.is_symlink():
            current = step
            continue
        links += 1
        target = os.readlink(step)
        if links > 40 or os.path.isabs(target):
            return False
        pending[:0] = PurePosixPath(target).parts
    return True


def _fingerprint(path: Path) -> tuple[str, bytes] | None:
    """Return what identifies a working file: its kind, with a link's target or a file's content and mode.

    A directory has a kind but no content, so it differs from any file. So does a special file, such as a
    FIFO, which is never opened: reading one would wait for a writer.
    """
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(mode):
        return 'link', os.fsencode(path.readlink())
    if stat.S_ISDIR(mode):
        return 'directory', b''
    if not stat.S_ISREG(mode):
        return 'special', b''
    return f'file {os.access(path, os.X_OK)}', path.read_bytes()


def _recorded(path: Path) -> list[str] | None:
    """Return a path's fingerprint in the form a record stores: its kind and a SHA-256."""
    fingerprint = _fingerprint(path)
    return None if fingerprint is None else [fingerprint[0], hashlib.sha256(fingerprint[1]).hexdigest()]


def _working_paths(worktree: Path) -> dict[str, list[str] | None]:
    """Return the fingerprint of every tracked or untracked path that git does not ignore, as it is on disk.

    Git's own view cannot stand in for this: its clean filters and ``eol`` attributes can map an edited file
    to an unchanged blob. A deleted tracked file maps to None.

    Raises:
        ValueError: If a path lies below a symlink, so its bytes could come from outside the worktree, or
            the worktree holds a special file that git does not ignore.
    """
    _refuse_special_files(worktree)
    listed = _git(worktree, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    names = sorted({name for name in listed.split('\0') if name})
    _refuse_symlinked_parents(worktree, names)
    return {name: _recorded(worktree / name) for name in names}


def _special_files(worktree: Path) -> list[str]:
    """Return every FIFO, socket or device file in the worktree; the walk follows no symlink and skips ``.git``."""
    special = []
    for directory, subdirectories, files in os.walk(worktree):
        subdirectories[:] = [name for name in subdirectories if name != '.git']
        for name in files:
            if name == '.git':
                continue
            path = Path(directory, name)
            mode = path.lstat().st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
                special.append(path.relative_to(worktree).as_posix())
    return sorted(special)


def _nested_repositories(worktree: Path) -> list[str]:
    """Return every ``.git`` entry below the worktree's root, a repository whose commits git would delete with it."""
    nested = []
    for directory, subdirectories, files in os.walk(worktree):
        if Path(directory) != worktree:
            nested += [Path(directory, '.git').relative_to(worktree).as_posix() for name in subdirectories + files
                       if name == '.git']
        subdirectories[:] = [name for name in subdirectories if name != '.git']
    return sorted(nested)


def _refuse_special_files(worktree: Path) -> None:
    """Raise ValueError if the worktree holds a FIFO, a socket or a device file that git does not ignore.

    ``git ls-files`` lists no such file, so no fingerprint would cover it, and a gate could leave one for the
    reviewer. ``git check-ignore`` applies git's own ignore rules, so a special file below an ignored path, such
    as a gate's cache, is allowed.
    """
    special = _special_files(worktree)
    if not special:
        return
    # check-ignore takes path names, not pathspecs, and refuses --literal-pathspecs.
    command = ['git', '-C', str(worktree), 'check-ignore', '-z', '--stdin']
    done = subprocess.run(command, input=os.fsencode('\0'.join(special)), capture_output=True, check=False)
    if done.returncode not in (0, 1):
        raise subprocess.CalledProcessError(done.returncode, command, done.stdout, done.stderr)
    ignored = {os.fsdecode(name) for name in done.stdout.split(b'\0') if name}
    kept = sorted(set(special) - ignored)
    if kept:
        raise ValueError(f'{kept} are special files, such as FIFOs, that git cannot track or compare')


def contained_paths(worktree: Path, tip: str) -> dict[str, list[str] | None]:
    """Return the fingerprints of a worktree at ``tip``, after checking that nothing in it leads outside it.

    Raises:
        ValueError: If the tip holds a gitlink, such as a submodule, whose content no review sees, a path
            lies below a symlink, the worktree holds a special file that git does not ignore, or a symlink's
            resolution leaves the worktree at any step.
    """
    listing = _git(worktree, 'ls-tree', '-r', '-z', tip)
    gitlinks = [entry.split('\t', 1)[1] for entry in listing.split('\0') if entry.startswith('160000 ')]
    if gitlinks:
        raise ValueError(f'{gitlinks} are gitlinks, such as submodules, whose content the review cannot see')
    paths = _working_paths(worktree)
    root = worktree.resolve()
    escaping = [name for name in paths if (root / name).is_symlink() and not _stays_inside(root, name)]
    if escaping:
        raise ValueError(f'{escaping} are symlinks whose resolution leaves the worktree')
    return paths


def load_local_only(repo: Path) -> list[str]:
    """Return the paths that ``worktree_gates.local_only`` declares in the source checkout's configuration.

    Raises:
        ValueError: If the configuration is not valid JSON, the ``worktree_gates`` object has an unknown key,
            or ``local_only`` is not a list of relative paths inside the repository.
    """
    path = repo / CONFIG_FILE
    if not path.is_file():
        return []
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f'{CONFIG_FILE}: {error}') from None
    table = config.get('worktree_gates', {}) if isinstance(config, dict) else None
    if not isinstance(table, dict):
        raise ValueError(f'{CONFIG_FILE}: the file or worktree_gates is not an object')
    unknown = sorted(set(table) - {'local_only'})
    if unknown:
        raise ValueError(f'{CONFIG_FILE}: unknown key worktree_gates.{unknown[0]}')
    local_only = table.get('local_only', [])
    if not isinstance(local_only, list) or not all(isinstance(name, str) for name in local_only):
        raise ValueError(f'{CONFIG_FILE}: worktree_gates.local_only must be a list of paths')
    return [_relative(name) for name in local_only]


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
    runs none, so no hook of the repository, wherever it is configured, runs in either worktree. Sparse
    checkout is off for the fill, because a sparse pattern of the repository would leave tracked paths out
    of both worktrees alike. Symlinks are on, whatever the configuration says, because a link that git wrote as
    a plain file would escape the containment check. A worktree that git registered but could not fill is
    removed again.
    """
    subprocess.run(
        ['git', '-C', str(repo), *NO_HOOKS, 'worktree', 'add', '--detach', '--no-checkout', str(worktree), tip],
        check=True, capture_output=True,
    )
    try:
        _git(worktree, *NO_HOOKS, *FILL, 'read-tree', '--reset', '-u', tip)
    except (OSError, subprocess.CalledProcessError):
        _remove_worktree(repo, worktree)
        raise


def _remove_worktree(repo: Path, worktree: Path) -> None:
    """Remove a worktree that this tool created, with every file in it."""
    subprocess.run(
        ['git', '-C', str(repo), 'worktree', 'remove', '--force', str(worktree)], check=True, capture_output=True,
    )


def _record_path(worktree: Path) -> Path:
    """Return where the record of a reviewer worktree lives: its own git directory, outside its files."""
    return _git_path(worktree, 'rev-parse', '--absolute-git-dir') / RECORD


def run_gates(worktree: Path) -> bool:
    """Run ``./run-gates.sh`` in the worktree, with ``PYTHONPATH`` set to it; return whether it passed."""
    env = {**os.environ, 'PYTHONPATH': str(worktree)}
    try:
        status = subprocess.run(['./run-gates.sh'], cwd=worktree, env=env, stdin=subprocess.DEVNULL).returncode
        reason = ''
    except OSError as error:
        # A project without the script, or with one that is not executable, fails like a failing gate.
        status, reason = 127, f': {error.strerror}'
    print(f"{'PASSED' if status == 0 else 'FAILED'} ./run-gates.sh{reason}", flush=True)
    return status == 0


def gate(repo: Path, tip: str) -> dict[str, list[str] | None] | None:
    """Run the gates in a temporary worktree at ``tip``; return its fingerprint, or None if a gate failed.

    The worktree is removed on every path, because nothing that the gates leave in it is reviewed.

    Raises:
        ValueError: If the worktree is not contained, as ``contained_paths`` checks, or lacks a tracked path.
        Changed: If the gates moved ``HEAD`` or changed a path that git does not ignore.
    """
    parent = Path(tempfile.mkdtemp(prefix='worktree-gates-'))
    worktree = parent / 'gates'
    try:
        _add_worktree(repo, worktree, tip)
        try:
            before = contained_paths(worktree, tip)
            absent = sorted(name for name, recorded in before.items() if recorded is None)
            if absent:
                raise ValueError(f'the checkout of the tip lacks {absent}, so no gate or review would see them')
            if not run_gates(worktree):
                return None
            if _commit(worktree, 'HEAD') != tip:
                raise Changed('a gate moved HEAD in the gate worktree')
            after = contained_paths(worktree, tip)
            changed = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
            if changed or set(before) != set(after):
                raise Changed(f'the gates changed {changed} in the gate worktree')
            return before
        finally:
            _remove_worktree(repo, worktree)
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def prepare(repo: Path, worktree: Path, base: str | None) -> tuple[str, str] | None:
    """Gate the candidate and create the reviewer worktree; return the base and the tip, or None on a failed gate.

    Raises:
        ValueError: If the source checkout is dirty outside its declared local paths, the range is unusable,
            the worktree path lies inside the repository, or a worktree is not contained.
        Changed: If the gates changed their worktree, or the reviewer worktree differs from the gated one.
    """
    if worktree.is_relative_to(repo):
        raise ValueError(f'{worktree} lies inside the repository; name a path outside it')
    # Replacements would mislead git status too, so they are refused first.
    _refuse_rewritten_objects(repo)
    local_only = load_local_only(repo)
    dirty = dirty_paths(repo)
    forgotten = [name for name in dirty if not _is_local(name, local_only)]
    if forgotten:
        raise ValueError(f'{forgotten} are not committed; commit them, or declare a local-only path')
    for name in dirty:
        print(f'worktree_gates: the local change in {name} stays out of the review, as local_only declares')
    base, tip = resolve_range(repo, base)
    gated = gate(repo, tip)
    if gated is None:
        return None
    _add_worktree(repo, worktree, tip)
    try:
        if contained_paths(worktree, tip) != gated:
            raise Changed('the reviewer worktree differs from the gated worktree at the same commit')
        record = {'base': base, 'tip': tip, 'paths': gated}
        _record_path(worktree).write_text(json.dumps(record, indent=1, sort_keys=True), encoding='utf-8')
    except (OSError, ValueError, subprocess.CalledProcessError):
        _remove_worktree(repo, worktree)
        raise
    return base, tip


def verify(worktree: Path) -> tuple[str, str]:
    """Return the base and the tip of a reviewer worktree, after checking it against its record.

    Raises:
        ValueError: If the worktree has no readable record of this tool, or the repository has replacement refs or
            grafts.
        Changed: If its ``HEAD`` moved, or a path that git does not ignore changed, appeared or went.
    """
    try:
        path = _record_path(worktree)
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(f'{worktree} is not a reviewer worktree that this tool prepared') from None
    valid = isinstance(record, dict) and isinstance(record.get('paths'), dict) and all(
        isinstance(record.get(key), str) and COMMIT.fullmatch(record[key]) for key in ('base', 'tip')
    )
    if not valid:
        raise ValueError(f'{path} is not a record of this tool')
    tip = record['tip']
    _refuse_rewritten_objects(worktree)
    if _commit(worktree, 'HEAD') != tip:
        raise Changed(f"the reviewer worktree's HEAD moved from the reviewed tip {tip}")
    current, recorded = contained_paths(worktree, tip), record['paths']
    changed = sorted(name for name in set(current) | set(recorded) if current.get(name) != recorded.get(name))
    if changed or set(current) != set(recorded):
        raise Changed(f'the reviewer worktree changed after the preparation in {changed}')
    return record['base'], tip


def remove(repo: Path, worktree: Path) -> None:
    """Remove a reviewer worktree that still matches its record and holds no ignored file.

    ``git worktree remove`` refuses a staged change, which leaves the files as recorded. Git would delete an
    ignored file, a special file and a nested repository, so they are refused.

    Raises:
        ValueError: If the worktree has no record of this tool.
        Changed: If it no longer matches its record, holds an ignored file, a special file or a nested repository,
            or git finds a change in it, which could be someone's work.
    """
    verify(worktree)
    status = _git(worktree, 'status', '--porcelain=v1', '-z', '--ignored', '--untracked-files=all')
    ignored = sorted(entry[3:] for entry in status.split('\0') if entry.startswith('!! '))
    # git status lists no special file, such as a FIFO, even an ignored one, and no repository nested in a
    # tracked directory. git would delete them too.
    kept = sorted({*ignored, *_special_files(worktree), *_nested_repositories(worktree)})
    if kept:
        raise Changed(
            f'the reviewer worktree holds {kept}, which git status does not show and git would delete; move or '
            'delete them, or remove the worktree with git worktree remove --force',
        )
    try:
        subprocess.run(['git', '-C', str(repo), 'worktree', 'remove', str(worktree)], check=True, capture_output=True)
    except subprocess.CalledProcessError as error:
        raise Changed(
            f'git keeps the reviewer worktree: {os.fsdecode(error.stderr).strip()}; inspect the change, '
            'then remove the worktree with git worktree remove --force',
        ) from None


def merge_problems(repo: Path, reviewed: str, commit: str, records: list[str]) -> list[str]:
    """Return why ``commit`` holds more than the reviewed tip plus an append to each named record.

    Each named record must be a regular file in both trees, with the same mode, whose reviewed bytes are
    a strict prefix of its new bytes. Every other path must be identical, so a removed or renamed record,
    a rewritten acceptance criterion and any other edit are reported.
    """
    problems = []
    raw = _git(repo, 'diff-tree', '-r', '-z', '--no-renames', reviewed, commit)
    fields = [field for field in raw.split('\0') if field]
    changed = {}
    # Each change is a header ':old-mode new-mode old-blob new-blob status' and a path.
    for header, name in zip(fields[0::2], fields[1::2]):
        old_mode, new_mode, old_blob, new_blob, status = header[1:].split(' ')
        changed[name] = (old_mode, new_mode, old_blob, new_blob, status)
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
        ValueError: If no record is named, the repository has grafts, a revision or the branch is unusable, or
            git cannot move the branch, for example because a worktree uses it.
    """
    if not records:
        raise ValueError('name the completion record of each task with --record; each one gains the verdict')
    records = [_relative(name) for name in records]
    others = [name for name in records if not re.fullmatch(r'tasks/closed/[^/]+\.md', name)]
    if others:
        raise ValueError(f'{others} are no completion records; a record is tasks/closed/<ID>.md')
    _refuse_rewritten_objects(repo)
    reviewed, commit = _commit(repo, reviewed), _commit(repo, commit)
    problems = merge_problems(repo, reviewed, commit, records)
    if problems:
        return problems
    if branch.startswith('-') or subprocess.run(
        ['git', 'check-ref-format', '--branch', branch], capture_output=True, check=False,
    ).returncode != 0:
        raise ValueError(f'{branch!r} is not a branch name')
    old = _commit(repo, f'refs/heads/{branch}')
    if not _is_ancestor(repo, old, commit):
        return [
            f'{branch} moved to {old}, which {commit} does not contain; integrate it into the candidate, '
            'run the gates again and obtain a follow-up review',
        ]
    if subprocess.run(
        ['git', '-C', str(repo), 'symbolic-ref', '--quiet', f'refs/heads/{branch}'], capture_output=True, check=False,
    ).returncode == 0:
        raise ValueError(f'{branch} is a symbolic ref; git would move the branch that it names')
    try:
        # git branch refuses a branch that a worktree uses, also during a rebase or a bisect, where the worktree's
        # HEAD is detached. It moves only the ref.
        _git(repo, *NO_HOOKS, 'branch', '--force', branch, commit)
    except subprocess.CalledProcessError as error:
        raise ValueError(f'git could not fast-forward {branch}: {os.fsdecode(error.stderr).strip()}') from None
    return []


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero on success. One when a gate failed, a worktree or a candidate changed, or the landing was refused.
        Two when the command could not run, such as for a dirty checkout or an unusable range.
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
            # Resolved once: a name such as main@{1} names another commit after the branch moved.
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
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f'worktree_gates: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

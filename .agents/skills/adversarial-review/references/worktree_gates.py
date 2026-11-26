#!/usr/bin/env python3
"""Freeze a candidate in its own git worktree and run the required gates there.

The worktree starts at ``HEAD`` and receives only the named files; a named file missing from the
repository is removed from the worktree, so deletions are part of the candidate. The gates run with
``PYTHONPATH`` set to the worktree, and ``check-coverage.sh`` refuses to measure any other package.
The worktree is left in place as the review target.

Two further modes serve the commit. ``--compare``, before the commit, checks that the repository's
working files still match the reviewed ones. ``--remove``, after the commit, removes the worktree,
and refuses unless the commit at the repository's ``HEAD`` holds the reviewed content. The
candidate's files are uncommitted in the worktree by design, so plain ``git worktree remove``
refuses; ``--remove`` forces the removal only after that check. ``--changed PATH`` names a reviewed
file that is expected to differ, such as a task record that gained its results after the review;
both modes skip it.

Freezing records the worktree's ``HEAD``, each named path, and every path that git does not ignore,
each with the fingerprint of its working bytes, in the worktree's own git directory. Both modes refuse
a worktree whose ``HEAD`` moved, whose named files no longer match that record, or that changed a path
outside them, and ``--remove`` also refuses a worktree whose index stages anything, so a change made in
the worktree after the freeze is never compared away or discarded unseen. Working bytes, not git's
view, decide: a line-ending change that ``text eol=lf`` normalizes away is still a change.

Freezing refuses a named file that git ignores, and the reviewed tree that ``--remove`` checks always
holds every named file, even one that an ignore rule matches later, so ``--remove`` cannot delete the
only copy of a named file. Freezing also refuses a symlink whose resolution leaves the worktree at any
step, through which a gate could run code that changes after the freeze. Once git has created the
worktree, a freeze that is refused or fails removes it again; a failure of ``git worktree add`` itself
leaves whatever git made. The worktree is created without running the repository's hooks. Both modes
compare every fingerprint before staging anything, because staging writes into the object store that
the worktree shares with the repository.

Git cannot track a FIFO, a socket or a device file, so neither git's listing nor a freeze record
holds one. Both modes refuse a worktree that holds such a file outside the paths that git ignores,
because the forced removal would delete it unseen.

Configuration: the top-level ``package`` key of ``agent-workflow.json`` in the repository names the
package that mypy checks, for example ``{"package": "media_transcriber"}``. A freeze reads it before it
creates the worktree, and the other modes do not need it. The gates are ``./check-coverage.sh``,
``mypy PACKAGE``, ``ruff check .`` and ``.agents/tools/sync.py --check``.
The tool needs Python 3.9 or later and Git. It uses only the standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

CONFIG_FILE = 'agent-workflow.json'
MANIFEST = 'worktree-gates.json'


def _relative(name: str) -> str:
    """Return a candidate path as git spells it, without ``.`` or empty components.

    Git reports ``app/x.py`` for ``./app/x.py``; a path stored in another
    spelling would never match git's view of the worktree.

    Raises:
        ValueError: If the path is empty, absolute or climbs with ``..``, so it could leave the tree.
    """
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'{name!r} is not a relative path inside the repository')
    return path.as_posix()


def _canonical(name: str) -> bool:
    """Return whether a path is relative, inside the tree and already in git's spelling."""
    try:
        return _relative(name) == name
    except ValueError:
        return False


def _refuse_symlinked_parents(root: Path, files: list[str]) -> None:
    """Raise ValueError if a file lies below a symlink under ``root``."""
    for name in files:
        if any((root / parent).is_symlink() for parent in PurePosixPath(name).parents):
            raise ValueError(f'{name} lies below a symlink in {root}')


def _refuse_unreviewable(worktree: Path, files: list[str], paths: dict[str, list[str] | None]) -> None:
    """Raise ValueError if the frozen worktree holds content that the review or the removal check cannot see.

    A named file that git ignores is in no reviewed tree, so ``--remove`` would find nothing missing from the
    commit and delete what may be its only copy. A symlink that resolves outside the worktree lets a gate run
    code, such as a test, from files that can change after the freeze while every fingerprint stays the same.

    Args:
        worktree: The frozen worktree, with the candidate's files applied.
        files: The named paths, in git's spelling.
        paths: Every tracked or untracked path that git does not ignore, as ``_working_paths`` returns them.
    """
    ignored = [
        name for name in files
        if name not in paths and ((worktree / name).is_symlink() or (worktree / name).exists())
    ]
    if ignored:
        raise ValueError(f'{ignored} are ignored by git, so no reviewed tree would hold them')
    root = worktree.resolve()
    escaping = [name for name in paths if (root / name).is_symlink() and not _stays_inside(root, name)]
    if escaping:
        raise ValueError(f'{escaping} are symlinks whose resolution leaves the worktree')


def _stays_inside(root: Path, name: str) -> bool:
    """Return whether resolving ``name`` below ``root`` never leaves ``root``, at any step of any link it follows.

    Checking only where a link ends is not enough: a chain that passes through a link outside the tree and
    comes back in reads the same file today, but that outer link can be repointed after the freeze without
    changing any fingerprint. The walk follows each component as the kernel does, and refuses an absolute
    target, a ``..`` above ``root`` and a chain longer than the kernel's limit of 40 links.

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


def freeze(repo: Path, worktree: Path, files: list[str]) -> None:
    """Create a detached worktree at ``HEAD`` and apply the candidate's files to it.

    Paths are checked before anything is written or removed, in the repository and then in the new
    worktree, whose tracked symlinks could otherwise redirect a copy or a removal outside it. The applied
    candidate is then refused if it holds a named file that git ignores or a symlink whose resolution
    leaves the worktree. Once ``git worktree add`` has succeeded, a refused or failed freeze removes the
    worktree again; it holds only copies.

    Raises:
        ValueError: If a file is not a relative path inside the repository or lies below a symlink, a named
            file is ignored by git, or a symlink's resolution leaves the worktree.
        OSError: If a named file cannot be copied, such as a directory.
        subprocess.CalledProcessError: If git cannot create or list the worktree.
    """
    files = [_relative(name) for name in files]
    _refuse_symlinked_parents(repo, files)
    # No hooks: a freeze is a copy, and a failing post-checkout hook would leave a registered worktree that no
    # cleanup below can tell apart from one that existed before.
    subprocess.run(
        [
            'git', '-C', str(repo), '-c', 'core.hooksPath=/dev/null',
            'worktree', 'add', '--detach', str(worktree), 'HEAD',
        ],
        check=True, capture_output=True,
    )
    try:
        _refuse_symlinked_parents(worktree, files)
        for name in files:
            source, target = repo / name, worktree / name
            if source.is_symlink() or source.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.unlink(missing_ok=True)
                shutil.copy2(source, target, follow_symlinks=False)
            else:
                target.unlink(missing_ok=True)
        paths = _working_paths(worktree)
        _refuse_unreviewable(worktree, files, paths)
        record = {
            'head': _git(worktree, 'rev-parse', 'HEAD').strip(),
            'files': {name: _recorded(worktree / name) for name in files},
            'paths': paths,
        }
        _manifest_path(worktree).write_text(json.dumps(record, indent=1, sort_keys=True), encoding='utf-8')
    except (OSError, ValueError, subprocess.CalledProcessError):
        # A copy or a freeze record that fails, such as for a named directory or a full disk, must not leave a
        # half-made worktree registered without a usable record.
        subprocess.run(
            ['git', '-C', str(repo), 'worktree', 'remove', '--force', str(worktree)], check=True, capture_output=True,
        )
        raise


def _git(root: Path, *arguments: str, env: dict[str, str] | None = None) -> str:
    """Return the output of a git command run in ``root``; pathspecs are taken literally.

    The output is decoded from bytes, not read as text: text mode translates a carriage return, which git
    allows in a path name, into a newline, and the path would then name no file.
    """
    command = ['git', '--literal-pathspecs', '-C', str(root), *arguments]
    return os.fsdecode(subprocess.run(command, check=True, capture_output=True, env=env).stdout)


def reviewed_content(worktree: Path, names: list[str]) -> tuple[str, list[str]]:
    """Return a git tree of the worktree's files and the paths in which it differs from its ``HEAD``.

    The tree is built in a temporary index, so the worktree's own index does not change. Ignored
    files, such as the caches the gates leave, are not part of it, but every named file that exists
    is, even if an ignore rule, such as the shared ``.git/info/exclude``, matches it after the freeze:
    the removal would otherwise find nothing missing from the commit and delete its only copy. File
    modes are always read from the files: with ``core.filemode`` off, git would drop a mode change,
    and the removal would then destroy it unseen.

    Args:
        worktree: The frozen worktree.
        names: The paths named at the freeze.
    """
    # Only files and links: forcing a directory would stage every ignored file below it.
    present = [name for name in names if (worktree / name).is_symlink() or (worktree / name).is_file()]
    with tempfile.TemporaryDirectory(prefix='worktree-gates-') as temporary:
        env = {**os.environ, 'GIT_INDEX_FILE': str(Path(temporary) / 'index')}
        _git(worktree, 'read-tree', 'HEAD', env=env)
        _git(worktree, '-c', 'core.filemode=true', 'add', '-A', env=env)
        if present:
            _git(worktree, '-c', 'core.filemode=true', 'add', '-f', '--', *present, env=env)
        tree = _git(worktree, 'write-tree', env=env).strip()
    differing = _git(worktree, 'diff', '--name-only', '--no-renames', '-z', 'HEAD', tree)
    return tree, [name for name in differing.split('\0') if name]


def _fingerprint(path: Path) -> tuple[str, bytes] | None:
    """Return what identifies a working file: its kind, with a link's target or a file's content and mode.

    A directory, such as a named file replaced by one, has a kind but no content, so it differs from any file.
    So does a special file, such as a FIFO, which is never opened: reading one would wait for a writer.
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
    """Return a path's fingerprint in the form the freeze record stores: its kind and a SHA-256."""
    fingerprint = _fingerprint(path)
    return None if fingerprint is None else [fingerprint[0], hashlib.sha256(fingerprint[1]).hexdigest()]


def _working_paths(worktree: Path) -> dict[str, list[str] | None]:
    """Return the fingerprint of every tracked or untracked path that git does not ignore, as it is on disk.

    Git's own view cannot stand in for this: its clean filters and ``eol`` attributes can map an edited file
    to an unchanged blob, and a forced removal would then discard the edit. A deleted tracked file maps to
    None.

    Raises:
        ValueError: If a path lies below a symlink, so its bytes could come from outside the worktree, or
            the worktree holds a special file that git does not ignore.
    """
    _refuse_special_files(worktree)
    listed = _git(worktree, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    names = sorted({name for name in listed.split('\0') if name})
    _refuse_symlinked_parents(worktree, names)
    return {name: _recorded(worktree / name) for name in names}


def _refuse_special_files(worktree: Path) -> None:
    """Raise ValueError if the worktree holds a FIFO, a socket or a device file that git does not ignore.

    ``git ls-files`` lists no such file, so no fingerprint would cover it, and the forced removal would delete
    it unseen. The walk does not follow symlinks and skips every ``.git`` entry. ``git check-ignore`` then
    applies git's own ignore rules, so a special file below an ignored path, such as a gate's cache, is allowed.
    """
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


def _manifest_path(worktree: Path) -> Path:
    """Return where the freeze record of a worktree lives: its own git directory, outside its files."""
    return Path(_git(worktree, 'rev-parse', '--absolute-git-dir').strip()) / MANIFEST


def reviewed_names(worktree: Path, changed: frozenset[str]) -> tuple[str, list[str]]:
    """Return the reviewed tree and the paths named at the freeze, less ``changed``, after checking the worktree.

    Raises:
        ValueError: If the worktree has no readable freeze record, its ``HEAD`` moved, a path lies below a
            symlink in it, a named file no longer matches its recorded fingerprint, or a path that was
            not named differs from ``HEAD`` or from its working bytes at the freeze.
    """
    path = _manifest_path(worktree)
    if not path.is_file():
        raise ValueError(f'{worktree} has no freeze record; only a worktree that this tool froze can be used')
    record = json.loads(path.read_text(encoding='utf-8'))
    valid = isinstance(record, dict) and isinstance(record.get('head'), str) and all(
        isinstance(record.get(key), dict) for key in ('files', 'paths')
    )
    # The freeze stores only canonical relative paths; any other key could make the checks read outside the worktree.
    if valid and not all(_canonical(name) for name in record['files']):
        valid = False
    if not valid:
        # A ValueError, not a TypeError: the record is data from disk, and main reports a ValueError as a refusal.
        raise ValueError(f'{path} is not a freeze record of this tool')
    if _git(worktree, 'rev-parse', 'HEAD').strip() != record['head']:
        raise ValueError(f"the frozen worktree's HEAD moved from {record['head']} after the freeze")
    files = record['files']
    names = sorted(files)
    _refuse_symlinked_parents(worktree, names)
    # Every fingerprint is compared before anything is staged: staging writes blobs into the object store that
    # the worktree shares with the repository, so a named file replaced by a directory of ignored files must be
    # refused here, not after its contents were stored.
    drifted = [name for name in names if _recorded(worktree / name) != files[name]]
    frozen, current = record['paths'], _working_paths(worktree)
    drifted += sorted(
        name for name in set(frozen) | set(current)
        if name not in files and (name not in frozen or name not in current or frozen[name] != current[name])
    )
    if drifted:
        raise ValueError(f'the frozen worktree changed after the freeze in {drifted}')
    tree, differing = reviewed_content(worktree, names)
    # Git's view can differ where the working bytes do not, such as a path that only the index changes.
    drifted = sorted(set(differing) - set(files))
    if drifted:
        raise ValueError(f'the frozen worktree changed after the freeze in {drifted}')
    return tree, [name for name in names if name not in changed]


def compare(repo: Path, worktree: Path, changed: frozenset[str]) -> list[str]:
    """Return the reviewed paths whose working files in the repository differ from the worktree's.

    Paths in ``changed`` are expected to differ and are skipped.

    Raises:
        ValueError: If the worktree no longer matches its freeze record, or a reviewed path lies below
            a symlink in either tree.
    """
    names = reviewed_names(worktree, changed)[1]
    _refuse_symlinked_parents(repo, names)
    _refuse_symlinked_parents(worktree, names)
    return [name for name in names if _fingerprint(repo / name) != _fingerprint(worktree / name)]


def remove(repo: Path, worktree: Path, changed: frozenset[str]) -> list[str]:
    """Remove the worktree if the commit at the repository's ``HEAD`` holds the reviewed content.

    Paths in ``changed`` are expected to differ and are skipped; the worktree's version of them is lost.

    Returns:
        The reviewed paths that the commit does not hold; the worktree is removed only if there are none.

    Raises:
        ValueError: If the worktree no longer matches its freeze record, or its index stages a change,
            which the forced removal would discard.
    """
    tree, names = reviewed_names(worktree, changed)
    index = _git(worktree, 'diff', '--cached', '--name-only', '--no-renames', '-z', 'HEAD')
    staged = [name for name in index.split('\0') if name]
    if staged:
        raise ValueError(f'the worktree index stages changes in {staged}; the removal would discard them')
    missing = _git(repo, 'diff', '--name-only', '--no-renames', '-z', tree, 'HEAD', '--', *names) if names else ''
    uncommitted = [name for name in missing.split('\0') if name]
    if not uncommitted:
        _git(repo, 'worktree', 'remove', '--force', str(worktree))
    return uncommitted


def load_package(root: Path) -> str:
    """Return the package that ``agent-workflow.json`` at ``root`` names.

    Raises:
        ValueError: If the file is missing or is not JSON, or its ``package`` is not a Python identifier.
    """
    path = root / CONFIG_FILE
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ValueError(f'{path} is missing; it names the package as {{"package": "..."}}') from None
    except json.JSONDecodeError as error:
        raise ValueError(f'{path} is not valid JSON: {error}') from None
    package = config.get('package') if isinstance(config, dict) else None
    if not isinstance(package, str) or not package.isidentifier():
        raise ValueError(f'{path} must name the package as a Python identifier, such as {{"package": "my_app"}}')
    return package


def gates(package: str) -> tuple[tuple[str, ...], ...]:
    """Return the required gates of a project whose package is ``package``, in the order they run."""
    return (
        ('./check-coverage.sh',), ('mypy', package), ('ruff', 'check', '.'), ('.agents/tools/sync.py', '--check'),
    )


def run_gates(worktree: Path, package: str) -> bool:
    """Run every gate in the worktree, even after one fails; return whether all passed."""
    env = {**os.environ, 'PYTHONPATH': str(worktree)}
    passed = True
    for gate in gates(package):
        try:
            status = subprocess.run(gate, cwd=worktree, env=env, stdin=subprocess.DEVNULL, check=False).returncode
            reason = ''
        except OSError as error:
            # A gate that cannot start, such as a missing sync.py, fails like any other gate.
            status, reason = 127, f': {error.strerror}'
        print(f"{'PASSED' if status == 0 else 'FAILED'} {' '.join(gate)}{reason}", flush=True)
        passed = passed and status == 0
    return passed


def main(argv: list[str] | None = None) -> int:
    """Freeze the candidate and run the gates, or compare or remove an existing worktree.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero when every gate passed, the files match or the worktree was removed. One when a gate
        failed, a file differs or the removal was refused. Two when the command could not run.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('worktree', type=Path, help='a new path, outside the repository, or the existing worktree')
    parser.add_argument('files', nargs='*', help="the candidate's root-relative files, to freeze it")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        '--compare', action='store_true', help="check that the repository's working files match the reviewed ones",
    )
    modes.add_argument(
        '--remove', action='store_true', help='remove the worktree if the commit at HEAD holds the reviewed content',
    )
    parser.add_argument(
        '--changed', action='append', default=[], metavar='PATH',
        help='a reviewed file that is expected to differ; --compare and --remove skip it; repeatable',
    )
    parser.add_argument('--repo', type=Path, default=Path.cwd(), help='the repository; default: the working directory')
    args = parser.parse_args(argv)
    if bool(args.files) == (args.compare or args.remove):
        parser.error('name the files to freeze a candidate, and no files with --compare or --remove')
    repo, worktree = args.repo.resolve(), args.worktree.resolve()
    try:
        if args.compare or args.remove:
            changed = frozenset(_relative(name) for name in args.changed)
            differing = compare(repo, worktree, changed) if args.compare else remove(repo, worktree, changed)
            if differing:
                where = "the repository's working files" if args.compare else 'the commit at HEAD'
                kept = '' if args.compare else '; the worktree is kept'
                print(f'worktree_gates: {where} differ from the reviewed content of {differing}{kept}', file=sys.stderr)
            return 1 if differing else 0
        package = load_package(repo)
        freeze(repo, worktree, args.files)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f'worktree_gates: {error}', file=sys.stderr)
        return 2
    return 0 if run_gates(worktree, package) else 1


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""Install a release of the shared workflow into a project, or check that its synced files match it.

``sync.py PROJECT --ref TAG`` installs the release that the annotated tag names, fetched from GitHub.
``--source`` names another repository, as a URL or a local path. A local path without ``--ref``
installs that checkout's ``HEAD``, for testing an unreleased version, and records the version that
``git describe`` gives. Files are read from Git objects, so their bytes and modes are exactly the
release's. The release's ``release.json`` lists the files that it publishes, at their project paths.

An install writes only the paths that the release or the previous manifest names, and
``agent-workflow.json``. It refuses, before it writes anything, a project with uncommitted changes in
those paths or in ``agent-workflow.json``, an untracked or ignored file at a path that the release
manages, and a path that a symlink, a directory or a file could redirect. It replaces a tracked file
at a path that the release manages, and removes each file that the previous release synced and the
new one dropped. It then records the version, each path with the SHA-256 and the mode of its content,
and a digest of both, in the ``sync`` object of ``agent-workflow.json``. The project's other objects
keep their content and their order.

``sync.py [PROJECT] --check`` reads only that committed manifest, so it runs offline and needs no
checkout of the shared workflow. It fails if a synced file was edited, removed or replaced, if its
mode changed, or if the manifest no longer matches its version.

The tool needs Python 3.9 or later. An install also needs Git. It uses only the standard library.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

CONFIG_FILE = 'agent-workflow.json'
RELEASE_FILE = 'release.json'
ATTRIBUTES = '.gitattributes'
DEFAULT_SOURCE = 'https://github.com/liboyin/agent-workflow-common.git'
MODES = {'100644': '644', '100755': '755'}
# A fetch runs no hook of the caller's configuration. The variables are a -c option that leaves git's messages alone.
NO_HOOKS = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.hooksPath', 'GIT_CONFIG_VALUE_0': os.devnull}


class Refusal(Exception):
    """A reason that the command cannot run, which ``main`` reports with exit status 2."""


@dataclass(frozen=True)
class Release:
    """The content of one release.

    Attributes:
        version: The tag, or what ``git describe`` gives for an unreleased commit.
        files: Each published path, mapped to its content and its mode, ``644`` or ``755``.
    """

    version: str
    files: dict[str, tuple[bytes, str]]


def _git(
    directory: Path, *arguments: str, data: bytes | None = None, env: dict[str, str] | None = None, own: bool = False,
) -> bytes:
    """Return the output of a git command run in ``directory``, without prompting for credentials.

    Args:
        directory: Where git runs.
        arguments: The git arguments.
        data: The command's standard input; without it, standard input is closed.
        env: Variables to set for git, beside the process's own.
        own: Whether ``directory`` is a temporary repository that the sync made. Git then runs without the
            variables that route a command to another repository, such as ``GIT_DIR`` and
            ``GIT_OBJECT_DIRECTORY``, so that nothing it writes reaches the project.

    Raises:
        Refusal: If git fails, with its message.
    """
    command = ['git', '-C', str(directory), *arguments]
    inherited = {key: value for key, value in os.environ.items() if not (own and key in _local_variables())}
    env = {**inherited, 'GIT_TERMINAL_PROMPT': '0', **(env or {})}
    if data is None:
        done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, env=env, check=False)
    else:
        done = subprocess.run(command, capture_output=True, input=data, env=env, check=False)
    if done.returncode != 0:
        message = os.fsdecode(done.stderr).strip() or f'exit status {done.returncode}'
        raise Refusal(f'git {" ".join(arguments[:2])} failed: {message}')
    return done.stdout


@functools.cache
def _local_variables() -> frozenset[str]:
    """Return the variables that tie a git command to one repository, which ``git rev-parse --local-env-vars`` lists."""
    command = ['git', 'rev-parse', '--local-env-vars']
    done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, check=True)
    return frozenset(done.stdout.decode().split())


def canonical(name: object) -> bool:
    """Return whether a path is a relative POSIX path in its normal spelling, outside ``.git``.

    Only such a path can be a synced file: any other spelling could name a file twice, leave the
    project, or reach Git's own data.
    """
    if not isinstance(name, str) or not name or '\\' in name or '\0' in name:
        return False
    path = PurePosixPath(name)
    return (
        path.as_posix() == name and not path.is_absolute() and '..' not in path.parts and '.git' not in path.parts
        and name != CONFIG_FILE
    )


def fetch(source: str, ref: str | None, work: Path) -> Release:
    """Fetch a release from ``source`` into the empty repository ``work`` and read its files.

    With ``ref``, the release is that annotated tag. Without it, ``source`` must be a local checkout,
    whose ``HEAD`` is read.

    Raises:
        Refusal: If the source or the tag cannot be fetched, the tag is not annotated, or the release's
            file list is invalid.
    """
    _git(work, 'init', '-q', '--bare', '--template=', own=True)
    if ref is None:
        local = Path(source)
        if not local.is_dir():
            raise Refusal(f'{source} is not a local checkout; name a release with --ref')
        _git(work, 'fetch', '-q', '--no-tags', str(local.resolve()), 'HEAD', env=NO_HOOKS, own=True)
        commit = _git(work, 'rev-parse', 'FETCH_HEAD', own=True).decode().strip()
        version = _git(local, 'describe', '--tags', '--always', 'HEAD').decode().strip()
        # A notice instead of git status, which can run a filter of the checkout.
        print(f'sync: installing the commit at HEAD of {source}; uncommitted changes there are not installed',
              file=sys.stderr)
    else:
        if not ref or ref.startswith('-') or not _git_ref_name_ok(work, ref):
            raise Refusal(f'{ref!r} is not a tag name')
        _git(work, 'fetch', '-q', '--no-tags', source, f'refs/tags/{ref}:refs/tags/{ref}', env=NO_HOOKS, own=True)
        if _git(work, 'cat-file', '-t', f'refs/tags/{ref}', own=True).decode().strip() != 'tag':
            raise Refusal(f'{ref} is not an annotated tag, so it is not a release')
        commit = _git(work, 'rev-parse', f'refs/tags/{ref}^{{commit}}', own=True).decode().strip()
        version = ref
    return Release(version, read_files(work, commit))


def _git_ref_name_ok(work: Path, ref: str) -> bool:
    """Return whether git accepts ``ref`` as the name of a tag."""
    command = ['git', '-C', str(work), 'check-ref-format', f'refs/tags/{ref}']
    return subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, check=False).returncode == 0


def read_files(work: Path, commit: str) -> dict[str, tuple[bytes, str]]:
    """Return each file that the commit's ``release.json`` lists, with its content and its mode.

    Raises:
        Refusal: If the list is missing or invalid, or a listed path is not a regular file in the commit.
    """
    try:
        listing = json.loads(_git(work, 'show', f'{commit}:{RELEASE_FILE}', own=True))
    except json.JSONDecodeError as error:
        raise Refusal(f'the release has an invalid {RELEASE_FILE}: {error}') from None
    names = listing.get('files') if isinstance(listing, dict) else None
    if not isinstance(names, list) or not names:
        raise Refusal(f'the release has an invalid {RELEASE_FILE}: it lists no files')
    invalid = [name for name in names if not canonical(name)]
    if invalid or len(set(names)) != len(names):
        raise Refusal(f'the release lists invalid or repeated paths: {invalid or sorted(names)}')
    files = {}
    for name in names:
        listed = _git(work, '--literal-pathspecs', 'ls-tree', '-z', commit, '--', name, own=True).rstrip(b'\0')
        mode, kind, rest = listed.split(b' ', 2) if listed.count(b' ') >= 2 else (b'', b'', b'')
        if kind != b'blob' or mode.decode() not in MODES:
            raise Refusal(f'the release lists {name}, which is not a regular file in it')
        files[name] = (_git(work, 'cat-file', 'blob', rest.split(b'\t', 1)[0].decode(), own=True), MODES[mode.decode()])
    return files


def entry(content: bytes, mode: str) -> dict[str, str]:
    """Return the manifest entry of a file: the SHA-256 of its content, and its mode."""
    return {'sha256': hashlib.sha256(content).hexdigest(), 'mode': mode}


def digest(version: str, files: dict[str, dict[str, str]]) -> str:
    """Return the SHA-256 of the version and the files of a manifest, in a canonical encoding."""
    encoded = json.dumps({'version': version, 'files': files}, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(encoded.encode()).hexdigest()


def load_config(project: Path) -> dict[str, object]:
    """Return the project's ``agent-workflow.json`` as an object, or an empty one if it has none.

    Raises:
        Refusal: If the file is a symlink or not a regular file, is not valid JSON, or is not an object.
    """
    path = project / CONFIG_FILE
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Refusal(f'{CONFIG_FILE} is a symlink or not a regular file; it must be the project\'s own file')
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise Refusal(f'{CONFIG_FILE} is not valid JSON: {error}') from None
    if not isinstance(config, dict):
        raise Refusal(f'{CONFIG_FILE} is not an object')
    return config


def manifest(config: dict[str, object]) -> tuple[str, dict[str, dict[str, str]], str] | None:
    """Return the version, the files and the digest of the ``sync`` object, or None if the project has none.

    Raises:
        Refusal: If the object does not have the shape that this tool writes, or a path is not canonical.
    """
    if 'sync' not in config:
        return None
    table = config['sync']
    if isinstance(table, dict):
        version, files, recorded = table.get('version'), table.get('files'), table.get('digest')
        if isinstance(version, str) and isinstance(recorded, str) and isinstance(files, dict) and all(
            canonical(name) and isinstance(value, dict) and set(value) == {'sha256', 'mode'}
            and all(isinstance(field, str) for field in value.values())
            for name, value in files.items()
        ):
            return version, files, recorded
    raise Refusal(f'the sync object of {CONFIG_FILE} is not a manifest that this tool wrote; restore it from Git')


def _refuse_redirected(project: Path, names: list[str]) -> None:
    """Raise Refusal if a path could lead outside the project, or something not a file stands in its way.

    A symlink at a path or above it would carry a write or a removal elsewhere. A directory at a path,
    or a file where a parent directory belongs, holds content that the release does not manage, and so
    does a parent that is another Git repository, such as a submodule.
    """
    for name in names:
        for parent in reversed(list(PurePosixPath(name).parents)[:-1]):
            path = project / parent
            if path.is_symlink() or (path.exists() and not path.is_dir()):
                raise Refusal(f'{name}: {parent} is a symlink or not a directory, so the sync could leave its path')
            if os.path.lexists(path / '.git'):
                raise Refusal(f'{name}: {parent} is another Git repository, such as a submodule, which the project '
                              'does not own')
        path = project / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise Refusal(f'{name} is a symlink or not a regular file, so the sync would replace what it does not own')


def _refuse_unclean(project: Path, names: list[str]) -> None:
    """Raise Refusal if Git reports any change, untracked file or ignored file at the named paths.

    Git holds a copy only of tracked, unchanged content, so only such a file may be replaced or removed.
    """
    output = _git(
        project, '--literal-pathspecs', 'status', '--porcelain=v1', '-z', '--untracked-files=all',
        '--ignored=matching', '--no-renames', '--', *names,
    )
    entries = [line.decode(errors='replace') for line in output.split(b'\0') if line]
    unmanaged = sorted(line[3:] for line in entries if line[:2] in ('??', '!!'))
    changed = sorted(line[3:] for line in entries if line[:2] not in ('??', '!!'))
    if unmanaged:
        raise Refusal(f'untracked or ignored files stand at paths that the release manages: {unmanaged}')
    if changed:
        raise Refusal(f'commit or discard the changes in these paths first: {changed}')


def _refuse_unrestorable(project: Path, names: list[str]) -> None:
    """Raise Refusal unless Git can restore each existing file at the named paths exactly as it is.

    ``git status`` does not show every change: ``--assume-unchanged`` and ``--skip-worktree`` hide an edit,
    and ``core.filemode=false`` hides a mode change. So each existing file must equal what a checkout of
    ``HEAD`` writes: the blob after Git's filters, and its executable bit. Run it after
    ``_refuse_redirected``, which leaves only regular files and absent paths.
    """
    existing = [name for name in names if (project / name).is_file()]
    if not existing:
        return
    # An existing file here passed _refuse_unclean, so it is tracked, and HEAD exists.
    listed = _git(project, '--literal-pathspecs', 'ls-tree', '-z', 'HEAD', '--', *existing)
    tracked = {}
    for line in listed.split(b'\0'):
        if line:
            meta, raw = line.split(b'\t', 1)
            tracked[os.fsdecode(raw)] = meta.split(b' ')[0].decode()
    differing = []
    for name in existing:
        mode = MODES.get(tracked.get(name, ''))
        path = project / name
        if mode is None or _mode(path) != mode or (
            _git(project, 'cat-file', '--filters', f'HEAD:{name}') != path.read_bytes()
        ):
            differing.append(name)
    if differing:
        raise Refusal(f'these files differ from HEAD, though git status may not show it: {differing}; '
                      'commit or discard the changes first')


def _refuse_hidden_entries(project: Path, names: list[str]) -> None:
    """Raise Refusal if Git hides the working state of a named path, with assume-unchanged or skip-worktree.

    ``git status`` then reports neither an edit nor a deletion, and a sparse checkout leaves such paths out on
    purpose, so the sync could recreate a file that the user removed. ``git ls-files -v`` tags an
    assume-unchanged entry with a lowercase letter and a skip-worktree entry with ``S``.
    """
    hidden = _hidden(project, '--literal-pathspecs', 'ls-files', '-v', '-z', '--', *names)
    if hidden:
        raise Refusal(f'Git hides the working state of these paths, with assume-unchanged or skip-worktree, such as '
                      f'for a sparse checkout: {hidden}; clear the flag first')


def _hidden(project: Path, *arguments: str) -> list[str]:
    """Return the paths that ``git ls-files -v`` with ``arguments`` tags as assume-unchanged or skip-worktree."""
    listed = _git(project, *arguments)
    return sorted(
        os.fsdecode(line[2:]) for line in listed.split(b'\0') if line and (line[:1].islower() or line[:1] == b'S')
    )


def _refuse_filtered(project: Path, names: list[str]) -> None:
    """Raise Refusal if a named path, or a tracked ``.gitattributes`` file, has a ``filter`` attribute.

    A filter is a program that Git runs when it reads or writes the file, such as for ``git status`` or a
    checkout. The sync cannot predict its output, so it refuses such a file, and it does so before any Git
    command that could run the filter. ``git check-attr``, ``git ls-files`` and ``git config`` run none.

    ``git check-attr`` prints ``unset`` and ``unspecified`` both for those states and for a driver of that name,
    so a configured driver with either name stops the sync too.
    """
    try:
        ambiguous = _git(project, 'config', '-z', '--name-only', '--get-regexp', r'^filter\.(unset|unspecified)\.')
    except Refusal:
        ambiguous = b''  # no such driver
    drivers = sorted({os.fsdecode(name) for name in ambiguous.split(b'\0') if name})
    if drivers:
        raise Refusal(f'Git configures a filter driver that git check-attr cannot tell from no filter: {drivers}; '
                      'rename or remove it first')
    tracked = _git(project, 'ls-files', '-z', '--', f':(glob)**/{ATTRIBUTES}').split(b'\0')
    paths = sorted({*names, *(os.fsdecode(name) for name in tracked if name)})
    filtered = _with_filter(_git(project, '--literal-pathspecs', 'check-attr', '-z', 'filter', '--', *paths))
    if filtered:
        raise Refusal(f'these paths have a filter attribute, which runs a program whenever Git reads or writes them: '
                      f'{filtered}; the sync needs their exact bytes, so remove the attribute first')


def _with_filter(listed: bytes) -> list[str]:
    """Return the paths that the output of ``git check-attr -z filter`` gives a filter, in order."""
    fields = listed.split(b'\0')
    return sorted(
        os.fsdecode(fields[index]) for index in range(0, len(fields) - 2, 3)
        if fields[index + 2] not in (b'unspecified', b'unset')
    )


def _committed_attributes(project: Path, dropped: list[str], files: dict[str, bytes]) -> dict[str, bytes]:
    """Return each ``.gitattributes`` file, by path, that the commit of this sync will hold.

    Those are the files at ``HEAD``, less the ones that the sync removes, with the ones that the release
    publishes. An uncommitted change to any of them, or one that is untracked or ignored, could mask a rule
    that the commit carries, so it stops the sync. So does an attribute file whose working state Git hides,
    because ``git status`` cannot show its change.

    Raises:
        Refusal: If an attribute file has an uncommitted change, is untracked or ignored, or has its working
            state hidden.
    """
    pathspec = f':(glob)**/{ATTRIBUTES}'
    status = _git(
        project, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--ignored=matching', '--no-renames', '--',
        pathspec,
    )
    unsettled = sorted(os.fsdecode(line[3:]) for line in status.split(b'\0') if line)
    if unsettled:
        raise Refusal(f'commit or discard the changes to these attribute files first: {unsettled}; they decide how Git '
                      'stores the synced files')
    hidden = _hidden(project, 'ls-files', '-v', '-z', '--', pathspec)
    if hidden:
        raise Refusal(f'Git hides the working state of these attribute files, with assume-unchanged or skip-worktree: '
                      f'{hidden}; clear the flag first, because they decide how Git stores the synced files')
    try:
        _git(project, 'rev-parse', '--verify', '-q', 'HEAD^{commit}')
    except Refusal:
        tracked: list[str] = []  # A repository without a commit holds no attribute file.
    else:
        listed = _git(project, 'ls-tree', '-r', '-z', '--name-only', 'HEAD')
        names = [os.fsdecode(name) for name in listed.split(b'\0') if name]
        tracked = [name for name in names if PurePosixPath(name).name == ATTRIBUTES]
    attributes = {name: _git(project, 'cat-file', 'blob', f'HEAD:{name}') for name in tracked if name not in dropped}
    attributes.update({name: content for name, content in files.items() if PurePosixPath(name).name == ATTRIBUTES})
    return attributes


@dataclass(frozen=True)
class Clone:
    """What only this clone adds to the attributes that decide a conversion.

    Attributes:
        info: The content of ``.git/info/attributes``, or None without one.
        attributes_file: The content that ``core.attributesFile`` names after the sync, empty if it names no
            file, or None without the setting.
        settings: The ``-c`` arguments for ``core.autocrlf`` and ``core.eol``.
    """

    info: bytes | None = None
    attributes_file: bytes | None = None
    settings: tuple[str, ...] = ()


def _setting(project: Path, key: str) -> str | None:
    """Return the exact value of a setting in the project, read as a path, or None if it is not set."""
    try:
        return os.fsdecode(_git(project, 'config', '-z', '--type=path', '--get', key).split(b'\0')[0])
    except Refusal:
        return None  # not set


def _clone(project: Path, dropped: list[str], files: dict[str, bytes]) -> Clone:
    """Return this clone's own attributes and settings, with the files that the sync writes or removes applied.

    Git reads a relative ``core.attributesFile`` from the root of the working tree. When that file is one that
    the sync writes or removes, the content after the sync decides.
    """
    info = Path(os.fsdecode(_git(project, 'rev-parse', '--git-path', 'info/attributes').strip()))
    info = info if info.is_absolute() else project / info
    settings = []
    for key in ('core.autocrlf', 'core.eol'):
        value = _setting(project, key)
        if value is not None:
            settings += ['-c', f'{key}={value}']
    configured = _setting(project, 'core.attributesFile')
    attributes_file = None
    if configured is not None:
        path = os.path.realpath(project / configured)  # an absolute value stays as it is
        after = {os.path.realpath(project / name): content for name, content in files.items()}
        after.update({os.path.realpath(project / name): b'' for name in dropped})
        attributes_file = after.get(path, Path(path).read_bytes() if os.path.isfile(path) else b'')
    return Clone(info.read_bytes() if info.is_file() else None, attributes_file, tuple(settings))


def _converted(files: dict[str, bytes], attributes: dict[str, bytes], clone: Clone) -> list[str]:
    """Return the files that Git would store or check out with other bytes, in a new repository with ``attributes``.

    The repository is temporary, and Git runs there without the variables that route a command to another
    repository, so no blob reaches the project's object store. It has no template, and Git's global and system
    configuration are left out, so only the clone's settings apply and no filter driver is configured. A file
    with a ``filter`` attribute counts as converted, because a filter is a program whose output the sync cannot
    predict.
    """
    env = {'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
    with tempfile.TemporaryDirectory(prefix='sync-attributes-') as temporary:
        work = Path(temporary)
        _git(work, 'init', '-q', '--template=', env=env, own=True)
        for name, content in attributes.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_bytes(content)
        if clone.info is not None:
            (work / '.git' / 'info').mkdir(exist_ok=True)
            (work / '.git' / 'info' / 'attributes').write_bytes(clone.info)
        settings = list(clone.settings)
        if clone.attributes_file is not None:
            (work / '.git' / 'attributes-file').write_bytes(clone.attributes_file)
            settings += ['-c', f'core.attributesFile={work / ".git" / "attributes-file"}']
        names = sorted(files)
        filtered = _with_filter(_git(work, *settings, 'check-attr', '-z', 'filter', '--', *names, env=env, own=True))
        converted = []
        for name in names:
            content = files[name]
            blob = _git(work, 'hash-object', '-w', '--no-filters', '--stdin', data=content, env=env, own=True).strip()
            cleaned = _git(work, *settings, 'hash-object', f'--path={name}', '--stdin', data=content, env=env, own=True)
            written = _git(work, *settings, 'cat-file', '--filters', f'--path={name}', blob.decode(), env=env, own=True)
            if name in filtered or cleaned.strip() != blob or written != content:
                converted.append(name)
    return converted


def _refuse_converted(project: Path, dropped: list[str], files: dict[str, bytes]) -> None:
    """Raise Refusal if Git would store or check out a file with other bytes than the sync writes.

    A ``.gitattributes`` rule, such as ``eol=crlf`` or a filter, or ``core.autocrlf`` converts a file when it is
    committed or checked out. A converted synced file fails ``--check`` in another clone, and the next install
    refuses it. So each file's blob must equal its bytes, and a checkout of that blob must write them back. That
    is checked twice: with only the attributes that the commit will hold, as any new clone sees them, and with
    this clone's own attributes and settings too.
    """
    attributes = _committed_attributes(project, dropped, files)
    clone = _clone(project, dropped, files)
    converted = set(_converted(files, attributes, Clone())) | set(_converted(files, attributes, clone))
    if converted:
        raise Refusal(f'Git would convert these files when it commits or checks them out, through .gitattributes '
                      f'or core.autocrlf: {sorted(converted)}; the sync needs their exact bytes')


def _write(path: Path, content: bytes, mode: int) -> None:
    """Replace ``path`` with ``content`` and the permission bits ``mode``; a failed write leaves the old file.

    The content goes to a new file in the same directory, which then replaces the path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix='.sync-')
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _umask() -> int:
    """Return the process's umask, which a checkout applies to the files that Git writes."""
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _permissions(mode: str) -> int:
    """Return the permission bits that a Git checkout gives a file of mode ``644`` or ``755``."""
    return (0o777 if mode == '755' else 0o666) & ~_umask()


def _mode(path: Path) -> str:
    """Return a file's mode as Git records it: ``755`` if its owner may execute it, otherwise ``644``."""
    return '755' if path.stat().st_mode & stat.S_IXUSR else '644'


def _state(path: Path) -> dict[str, str] | None:
    """Return the manifest entry of the regular file at ``path``, or None if there is none."""
    if path.is_symlink() or not path.is_file():
        return None
    return entry(path.read_bytes(), _mode(path))


def install(project: Path, release: Release) -> dict[str, list[str]]:
    """Install ``release`` into ``project``; return the paths that were added, replaced and removed.

    Every check runs before the first write.

    Raises:
        Refusal: If the project is not the root of a Git working tree, its configuration or manifest is
            invalid or inconsistent, or a check refuses a path.
    """
    project = project.resolve()
    root = Path(_git(project, 'rev-parse', '--show-toplevel').decode().strip()).resolve()
    if root != project:
        raise Refusal(f'{project} is not the root of its Git working tree, {root}')
    config = load_config(project)
    previous = manifest(config)
    if previous is not None and previous[2] != digest(previous[0], previous[1]):
        raise Refusal(f'the sync manifest in {CONFIG_FILE} does not match version {previous[0]}, so it cannot decide '
                      'which files to remove; restore it from Git')
    old = sorted(previous[1]) if previous else []
    dropped = sorted(set(old) - set(release.files))
    names = sorted(set(old) | set(release.files))
    _refuse_redirected(project, names)
    _refuse_filtered(project, [*names, CONFIG_FILE])
    _refuse_unclean(project, [*names, CONFIG_FILE])
    _refuse_hidden_entries(project, [*names, CONFIG_FILE])
    _refuse_unrestorable(project, [*names, CONFIG_FILE])
    files = {name: entry(content, mode) for name, (content, mode) in release.files.items()}
    config['sync'] = {'version': release.version, 'files': files, 'digest': digest(release.version, files)}
    text = (json.dumps(config, indent=2, ensure_ascii=False) + '\n').encode()
    contents = {name: content for name, (content, _) in release.files.items()}
    _refuse_converted(project, dropped, {**contents, CONFIG_FILE: text})
    changes: dict[str, list[str]] = {'added': [], 'replaced': [], 'removed': []}
    for name, (content, mode) in sorted(release.files.items()):
        current = _state(project / name)
        if current != files[name]:
            changes['added' if current is None else 'replaced'].append(name)
            _write(project / name, content, _permissions(mode))
    for name in dropped:
        path = project / name
        if path.is_file():
            path.unlink()
            changes['removed'].append(name)
            _remove_empty_parents(project, path.parent)
    _write(project / CONFIG_FILE, text, _config_mode(project))
    return changes


def _config_mode(project: Path) -> int:
    """Return the permission bits that ``agent-workflow.json`` keeps: its own if it exists, else a checkout's."""
    path = project / CONFIG_FILE
    return stat.S_IMODE(path.stat().st_mode) if path.is_file() else _permissions('644')


def _remove_empty_parents(project: Path, directory: Path) -> None:
    """Remove ``directory`` and each parent below ``project`` while it is empty."""
    while directory != project and not any(directory.iterdir()):
        directory.rmdir()
        directory = directory.parent


def check(project: Path) -> list[str]:
    """Return a problem for each synced file that no longer matches the manifest, and for a broken manifest.

    Raises:
        Refusal: If the project has no manifest, or its configuration cannot be read.
    """
    project = project.resolve()
    found = manifest(load_config(project))
    if found is None:
        raise Refusal(f'{CONFIG_FILE} records no release; install one with sync.py PROJECT --ref TAG')
    version, files, recorded = found
    problems = []
    if recorded != digest(version, files):
        problems.append(f'{CONFIG_FILE}: the sync manifest does not match version {version}; restore it from Git')
    for name, expected in sorted(files.items()):
        path = project / name
        if any((project / parent).is_symlink() for parent in PurePosixPath(name).parents):
            problems.append(f'{name}: lies below a symlink')
        elif path.is_symlink() or (path.exists() and not path.is_file()):
            problems.append(f'{name}: is not a regular file')
        elif not path.exists():
            problems.append(f'{name}: missing')
        else:
            current = entry(path.read_bytes(), _mode(path))
            if current['sha256'] != expected['sha256']:
                problems.append(f'{name}: edited; its content differs from version {version}')
            elif current['mode'] != expected['mode']:
                problems.append(f"{name}: mode {current['mode']}, but version {version} has {expected['mode']}")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Install a release, or check the synced files.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero on success, one when ``--check`` finds a problem, two when the command cannot run.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('project', type=Path, nargs='?', default=Path('.'), help='the project; default: .')
    parser.add_argument('--check', action='store_true', help='check the synced files against the manifest')
    parser.add_argument('--ref', help='the release tag to install, such as v1.0.0')
    parser.add_argument(
        '--source', help=f'the repository to install from, a URL or a local path; default: {DEFAULT_SOURCE}',
    )
    args = parser.parse_args(argv)
    if args.check and (args.ref or args.source):
        parser.error('--check takes no --ref or --source')
    if not args.check and not args.ref and not args.source:
        parser.error('name a release with --ref, or a local checkout with --source')
    try:
        if args.check:
            problems = check(args.project)
            for problem in problems:
                print(f'sync: {problem}', file=sys.stderr)
            if not problems:
                print('sync: every synced file matches its release')
            return 1 if problems else 0
        with tempfile.TemporaryDirectory(prefix='sync-') as work:
            release = fetch(args.source or DEFAULT_SOURCE, args.ref, Path(work))
        changes = install(args.project, release)
    except (Refusal, OSError) as error:
        print(f'sync: {error}', file=sys.stderr)
        return 2
    for kind, names in changes.items():
        for name in names:
            print(f'{kind} {name}')
    unchanged = len(release.files) - len(changes['added']) - len(changes['replaced'])
    print(f'sync: installed {release.version}; {unchanged} files unchanged. Review the diff, run the gates and commit.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

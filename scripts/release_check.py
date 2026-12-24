#!/usr/bin/env python3
"""Check the state that each step of this repository's release procedure needs, without changing anything.

README.md's "Make a release" names a stage after each manual step. Each stage prints one line for each check,
as ``PASS``, ``WAIT`` or ``FAIL`` with its evidence, and exits 0 only when every check passes:

- ``prep``: locally on ``release/VERSION``, before pushing or opening the pull request. Checks the committed
  metadata of step 1 offline (no network or ``gh``): ``pyproject.toml`` and ``uv.lock`` set the version,
  ``DESIGN.md`` has a ``Decisions for VERSION`` heading, the upgrade step of ``tasks/TODO.md`` names
  ``VERSION``, the example tags in ``README.md`` and ``.agents/README.md`` match ``VERSION``, and
  ``CHANGELOG.md`` has a ``## VERSION`` section with an ``### Update steps`` heading and no ``## Unreleased``
  section. Each numbered update step
  cites the ``install step N``, the ``conformance rule `NAME``` or the ``checklist item N`` of
  ``.agents/README.md`` that holds its requirement, and each citation names one that it defines. Each test of
  the previous release that the version removed, named by its file, its class and its function, has an entry
  in ``tests/lineage.json``.
- ``ci``: after the release branch is pushed and its draft pull request to ``main`` is opened. The local
  branch ``release/VERSION`` exists, and its tip, the evidence commit, has one parent and sets the version in
  ``pyproject.toml``. The remote branch points to that commit. In the GitHub repository that the remote's URL
  names, the newest pull request from the branch to ``main`` is an open draft, or GitHub merged it as the
  evidence commit itself. The newest run of ``CI.yaml`` for that commit in that pull request succeeded, and the
  base that it merged is an ancestor of the evidence commit. A remote
  tag of the version, if any, is annotated and points to that commit.
- ``land``: before ``worktree_gates.py land``. Every check of ``ci``, and local ``main`` contains remote
  ``main``, is an ancestor of the evidence commit, and no worktree has it checked out. Local ``main`` may hold
  reviewed work that landed but was not pushed, because the release branch starts from it.
- ``tag``: after ``main`` is pushed and the tag is created. Remote ``main`` points to the evidence commit, and
  the local tag is annotated and points to it. A remote tag, if any, is annotated and points to it too.
- ``published``: after the tag is pushed. Every check of ``tag``, and the remote tag exists.

A CI run that has not finished is ``WAIT``: check again later. A finished run is ``WAIT`` too if its only
unsuccessful jobs never started, such as when GitHub had no machine for them: rerun them on the same commit with
the command that the check prints. The exit status is 0 when every check passes,
1 when one waits or fails, and 2 when the check cannot run, such as for a malformed version, a Git error or
a missing ``gh`` command.

The tool is local to agent-workflow-common and is not published. It reads the remote with ``git ls-remote``
and the pull request and its CI run with ``gh``, so it needs the network, Git and an authenticated GitHub CLI. It
needs Python 3.9 or later and uses only the standard library.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

STAGES = ('prep', 'ci', 'land', 'tag', 'published')
WORKFLOW = 'CI.yaml'
_VERSION_RE = re.compile(r'v(\d+\.\d+\.\d+)')
_PYPROJECT_VERSION_RE = re.compile(r'^version\s*=\s*"([^"]*)"', re.MULTILINE)
_UV_LOCK_VERSION_RE = re.compile(
    r'^\[\[package\]\]\s*\nname\s*=\s*"agent-workflow-common"\s*\nversion\s*=\s*"([^"]*)"',
    re.MULTILINE,
)
_README_TAG_RE = re.compile(r'such as `(v\d+\.\d+\.\d+)`')
_REF_TAG_RE = re.compile(r'--ref (v\d+\.\d+\.\d+)')
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
_WROTE_BYTECODE, sys.dont_write_bytecode = sys.dont_write_bytecode, True
try:
    import audit_tests  # noqa: E402
finally:
    sys.dont_write_bytecode = _WROTE_BYTECODE
_STEP_RE = re.compile(r'^\d+\. (.*)$', re.MULTILINE)
_RULE_CITATION_RE = re.compile(r'conformance rules? `([a-z-]+)`')
# A citation of one number or of a list, such as ``install steps 1, 2 and 4``: every number of it counts.
_ITEM_CITATION_RE = re.compile(r'checklist items? (\d+(?:(?:,? and |, )\d+)*)')
_STEP_CITATION_RE = re.compile(r'install steps? (\d+(?:(?:,? and |, )\d+)*)')
_RULE_RE = re.compile(r'^- `([a-z-]+)`:', re.MULTILINE)
_ITEM_RE = re.compile(r'^(\d+)\. ', re.MULTILINE)
_TODO_UPGRADE_RE = re.compile(r'Update the switched-over projects to `(v\d+\.\d+\.\d+)`')
_GITHUB_RE = re.compile(r'(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+/[^/]+?)(?:\.git)?/?')


class CannotCheck(Exception):
    """A failure that stops the check before it can judge the release, such as a Git or ``gh`` error."""


@dataclass(frozen=True)
class Result:
    """The outcome of one check: ``PASS``, ``WAIT`` or ``FAIL``, its name and its evidence."""

    status: str
    name: str
    detail: str


def _run(command: list[str], cwd: Path) -> str:
    """Run a command and return its standard output.

    Raises:
        CannotCheck: If the command is missing or exits non-zero.
    """
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except OSError as error:
        raise CannotCheck(f'cannot run {command[0]}: {error}') from None
    if done.returncode != 0:
        raise CannotCheck(f'{" ".join(command[:3])} failed: {done.stderr.strip()}')
    return done.stdout


def _git(repo: Path, *args: str) -> str:
    """Run git in the repository and return its stripped output."""
    return _run(['git', *args], repo).strip()


def _local(repo: Path, ref: str) -> str | None:
    """Return the commit that a local ref points to, peeling a tag, or None if the ref does not exist."""
    done = subprocess.run(
        ['git', 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{ref}^{{commit}}'],
        cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def remote_refs(repo: Path, remote: str, branch: str, tag: str) -> dict[str, str]:
    """Return the remote's ``main``, release branch and tag, mapping each ref name to its object.

    A peeled tag appears as ``refs/tags/<tag>^{}``, mapped to the commit that the tag points to.
    """
    names = ['refs/heads/main', f'refs/heads/{branch}', f'refs/tags/{tag}', f'refs/tags/{tag}^{{}}']
    output = _git(repo, 'ls-remote', remote, *names)
    refs = {}
    for line in output.splitlines():
        sha, name = line.split('\t', 1)
        refs[name] = sha
    return refs


def github_repository(repo: Path, remote: str) -> str:
    """Return ``github.com/OWNER/NAME`` for the GitHub repository whose refs ``git ls-remote`` reads.

    ``gh`` chooses its own default repository, which can be a fork or an upstream of the remote, and its own
    host, which ``GH_HOST`` can set. A repository with its host binds the CI result to the endpoint whose refs
    the check reads. ``git ls-remote --get-url`` names that endpoint, after ``url.<base>.insteadOf`` rewrites
    the configured URL, and without a network call. A remote with several URLs is refused rather than matched
    to one of them. The diagnostics name the remote and never print its URL, which can hold a token.

    Raises:
        CannotCheck: If the remote has no URL or several, or its URL names no repository on github.com.
    """
    urls = _git(repo, 'config', '--get-all', f'remote.{remote}.url').splitlines()
    if len(urls) != 1:
        raise CannotCheck(f'{remote} has {len(urls)} URLs; the check needs the one URL that ls-remote reads')
    match = _GITHUB_RE.fullmatch(_git(repo, 'ls-remote', '--get-url', remote))
    if match is None:
        raise CannotCheck(f'the URL of {remote} names no repository on github.com')
    return f'github.com/{match[1]}'


def never_started(repo: Path, github: str, run_id: int) -> list[str]:
    """Return the unsuccessful jobs of a finished run if none of them started, and an empty list otherwise.

    GitHub cancels a job that gets no machine, and lists no step for it. Such a job says nothing about the commit,
    while a job with a step, or a run that failed without an unsuccessful job, can hold a real failure.
    """
    host, name = github.split('/', 1)
    output = _run(['gh', 'api', '--hostname', host, f'repos/{name}/actions/runs/{run_id}/jobs?per_page=100'], repo)
    try:
        unsuccessful = [
            job for job in json.loads(output)['jobs'] if job['conclusion'] not in ('success', 'skipped', 'neutral')
        ]
        return [] if any(job['steps'] for job in unsuccessful) else [job['name'] for job in unsuccessful]
    except (ValueError, KeyError, TypeError):
        raise CannotCheck(f'gh api printed no jobs: {output.strip()[:200]!r}') from None


def ci_run(repo: Path, github: str, number: int, sha: str) -> Result:
    """Judge the newest pull request run of the CI workflow of ``github`` for the evidence commit in a pull request.

    A pull request run tests its head commit merged into the pull request's base, and pull requests to different
    bases can share a head commit. The run must therefore belong to the release's pull request, and the base that
    it merged must be an ancestor of the evidence commit. That merge then has the tree of the evidence commit, to
    which the landing fast-forwards ``main``. ``gh run list`` names no pull request, so the REST API answers.
    """
    host, name = github.split('/', 1)
    output = _run(
        ['gh', 'api', '--hostname', host,
         f'repos/{name}/actions/workflows/{WORKFLOW}/runs?event=pull_request&head_sha={sha}&per_page=100'],
        repo,
    )
    try:
        runs = [
            (run, pr) for run in json.loads(output)['workflow_runs']
            for pr in run.get('pull_requests') or [] if pr.get('number') == number
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise CannotCheck(f'gh api printed no workflow runs: {output.strip()[:200]!r}') from None
    if not runs:
        return Result('WAIT', 'ci', f'no pull request run of {WORKFLOW} for {sha} in pull request #{number} yet')
    run, pr = runs[0]
    where = run.get('html_url', run.get('id'))
    if run.get('head_sha') != sha:
        return Result('FAIL', 'ci', f'the newest run {where} tested {run.get("head_sha")}, not {sha}')
    base = pr.get('base') or {}
    if base.get('ref') != 'main':
        return Result('FAIL', 'ci', f'run {where} tested a merge into {base.get("ref")}, not into main')
    base_sha = str(base.get('sha'))
    ancestor = subprocess.run(
        ['git', 'merge-base', '--is-ancestor', base_sha, sha], cwd=repo,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
    ).returncode == 0
    if not ancestor:
        return Result('FAIL', 'ci', f'run {where} tested a merge into {base_sha}, not a known ancestor of {sha}')
    if run.get('status') != 'completed':
        return Result('WAIT', 'ci', f'run {where} is {run.get("status")}')
    if run.get('conclusion') != 'success':
        waiting = never_started(repo, github, run['id'])
        if waiting:
            return Result('WAIT', 'ci', f'run {where} has jobs that never started: {", ".join(waiting)}; rerun them '
                          f'with: gh run rerun {run["id"]} --failed --repo {github}')
        return Result('FAIL', 'ci', f'run {where} concluded {run.get("conclusion")}')
    return Result('PASS', 'ci', f'run {where} succeeded')


def pull_request(repo: Path, github: str, branch: str, sha: str) -> tuple[Result, int | None]:
    """Judge the newest pull request from the release branch of ``github`` to ``main``, and return its number.

    GitHub cannot merge a draft, so an open draft guards the reviewed evidence commit against GitHub's merge
    methods, which each create a new commit. Once the landing pushes ``main``, GitHub marks the pull request as
    merged with the evidence commit itself as its merge commit. A pull request from a fork is ignored, because
    a fork's branch can have the same name.
    """
    output = _run(
        ['gh', 'pr', 'list', '--repo', github, '--head', branch, '--base', 'main', '--state', 'all', '--limit', '20',
         '--json', 'number,state,isDraft,isCrossRepository,mergeCommit,url'],
        repo,
    )
    try:
        parsed = json.loads(output)
        if not isinstance(parsed, list):
            raise TypeError('expected a list')
        found = [pr for pr in parsed if not pr.get('isCrossRepository')]
    except (ValueError, TypeError, AttributeError):
        raise CannotCheck(f'gh pr list printed no list of pull requests: {output.strip()!r}') from None
    if not found:
        return Result('FAIL', 'pull request', f'no pull request from {branch} to main; open it with --draft'), None
    pr = found[0]
    number = pr.get('number')
    where = pr.get('url', number)
    state = pr.get('state')
    if state == 'OPEN':
        if pr.get('isDraft') is True:
            return Result('PASS', 'pull request', f'{where} is an open draft'), number
        return Result('FAIL', 'pull request', f'{where} is ready to merge; make it a draft: gh pr ready --undo'), number
    if state == 'MERGED':
        merged = (pr.get('mergeCommit') or {}).get('oid')
        if merged == sha:
            return Result('PASS', 'pull request', f'{where} is merged as {sha}'), number
        return Result('FAIL', 'pull request', f'{where} was merged as {merged}, not as {sha}'), number
    return Result('FAIL', 'pull request', f'{where} is {state}'), number


def _equal(name: str, actual: str | None, expected: str, what: str) -> Result:
    """Return PASS if ``actual`` is ``expected``, and FAIL naming ``what`` otherwise."""
    if actual == expected:
        return Result('PASS', name, f'{what} is {expected}')
    return Result('FAIL', name, f'{what} is {actual or "absent"}, not {expected}')


def _ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    """Return whether ``ancestor`` is an ancestor of ``descendant``, or the same commit."""
    return subprocess.run(
        ['git', 'merge-base', '--is-ancestor', ancestor, descendant], cwd=repo, stdin=subprocess.DEVNULL,
        capture_output=True,
    ).returncode == 0


def _checked_out(repo: Path, branch: str) -> list[str]:
    """Return the worktrees that have the local branch checked out."""
    paths, found = '', []
    for line in _git(repo, 'worktree', 'list', '--porcelain').splitlines():
        if line.startswith('worktree '):
            paths = line.split(' ', 1)[1]
        elif line == f'branch refs/heads/{branch}':
            found.append(paths)
    return found


def _subsection(text: str, heading: str) -> str:
    """Return the body of the ``###`` subsection ``heading`` of a Markdown text, or an empty string."""
    block = re.search(rf'^### {re.escape(heading)}[ \t]*\n(.*?)(?=^##|\Z)', text, re.MULTILINE | re.DOTALL)
    return block.group(1) if block is not None else ''


def requirements(tools_readme: str) -> tuple[set[str], set[str], set[str]]:
    """Return the conformance rules, the checklist items and the install steps that ``.agents/README.md`` defines."""
    rules = set(_RULE_RE.findall(_subsection(tools_readme, 'The conformance rules')))
    items = set(_ITEM_RE.findall(_subsection(tools_readme, 'The checklist')))
    steps = set(_ITEM_RE.findall(_subsection(tools_readme, 'Install or update')))
    return rules, items, steps


def uncited_steps(section: str, rules: set[str], items: set[str], steps: set[str]) -> list[str]:
    """Return each numbered update step of a changelog section that cites no requirement, or one that does not exist.

    Each step cites where ``.agents/README.md`` holds its requirement: the ``install step N`` of the steps of
    every update, the ``conformance rule `NAME``` or the ``checklist item N``. A project after a long gap
    finds each requirement there. Each citation must name a step, a rule or an item that ``steps``,
    ``rules`` and ``items`` hold. Whether the cited requirement covers the whole step is for the release's
    review to judge.
    """
    uncited = []
    for step in _STEP_RE.findall(_subsection(section, 'Update steps')):
        cited_rules = set(_RULE_CITATION_RE.findall(step))
        cited_items = {number for found in _ITEM_CITATION_RE.findall(step) for number in re.findall(r'\d+', found)}
        cited_steps = {number for found in _STEP_CITATION_RE.findall(step) for number in re.findall(r'\d+', found)}
        cited = cited_rules or cited_items or cited_steps
        if not cited or cited_rules - rules or cited_items - items or cited_steps - steps:
            uncited.append(step)
    return uncited


def _version_key(tag: str) -> tuple[int, int, int] | None:
    """Return a release tag's version as numbers for ordering, or None if it is no ``vX.Y.Z`` tag."""
    match = _VERSION_RE.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = match[1].split('.')
    return int(major), int(minor), int(patch)


def _tests_at(repo: Path, commit: str) -> set[str]:
    """Return the IDs of the tests in ``tests/test_*.py`` at ``commit``, each with its file and class."""
    ids: set[str] = set()
    for path in _git(repo, 'ls-tree', '-r', '--name-only', commit, '--', 'tests').splitlines():
        if re.fullmatch(r'tests/test_[^/]*\.py', path):
            ids |= audit_tests.test_ids(path, _git(repo, 'show', f'{commit}:{path}'))
    return ids


def previous_release(repo: Path, version: str) -> str | None:
    """Return the newest tag ``vX.Y.Z`` below ``version``, or None if there is none."""
    key = _version_key(version)
    tags = [(_version_key(tag), tag) for tag in _git(repo, 'tag', '--list', 'v*').split()]
    older = [(found, tag) for found, tag in tags if found is not None and key is not None and found < key]
    return max(older)[1] if older else None


def lineage_result(repo: Path, commit: str, version: str) -> Result:
    """Check that each test of the previous release that ``commit`` removed has an entry in the lineage file."""
    previous = previous_release(repo, version)
    if previous is None:
        return Result('PASS', 'lineage', f'no release below {version}, so no test was removed')
    removed = _tests_at(repo, previous) - _tests_at(repo, commit)
    lineage = json.loads(_git(repo, 'show', f'{commit}:{audit_tests.LINEAGE}')) if removed else {'tests': {}}
    missing = sorted(removed - set(lineage.get('tests', {})))
    if missing:
        return Result('FAIL', 'lineage', f'{audit_tests.LINEAGE} lacks the tests removed since {previous}: {missing}')
    detail = f'{audit_tests.LINEAGE} names each of the {len(removed)} tests removed since {previous}'
    return Result('PASS', 'lineage', detail)


def prep_checks(repo: Path, commit: str, version: str, number: str) -> list[Result]:
    """Check the local release-preparation metadata committed at ``commit`` without network or ``gh``."""
    pyproject = _PYPROJECT_VERSION_RE.search(_git(repo, 'show', f'{commit}:pyproject.toml'))
    lock = _UV_LOCK_VERSION_RE.search(_git(repo, 'show', f'{commit}:uv.lock'))
    design = _git(repo, 'show', f'{commit}:DESIGN.md')
    todo = _git(repo, 'show', f'{commit}:tasks/TODO.md')
    readme = _git(repo, 'show', f'{commit}:README.md')
    tools_readme = _git(repo, 'show', f'{commit}:.agents/README.md')
    has_changelog = bool(_git(repo, 'ls-tree', commit, '--', 'CHANGELOG.md'))
    changelog = _git(repo, 'show', f'{commit}:CHANGELOG.md') if has_changelog else ''
    design_ok = bool(re.search(rf'^## \d+\. Decisions for {re.escape(version)}$', design, re.MULTILINE))
    upgrades = _TODO_UPGRADE_RE.findall(todo)
    section = re.search(rf'^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)', changelog, re.MULTILINE | re.DOTALL)
    steps = section is not None and re.search(r'^### Update steps[ \t]*$', section.group(1), re.MULTILINE) is not None
    unreleased = re.search(r'^## Unreleased[ \t]*$', changelog, re.MULTILINE) is not None
    if unreleased:
        changelog_detail = 'CHANGELOG.md still has a "## Unreleased" section; rename it to the version'
    elif steps:
        changelog_detail = f'CHANGELOG.md has a {version} section with update steps'
    else:
        changelog_detail = f'CHANGELOG.md lacks a "## {version}" section with an "### Update steps" heading'
    steps = steps and not unreleased
    rules, items, install = requirements(tools_readme)
    uncited = uncited_steps(section.group(1), rules, items, install) if section is not None else []
    uncited_detail = (f'CHANGELOG.md update steps cite no existing install step, conformance rule or checklist '
                      f'item of .agents/README.md: {uncited}' if uncited
                      else 'each update step of CHANGELOG.md cites an existing requirement')
    readme_tags = _README_TAG_RE.findall(readme)
    tools_tags = _REF_TAG_RE.findall(tools_readme)
    return [
        _equal('version', pyproject.group(1) if pyproject else None, number, 'pyproject.toml version'),
        _equal('lock', lock.group(1) if lock else None, number, 'uv.lock version'),
        Result(
            'PASS' if design_ok else 'FAIL', 'design',
            f'DESIGN.md {"has" if design_ok else "lacks"} heading "Decisions for {version}"',
        ),
        # A step in other words has no tag to compare, so it fails too instead of hiding a stale one.
        Result(
            'PASS' if upgrades and set(upgrades) == {version} else 'FAIL', 'todo',
            f'tasks/TODO.md: "Update the switched-over projects to" names {upgrades or "no tag"}, expected [{version}]',
        ),
        Result(
            'PASS' if readme_tags and set(readme_tags) == {version} else 'FAIL', 'readme tags',
            f'README.md example tags are {readme_tags or "absent"}, expected [{version}]',
        ),
        Result(
            'PASS' if tools_tags and set(tools_tags) == {version} else 'FAIL', 'tools tags',
            f'.agents/README.md example tags are {tools_tags or "absent"}, expected [{version}]',
        ),
        Result('PASS' if steps else 'FAIL', 'changelog', changelog_detail),
        Result('FAIL' if uncited else 'PASS', 'update steps', uncited_detail),
        lineage_result(repo, commit, version),
    ]


def check(repo: Path, version: str, stage: str, remote: str = 'origin') -> list[Result]:
    """Run the checks of ``stage`` and every stage that it includes, and return their results in order.

    Raises:
        CannotCheck: If the version is malformed, or Git or ``gh`` cannot answer.
    """
    match = _VERSION_RE.fullmatch(version)
    if match is None:
        raise CannotCheck(f'{version} is not a version such as v1.2.3')
    branch = f'release/{version}'
    evidence = _local(repo, f'refs/heads/{branch}')
    if evidence is None:
        raise CannotCheck(f'there is no local branch {branch}')
    if stage == 'prep':
        return prep_checks(repo, evidence, version, match.group(1))
    # The remote's repository is resolved first, so a remote that cannot be checked stops before any network call.
    github = github_repository(repo, remote) if stage in ('ci', 'land') else ''
    remote_sha = remote_refs(repo, remote, branch, version)
    tag_ref = f'refs/tags/{version}'
    # ls-remote peels only an annotated tag, so a tag without a peeled line is lightweight.
    remote_tag = remote_sha.get(f'{tag_ref}^{{}}')
    tag_pushed = tag_ref in remote_sha

    def remote_tag_result() -> Result:
        """Judge the remote tag: annotated, and pointing to the evidence commit."""
        if tag_pushed and remote_tag is None:
            return Result('FAIL', 'remote tag', f'{remote} tag {version} is lightweight; a release tag is annotated')
        return _equal('remote tag', remote_tag, evidence, f'{remote} tag {version}')

    results = []
    if stage in ('ci', 'land'):
        parents = _git(repo, 'rev-list', '--parents', '-n', '1', evidence).split()[1:]
        results.append(
            Result('PASS' if len(parents) == 1 else 'FAIL', 'evidence', f'{branch} is at {evidence}, with '
                   f'{len(parents)} parent{"" if len(parents) == 1 else "s"}'),
        )
        found = _PYPROJECT_VERSION_RE.search(_git(repo, 'show', f'{evidence}:pyproject.toml'))
        results.append(_equal('version', found.group(1) if found else None, match.group(1), 'pyproject.toml version'))
        results.append(_equal('pushed', remote_sha.get(f'refs/heads/{branch}'), evidence, f'{remote}/{branch}'))
        if tag_pushed:
            results.append(remote_tag_result())
        opened, number = pull_request(repo, github, branch, evidence)
        results.append(opened)
        if number is None:
            results.append(Result('FAIL', 'ci', 'no pull request whose run could be found'))
        else:
            results.append(ci_run(repo, github, number, evidence))
    if stage == 'land':
        main = _local(repo, 'refs/heads/main')
        remote_main = remote_sha.get('refs/heads/main')
        if remote_main is None:
            results.append(Result('FAIL', 'main', f'{remote} has no branch main'))
        elif main is None:
            results.append(Result('FAIL', 'main', 'there is no local branch main'))
        else:
            # Local main may hold reviewed work that landed but was not pushed, below the release branch.
            contains = _ancestor(repo, remote_main, main)
            results.append(Result('PASS' if contains else 'FAIL', 'main', f'local main {main} '
                                  f'{"contains" if contains else "does not contain"} {remote}/main {remote_main}'))
        if main is not None:
            ancestor = _ancestor(repo, main, evidence)
            results.append(Result('PASS' if ancestor else 'FAIL', 'fast-forward', f'main {main} is '
                                  f'{"" if ancestor else "not "}an ancestor of {evidence}'))
        users = _checked_out(repo, 'main')
        results.append(Result('FAIL' if users else 'PASS', 'checkout', f'main is checked out in {users}'
                              if users else 'no worktree has main checked out'))
    if stage in ('tag', 'published'):
        results.append(_equal('main', remote_sha.get('refs/heads/main'), evidence, f'{remote}/main'))
        kind = subprocess.run(
            ['git', 'cat-file', '-t', tag_ref], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        ).stdout.strip()
        results.append(Result('PASS' if kind == 'tag' else 'FAIL', 'annotated', f'local {version} is '
                              f'{"an annotated tag" if kind == "tag" else kind or "absent"}'))
        results.append(_equal('tag', _local(repo, tag_ref), evidence, f'local tag {version}'))
        if stage == 'published' or tag_pushed:
            results.append(remote_tag_result())
    return results


def main(argv: list[str] | None = None) -> int:
    """Check one stage of a release and print each result.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        Zero when every check passes, one when a check waits or fails, and two when the check cannot run.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('version', help='the release, such as v1.2.3')
    parser.add_argument('stage', choices=STAGES, help='the step of the release procedure to check')
    parser.add_argument('--repo', type=Path, default=Path.cwd(), help='the repository; default: the working directory')
    parser.add_argument('--remote', default='origin', help='the remote; default: origin')
    args = parser.parse_args(argv)
    try:
        results = check(args.repo, args.version, args.stage, args.remote)
    except CannotCheck as error:
        print(f'release_check: cannot check the release: {error}', file=sys.stderr)
        return 2
    for result in results:
        print(f'{result.status} {result.name}: {result.detail}')
    ready = all(result.status == 'PASS' for result in results)
    print(f'release_check: {args.version} {args.stage}: {"ready" if ready else "not ready"}')
    return 0 if ready else 1


if __name__ == '__main__':
    sys.exit(main())

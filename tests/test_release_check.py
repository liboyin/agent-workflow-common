"""Exercise scripts/release_check.py with an owned repository, an owned bare remote and a stub of ``gh``."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from review_repo import git

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/release_check.py'
SPEC = importlib.util.spec_from_file_location('release_check', SCRIPT)
release_check = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = release_check
SPEC.loader.exec_module(release_check)

VERSION = 'v1.1.0'
GITHUB_URL = 'ssh://git@github.com/example/project.git'
BRANCH = f'release/{VERSION}'


class Release:
    """A checkout whose release branch holds a reviewed tip and an evidence commit, with a bare ``origin``.

    Attributes:
        repo: The checkout, which starts on ``main``.
        origin: The bare remote, which holds ``main`` at the base.
        evidence: The tip of the release branch.
        gh_output: The file whose content the ``gh`` stub prints for the runs of ``gh api``.
        jobs_output: The file whose content the stub prints for the jobs of a run.
        pr_output: The file whose content the stub prints for ``gh pr``.
        gh_calls: The file to which the stub appends its arguments.
    """

    def __init__(self, tmp_path, monkeypatch):
        """Build the checkout, the remote and the stub, and put the stub first on ``PATH``."""
        self.repo, self.origin = tmp_path / 'repo', tmp_path / 'hosted/example/project.git'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        self.write_version('1.0.0')
        git(self.repo, 'add', 'pyproject.toml')
        git(self.repo, 'commit', '-q', '-m', 'base')
        self.base = git(self.repo, 'rev-parse', 'HEAD').strip()
        git(tmp_path, 'init', '-q', '--bare', str(self.origin))
        # The remote is a GitHub URL. A stand-in for ssh serves each path under /example/ from the owned
        # directory hosted/example/, so Git resolves, pushes and lists the remote with no network.
        ssh = tmp_path / 'ssh-to-hosted'
        ssh.write_text(
            '#!/bin/bash\n'
            # The last argument is the remote command, such as git-upload-pack '/example/project.git'.
            f'exec bash -c "$(printf %s "${{@: -1}}" | sed "s|\'/|\'{tmp_path}/hosted/|")"\n',
            encoding='utf-8',
        )
        ssh.chmod(0o755)
        # GIT_SSH runs the path itself, with no shell, so a space in it stays one word.
        monkeypatch.setenv('GIT_SSH', str(ssh))
        monkeypatch.setenv('GIT_SSH_VARIANT', 'simple')
        # Only the local and ssh transports, which never leave the owned directory, may run, so a check that
        # reaches ls-remote with another URL fails instead of sending a request.
        monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file:ssh')
        git(self.repo, 'remote', 'add', 'origin', GITHUB_URL)
        git(self.repo, 'push', '-q', 'origin', 'main')
        git(self.repo, 'branch', '-q', BRANCH)
        git(self.repo, 'worktree', 'add', '-q', str(tmp_path / 'release'), BRANCH)
        self.release = tmp_path / 'release'
        (self.release / 'pyproject.toml').write_text('[project]\nversion = "1.1.0"\n', encoding='utf-8')
        git(self.release, 'commit', '-q', '-am', 'reviewed tip')
        git(self.release, 'commit', '-q', '--allow-empty', '-m', 'evidence')
        self.evidence = git(self.repo, 'rev-parse', BRANCH).strip()
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        self.gh_output, self.gh_calls = tmp_path / 'gh-output', tmp_path / 'gh-calls'
        self.pr_output, self.jobs_output = tmp_path / 'pr-output', tmp_path / 'jobs-output'
        stub = bin_dir / 'gh'
        stub.write_text(
            f'#!/bin/bash\necho "$*" >> "{self.gh_calls}"\n'
            f'if [ "$1" = pr ]; then cat "{self.pr_output}"\n'
            f'elif [[ "$*" = */runs/7/jobs* ]]; then cat "{self.jobs_output}"\n'
            f'else cat "{self.gh_output}"; fi\n'
            'exit "${GH_STATUS:-0}"\n',
            encoding='utf-8',
        )
        stub.chmod(0o755)
        monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
        self.ci('completed', 'success')
        self.jobs(('ubuntu', 'failure', 7))
        self.pr('OPEN', draft=True)

    def write_version(self, version):
        """Write ``pyproject.toml`` with the version into the main checkout."""
        (self.repo / 'pyproject.toml').write_text(f'[project]\nversion = "{version}"\n', encoding='utf-8')

    def ci(self, status, conclusion, sha=None, number=3, base_ref='main', base_sha=None):
        """Make the stub report one run of pull request ``number`` with the status and the conclusion.

        The run tested ``sha``, by default the evidence commit, merged into ``base_ref`` at ``base_sha``, by default
        the base commit of ``main``.
        """
        run = {'id': 7, 'head_sha': sha or self.evidence, 'status': status, 'conclusion': conclusion,
               'html_url': 'https://example.invalid/runs/7',
               'pull_requests': [{'number': number, 'base': {'ref': base_ref, 'sha': base_sha or self.base}}]}
        self.gh_output.write_text(json.dumps({'workflow_runs': [run]}), encoding='utf-8')

    def jobs(self, *jobs):
        """Make the stub report the jobs of the run, each given as its name, its conclusion and its number of steps."""
        listed = [{'name': name, 'conclusion': conclusion, 'steps': [{'number': number} for number in range(steps)]}
                  for name, conclusion, steps in jobs]
        self.jobs_output.write_text(json.dumps({'jobs': listed}), encoding='utf-8')

    def pr(self, state, draft=False, merged_as=None, fork_first=False):
        """Make the stub report one pull request from the release branch, after a fork's open draft if asked."""
        prs = [{'number': 3, 'state': state, 'isDraft': draft, 'isCrossRepository': False,
                'mergeCommit': {'oid': merged_as} if merged_as else None, 'url': 'https://example.invalid/pull/3'}]
        if fork_first:
            prs.insert(0, {'number': 4, 'state': 'OPEN', 'isDraft': True, 'isCrossRepository': True,
                           'mergeCommit': None, 'url': 'https://example.invalid/pull/4'})
        self.pr_output.write_text(json.dumps(prs), encoding='utf-8')

    def push_branch(self):
        """Push the release branch."""
        git(self.repo, 'push', '-q', 'origin', BRANCH)

    def land(self):
        """Do what the landing does: move the main checkout off main, fast-forward main and push it."""
        git(self.repo, 'switch', '-q', '--detach')
        git(self.repo, 'branch', '-q', '-f', 'main', self.evidence)
        git(self.repo, 'push', '-q', 'origin', 'main')

    def run(self, stage, capsys, version=VERSION):
        """Run the tool on the checkout; return the status and a mapping of each check's name to its status."""
        status = release_check.main([version, stage, '--repo', str(self.repo)])
        out = capsys.readouterr().out.splitlines()
        results = {}
        for line in out[:-1]:
            word, rest = line.split(' ', 1)
            results[rest.split(':', 1)[0]] = word
        return status, results


@pytest.fixture
def release(tmp_path, monkeypatch):
    """Provide a release whose branch is not yet pushed and whose CI run succeeded."""
    return Release(tmp_path, monkeypatch)


def test_ci_passes_for_a_pushed_evidence_commit_with_a_successful_run(release, capsys):
    """The newest pull request run of CI.yaml for the evidence commit on the release branch decides the ci check."""
    release.push_branch()
    status, results = release.run('ci', capsys)
    assert status == 0
    assert set(results.values()) == {'PASS'}
    assert set(results) == {'evidence', 'version', 'pushed', 'pull request', 'ci'}
    calls = release.gh_calls.read_text(encoding='utf-8')
    assert '--repo github.com/example/project --head release/v1.1.0 --base main' in calls
    assert ('api --hostname github.com repos/example/project/actions/workflows/CI.yaml/runs'
            f'?event=pull_request&head_sha={release.evidence}&' in calls)


def test_ci_fails_before_the_branch_is_pushed(release, capsys):
    """CI evidence for a branch that the remote lacks is no evidence for the local tip."""
    expected = {'evidence': 'PASS', 'version': 'PASS', 'pushed': 'FAIL', 'pull request': 'PASS', 'ci': 'PASS'}
    assert release.run('ci', capsys) == (1, expected)


def test_ci_fails_when_the_remote_branch_is_another_commit(release, capsys):
    """A local commit above the pushed tip is not the commit that CI tested."""
    release.push_branch()
    git(release.release, 'commit', '-q', '--allow-empty', '-m', 'unpushed')
    release.evidence = git(release.repo, 'rev-parse', BRANCH).strip()
    release.ci('completed', 'success')
    assert release.run('ci', capsys)[1]['pushed'] == 'FAIL'


@pytest.mark.parametrize(
    ('status', 'conclusion', 'expected'),
    [('in_progress', '', 'WAIT'), ('queued', '', 'WAIT'), ('completed', 'failure', 'FAIL'),
     ('completed', 'cancelled', 'FAIL')],
)
def test_ci_waits_for_a_running_run_and_fails_an_unsuccessful_one(release, capsys, status, conclusion, expected):
    """An unfinished run waits, and a finished run passes only with success."""
    release.push_branch()
    release.ci(status, conclusion)
    status, results = release.run('ci', capsys)
    assert (status, results['pushed'], results['pull request'], results['ci']) == (1, 'PASS', 'PASS', expected)


@pytest.mark.parametrize(
    ('jobs', 'expected'),
    [
        ([('ubuntu', 'success', 7), ('macos', 'cancelled', 0)], 'WAIT'),
        ([('macos', 'cancelled', 0), ('ubuntu', 'skipped', 0)], 'WAIT'),
        ([('ubuntu', 'failure', 7), ('macos', 'cancelled', 0)], 'FAIL'),
        ([('ubuntu', 'success', 7), ('macos', 'cancelled', 3)], 'FAIL'),
        ([('ubuntu', 'success', 7)], 'FAIL'),
        ([], 'FAIL'),
    ],
    ids=['never-started', 'the-rest-skipped', 'another-job-failed', 'cancelled-midway', 'none-unsuccessful', 'no-job'],
)
def test_ci_waits_only_if_every_unsuccessful_job_never_started(release, capsys, jobs, expected):
    """A job that got no machine says nothing about the commit, and any other unsuccessful run is a failure."""
    release.push_branch()
    release.ci('completed', 'failure')
    release.jobs(*jobs)
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 1
    line = next(line for line in capsys.readouterr().out.splitlines() if ' ci: ' in line)
    assert line.split(' ', 1)[0] == expected
    command = 'gh run rerun 7 --failed --repo github.com/example/project'
    assert (command in line) == (expected == 'WAIT')
    assert (f'never started: macos; rerun them with: {command}' in line) == (expected == 'WAIT')


def test_ci_waits_when_no_run_exists(release, capsys):
    """A pull request whose run has not appeared yet waits."""
    release.push_branch()
    release.gh_output.write_text('{"workflow_runs": []}', encoding='utf-8')
    assert release.run('ci', capsys)[1]['ci'] == 'WAIT'


def test_ci_needs_a_run_of_the_release_pull_request_that_merged_an_ancestor_of_main(release, capsys):
    """Pull requests to other bases can share the head commit, and each run tests a merge into its own base."""
    release.push_branch()
    release.ci('completed', 'success', number=4)
    assert release.run('ci', capsys)[1]['ci'] == 'WAIT'
    release.ci('completed', 'success', base_ref='staging')
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 1
    assert 'tested a merge into staging, not into main' in capsys.readouterr().out
    git(release.repo, 'commit', '-q', '--allow-empty', '-m', 'main moved on')
    moved = git(release.repo, 'rev-parse', 'HEAD').strip()
    for base_sha in (moved, '1' * 40):
        release.ci('completed', 'success', base_sha=base_sha)
        assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 1
        assert f'tested a merge into {base_sha}, not a known ancestor of' in capsys.readouterr().out
    release.ci('completed', 'success', base_sha=release.evidence)
    assert release.run('ci', capsys)[1]['ci'] == 'PASS'


def test_ci_fails_without_a_pull_request_whose_run_it_could_find(release, capsys):
    """Without the release's pull request, no run can be bound to it."""
    release.push_branch()
    release.pr_output.write_text('[]', encoding='utf-8')
    assert release.run('ci', capsys)[1] == {'evidence': 'PASS', 'version': 'PASS', 'pushed': 'PASS',
                                            'pull request': 'FAIL', 'ci': 'FAIL'}
    assert 'run list' not in release.gh_calls.read_text(encoding='utf-8')
    assert 'actions' not in release.gh_calls.read_text(encoding='utf-8')


def test_ci_fails_a_run_of_another_commit(release, capsys):
    """A run that tested another commit gives no evidence for the evidence commit."""
    release.push_branch()
    release.ci('completed', 'success', sha='0' * 40)
    assert release.run('ci', capsys)[1]['ci'] == 'FAIL'


def test_ci_fails_a_version_that_pyproject_does_not_set(release, capsys):
    """The release candidate bundles the version bump, and an unknown branch cannot be checked."""
    release.push_branch()
    assert release.run('ci', capsys, version='v1.1.1')[0] == 2
    git(release.repo, 'branch', '-q', 'release/v1.1.1', BRANCH)
    git(release.repo, 'push', '-q', 'origin', 'release/v1.1.1')
    status, results = release.run('ci', capsys, version='v1.1.1')
    assert (status, results['version']) == (1, 'FAIL')


def test_ci_fails_an_evidence_commit_that_is_a_merge(release, capsys):
    """The landing needs an evidence commit whose sole parent is the reviewed tip."""
    git(release.repo, 'switch', '-q', '-c', 'side')
    git(release.repo, 'commit', '-q', '--allow-empty', '-m', 'side')
    git(release.release, 'merge', '-q', '--no-ff', '-m', 'merge evidence', 'side')
    release.evidence = git(release.repo, 'rev-parse', BRANCH).strip()
    release.push_branch()
    release.ci('completed', 'success')
    assert release.run('ci', capsys)[1]['evidence'] == 'FAIL'


def test_land_fails_while_the_main_checkout_has_main(release, capsys):
    """Git refuses to move a branch that a worktree has checked out, so land needs main free."""
    release.push_branch()
    status, results = release.run('land', capsys)
    assert (status, results['checkout'], results['main'], results['fast-forward']) == (1, 'FAIL', 'PASS', 'PASS')


def test_land_passes_once_main_is_free_and_matches_the_remote(release, capsys):
    """Land repeats the ci checks and adds the state of main."""
    release.push_branch()
    git(release.repo, 'switch', '-q', '--detach')
    status, results = release.run('land', capsys)
    assert status == 0
    assert set(results) == {'evidence', 'version', 'pushed', 'pull request', 'ci', 'main', 'fast-forward', 'checkout'}


def test_land_passes_above_work_that_landed_but_was_not_pushed(release, capsys):
    """A release branch may start from a local main that holds reviewed, unpushed work (T55)."""
    release.push_branch()
    git(release.repo, 'switch', '-q', '--detach')
    git(release.repo, 'branch', '-f', 'main', f'{release.evidence}~1')
    status, results = release.run('land', capsys)
    assert (status, results['main'], results['fast-forward']) == (0, 'PASS', 'PASS')


def test_land_fails_when_local_main_cannot_fast_forward_to_the_release(release, capsys):
    """A commit on local main that the release branch lacks would be lost by the landing."""
    release.push_branch()
    git(release.repo, 'commit', '-q', '--allow-empty', '-m', 'unpushed on main')
    git(release.repo, 'switch', '-q', '--detach')
    status, results = release.run('land', capsys)
    assert (status, results['main'], results['fast-forward']) == (1, 'PASS', 'FAIL')


def test_land_fails_when_local_main_lacks_the_remote_main(release, capsys):
    """A remote main that moved on would make the push of main fail, so the landing waits for it."""
    release.push_branch()
    git(release.repo, 'switch', '-q', 'main')
    git(release.repo, 'commit', '-q', '--allow-empty', '-m', 'pushed by someone else')
    git(release.repo, 'push', '-q', 'origin', 'main')
    git(release.repo, 'reset', '-q', '--hard', 'HEAD~1')
    git(release.repo, 'switch', '-q', '--detach')
    status, results = release.run('land', capsys)
    assert (status, results['main'], results['fast-forward']) == (1, 'FAIL', 'PASS')


def test_land_fails_when_the_remote_has_no_main(release, capsys):
    """A remote without main has no reviewed base to fast-forward."""
    release.push_branch()
    git(release.repo, 'push', '-q', 'origin', '--delete', 'main')
    git(release.repo, 'switch', '-q', '--detach')
    assert release.run('land', capsys)[1]['main'] == 'FAIL'


def test_tag_needs_main_pushed_and_an_annotated_tag_at_the_evidence_commit(release, capsys):
    """Each tag check fails on its own, and only an annotated tag at the evidence commit passes."""
    release.push_branch()
    status, results = release.run('tag', capsys)
    assert (status, results) == (1, {'main': 'FAIL', 'annotated': 'FAIL', 'tag': 'FAIL'})
    release.land()
    git(release.repo, 'tag', VERSION, release.evidence)
    assert release.run('tag', capsys) == (1, {'main': 'PASS', 'annotated': 'FAIL', 'tag': 'PASS'})
    git(release.repo, 'tag', '-d', VERSION)
    git(release.repo, 'tag', '-a', '-m', 'release', VERSION, 'main~1')
    assert release.run('tag', capsys) == (1, {'main': 'PASS', 'annotated': 'PASS', 'tag': 'FAIL'})
    git(release.repo, 'tag', '-f', '-a', '-m', 'release', VERSION, release.evidence)
    assert release.run('tag', capsys) == (0, {'main': 'PASS', 'annotated': 'PASS', 'tag': 'PASS'})


def test_published_needs_the_remote_tag_at_the_evidence_commit(release, capsys):
    """Published needs the pushed tag, and a published release still passes ci."""
    release.push_branch()
    release.land()
    git(release.repo, 'tag', '-a', '-m', 'release', VERSION, release.evidence)
    assert release.run('published', capsys)[1]['remote tag'] == 'FAIL'
    git(release.repo, 'push', '-q', 'origin', VERSION)
    assert release.run('published', capsys)[0] == 0
    release.pr('MERGED', draft=True, merged_as=release.evidence)
    # After publication, every stage sees the remote tag, and ci still passes.
    status, results = release.run('ci', capsys)
    assert (status, results['remote tag']) == (0, 'PASS')


def test_a_remote_tag_at_another_commit_fails_every_stage(release, capsys):
    """A tag must not move once pushed, so a remote tag elsewhere fails the release."""
    release.push_branch()
    git(release.repo, 'tag', '-a', '-m', 'wrong', VERSION, 'main')
    git(release.repo, 'push', '-q', 'origin', VERSION)
    git(release.repo, 'tag', '-d', VERSION)
    assert release.run('ci', capsys)[1]['remote tag'] == 'FAIL'
    release.land()
    git(release.repo, 'tag', '-a', '-m', 'release', VERSION, release.evidence)
    assert release.run('tag', capsys)[1]['remote tag'] == 'FAIL'


def test_a_lightweight_remote_tag_fails_although_the_local_tag_is_annotated(release, capsys):
    """A release tag is annotated, and the remote one is what projects install."""
    release.push_branch()
    release.land()
    git(release.repo, 'tag', VERSION, release.evidence)
    git(release.repo, 'push', '-q', 'origin', VERSION)
    git(release.repo, 'tag', '-f', '-a', '-m', 'release', VERSION, release.evidence)
    assert release_check.main([VERSION, 'published', '--repo', str(release.repo)]) == 1
    out = capsys.readouterr().out
    assert f'FAIL remote tag: origin tag {VERSION} is lightweight' in out
    assert 'PASS annotated' in out
    assert release.run('ci', capsys)[1]['remote tag'] == 'FAIL'


def test_ci_passes_only_an_open_draft_or_a_pull_request_merged_as_the_evidence_commit(release, capsys):
    """A draft cannot be merged on GitHub, whose merge methods would replace the reviewed evidence commit."""
    release.push_branch()
    for state, draft, merged_as, expected in [
        ('OPEN', False, None, 'is ready to merge; make it a draft'),
        ('CLOSED', True, None, 'is CLOSED'),
        ('MERGED', False, '1' * 40, f'was merged as {"1" * 40}, not as {release.evidence}'),
        ('MERGED', False, None, f'was merged as None, not as {release.evidence}'),
    ]:
        release.pr(state, draft=draft, merged_as=merged_as)
        assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 1
        assert f'FAIL pull request: https://example.invalid/pull/3 {expected}' in capsys.readouterr().out
    release.pr('MERGED', merged_as=release.evidence)
    assert release.run('ci', capsys) == (0, dict.fromkeys(('evidence', 'version', 'pushed', 'pull request', 'ci'),
                                                         'PASS'))
    assert '--head release/v1.1.0 --base main --state all' in release.gh_calls.read_text(encoding='utf-8')


def test_ci_fails_without_a_pull_request_from_the_repository_itself(release, capsys):
    """A fork's pull request from a branch of the same name is not the release's pull request."""
    release.push_branch()
    release.pr('OPEN', fork_first=True)
    assert release.run('ci', capsys)[1]['pull request'] == 'FAIL'
    release.pr_output.write_text('[]', encoding='utf-8')
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 1
    assert 'no pull request from release/v1.1.0 to main; open it with --draft' in capsys.readouterr().out
    for output in ('not json', '{"number": 3}', 'null', '123', '[1]'):
        release.pr_output.write_text(output, encoding='utf-8')
        assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 2
        assert 'gh pr list printed no list of pull requests' in capsys.readouterr().err


@pytest.mark.parametrize('url', [
    'https://github.com/example/project.git', 'https://github.com/example/project',
    'git@github.com:example/project.git', 'ssh://git@github.com/example/project.git',
])
def test_the_ci_query_names_the_github_repository_of_the_remote(release, url):
    """Without a host and repository, gh chooses its own, such as a fork or the host that GH_HOST names."""
    git(release.repo, 'remote', 'set-url', 'origin', url)
    assert release_check.github_repository(release.repo, 'origin') == 'github.com/example/project'


def test_a_remote_that_names_no_github_repository_cannot_be_checked(release, capsys):
    """Without a GitHub repository, no CI run can be bound to the remote branch."""
    git(release.repo, 'remote', 'set-url', 'origin', str(release.origin))
    release.push_branch()
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 2
    assert 'the URL of origin names no repository on github.com' in capsys.readouterr().err


def test_the_ci_query_follows_a_rewrite_of_the_remote_url(release, capsys):
    """Git lists the refs of the rewritten endpoint, so CI must come from that repository, not the configured one."""
    (release.origin.parent / 'fork.git').symlink_to(release.origin)
    git(release.repo, 'config', 'url.ssh://git@github.com/example/fork.git.insteadOf', GITHUB_URL)
    release.push_branch()
    assert release.run('ci', capsys)[0] == 0
    calls = release.gh_calls.read_text(encoding='utf-8')
    assert '--repo github.com/example/fork ' in calls
    assert 'repos/example/fork/actions' in calls
    assert 'example/project' not in calls


def test_a_remote_with_several_urls_cannot_be_checked(release, capsys):
    """ls-remote reads the first URL, so CI from another URL of the same remote would be no evidence."""
    release.push_branch()
    git(release.repo, 'config', '--add', 'remote.origin.url', 'https://github.com/other/fork.git')
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 2
    assert 'origin has 2 URLs' in capsys.readouterr().err


def test_a_diagnostic_never_prints_the_remote_url(release, capsys):
    """A URL can hold a token, which must not reach a release log. ls-remote --get-url makes no network call."""
    url = 'https://user:synthetic-secret@example.invalid/project.git'
    git(release.repo, 'remote', 'set-url', 'origin', url)
    assert release_check.main([VERSION, 'ci', '--repo', str(release.repo)]) == 2
    captured = capsys.readouterr()
    assert 'synthetic-secret' not in captured.err + captured.out
    assert 'the URL of origin names no repository on github.com' in captured.err


@pytest.mark.parametrize('version', ['1.1.0', 'v1.1', 'v1.1.0-rc1'])
def test_a_malformed_version_cannot_be_checked(release, capsys, version):
    """Only vMAJOR.MINOR.PATCH names a release."""
    assert release_check.main([version, 'ci', '--repo', str(release.repo)]) == 2
    assert 'is not a version such as v1.2.3' in capsys.readouterr().err


def test_a_failing_or_missing_gh_stops_the_check(release, capsys, monkeypatch):
    """A gh failure is no CI result, so the check cannot run."""
    release.push_branch()
    arguments = [VERSION, 'ci', '--repo', str(release.repo)]
    monkeypatch.setenv('GH_STATUS', '4')
    assert release_check.main(arguments) == 2
    assert 'gh pr list failed' in capsys.readouterr().err
    monkeypatch.delenv('GH_STATUS')
    release.gh_output.write_text('not json', encoding='utf-8')
    assert release_check.main(arguments) == 2
    assert 'gh api printed no workflow runs' in capsys.readouterr().err
    for output in ('[]', '{"workflow_runs": [{"pull_requests": 3}]}'):
        release.gh_output.write_text(output, encoding='utf-8')
        assert release_check.main(arguments) == 2
        assert 'gh api printed no workflow runs' in capsys.readouterr().err
    release.ci('completed', 'failure')
    for output in ('not json', '{}', '{"jobs": [{"name": "macos"}]}'):
        release.jobs_output.write_text(output, encoding='utf-8')
        assert release_check.main(arguments) == 2
        assert 'gh api printed no jobs' in capsys.readouterr().err
    # Only Git and what the ssh stand-in runs are on PATH, so a real gh of the host can never run.
    only_git = release.repo.parent / 'only-git'
    only_git.mkdir()
    for name in ('git', 'git-upload-pack', 'bash', 'sed'):
        (only_git / name).symlink_to(shutil.which(name))
    monkeypatch.setenv('PATH', str(only_git))
    assert release_check.main(arguments) == 2
    assert 'cannot run gh' in capsys.readouterr().err


def test_the_tool_runs_as_a_program():
    """The script runs from its path and documents its stages."""
    done = subprocess.run([sys.executable, str(SCRIPT), '--help'], capture_output=True, text=True, check=False)
    assert done.returncode == 0
    assert 'prep' in done.stdout
    assert 'published' in done.stdout


CHANGELOG = '# Changelog\n\n## v1.1.0\n\n### Update steps\n\nNone beyond the sync.\n\n## v1.0.0\n\n### Changes\n'
STEPS_ELSEWHERE = '# Changelog\n\n## v1.1.0\n\n### Changes\n\n## v1.0.0\n\n### Update steps\n'


def _write_prep_files(worktree, *, pyproject='1.1.0', lock='1.1.0', design='v1.1.0',
                      todo='Update the switched-over projects to', upgrade='v1.1.0',
                      readme='such as `v1.1.0`', tools='--ref v1.1.0', changelog=CHANGELOG):
    """Write release-preparation metadata files into ``worktree`` and commit them."""
    (worktree / 'pyproject.toml').write_text(f'[project]\nversion = "{pyproject}"\n', encoding='utf-8')
    (worktree / 'uv.lock').write_text(
        f'version = 1\n\n[[package]]\nname = "agent-workflow-common"\nversion = "{lock}"\n', encoding='utf-8',
    )
    (worktree / 'DESIGN.md').write_text(f'# Design\n\n## 9. Decisions for {design}\n', encoding='utf-8')
    (worktree / 'tasks').mkdir(exist_ok=True)
    (worktree / 'tasks/TODO.md').write_text(
        f'# TODO\n\n1. {todo} `{upgrade}`.\n', encoding='utf-8',
    )
    (worktree / 'README.md').write_text(f'# README\n\n`<tag>` is the release, {readme}.\n', encoding='utf-8')
    (worktree / '.agents').mkdir(exist_ok=True)
    (worktree / '.agents/README.md').write_text(
        f'# Tools\n\n.agents/tools/sync.py PROJECT {tools}\n\n### The checklist\n\n1. **AGENTS.md** first.\n',
        encoding='utf-8')
    names = ['pyproject.toml', 'uv.lock', 'DESIGN.md', 'tasks/TODO.md', 'README.md', '.agents/README.md']
    if changelog is not None:
        (worktree / 'CHANGELOG.md').write_text(changelog, encoding='utf-8')
        names.append('CHANGELOG.md')
    git(worktree, 'add', *names)
    git(worktree, 'commit', '-q', '-m', 'prep files')


def test_prep_passes_offline_when_all_release_metadata_matches(release, capsys, monkeypatch):
    """The prep stage checks all committed release metadata locally without touching the remote or gh."""
    _write_prep_files(release.release)
    # Remove remote URL and gh from PATH to prove prep makes neither remote nor gh calls.
    git(release.repo, 'remote', 'remove', 'origin')
    only_git = release.repo.parent / 'prep-only-git'
    only_git.mkdir()
    (only_git / 'git').symlink_to(shutil.which('git'))
    monkeypatch.setenv('PATH', str(only_git))
    status, results = release.run('prep', capsys)
    assert status == 0
    assert results == dict.fromkeys(
        ('version', 'lock', 'design', 'todo', 'readme tags', 'tools tags', 'changelog', 'update steps', 'lineage'),
        'PASS',
    )


@pytest.mark.parametrize(('override', 'failing'), [
    ({'pyproject': '1.0.0'}, 'version'),
    ({'lock': '1.0.0'}, 'lock'),
    ({'design': 'v1.0.0'}, 'design'),
    ({'todo': 'Move the projects to'}, 'todo'),
    ({'upgrade': 'v1.0.0'}, 'todo'),
    ({'readme': 'such as `v1.0.0`'}, 'readme tags'),
    ({'tools': '--ref v1.0.0'}, 'tools tags'),
    ({'tools': 'no example tags here'}, 'tools tags'),
    ({'changelog': None}, 'changelog'),
    ({'changelog': '# Changelog\n\n## v1.0.0\n\n### Update steps\n'}, 'changelog'),
    ({'changelog': STEPS_ELSEWHERE}, 'changelog'),
    ({'changelog': CHANGELOG.replace('# Changelog\n', '# Changelog\n\n## Unreleased\n\n### Changes\n')}, 'changelog'),
    ({'changelog': CHANGELOG.replace('None beyond the sync.\n', '1. Add a section to TODO.\n')}, 'update steps'),
    ({'changelog': CHANGELOG.replace('None beyond the sync.\n', '1. Run `scripts/run-gates.sh` (install step 1).\n')},
     'update steps'),
], ids=['pyproject', 'uv-lock', 'design-heading', 'todo-reworded', 'todo-upgrade', 'readme-tag', 'tools-tag',
        'missing-tools-tag', 'no-changelog', 'no-changelog-section', 'no-update-steps', 'unreleased-left',
        'uncited-step', 'install-step-not-in-readme'])
def test_prep_fails_when_any_release_metadata_item_drifts(release, capsys, override, failing):
    """Each release-prep check fails independently when its file still carries an older tag or version."""
    _write_prep_files(release.release, **override)
    status, results = release.run('prep', capsys)
    assert status == 1
    assert results[failing] == 'FAIL'
    assert all(value == 'PASS' for key, value in results.items() if key != failing)


@pytest.mark.parametrize(('step', 'cited'), [
    ('Run `.agents/tools/sync.py . --ref v1.1.0` on a work branch (install steps 1 and 2).', True),
    ('Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit (install step 4).', True),
    ('Add the section that conformance rule `todo-sections` names.', True),
    ('Reduce the Gates line of AGENTS.md (checklist item 2).', True),
    ('Run `scripts/run-gates.sh`, then add the environment override to AGENTS.md before committing.', False),
    ('Run `scripts/run-gates.sh` (checklist item 99).', False),
    ('Run the sync (install steps 1 and 7).', False),
    ('Run the sync (install steps 1, 2 and 99).', False),
    ('Run the sync and the gates (install steps 1, 2, and 4).', True),
    ('Update AGENTS.md (checklist items 1 and 2).', True),
    ('Update AGENTS.md (checklist items 1, 2 and 9).', False),
    ('Add a section to TODO.', False),
    ('Follow the conformance rules.', False),
    ('Add an integration-test gate to `scripts/run-gates.sh`.', False),
    ('Add a section to TODO, as conformance rule `missing-rule` describes.', False),
    ('Reduce the Gates line (checklist item 2, then checklist item 99).', False),
], ids=['sync', 'gates', 'rule', 'checklist', 'standard-prefix', 'prefix-unknown-item', 'unknown-install-step',
        'listed-unknown-step', 'listed-steps', 'listed-items', 'listed-unknown-item',
        'uncited', 'vague', 'names-a-gate', 'unknown-rule', 'unknown-item'])
def test_an_update_step_cites_an_existing_requirement(step, cited):
    """Each step names an install step, a rule or a checklist item that .agents/README.md defines."""
    section = f'### Changes\n\n- A change.\n\n### Update steps\n\n1. {step}\n\n### Notes\n\n2. Not a step.\n'
    assert release_check.uncited_steps(section, {'todo-sections'}, {'1', '2'}, {'1', '2', '3', '4'}) == (
        [] if cited else [step])


def test_the_requirements_are_the_rules_items_and_steps_that_the_tools_readme_defines():
    """Only the rule bullets and the numbered checklist items and install steps count, each in its own section."""
    readme = ('# Tools\n\n### Install or update\n\n1. Sync.\n2. Check.\n\n### The conformance rules\n\n'
              '- `gate-script`: the script.\n- `todo-sections`: TODO.\n\nA note.\n\n### The checklist\n\n'
              '1. **AGENTS.md** first.\n2. **More.**\n3. **Last.**\n\n## Other\n\n4. Not an item.\n'
              '- `not-a-rule`: elsewhere.\n')
    assert release_check.requirements(readme) == ({'gate-script', 'todo-sections'}, {'1', '2', '3'}, {'1', '2'})


def test_the_tools_readme_documents_each_conformance_rule():
    """Each rule of conformance.py is listed in .agents/README.md, so a step can cite it, and no other is."""
    tools = Path(release_check.__file__).resolve().parents[1] / '.agents'
    spec = importlib.util.spec_from_file_location('conformance_rules', tools / 'tools/conformance.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rules, items, steps = release_check.requirements((tools / 'README.md').read_text(encoding='utf-8'))
    assert rules == set(module.RULES)
    assert items == {str(number) for number in range(1, len(items) + 1)}
    assert steps == {'1', '2', '3', '4'}


@pytest.mark.parametrize('recorded', [True, False], ids=['in-lineage', 'missing'])
def test_prep_requires_a_lineage_entry_for_each_test_that_the_release_removed(release, capsys, recorded):
    """A test of the previous release that the new one removed needs an entry, so a project's audit can map it."""
    (release.release / 'tests').mkdir()
    (release.release / 'tests/test_tool.py').write_text(
        'def test_kept():\n    pass\n\n\ndef test_gone():\n    pass\n\nPROBE = """\ndef test_probe():\n"""\n',
        encoding='utf-8')
    git(release.release, 'add', 'tests')
    git(release.release, 'commit', '-q', '-m', 'tests')
    git(release.release, 'tag', '-a', '-m', 'v1.0.0', 'v1.0.0')
    (release.release / 'tests/test_tool.py').write_text('def test_kept():\n    pass\n', encoding='utf-8')
    entries = {'tests/test_tool.py::test_gone': {'since': 'v1.1.0', 'now': [], 'note': 'Retired.'}} if recorded else {}
    (release.release / 'tests/lineage.json').write_text(json.dumps({'tests': entries}), encoding='utf-8')
    git(release.release, 'add', 'tests')
    git(release.release, 'commit', '-q', '-m', 'remove a test')
    _write_prep_files(release.release)
    status, results = release.run('prep', capsys)
    assert results['lineage'] == ('PASS' if recorded else 'FAIL')
    assert status == (0 if recorded else 1)


@pytest.mark.parametrize('entry', [None, 'test_runs', 'tests/test_b.py::test_runs'], ids=['none', 'bare', 'other-file'])
def test_prep_names_a_removed_test_by_its_file_so_a_namesake_does_not_cover_it(release, capsys, entry):
    """Another tool's test of the same name, or an entry for another file, does not account for a removed test."""
    (release.release / 'tests').mkdir()
    for name in ('test_a.py', 'test_b.py'):
        (release.release / 'tests' / name).write_text('def test_runs():\n    pass\n', encoding='utf-8')
    git(release.release, 'add', 'tests')
    git(release.release, 'commit', '-q', '-m', 'tests')
    git(release.release, 'tag', '-a', '-m', 'v1.0.0', 'v1.0.0')
    (release.release / 'tests/test_a.py').write_text('def test_other():\n    pass\n', encoding='utf-8')
    entries = {} if entry is None else {entry: {'since': 'v1.1.0', 'now': [], 'note': 'Retired.'}}
    (release.release / 'tests/lineage.json').write_text(json.dumps({'tests': entries}), encoding='utf-8')
    git(release.release, 'add', 'tests')
    git(release.release, 'commit', '-q', '-m', 'remove a test')
    _write_prep_files(release.release)
    status, results = release.run('prep', capsys)
    assert (status, results['lineage']) == (1, 'FAIL')


def test_the_previous_release_is_the_newest_tag_below_the_version(release):
    """Only release tags count, ordered as numbers, and none at or above the version."""
    for tag in ('v0.9.0', 'v0.10.0', 'v1.1.0', 'v2.0.0', 'latest'):
        git(release.repo, 'tag', tag)
    assert release_check.previous_release(release.repo, VERSION) == 'v0.10.0'

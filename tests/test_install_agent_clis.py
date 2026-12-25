"""Exercise the installer of the agent CLIs with owned stubs, never a real installer or the network."""

import shlex
from pathlib import Path

import pytest

# Shell scripts are not importable, so the script under test is named by path instead of `testee`.
SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/install-agent-clis.sh'
URLS = {
    'claude': 'https://claude.ai/install.sh',
    'codex': 'https://chatgpt.com/codex/install.sh',
    'agy': 'https://antigravity.google/cli/install.sh',
}
# The ways in which an attempt fails: a broken download, an installer that fails at once or after it installed a
# working command, and an installer that exits 0 but leaves no command or a broken one.
FAULT_KINDS = ['download', 'installer', 'late', 'absent', 'broken']
# Each installer logs its run and all of its standard input, which must be empty. It then installs a command
# that prints its argument and its own standard input, unless its case in `$FAULTS/<name>` says otherwise.
INSTALLER = """
echo "install {name} codex_non_interactive=${{CODEX_NON_INTERACTIVE:-}} stdin=$(cat)" >> "$CALLS"
mkdir -p "$HOME/.local/bin"
command="$HOME/.local/bin/{name}"
if [ "$fault" = installer ]; then exit 5; fi
if [ "$fault" = broken ]; then printf '#!/bin/sh\\nexit 6\\n' > "$command"
elif [ "$fault" != absent ]; then printf '#!/bin/sh\\necho "{name} $1$(cat)"\\n' > "$command"; fi
if [ -e "$command" ]; then chmod +x "$command"; fi
if [ "$fault" = late ]; then exit 7; fi
"""


@pytest.fixture
def install(run_shell_script):
    """Provide a run of the script with stubs, which returns the completed process and the recorded calls.

    The stubbed ``curl`` serves an installer for each known URL. ``faults`` maps a CLI to the kind of its fault and
    the number of attempts that the fault lasts. The kind ``download`` writes half an installer and fails.
    """
    runner = run_shell_script
    calls, installers, stubs = (runner.cwd / name for name in ('calls', 'installers', 'bin'))
    for directory in (installers, stubs):
        directory.mkdir()
    for name in URLS:
        (installers / name).write_text(INSTALLER.format(name=name), encoding='utf-8')
    cases = '\n'.join(f'  {url}) name={name};;' for name, url in URLS.items())
    curl = f"""
echo "curl $*" >> "$CALLS"
for url; do :; done
case "$url" in
{cases}
  *) exit 90;;
esac
while [ "$1" != -o ]; do shift; done
target=$2
count=$(($(cat "$STATE/$name" 2>/dev/null || echo 0) + 1))
echo "$count" > "$STATE/$name"
fault=none
for entry in $FAULTS; do
  IFS=: read -r cli kind attempts <<< "$entry"
  if [ "$cli" = "$name" ] && [ "$count" -le "$attempts" ]; then fault=$kind; fi
done
if [ "$fault" = download ]; then echo 'echo "ran a partial installer" >> "$CALLS"' > "$target"; exit 22; fi
{{ echo "fault=$fault"; cat {shlex.quote(str(installers))}/"$name"; }} > "$target"
"""
    for name, body in {'curl': curl, 'sleep': 'echo "sleep $*" >> "$CALLS"\n'}.items():
        stub = stubs / name
        stub.write_text(f'#!/bin/bash\nset -eu\n{body}', encoding='utf-8')
        stub.chmod(0o755)
    state = runner.cwd / 'state'
    state.mkdir()
    # The shared runner closes standard input. This caller has input of its own, as a creation hook can.
    caller = runner.cwd / 'caller.sh'
    caller.write_text('exec bash "$@" <<< "input of the caller"\n', encoding='utf-8')

    def run(*args, faults=None):
        entries = ' '.join(f'{name}:{kind}:{attempts}' for name, (kind, attempts) in (faults or {}).items())
        result = runner(caller, SCRIPT, *args, path_dirs=(stubs,), env={
            'CALLS': str(calls), 'STATE': str(state), 'FAULTS': entries,
        })
        return result, calls.read_text(encoding='utf-8').splitlines() if calls.exists() else []

    return run


def installs(calls):
    """Return the CLI of each installer that ran, in order."""
    return [call.split()[1] for call in calls if call.startswith('install ')]


def test_all_three_clis_are_installed_without_a_prompt(install, run_shell_script):
    """Each official installer runs once, without the input of the caller, and Codex is told not to prompt."""
    result, calls = install()

    assert result.returncode == 0, result.stderr
    assert result.stderr == ''
    assert result.stdout.splitlines() == ['claude --version', 'codex --version', 'agy --version']
    assert installs(calls) == ['claude', 'codex', 'agy']
    assert [call.split()[-1] for call in calls if call.startswith('curl ')] == list(URLS.values())
    assert [call for call in calls if call.startswith('install ')] == [
        f'install {name} codex_non_interactive=1 stdin=' for name in URLS
    ]
    assert not [call for call in calls if call.startswith('sleep ')]
    assert list(run_shell_script.temp.iterdir()) == []


@pytest.mark.parametrize('name', list(URLS))
@pytest.mark.parametrize('kind', FAULT_KINDS)
def test_a_cli_that_keeps_failing_is_named_and_never_stops_the_others(install, run_shell_script, name, kind):
    """After three attempts, the script goes on, installs the other two and exits 1 with the name of the failure."""
    result, calls = install(faults={name: (kind, 3)})

    assert result.returncode == 1
    assert result.stderr.splitlines()[-1] == f'install-agent-clis: not installed: {name}'
    others = [other for other in URLS if other != name]
    assert result.stdout.splitlines() == [f'{other} --version' for other in others]
    assert [other for other in installs(calls) if other != name] == others
    assert len([call for call in calls if call.endswith(URLS[name])]) == 3
    assert calls.count('sleep 5') == 2
    assert list(run_shell_script.temp.iterdir()) == []


def test_every_failure_is_named(install):
    """The last line names each CLI that is missing, not only the first or the last."""
    result, _ = install(faults={'claude': ('download', 3), 'agy': ('installer', 3)})

    assert result.returncode == 1
    assert result.stderr.splitlines()[-1] == 'install-agent-clis: not installed: claude agy'


@pytest.mark.parametrize('kind', FAULT_KINDS)
def test_a_transient_failure_is_retried_and_forgotten(install, kind):
    """A CLI that installs at the third attempt counts as installed, and each failed attempt is reported."""
    result, _ = install(faults={'codex': (kind, 2)})

    assert result.returncode == 0, result.stderr
    assert [line for line in result.stderr.splitlines() if line.startswith('install-agent-clis: ')] == [
        'install-agent-clis: attempt 1 of 3 to install codex failed',
        'install-agent-clis: attempt 2 of 3 to install codex failed',
    ]


def test_a_partial_download_never_runs(install):
    """An installer whose download failed is not executed, even if a part of it arrived."""
    _, calls = install(faults={'claude': ('download', 1)})

    assert 'ran a partial installer' not in calls
    assert installs(calls) == ['claude', 'codex', 'agy']


def test_an_argument_is_rejected_before_any_download(install):
    """An option such as --help fails with a message instead of installing anything."""
    result, calls = install('--help')

    assert result.returncode == 2
    assert result.stderr == "install-agent-clis: expected no arguments, got '--help'\n"
    assert calls == []

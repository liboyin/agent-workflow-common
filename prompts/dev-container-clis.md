# Move a dev container to the shared CLI installer

This file holds a prompt for an agent that works in one project. It configures `gh` login persistence on a volume as the default for dev containers. At the user's request, it also moves the dev container to `scripts/install-agent-clis.sh` and volumes for Claude Code, Codex, and Antigravity CLI. [D54](../DESIGN.md#d54), [D55](../DESIGN.md#d55), and [D56](../DESIGN.md#d56) hold the reasons.

**Order.** Start with media-transcriber, and finish its [checks after the rebuild](#checks-after-the-rebuild) before the next project. Then take youtube-collector, youtube-whisperer and handbrake-daemon. After them, take podcast-transcript, pathlib-extensions, meme-ai and menu-ai. Leave coding-interview-prep, llm-policy-library and ocr-pdf-web until their next use.

**Before you start.** The project needs a release that holds the script. A project that does not install the shared workflow [adopts it](../README.md#adopt-the-workflow) first.

## The prompt

Copy the text below into a session in the project.

```text
Configure this project's dev container to keep the GitHub CLI (gh) login on a named volume by default
(installing gh in the container image if it is not installed yet). Only if I also explicitly request
agent CLIs in this prompt, move Claude Code, Codex, and Antigravity CLI to
scripts/install-agent-clis.sh with named volumes for their state.

Read AGENTS.md, the files in .devcontainer/, the Dockerfile and Compose files that they use, the tests
that read them, and .agents/dev-containers.md. That file is the contract. Follow
the project's own workflow for the boundary, the gates, the review, and the records.

Stop and ask me if I requested agent CLIs and scripts/install-agent-clis.sh is missing, or if a step
below conflicts with a decision in DESIGN.md. A completion record can say that the gh login stays off
the volume. That is no conflict, because I have decided since then to keep it there.

Limits:
- Never read a .env file, and never print the value of an environment variable of a container.
- Never delete, rename or recreate a volume. An existing dev_persist volume holds sessions and logins,
  so keep its name, its mount point, and the values of GH_CONFIG_DIR, CLAUDE_CONFIG_DIR, and CODEX_HOME.
- Leave local edits that I have not committed alone. Some are marked "LOCAL ONLY".
- Do not change how the container gets SSH keys. If it mounts ~/.ssh, tell me at the end.
- Do not rebuild the container. I do that.

Default path (always apply for gh):
1. Storage. Use the project's existing form of configuration.
   - Compose: in the dev container's Compose file, mount dev_persist at ~/persist (writing the home
     directory of the remote user in full), declare dev_persist, and set GH_CONFIG_DIR to ~/persist/gh.
     If a layer replaces the mounts with !override, add dev_persist to that list. If the project has a
     second configuration, such as real-data/, check that it gets it too.
   - No Compose: add a mount of type=volume to devcontainer.json with source <project>_dev_persist,
     and set GH_CONFIG_DIR in containerEnv.
   - Ensure gh is installed in the container image, such as through docker-build-common.
2. Ownership of ~/persist.
   - If the project's Dockerfile already has the remote user, create ~/persist there as that user, with
     "install -d", in the stage that the dev container builds.
   - Otherwise, set onCreateCommand to a non-recursive "sudo chown" of ~/persist. It must be
     onCreateCommand, because the editor can connect before postCreateCommand ends.
3. Creation hook.
   - Create the directory of GH_CONFIG_DIR with mode 700.
4. Tests and documents. Update the tests, comments, and documents that pin the hook, mounts, volumes,
   or gh login setup. The README names this command for the gh login:
   gh auth login --git-protocol ssh --skip-ssh-key
   Git stays on SSH, and gh needs the login because GitHub's API takes no SSH key.

Opt-in path (apply ONLY if I explicitly ask to install the three agent CLIs):
5. Agent CLI storage and mount points.
   - Add the dev_gemini volume mounted at ~/.gemini (or <project>_dev_gemini without Compose), and set
     CLAUDE_CONFIG_DIR and CODEX_HOME to ~/persist/claude and ~/persist/codex.
   - Create ~/.gemini in the Dockerfile as the remote user with "install -d" (or include it in the
     non-recursive "sudo chown" in onCreateCommand).
6. Agent CLI creation hook and cleanup.
   - Create the directories of CLAUDE_CONFIG_DIR and CODEX_HOME with mode 700.
   - Call scripts/install-agent-clis.sh as the last step of the hook, so its failure hides no other step.
   - Remove every other installation of the three CLIs: the curl commands, the export of PATH after
     them, and the dev container Feature claude-code with its entry in devcontainer-lock.json.
   - Remove the link from ~/.gemini, its condition, and GEMINI_PERSIST_DIR.
   - Remove the mount of ~/.claude/plugins/installed_plugins.json, and each chown of ~/.claude or
     ~/.claude/plugins that existed only for it.
7. Agent CLI tests and documents. Update the tests and documents for the hook, mounts, and volumes,
   deleting a test only if the behavior it protects is gone. The hook's test replaces the shared script
   with a stub, because agent-workflow-common tests the script itself.

At the end, tell me what changed, what you could not check inside the container, and these host steps:
- State that any rebuild would destroy (always check, for both the gh-only and opt-in paths). Look for
  ~/.claude, ~/.claude.json, ~/.codex, and ~/.gemini that lie in the container and not on a volume, and
  for files in an old ~/persist/gemini directory. List each one with its size and whether it holds
  sessions, but never print its content. If you do not run in the container, say that I must check
  this. Then give me the host "docker cp" commands to copy each such path to a new mode-700 directory
  on the host outside every repository, and a check that each copy holds the files.
- After the rebuild, before I start a CLI:
  - If the opt-in agent CLI path was applied, give me "docker cp -a" commands to copy each backup into
    its new volume path (CLAUDE_CONFIG_DIR, also for .claude.json, CODEX_HOME, or ~/.gemini), only into
    a place that holds no sessions yet, and check that the remote user owns the files. Tell me to delete
    the host backups only after the final rebuild check confirms those sessions are recovered on the
    volumes.
  - If only the gh path was applied and off-volume state exists, tell me not to restore those backups
    into a non-volume container path before the second rebuild, and not to delete them after the gh
    rebuild checks pass. Tell me to retain the verified host backups until I recover them on persistent
    volumes or deliberately choose to discard them.
- If gh keeps its login in ~/.config/gh in the container, tell me, but do not list it for a copy. A
  copied login can stop working, so I sign in again after the rebuild.
- How to rebuild the container, and the checks after the rebuild for the paths that were applied.
```

## Before the first rebuild

A rebuild deletes the old container, and everything in it that is on no volume. Do not rebuild until you have done this on the host, for either path:

1. Close every running session of the three CLIs in the container.
2. Copy each off-volume path that the agent listed out of the old container with `docker cp`, which also reads a stopped container. Keep the copies private in a mode-700 directory on the host because they hold logins, and check that each copy holds the session files.
3. If `gh` keeps its login in `~/.config/gh` in the old container, run `gh auth logout` there, because you do not need its token after the rebuild. Check that the output says `Revoked GitHub CLI OAuth token`. Without that line, the token can stay valid, and you revoke it in your GitHub settings:
   - A token from the browser login, which an older `gh` does not revoke: revoke the GitHub CLI application. This ends every such login, on all your devices.
   - A personal access token, which no `gh` revokes: delete that token. Revoking the application does not affect it.

After the rebuild, handle any host backups according to the path you applied:

- **Opt-in agent CLI path:** copy any saved state into the volumes after the first rebuild as the agent described, then run the checks below. Delete the host copies only after the final rebuild check confirms that the CLIs still list those recovered sessions.
- **`gh`-only path:** do not restore saved off-volume state into a non-volume container path before the second rebuild. Do not delete the host copies after the `gh` rebuild checks pass, because those checks do not verify agent CLI recovery. Retain the verified host backups until you recover them (for example, on persistent volumes) or deliberately choose to discard them.

If no container of the project exists any more, the state that lay only in it is already gone. An old `dev_persist` volume can still exist, and its `gemini` directory can hold files to copy.

## Checks after the rebuild

The user does these on the host, because a dev container has no Docker daemon:

1. Rebuild the container. The creation hook ends without an error.
2. Run `gh auth login --git-protocol ssh --skip-ssh-key`, unless `gh auth status` already reports a login from `hosts.yml` in the directory of `GH_CONFIG_DIR`. If it names `GH_TOKEN` or `GITHUB_TOKEN` instead, the login comes from the environment and shows nothing about the volume. Clear these variables with `unset GH_TOKEN GITHUB_TOKEN` in the terminal before you sign in and before each check, because `gh` stores no login while one is set.
3. If you applied the opt-in agent CLI path, check that `claude --version`, `codex --version`, and `agy --version` run in a new terminal. Also verify that earlier sessions from an old `dev_persist` volume or host copies are listed, sign in to each CLI that asks, and start one short conversation in each.
4. Rebuild again. `gh auth status` still reports the login from the same `hosts.yml`. If you applied the opt-in agent CLI path, all three CLIs are still signed in and each lists its conversation.

## After the last project

meme-ai, menu-ai, llm-policy-library and coding-interview-prep mount `~/.claude/plugins/installed_plugins.json` from the host. If that path is an empty directory on the host, Docker probably created it because the file was missing. Remove it with `sudo rmdir` after the last of the four drops the mount, because the next container that mounts it can create it again.

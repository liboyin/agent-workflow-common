# Move a dev container to the shared CLI installer

This file holds a prompt for an agent that works in one project. It configures `gh` login persistence on a volume as the default for dev containers. At the user's request, it also moves the dev container to `scripts/install-agent-clis.sh` and volumes for Claude Code, Codex, and Antigravity CLI. [D54](../DESIGN.md#d54), [D55](../DESIGN.md#d55), and [D56](../DESIGN.md#d56) hold the reasons.

**Order.** Start with media-transcriber, and finish its [checks after the rebuild](#checks-after-the-rebuild) before the next project. Then take youtube-collector, youtube-whisperer and handbrake-daemon. After them, take podcast-transcript, pathlib-extensions, meme-ai and menu-ai. Leave coding-interview-prep, llm-policy-library and ocr-pdf-web until their next use.

**Before you start.** The project needs a release that holds the script. A project that does not install the shared workflow [adopts it](../README.md#adopt-the-workflow) first.

## The prompt

Copy the text below into a session in the project.

```text
Configure this project's dev container to keep the GitHub CLI (gh) login on a named volume by default
(installing gh in the container image if it is not installed yet), and at my request move the three
agent CLIs (Claude Code, Codex, and Antigravity CLI) to scripts/install-agent-clis.sh with named
volumes for their state.

Read AGENTS.md, the files in .devcontainer/, the Dockerfile and Compose files that they use, the tests
that read them, and .agents/dev-containers.md. That file is the contract. Follow
the project's own workflow for the boundary, the gates, the review, and the records.

Stop and ask me if scripts/install-agent-clis.sh is missing, or if a step below conflicts with a
decision in DESIGN.md. A completion record can say that the gh login stays off the volume. That is no
conflict, because I have decided since then to keep it there.

Limits:
- Never read a .env file, and never print the value of an environment variable of a container.
- Never delete, rename or recreate a volume. An existing dev_persist volume holds sessions and logins,
  so keep its name, its mount point, and the values of CLAUDE_CONFIG_DIR, CODEX_HOME and GH_CONFIG_DIR.
- Leave local edits that I have not committed alone. Some are marked "LOCAL ONLY".
- Do not change how the container gets SSH keys. If it mounts ~/.ssh, tell me at the end.
- Do not rebuild the container. I do that.

1. Storage. Use the project's existing form of configuration.
   - Compose: in the dev container's Compose file, mount dev_persist at ~/persist, and a new volume
     dev_gemini at ~/.gemini. Write the home directory of the remote user in full. Set
     CLAUDE_CONFIG_DIR and CODEX_HOME to ~/persist/claude and ~/persist/codex in the same way.
     Declare both volumes. If a layer replaces the mounts with !override, add the volumes to that list.
     If the project has a second configuration, such as real-data/, check that it gets them too.
   - No Compose: add two mounts of type=volume to devcontainer.json, with the sources
     <project>_dev_persist and <project>_dev_gemini, and set the two variables in containerEnv.
   - Set GH_CONFIG_DIR to ~/persist/gh beside CLAUDE_CONFIG_DIR and CODEX_HOME (by default for dev
     containers; ensure gh is installed in the container image, such as through docker-build-common).
2. Ownership of the mount points, ~/persist and ~/.gemini.
   - If the project's Dockerfile already has the remote user, create both there as that user, with
     "install -d", in the stage that the dev container builds.
   - Otherwise, set onCreateCommand to a non-recursive "sudo chown" of the two directories. It must be
     onCreateCommand, because the editor can connect before postCreateCommand ends.
3. Creation hook.
   - Create the directories of GH_CONFIG_DIR, CLAUDE_CONFIG_DIR, and CODEX_HOME with mode 700.
   - Then call scripts/install-agent-clis.sh, as the last step, so that its failure hides no other step.
   - Remove every other installation of the three CLIs: the curl commands, the export of PATH after
     them, and the dev container Feature claude-code with its entry in devcontainer-lock.json.
   - Remove the link from ~/.gemini, its condition, and GEMINI_PERSIST_DIR.
4. Remove the mount of ~/.claude/plugins/installed_plugins.json, and each chown of ~/.claude or
   ~/.claude/plugins that existed only for it.
5. Tests and documents. Update the tests that pin the hook, the mounts or the volumes, and delete a test
   only if the behavior that it protects is gone. The hook's test replaces the shared script with a stub,
   because agent-workflow-common tests the script itself. Update the comments and documents that describe
   the installation or the storage. The README names this command for the gh
   login: gh auth login --git-protocol ssh --skip-ssh-key
   Git stays on SSH, and gh needs the login because GitHub's API takes no SSH key.

At the end, tell me what changed, what you could not check inside the container, and these host steps:
- State that a rebuild would destroy. Look for ~/.claude, ~/.claude.json, ~/.codex and ~/.gemini that lie
  in the container and not on a volume, and for files in an old ~/persist/gemini directory. List each
  one with its size and whether it holds sessions, but never print its content. If you do not run in the
  container, say that I must check this. Then give me the commands of the next two items.
- Before the rebuild: "docker cp" of each such path to a new directory on the host with mode 700,
  outside every repository, and a check that the copy holds the files.
- After the rebuild, before I start a CLI: "docker cp -a" of each copy into its new place, which is
  the directory of CLAUDE_CONFIG_DIR (also for .claude.json), the directory of CODEX_HOME, or ~/.gemini.
  Copy only into a place that holds no sessions yet, and check that the remote user owns the files.
- If gh keeps its login in ~/.config/gh in the container, tell me, but do not list it for a copy. A
  copied login can stop working, so I sign in again after the rebuild.
- How to rebuild the container, and the checks after the rebuild.
```

## Before the first rebuild

A rebuild deletes the old container, and everything in it that is on no volume. Do not rebuild until you have done this on the host:

1. Close every session of the three CLIs in the container.
2. Copy each path that the agent listed out of the old container. `docker cp` also reads a stopped container. The copies hold logins, so keep them private.
3. Check that each copy holds the session files.
4. If `gh` keeps its login in `~/.config/gh` in the old container, run `gh auth logout` there, because you do not need its token after the rebuild. Check that the output says `Revoked GitHub CLI OAuth token`. Without that line, the token can stay valid, and you revoke it in your GitHub settings:
   - A token from the browser login, which an older `gh` does not revoke: revoke the GitHub CLI application. This ends every such login, on all your devices.
   - A personal access token, which no `gh` revokes: delete that token. Revoking the application does not affect it.

After the rebuild, copy them into the volumes as the agent described, and do the checks below. Delete the copies only after the last check passes. If no container of the project exists any more, the state that lay only in it is already gone. An old `dev_persist` volume can still exist, and its `gemini` directory can hold files to copy.

## Checks after the rebuild

The user does these on the host, because a dev container has no Docker daemon:

1. Rebuild the container. The creation hook ends without an error, and `claude --version`, `codex --version` and `agy --version` run in a new terminal.
2. Earlier sessions from an old `dev_persist` volume, or from the copies of the old container, are still listed.
3. Sign in to each CLI that asks for it, and start one short conversation in each.
4. Run `gh auth login --git-protocol ssh --skip-ssh-key`, unless `gh auth status` already reports a login from `hosts.yml` in the directory of `GH_CONFIG_DIR`. If it names `GH_TOKEN` or `GITHUB_TOKEN` instead, the login comes from the environment and shows nothing about the volume. Clear these variables with `unset GH_TOKEN GITHUB_TOKEN` in the terminal before you sign in and before each check, because `gh` stores no login while one is set.
5. Rebuild again. All three CLIs are still signed in, and each lists its conversation. `gh auth status` still reports the login from the same `hosts.yml`.

## After the last project

meme-ai, menu-ai, llm-policy-library and coding-interview-prep mount `~/.claude/plugins/installed_plugins.json` from the host. If that path is an empty directory on the host, Docker probably created it because the file was missing. Remove it with `sudo rmdir` after the last of the four drops the mount, because the next container that mounts it can create it again.

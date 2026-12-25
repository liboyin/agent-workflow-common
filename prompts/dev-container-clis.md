# Move a dev container to the shared CLI installer

This file holds a prompt for an agent that works in one project. It moves the project's dev container to `scripts/install-agent-clis.sh`, and to volumes that keep the state of Claude Code, Codex and Antigravity CLI across rebuilds. [D54](../DESIGN.md#d54) holds the reasons.

**Order.** Start with media-transcriber, and finish its [checks after the rebuild](#checks-after-the-rebuild) before the next project. Then take youtube-collector, youtube-whisperer and handbrake-daemon. After them, take podcast-transcript, pathlib-extensions, meme-ai and menu-ai. Leave coding-interview-prep, llm-policy-library and ocr-pdf-web until their next use.

**Before you start.** The project needs a release that holds the script. A project that does not install the shared workflow [adopts it](../README.md#adopt-the-workflow) first.

## The prompt

Copy the text below into a session in the project.

```text
Move this project's dev container to the shared installer of the agent CLIs, and keep the state of
Claude Code, Codex and Antigravity CLI on named volumes.

Read AGENTS.md, the files in .devcontainer/, the Dockerfile and Compose files that they use, the tests
that read them, and "install-agent-clis.sh" in .agents/README.md. That section is the contract. Follow
the project's own workflow for the boundary, the gates, the review and the records.

Stop and ask me if scripts/install-agent-clis.sh is missing, or if a step below conflicts with a
decision in DESIGN.md.

Limits:
- Never read a .env file, and never print the value of an environment variable of a container.
- Never delete, rename or recreate a volume. An existing dev_persist volume holds sessions and logins,
  so keep its name, its mount point, and the values of CLAUDE_CONFIG_DIR and CODEX_HOME.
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
2. Ownership of the mount points, ~/persist and ~/.gemini.
   - If the project's Dockerfile already has the remote user, create both there as that user, with
     "install -d", in the stage that the dev container builds.
   - Otherwise, set onCreateCommand to a non-recursive "sudo chown" of the two directories. It must be
     onCreateCommand, because the editor can connect before postCreateCommand ends.
3. Creation hook.
   - Create the directories of CLAUDE_CONFIG_DIR and CODEX_HOME with mode 700.
   - Then call scripts/install-agent-clis.sh, as the last step, so that its failure hides no other step.
   - Remove every other installation of the three CLIs: the curl commands, the export of PATH after
     them, and the dev container Feature claude-code with its entry in devcontainer-lock.json.
   - Remove the link from ~/.gemini, its condition, and GEMINI_PERSIST_DIR.
4. Remove the mount of ~/.claude/plugins/installed_plugins.json, and each chown of ~/.claude or
   ~/.claude/plugins that existed only for it.
5. Tests and documents. Update the tests that pin the hook, the mounts or the volumes, and delete a test
   only if the behavior that it protects is gone. The hook's test replaces the shared script with a stub,
   because agent-workflow-common tests the script itself. Update the comments and documents that describe
   the installation or the storage.

At the end, tell me what changed, what you could not check inside the container, and these host steps:
- If an old ~/persist/gemini directory holds files, how to copy them into the new volume before the
  first sign-in. Do not delete the old directory.
- How to rebuild the container, and the checks after the rebuild.
```

## Checks after the rebuild

The user does these on the host, because a dev container has no Docker daemon:

1. Rebuild the container. The creation hook ends without an error, and `claude --version`, `codex --version` and `agy --version` run in a new terminal.
2. Earlier Claude Code and Codex sessions of a project with an old `dev_persist` volume are still listed, and both CLIs are still signed in.
3. Sign in to each CLI that asks for it, and start one short conversation in each.
4. Rebuild again. All three CLIs are still signed in, and each lists its conversation.

## After the last project

meme-ai, menu-ai, llm-policy-library and coding-interview-prep mount `~/.claude/plugins/installed_plugins.json` from the host. If that path is an empty directory on the host, Docker probably created it because the file was missing. Remove it with `sudo rmdir` after the last of the four drops the mount, because the next container that mounts it can create it again.

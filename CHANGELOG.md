# Changelog

This file lists the changes of each release and the update steps that a project follows to install it. [DESIGN.md](DESIGN.md#d40) records why it exists. It is not published, but `sync.py` reads it from the release that it installs.

- Each release has one section, `## vMAJOR.MINOR.PATCH`, newest first.
- A change that lands between releases adds its lines to an `## Unreleased` section at the top. [AGENTS.md](AGENTS.md#this-repository) says which changes need them. The release renames that section to its version.
- `### Changes` lists what changed.
- `### Update steps` lists every change that a project makes to its own files to complete the update. This includes a local file that a new rule needs, and each reference to a moved file.
- If a release needs nothing beyond the sync, its update steps say so.
- If a project skips releases, it syncs once, to the destination tag, and conforms to it as the destination's `.agents/conformance.md` describes. Its conformance rules and checklist hold what the skipped releases require of a project's own files. A release before `v5.4.0` has no such section. An update to one takes the steps that change the project's own files, of every release after its installed one, in release order.
- After an install, `sync.py` prints every section after the previously installed version, up to the new one. An install of an untagged commit also prints `## Unreleased`.

The sections before `v5.2.0` restate the messages of their tags.

## Unreleased

### Changes

- `.agents/languages/typescript.md` makes a random test order part of the setup, with `sequence: { shuffle: true }` for Vitest and `randomize: true` for Jest. It also says how to reproduce an order from its seed ([T92](tasks/closed/T92.md)).
- If the Codex CLI or the reviewer's turn fails, `dispatch.py` names the cause on standard error and says that the review gave no verdict. It no longer prints the reviewer's last interim remark where the report belongs. A failed turn is a failure even if the CLI exits with 0 ([T94](tasks/closed/T94.md)).
- The reviewer considers in each assessment of the complete candidate whether another design would suit the change better, and its report gains a Design section. The main agent decides on each proposal ([D58](DESIGN.md#d58), [T95](tasks/closed/T95.md)).
- `WORKFLOW.md` lets the main agent make one design switch alone during a review, if the switch keeps the accepted outcome, the scope, the public interfaces, the accepted risk, and every decision of the user. A fresh reviewer then assesses the complete candidate.
- If a significantly better architecture needs only a minor change to the current design, or a relaxed requirement, the main agent raises the choice to the user and explains the trade-off.
- If two assessments in a row each bring a new Blocking finding in the same part of a change, the main agent reconsiders the design before the next fix.
- `STYLE.md` defines "design proposal" and "design switch".
- `mutate.py` counts a `SyntaxError` as broken code only if the compiler raised it for a file of the scratch copy. One that running code raises about its data, such as Pillow's for a damaged image or an XML parser's for damaged XML, is now a behavioral failure and can read `KILLED` ([T96](tasks/closed/T96.md)).
- `mutate.py` never reports `KILLED` for a mutant that breaks the syntax of a Python file. Before, such a mutant could read `KILLED` if the code under test wrapped the `SyntaxError` in another exception, or if only a child process met it. The same holds for a mutant that adds a warning of the compiler, such as one about an invalid escape sequence, because a warning filter can turn it into a `SyntaxError` ([T96](tasks/closed/T96.md)).
- `mutate.py` refuses an empty `MUTANTS` list with exit status 2 and writes no evidence. Before, it reported `Not killed: 0` and exited with 0 ([T86](tasks/closed/T86.md)).
- `mutate.py` reports a timeout or unverified provenance ahead of a syntax or compiler-warning rejection in its `advice:` line ([T99](tasks/closed/T99.md)).
- `WORKFLOW.md` removes the Honest verification section ([D59](DESIGN.md#d59), [T99](tasks/closed/T99.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. If the project lists `typescript`, set the random test order in the configuration of Vitest or Jest, as the Setup section of the [guide](.agents/languages/typescript.md#setup) shows. Run the tests with several seeds, and fix each test that depends on the order (checklist item 5).
3. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

## v5.10.1

### Changes

- WORKFLOW.md: the main harness is the harness of the current conversation. Earlier releases said that the user chooses it. Item 2 of the checklist in `.agents/conformance.md` no longer asks AGENTS.md to name one ([D57](DESIGN.md#d57), [T91](tasks/closed/T91.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. In AGENTS.md, remove the statement that the user chose a main harness. Say how the reviewer starts under Codex and under any other harness, as the [template](templates/AGENTS.md.template) shows. If AGENTS.md does not record that the user accepts the dispatch without a sandbox, ask the user first (checklist item 2).
3. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

## v5.10.0

### Changes

- `.agents/dev-containers.md` makes `gh` and `GH_CONFIG_DIR` login persistence the default for dev containers and names mode 700 for CLI state directories. Installing the three agent CLIs via `scripts/install-agent-clis.sh` is opt-in at the user's request ([D55](DESIGN.md#d55), [D56](DESIGN.md#d56), [T85](tasks/closed/T85.md), [T89](tasks/closed/T89.md)).
- `.agents/README.md` splits install and conformance into `.agents/conformance.md` and dev-container setup into `.agents/dev-containers.md`, trims duplicated `--help` tool prose, and uses generic `v1.2.3` example tags ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).
- `WORKFLOW.md`, `STYLE.md`, `tasks/README.md`, `adversarial-review/SKILL.md`, and `project-review/SKILL.md` list the new governance files and name the three main harnesses (Claude Code, Codex, and Antigravity). They also add the Oxford comma rule, require self-contained context for new tasks, and add a governance-pruning review lens ([D56](DESIGN.md#d56), [T89](tasks/closed/T89.md)).
- `sync.py --help` says that an install takes a proxy or a CA certificate only from the environment, such as `https_proxy` or `GIT_SSL_CAINFO`. `.agents/README.md` held this note before ([T90](tasks/closed/T90.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Repoint moved conformance links with `.agents/tools/relink.py .agents/README.md#conform-to-the-release .agents/conformance.md`, `.agents/tools/relink.py .agents/README.md#install-or-update .agents/conformance.md#install-or-update`, `.agents/tools/relink.py .agents/README.md#the-conformance-rules .agents/conformance.md#the-conformance-rules`, and `.agents/tools/relink.py .agents/README.md#the-checklist .agents/conformance.md#the-checklist` (checklist item 9).
3. Repoint moved dev-container links with `.agents/tools/relink.py .agents/README.md#install-agent-clissh .agents/dev-containers.md` and `.agents/tools/relink.py .agents/README.md#keep-the-login-of-the-github-cli .agents/dev-containers.md#keep-the-login-of-the-github-cli` (checklist item 9).
4. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing else in a project's own files. A project with a dev container configures `gh` login persistence by default and MAY move to `scripts/install-agent-clis.sh` at the user's request, as a change of its own. The [migration prompt](prompts/dev-container-clis.md) covers it.

## v5.9.0

### Changes

- `scripts/install-agent-clis.sh` is a new synced script. It installs Claude Code, Codex and Antigravity CLI in a dev container, and one failed installer no longer stops the others. [.agents/dev-containers.md](.agents/dev-containers.md) describes it, and how a container keeps the state of the CLIs ([D54](DESIGN.md#d54), [T83](tasks/closed/T83.md)).
- `check_docs.py` ignores multi-backtick inline code spans in links, anchors and style checks, sharing the same pattern as `close_task.py` ([T84](tasks/closed/T84.md)).
- `check_docs.py` checks reference links whose text is inline code, such as ``[`foo`][guide]``. Earlier releases skipped such a link if the code was in single backticks, so the check can now report an undefined reference that they missed ([T84](tasks/closed/T84.md)).
- `mutate.py` issues the Linux `FICLONE` ioctl only on Linux, and copies directly with `shutil.copy2` on macOS ([T84](tasks/closed/T84.md)).
- The `retired-paths` conformance rule matches environment file names without regard to case, so a case-insensitive volume never opens `.ENV` or `.Env.local` ([T84](tasks/closed/T84.md)).
- `.agents/README.md` fixes the link to `run-gates.sh`, and says that `CLAUDE_CONFIG_DIR` and `CODEX_HOME` are set and created before `scripts/install-agent-clis.sh` runs ([T84](tasks/closed/T84.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing in a project's own files, but step 2 can report an undefined reference that earlier releases missed. Correct each one in the update. A project with a dev container MAY move it to `scripts/install-agent-clis.sh` with the [migration prompt](prompts/dev-container-clis.md), as a change of its own.

## v5.8.0

### Changes

- WORKFLOW.md: the user's approval of a goal, a finding, a proposal or a task is not the review of a governance diff. The grouped task skill and the review procedure name that review before the commit of the candidate ([D52](DESIGN.md#d52), [T81](tasks/closed/T81.md)).
- `mutate.py` adds a `WARNING` line to a kill whose `TypeError` or `AttributeError` starts in the mutated file, because the mutated code may have crashed. The verdict stays `KILLED` ([D53](DESIGN.md#d53), [T79](tasks/closed/T79.md)).
- `mutate.py` names tracked files with uncommitted edits on a `WARNING` line, in the evidence and on the standard error. The run goes on, and its exit status stays ([D53](DESIGN.md#d53), [T80](tasks/closed/T80.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing in a project's own files.

## v5.7.0

### Changes

- `close_task.py` stages nothing. It moved the task's file with `git mv`, which staged the move without the tool's other edits, so another commit could take a part of the closing along. Its last line names the staging as a step of the closing ([T77](tasks/closed/T77.md)).
- WORKFLOW.md: a change that only sets the project's own version skips the formal review, if a tool of the project compares the built version with the declared one. It still passes the gates and leaves a completion record ([D51](DESIGN.md#d51), [T76](tasks/closed/T76.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing in a project's own files.

## v5.6.1

### Changes

- The example tags of `.agents/README.md` name this release. Nothing else that a project receives changes. The release holds changes to how this repository tests and publishes its releases ([D50](DESIGN.md#d50), [T75](tasks/closed/T75.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing in a project's own files.

## v5.6.0

### Changes

- A project lists its languages in the new `languages` key of `agent-workflow.json`: `python`, `swift` or `typescript`, which covers JavaScript. Without the key, a project counts as Python. An invalid list fails `sync.py --check` ([D48](DESIGN.md#d48), [T71](tasks/closed/T71.md)).
- `.agents/languages/` holds a new synced guide for each language, with its setup, gates, coverage and mutation testing. WORKFLOW.md lists the guides among the governance files. The sections `check_coverage.py` and "Updating dependencies" of `.agents/README.md` moved to `python.md` ([T71](tasks/closed/T71.md)).
- WORKFLOW.md: the coverage threshold of 90% applies to the metrics of each language's guide, for each file and for the project. A project overrides it in AGENTS.md with a reason. Each language passes on its own, and a gate fails if it leaves a source file unmeasured ([T71](tasks/closed/T71.md)).
- The review skill requires a scratch runner that meets a stated contract, instead of `mutate.py` in every project. The scratch-testing recipe holds the contract, and a procedure by hand for a language without a runner ([T71](tasks/closed/T71.md)).
- The rule of retired paths allows `check-coverage.sh` in a project that lists `swift` ([T71](tasks/closed/T71.md)).
- `sync.py --check` fails on a top-level key of `agent-workflow.json` that no tool reads, such as a misspelled one ([D49](DESIGN.md#d49), [T74](tasks/closed/T74.md)).
- `check_docs.py` reports a link whose path differs from the file only in case. Linux does not find such a file ([T74](tasks/closed/T74.md)).
- `dispatch.py` takes `--model` and `--effort` for one run, and prints the values that it used on a `REVIEWER` line. It passes the effort with the `--effort` option of the Codex CLI, because the CLI deprecated the old form ([T74](tasks/closed/T74.md)).
- `worktree_gates.py prepare` refuses a path that already holds something before it runs the gates ([T74](tasks/closed/T74.md)).
- `relink.py` drops the fragment when a heading becomes a whole file ([T64](tasks/closed/T64.md)).
- The Swift guide puts the tests in `tests/`, in lower case ([D49](DESIGN.md#d49), [T74](tasks/closed/T74.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. If the project is not in Python alone, set `languages` in `agent-workflow.json`, and follow the guide of each language. A Python project needs no change (checklist items 4 and 5).
3. If `COVERAGE_THRESHOLD` or another setting lowers a coverage threshold, record it in AGENTS.md with its reason (checklist item 5).
4. Repoint each link to a moved heading with `.agents/tools/relink.py .agents/README.md#check_coveragepy .agents/languages/python.md#check_coveragepy` and `.agents/tools/relink.py .agents/README.md#updating-dependencies .agents/languages/python.md#updating-dependencies` (checklist item 9).
5. Remove each unknown top-level key of `agent-workflow.json` that `sync.py --check` names, or correct its spelling (checklist item 4).
6. Check that `codex exec --help` lists `--effort`, and update the Codex CLI if it does not (checklist item 10).
7. Run `.agents/tools/check_docs.py`, and correct each link that differs from its file in case. Run `scripts/run-gates.sh`, and commit the update as one change (install step 4).

## v5.5.2

### Changes

- The project-review skill says who reviews: the main agent, in its own session, optionally with its own subagents. The review is a read-only assessment, so the Codex reviewer of the formal review does not apply, unless the user asks for it.

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing else in a project's own files.

## v5.5.1

### Changes

- The `retired-paths` rule never opens an environment file in the directories that it lists, such as `.devcontainer/.env`, because such a file can hold secrets ([T68](tasks/closed/T68.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check` (install steps 1 and 2).
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

The release changes nothing else in a project's own files.

## v5.5.0

### Changes

- The `retired-paths` conformance rule also reads the files directly in `.devcontainer/`, and reports a `git clone` of agent-workflow-common there or in the other files that it reads ([T65](tasks/closed/T65.md)).
- `.agents/README.md`: install step 1 gives the commands of a first install, which runs `sync.py` from a disposable clone of the tag. Checklist item 7 says to remove a clone of agent-workflow-common and only its tests. Checklist item 8 lets the user accept a gap as a deferred finding, and keeps an old test only if it still runs against the synced tool ([T65](tasks/closed/T65.md)).
- The AGENTS.md template gives each project section a heading, so other documents can link to it. Checklist item 1 says so ([T65](tasks/closed/T65.md)).
- `tests/lineage.json` maps ten more tests of the freeze model of `worktree_gates.py`, which old project copies held, so `scripts/audit_tests.py` reports none of them as unmatched ([T65](tasks/closed/T65.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check`. Fix each problem that the `retired-paths` rule now reports, such as a clone of agent-workflow-common in any file that it reads, or a call of a moved script in `.devcontainer/` (install steps 1 and 2).
2. A switch-over from old copies removes only the tests of a clone. It records each gap that the audit or a lineage note shows (checklist items 7 and 8).
3. If AGENTS.md labels its project sections in bold, turn them into headings, and repoint the links with `relink.py` (checklist items 1 and 9).
4. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

## v5.4.0

### Changes

- WORKFLOW.md: a synced file that `sync.py` installs unchanged needs no diff review in the project. A first install still needs the review of the lines that it removes from the old copies ([D43](DESIGN.md#d43), [T57](tasks/closed/T57.md)).
- WORKFLOW.md: `scripts/run-gates.sh` is the one list of the gates. AGENTS.md names only what a project adds to the default script or changes in it. The AGENTS.md template follows ([T57](tasks/closed/T57.md)).
- WORKFLOW.md: a completion record holds evidence. An instruction or a mapping that future work needs moves into the document that owns it ([T57](tasks/closed/T57.md)).
- WORKFLOW.md: documentation, governance files included, is structured for progressive disclosure. The documents that every agent reads hold only what every task needs, and route to the owner of each activity. The project review checks it as a new lens ([D44](DESIGN.md#d44), [T61](tasks/closed/T61.md)).
- The `gate-script` conformance rule splits the gate script at newlines only, as Bash does ([T62](tasks/closed/T62.md)).
- `sync.py --check` also runs the conformance rules of the new synced `.agents/tools/conformance.py` on the project's own files. `.agents/README.md`'s new section "Conform to the release" lists the rules and a checklist of the steps that need judgment. A project skips a rule in `agent-workflow.json`, with a reason ([D43](DESIGN.md#d43), [T58](tasks/closed/T58.md)).
- `.agents/tools/relink.py`, a new synced tool, repoints every link to a moved file or heading. A label that is only the old file's name follows, and `check_docs.py` counts neither change as a changed line ([D43](DESIGN.md#d43), [T60](tasks/closed/T60.md)).
- `scripts/audit_tests.py` maps a project's old tests of the shared tools to the tests of the release, through `tests/lineage.json`. `release_check.py prep` requires a lineage entry for each test that a release removes ([D43](DESIGN.md#d43), [T59](tasks/closed/T59.md)).
- `scripts/release_check.py prep` requires each update step to cite the install step, the conformance rule or the checklist item of `.agents/README.md` that holds it, and each citation to exist ([T58](tasks/closed/T58.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref <tag>` on a work branch, then `.agents/tools/sync.py --check`. Fix each problem that a conformance rule reports, or skip the rule in `agent-workflow.json` with a reason (install steps 1 and 2).
2. In AGENTS.md, reduce the Gates line to what the project adds to the default `scripts/run-gates.sh` or changes in it (checklist item 2).
3. Repoint each link to the removed heading `.agents/README.md#update-to-a-release` with `.agents/tools/relink.py .agents/README.md#update-to-a-release .agents/README.md#conform-to-the-release` (checklist item 9).
4. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change (install step 4).

## v5.3.1

### Changes

- `check_docs.py` treats indented code and a fenced block inside a block quote as code, as CommonMark does. It checks no link or style rule in them, and `close_task.py` rewrites no link in them ([T53](tasks/closed/T53.md)).
- `worktree_gates.py land` runs the evidence commit's own `check_docs.py`, with the reviewed base, before the branch moves. The gates never saw the appended evidence. A failure names the remedy: fix the record and amend the evidence commit ([T54](tasks/closed/T54.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref v5.3.1` on a work branch.
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change.

The release changes nothing else in a project's own files.

## v5.3.0

### Changes

- WORKFLOW.md says that recording an accepted decision as implemented is not a rule-changing governance edit ([D41](DESIGN.md#d41), [T48](tasks/closed/T48.md)).
- `.agents/tools/close_task.py`, a new synced tool, moves a closed task's file, removes its index line and fixes the links that the move broke. `tasks/README.md`'s closing steps use it ([T49](tasks/closed/T49.md)).
- `check_docs.py` says how to fix a flagged line in a file under `changed_lines_only` ([T50](tasks/closed/T50.md)).
- `mutate.py` reports a mutant whose old text no longer occurs exactly once as `STALE`, and still runs the others. Such a run now exits 1 with a report, where it exited 2 with none ([T51](tasks/closed/T51.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref v5.3.0` on a work branch.
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change.

The release changes nothing else in a project's own files.

## v5.2.0

### Changes

- This changelog holds the changes and the update steps of each release. Each change adds its lines under `## Unreleased`. `scripts/release_check.py prep` checks that the release has a section with update steps and no `## Unreleased` section ([D40](DESIGN.md#d40), [T46](tasks/closed/T46.md)).
- `sync.py` prints the changelog sections after the previously installed version. It also lists the tracked files that still name a file that the release removed.
- `sync.py --source` accepts a path relative to the current directory together with `--ref`.
- `worktree_gates.py land` refuses a branch that a worktree has checked out, and says to switch that checkout to another branch ([T47](tasks/closed/T47.md)).

### Update steps

1. Run `.agents/tools/sync.py . --ref v5.2.0` on a work branch.
2. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change.

`sync.py` prints the changelog only from the version after this one, because the installed copy of `sync.py` runs the update. Read this file at the destination tag until then.

## v5.1.0

### Changes

- WORKFLOW.md adds DESIGN.md and `.agents/README.md` to the governance files. Before a commit, the main agent finishes the other independent work and shows each governance file's diff with a summary ([D39](DESIGN.md#d39)).
- `mutate.py` runs focused tests in parallel with `--workers N`, handles an abrupt exit of an xdist worker, and runs its subprocesses with a UTF-8 locale.
- `worktree_gates.py` resolves the repository's Git root, and refuses a reviewer worktree inside the repository or around it.
- `check_docs.py` caches the targets and anchors that it parses, and refuses a symlinked JSON configuration.
- The default gate script runs the fast checks before pytest.

### Update steps

1. If the project is at `v4.x`, follow the update steps of `v5.0.0` too, as the introduction says for a skipped release.
2. Run `.agents/tools/sync.py . --ref v5.1.0` on a work branch.
3. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change.

## v5.0.0

### Changes

- Breaking: a project keeps its scripts in `scripts/` ([D36](DESIGN.md#d36)). The gate command is `scripts/run-gates.sh`. `worktree_gates.py prepare` runs it, and refuses a tip without it.
- The release publishes `scripts/update-dependencies.sh`. `sync.py` installs it and removes the old copy at the root.
- `prepare` passes the candidate's base to `check_docs.py` through `CHECK_DOCS_BASE`.
- `tasks/README.md` asks to group related findings into one task. TODO indexes the deferred findings with their revisit triggers.
- WORKFLOW.md asks agents to tell the user when a procedure departs from common practice without a recorded reason ([D37](DESIGN.md#d37)).

### Update steps

1. Run `.agents/tools/sync.py . --ref v5.0.0` on a work branch.
2. Run `git mv run-gates.sh scripts/`.
3. Change the script's `cd` line to the parent directory, with `CDPATH` cleared: `CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."`.
4. Point CI and AGENTS.md at `scripts/run-gates.sh`.
5. Search the project for `run-gates.sh` and `update-dependencies.sh`, and update each reference outside the completion records. Look in the README, build files such as `.dockerignore`, CI and container files.
6. Add a `## Deferred findings` section to `tasks/TODO.md`.
7. Run `.agents/tools/check_docs.py` and `scripts/run-gates.sh`, and commit the update as one change.

## v4.1.0

### Changes

- The installed coverage gate and this repository's gate share one calculation of statement and branch coverage.
- A verdict covers only the tip that it assessed. A completion record traces each accepted kill of a mutant.
- `mutate.py` hashes the raw targets of symlinks.

### Update steps

1. Run `.agents/tools/sync.py . --ref v4.1.0` on a work branch.
2. Run `./run-gates.sh`, and commit the update as one change.

## v4.0.0

### Changes

- Breaking: the default threshold of `check_coverage.py` rises from 80% to 90%. A project with a file below 90% fails the gate after the update.
- The tools write no bytecode beside themselves, so a tool run in a reviewer worktree no longer makes the worktree unremovable.
- `worktree_gates.py` refuses a damaged worktree record, names it and keeps the worktree.

### Update steps

1. Run `.agents/tools/sync.py . --ref v4.0.0` on a work branch.
2. If a file is below 90%, raise its coverage, or set `COVERAGE_THRESHOLD`. A project that lowers the threshold also lowers its own `--cov-fail-under`.
3. Run `./run-gates.sh`, and commit the update as one change.

## v3.0.1

### Changes

- With `core.filemode` off, `worktree_gates.py` no longer accepts a worktree whose executable modes differ from the gated tip.

### Update steps

None beyond the sync.

## v3.0.0

### Changes

- Breaking: `.agents/tools/check_coverage.py`, in Python 3.11 or later, replaces `.agents/tools/check-coverage.sh`.
- The release publishes `.agents/tools/common.py` and the project-review skill.
- `mutate.py` runs mutants in parallel, stops at the first failure, and cleans up its processes.

### Update steps

1. Run `.agents/tools/sync.py . --ref v3.0.0` on a work branch.
2. In `./run-gates.sh`, replace `check-coverage.sh` with `.agents/tools/check_coverage.py`.
3. Search the project for `check-coverage.sh`, and update each reference outside the completion records.
4. Run `./run-gates.sh`, and commit the update as one change.

## v2.0.0

### Changes

- Breaking: a review assesses a committed range from a base to a tip. `snapshot.py` and the review of uncommitted work are gone.
- Breaking: the project owns `./run-gates.sh`, the one gate command.
- `worktree_gates.py` prepares, starts, finishes, lands and removes reviewer worktrees.

### Update steps

1. Run `.agents/tools/sync.py . --ref v2.0.0` on a work branch.
2. Write `./run-gates.sh` from the template, and point CI at it.
3. Run `./run-gates.sh`, and commit the update as one change.

## v1.0.0

### Changes

- The first release: the shared rules, the review and grouped-task skills, and the shared tools.

### Update steps

A project adopts the workflow with the [adoption guide](README.md#adopt-the-workflow).

# dev-workflow

A Claude Code plugin with a shared development workflow for small personal projects:
test and review agents, project-context rules and documentation checks.

## What is inside

| Part | Path | What it does |
|---|---|---|
| Agent `test-writer` | `agents/test-writer.md` | Writes and runs offline tests for the risky edge cases of the pending change, within a test budget (default model Haiku). |
| Agent `code-reviewer` | `agents/code-reviewer.md` | Reviews the change, writes `REVIEW.md` for the PR; every finding quotes real code (default model Haiku). |
| Skill `project-context` | `skills/project-context/SKILL.md` | Rules: `PROJECT_CONTEXT.md` with a line index, English docs, git flow, no Claude attribution. |
| Skill `setup` | `skills/setup/SKILL.md` | `/dev-workflow:setup`: picks the model of each service agent once per machine (`~/.claude/dev-workflow.json`). |
| Skill `prune-tests` | `skills/prune-tests/SKILL.md` | `/dev-workflow:prune-tests`: one-off cleanup of a project's tests down to the test budget, as its own PR. |
| Skill `design-system` | `skills/design-system/SKILL.md` | One look for new projects: `DESIGN.md` (rules and values), `tokens.css`, `components.css` and `example.html`. Light and dark; English, Russian, Hebrew. |
| Index builder | `scripts/update_manual_index.py` (rules: `manual_index.py`) | Line index of `## ` sections at the top of a long `.md` file. |
| Stale-reference check | `scripts/check_doc_refs.py` (`doc_ref_check.py`, `doc_refs.py`, `repo_files.py`) | Names in backticks that no longer exist in the repo; JSON output. |
| Context backup | `scripts/backup_context.py` | Copies `PROJECT_CONTEXT.md` into a private contexts repo (`<repo>/<project>/PROJECT_CONTEXT.md`), commits and pushes; `--restore` brings it back. |
| Quote check | `scripts/verify_quotes.py` (rules: `review_quotes.py`) | Every `Quote: <path> \| <line>` in a review must match the file verbatim; JSON output. |
| Hooks | `hooks/hooks.json` | Name the scripts folder in the session and subagent context, and the agents' models in the session; block a `git commit` whose changed `.md` files have stale references; rebuild the index after Claude edits a `.md` that has INDEX markers. |
| Look at the neighbours | `hooks/neighbour_hook.py` | Tells the main session when other repositories changed while a subagent worked. Uses the policy file of the guard. |
| Subagent guard | `hooks/guard_hook.py` | Refuses calls of subagents that touch keys, private data, live services or folders that are not theirs. Off until you write its policy file, see below. |

The agents read project facts (how to run tests, live services to avoid, review focus)
from the "Agent notes" section of the project's `PROJECT_CONTEXT.md`.

## Changes

- 0.15.0: before a merge the affected test files run; the whole suite only when the change touches widely used code or is large, or when asked for, and otherwise from time to time. Public repos still run everything in CI.
- 0.14.0: the agents run only the affected test files while they work; the test writer runs the whole suite once at the end, the reviewer only when the request does not say that it passed on the current code. The main session names the changed modules and test files in the call.
- 0.13.0: after a subagent has worked, the main session is told which other repositories changed meanwhile (`watch` in the policy file of the guard). It informs only; nothing new is refused.
- 0.12.0: skill `design-system`: a neutral, dense style for services, tables and calendars in the open DESIGN.md format, with the values and components as plain CSS, light and dark themes, right-to-left layout, a month view and an example page. New projects copy it; a project with a `DESIGN.md` of its own keeps it.
- 0.11.2: the guard refuses a plain assignment of a key file (not only `export`) and taking away the variables that hide the key files; `python3` gets them hidden as `python` does.
- 0.11.1: the guard tells a subagent the assignments that hide key files, so that auto mode does not refuse a command because a hook changed it. A command without them still gets them added.
- 0.11.0: a guard for subagents (`~/.claude/dev-workflow-guard.json`): protected files and ports, no merge / deploy / publish / force-push / stopping of programs, writing only in the project and in a folder of the agent's own, scripts run only from there, key files hidden from programs, a log of refusals. The main session is never checked.
- 0.10.1: the Python coverage command of the lost-test check has a PowerShell form next to the bash one.
- 0.10.0: `prune-tests` checks for lost tests with a branch-coverage diff (before and after the cleanup) plus a few hand mutations on error, data-loss and security paths, instead of `mutmut`, which does not run on Windows and is slow. Mutation tools (Stryker, `cargo-mutants`, `cosmic-ray`) run only on request.
- 0.9.0: CI only for public repos (free hosted runners); a private repo gets no GitHub Actions CI, runs tests and lint locally before merge, and notes this in its context "Agent notes".
- 0.8.0: `PROJECT_CONTEXT.md` backup: `scripts/backup_context.py` copies it into a private contexts repo (one folder per project), commits and pushes; `--restore` brings it back into a project that lost it. `/dev-workflow:setup` asks for the repo (and can create it as private); git-flow step 7 runs the backup.
- 0.7.0: before Claude runs `git commit`, a hook checks the changed Markdown files (staged, unstaged or new) with `check_doc_refs.py` and blocks the commit with the list of stale references. Works in every project without installing git hooks; the hook's own errors never block.
- 0.6.0: the reviewer has a re-check mode run after the findings are fixed: it confirms each finding against the current code, re-quotes it, checks the fixes for new bugs and updates the verdict, so the PR body matches what is merged. Mutation testing rule (which code the tests do not really check), run in `prune-tests` and on request, not on every change.
- 0.5.0: CI and release rules: tests and the stack's linter / formatter run in GitHub Actions on each PR (on every system the code runs on), `main` merges only when they pass, each version gets a `v<version>` tag and release. Agents run the lint check named in "Agent notes". The plugin itself now has CI on Windows and Ubuntu, `ruff`, and automatic releases.
- 0.4.3: `check_doc_refs.py` checks `./x` and `../x` references, resolved from the doc's folder (they must name that exact file; a path leaving the repo is skipped), and matches letter case exactly on disk, so a wrong-case reference fails on Windows as on Linux.
- 0.4.2: `check_doc_refs.py` reports a file moved to another folder: a path with folders must equal a tracked path or its tail (`jobs/x.py` still matches `app/jobs/x.py`); before, any tracked file with the same name made it pass. Bare file names are matched by name as before. A runtime file named in the code with folders passes when the code writes the whole path or builds it from quoted parts (`os.path.join('data', 'state.json')`); a bare name in the code no longer saves a wrong folder. Non-ASCII tracked file names are read correctly (`git ls-files -z`, no octal quoting).
- 0.4.1: one test file per module, named after it in the framework's usual form (`test_<module>.py`, `<module>.test.ts`, `<module>_test.go`, ...); the context's code map names each module's test file. The reviewer flags test files not named after their module.
- 0.4.0: test budget for `test-writer` (every test guards a nameable risk, size follows the change, no tests of prose wording, no new tests for docs-only changes, parametrize copies, add to the module's existing test file, tidy touched files); "Agent notes" may tighten or override it. The reviewer flags tests that break the budget. New skills `setup` (models of the service agents, chosen once per machine; default Haiku; other vendors or local models through a gateway) and `prune-tests` (one-off cleanup of a project's tests, run only on request).
- 0.3.0: modules are grouped into folders by feature, not by layer (no size threshold): a feature with two or more modules gets its own folder, shared code goes into a folder named for what it holds, the top level keeps only the entry point and shared transport. Moving an existing flat layout is its own change. The reviewer flags new modules placed outside their feature folder.
- 0.2.2: the index header names the plugin scripts folder (`python "<scripts>/update_manual_index.py" <file>`) instead of a bare `python update_manual_index.py`, which failed in repos without a copy of the script; a file name with spaces or shell characters is quoted. Old headers are rewritten on the next reindex.
- 0.2.1: the catch-all rule is defined by content, not by a list of names; it says where a helper goes, which layer a pure helper belongs to, how to treat existing catch-all modules (no new code, split as a separate change) and that test helpers are exempt. The reviewer applies the same rule.
- 0.2.0: code-structure rules by layer (entry point, transport, service, shared state, adapters, config); file headers and the context's code map now name each module's layer — add it to existing projects when their modules are touched. The reviewer checks layer crossings; test-writer tests each layer on its own.
- 0.1.0: first version.

## Install

```
claude plugin marketplace add Urazov-dev/dev-workflow
claude plugin install dev-workflow@dev-workflow
```

From a local clone: `claude plugin marketplace add <path-to-clone>`.
After install the agents are `dev-workflow:test-writer` and `dev-workflow:code-reviewer`.
Run `/dev-workflow:setup` once to choose their models (without it they run on Haiku); the choice applies to every project.
Hooks run `python`, so Python 3.10+ must be on `PATH`.

## Guard for subagents

A subagent shares the disk, the ports and the temporary folder with the main session. The guard is a `PreToolUse` hook
that checks its calls of Bash, PowerShell, Monitor, Read, Grep, Glob, Write, Edit, MultiEdit and NotebookEdit. It works in the projects named in
`~/.claude/dev-workflow-guard.json`; without this file it does nothing:

```json
{
  "projects": {"C:/Projects/app": {}, "C:/Projects/site": {"ports": [3000]}},
  "protected": ["app.env", "D:/Data"],
  "ports": [8080],
  "commands": ["app_service\\.ps1\\W+(start|stop|restart)"],
  "no_env_files": ["APP_ENV_FILE"],
  "watch": ["C:/Projects"]
}
```

- `protected`: a file name (protected everywhere) or a path; no reading, no writing. A name covers its copies
  (`app.env.bak`), but not `app.env.example`, `.sample`, `.template`, `.dist`.
- `ports`: live services on this machine. `commands`: regular expressions of commands only the main session runs.
- `no_env_files`: variables that name a file with keys; for programs of a subagent they point at a missing file. The
  agent is told at its start to write these assignments itself, because Claude Code's auto mode refuses a command that a
  hook changed after the review; a command without them still gets them added. Taking such a variable away is refused
  (`unset`, `env -u`, `env -i`, `export -n`, an empty value, `Remove-Item env:NAME`, `$env:NAME=$null`).
- A plain assignment (`X=app.env python t.py`, `$env:X='app.env'`) is checked for protected files as `export` is; a
  value with blanks counts only when it starts like a path, so that a message kept in a variable stays allowed.
- `watch`: repositories, or folders of repositories, that are looked at before and after a subagent works (without it: the
  other `projects`). It forbids nothing: when a commit, a changed or new file, or a key file named in `protected` differs, the main
  session is told with its next message or when the agent returns. Only names, sizes and times are compared. It cannot tell who
  made the change, and files that git ignores are not seen (except those key files in the main folder of a repository). A look
  ends after 4 seconds; a repository that was not read by then is left out.
- A project may add to each list. A worktree counts as its project.
- Always refused: `gh pr merge`, changes of releases and settings on GitHub, pushes to `main` or with `--force` (`--force-with-lease`
  on your own branch is allowed),
  `git reset --hard` and `git clean` in the main folder (in a worktree they are allowed), deploying and publishing, stopping programs and services, scheduled tasks.
- Writing and deleting: only in the working tree of the project and in the agent's own folder
  (`<scratchpad>/agents/<agent id>`, named to the agent when it starts). Scripts run only from there, and a script in the
  own folder is read before it runs. Without a scratchpad the own folder lies in the temporary folder of the system. A
  target the guard cannot know (`"$OUT/a.txt"`) is refused only when something is deleted.
- Refusals are written to `~/.claude/dev-workflow-guard.log` (time, agent, tool, reason; not the command).
- An error of the guard or a broken policy file refuses the calls of subagents, never those of the main session.

It protects against mistakes, not against malice: it reads the text of a command, and a program can build a path that no
rule sees. A value taken from a variable the command does not set is not known and is not checked; neither is a relative
path with blanks in a plain assignment (`X='My Files/app.env'`), or a variable removed through
`[Environment]::SetEnvironmentVariable`, `eval` or `env -S`. Tools of MCP servers and WebFetch are not checked, and
a search through a whole folder (`grep -r`) may read a protected file in it. When the hook cannot start (no `python` on
`PATH`) or runs out of time, Claude Code lets the call through. For real isolation run agents under another account or in a container.

## Doc tools by hand

```
python <plugin>/scripts/update_manual_index.py PROJECT_CONTEXT.md
python <plugin>/scripts/check_doc_refs.py --root .        # MANUAL.md README.md PROJECT_CONTEXT.md
python <plugin>/scripts/verify_quotes.py REVIEW.md --root .
```

- Index: every `## ` section needs a one-line `> ` summary under the heading. The block between
  `<!-- INDEX:START -->` and `<!-- INDEX:END -->` is replaced; line endings are kept.
- Stale references: history goes between `<!-- docrefs:off -->` and `<!-- docrefs:on -->`; external
  names go to `.docrefs-ignore` in the project root (one per line, `#` comments). The generated index block is skipped.

## Development

```
python -m pytest -q
python -m ruff check . && python -m ruff format --check .
```

Tests are offline and run on temporary folders. CI runs both on Windows and Ubuntu; a release is tagged automatically when the version in `plugin.json` changes on `main`.

## License

MIT, see `LICENSE`.

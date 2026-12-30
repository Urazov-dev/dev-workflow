---
name: project-context
description: Workflow rules for the user's projects. Use at the start of work in a repo that has PROJECT_CONTEXT.md, when the user says "контекст" or names a context section (e.g. "§12.6"), before making a change (branch, tests, review, PR, merge), and when editing project docs or their indexes.
---

# Project context and workflow

## Language
- Docs (README, MANUAL, PROJECT_CONTEXT), code comments, docstrings, file headers, commit messages, PR descriptions and REVIEW.md are in English.
- Answer the user in Russian.
- User-facing strings (page texts, prompts, test data) stay in the language they are in.

## PROJECT_CONTEXT.md
- Every project keeps its living context in `PROJECT_CONTEXT.md` at the repo root: summary, quick reference, decisions, history, code map, TODO, rules, and an "Agent notes" section.
- "Agent notes" is how the shared agents learn a project; there are no per-project copies of them. It holds: stack and language, test framework and the exact test command, the lint / format commands, where tests live and their setup (env vars, fixtures), live services and ports never to touch, what to mock, review focus (shared state, injection points, private data, platform specifics), catch-all modules waiting to be split, a flat layout waiting to be moved into feature folders. Write it when the project starts; update it when any of these change. A project that really needs its own agent puts it in its `.claude/agents/`.
- The file is outside git (listed in `.gitignore`): it may hold private paths and plans. Its backup lives in a private contexts repo (one folder per project; see git-flow step 7). A project without the file restores it with `python "<scripts>/backup_context.py" --project <repo> --restore`; never overwrite an existing file without the user's say.
- It has a line index at the top between `<!-- INDEX:START -->` and `<!-- INDEX:END -->`. Read the index first, then only the line ranges you need. Never read the whole file.
- Every `## ` section has a one-line `> ` summary right under the heading; the index is built from them.
- "контекст" from the user means: read the index, then the summary and the sections the task needs. "§N.M" means that section of the context.
- After the work: update the context (status, history, code map, TODO checkboxes with the PR number), then rebuild the index.

## Doc tools (scripts folder of this plugin)
The plugin names its scripts folder in the session context ("dev-workflow plugin: scripts folder is ..."); below it is `<scripts>`.
- `python "<scripts>/update_manual_index.py" <file.md>`: rebuilds the line index. A hook already runs it after every Edit / Write of a `.md` file that has the INDEX markers; run it by hand after edits made another way.
- `python "<scripts>/check_doc_refs.py" [docs] --root <repo>`: names in backticks that no longer exist in the repo (stale docs). JSON output. A hook runs it on the changed `.md` files before every `git commit` Claude makes and blocks the commit until they are fixed. History goes between `<!-- docrefs:off -->` and `<!-- docrefs:on -->`; external names go to `.docrefs-ignore`.
- `python "<scripts>/verify_quotes.py" REVIEW.md --root <repo>`: checks that every review finding quotes real code.
- Before recommending a name from docs or memory, check that it exists.

## Code structure (any language)
- Plan the module boundary before coding a feature. Build it as small, understandable, reusable components with one responsibility each, reusing existing parts first.
- Size: about 100–400 lines per file (module, class file, component). Smaller only when it does not create import cycles or edits spread over many files; a file past ~400 lines is a candidate for splitting (the reviewer flags it; split it or say why not). Size alone is not enough: a short file that mixes layers still has to be split.

### Atomic logic: one layer per module
Each module belongs to exactly one layer and does only that layer's job:
- **Entry point** (`main`, `Program`, `index`, `cmd/`): reads config, wires the parts together, starts the app. No business logic, no request handling, no SQL.
- **Transport** (API routes / controllers, CLI commands, UI event handlers, message consumers): parse and validate input, call one service function, turn its result or error into a response. No business rules, no direct file / DB / network access.
- **Domain / service logic**: the rules and calculations. Plain functions or classes that take data and return data; no web framework, request objects, HTTP codes or global state inside. This layer gets most of the unit tests and needs no mocks.
- **Adapters** (DB, files, network clients, subprocesses, external APIs, models): one adapter per external thing, a small interface, no business rules. Tests replace them with fakes.
- **Config**: one module that reads settings. The entry point and transport read it and pass values on; services get settings as arguments instead of importing config (in a project that already looks settings up through the config module at use time, keep its convention and say so in "Agent notes").
- **Shared state** (job registries, caches, locks): in its own module with a small API; nothing else touches the raw structure or the lock.
- Helpers: a helper used by one module stays in that module (not exported) and is part of that module's layer. A helper module shared by several modules is domain / service code if it is pure (formatting, parsing, name or path rules, no I/O), or an adapter if it touches files, network or processes; its header names that layer.

Rules that follow from it:
- Dependencies point inwards: entry point → transport → service → shared state / adapters. A service never imports a router, the entry point never holds logic, an adapter or the shared-state module never calls a service.
- No catch-all modules. A catch-all is a module that groups unrelated functions or mixes layers. Decide by content, not by name: names like `utils`, `helpers`, `common`, `misc`, `shared`, `tools`, `lib`, `core` often signal one, but a module with one clear job is fine whatever it is called. Where a helper goes:
  - used by one module: in that module, not exported;
  - used by several modules: its own small module named for what it does (`time_format`, `safe_names`, `retry`, `process_kill`), in its layer (see "Helpers" above); an adapter helper wraps one external thing, a helper for another external thing is another module.
  - Existing catch-all modules: do not add new functions, classes or constants to them; fixing code that is already there is fine. Put new code in a module named for what it does. Split an existing one as its own change (branch, tests, review), not inside an unrelated change, and list it in "Agent notes" until it is split.
  - Test code is exempt: shared fixtures and test helpers (`conftest.py`, `tests/helpers.py`, `testutils`) are fine.
- One function does one thing at one level of detail; if it needs "and" in its name or a comment that splits it into steps, split it.
- Pass dependencies in (arguments, constructor) instead of reaching for globals, so a test can hand in a fake.
- No side effects at import / load time (no threads, network, file writes): they start from the entry point.
- Example: a "transcribe" endpoint (transport) only validates the request and calls the job service's `submit(...)`; the job service (service) decides queueing and stores the job through the job store (shared state, owns the dict and its lock); the model wrapper is an adapter; `main` (entry point) only builds the app and starts the worker.

### User interface
- UI follows the project's `DESIGN.md`. A new project without one takes it from the `design-system` skill of this plugin. No colours, sizes or fonts outside of its tokens.

### File headers and map
- Every code file starts with a 5–10 line header comment in the language's usual form (docstring, `//` or `/** */` block, `#`): responsibility, layer, main functions or exports, dependencies, what breaks easily. No line numbers in it.
- The context's code map names every module, its layer, what it owns and its test file; update it when modules change. Add the test file to existing maps when their modules are touched.

### Folders by feature
Group modules into folders (packages, directories) by feature, not by layer, and with no project-size threshold: the folder shows what a module is for, its header shows its layer.
- A feature with two or more modules gets its own folder (`develop/`, `cull/`, `billing/`); a feature with one module may stay a file at the top level and moves into a folder when its second module appears.
- Code used by several features goes into a folder named for what it holds (`io/`, `imaging/`, `storage/`), not into one feature's folder and not into a catch-all.
- The top level keeps only the entry point, the transport and config that serve every feature (`main`, `cli`, `app`, `config`), and one-module features until their second module appears.
- A folder holds its feature's modules of every layer. A feature's public modules are the ones other features are meant to call (its service and its data types); the rest are internals. Dependencies between features point at public modules, never at internals, and never in a cycle.
- In languages where a folder is a package (a Python `__init__` file, a Go package), keep the package file small: exports only, no logic, no import-time side effects.
- Moving existing flat modules into feature folders is its own change (branch, tests, review), not part of an unrelated change; until then list the flat layout in "Agent notes".

## Git flow (every change)
1. New branch from an up-to-date `main` (`git pull` first; never commit on `main`).
2. Make the change; update README / MANUAL for user-visible changes.
3. Agent `test-writer`: offline pytest tests for the edge cases; fix real bugs it finds. In the call of this agent and of `code-reviewer`, name the changed modules and the affected test files (by name and by imports), so that they do not search for them; say which tests passed on the current code, and whether the whole suite did.
4. Agent `code-reviewer`: writes `REVIEW.md` with verified quotes; fix the findings or explain why not. After fixing, run `code-reviewer` again in re-check mode: it confirms each finding against the current code, re-quotes it and checks the fixes for new bugs, so the PR body matches what is merged.
5. Commit, push, open a PR with `REVIEW.md` as the body (`gh pr create --body-file REVIEW.md`), then merge into `main`:
   - repo with CI: wait for it (`gh pr checks --watch`) and merge only when it is green; never bypass branch protection (`--admin`); a red check is fixed on the branch first;
   - private repo without CI: merge once the affected tests and the lint check pass locally on the final commit. The whole suite runs before a merge only when the change touches code that much of the project uses (routing, config, storage, shared helpers, test fixtures) or is large (the main session judges that and says so in the request); otherwise it is run from time to time (and when the user asks), and what it finds is repaired as its own change.
6. Restart the live service only if the project has one and nothing is running in it: check its job queue first; if work is queued or running, ask the user when to restart.
7. Update `PROJECT_CONTEXT.md` and rebuild the index; run `check_doc_refs.py`; back it up: `python "<scripts>/backup_context.py" --project <repo>` (copies it into the private contexts repo chosen in `/dev-workflow:setup`, commits and pushes; if it reports no backup folder, mention it once).

## CI, lint and releases
- A public project on GitHub runs its tests and its linter / formatter in GitHub Actions on each PR and on `main` (hosted runners are free for public repos); `main` is protected so a PR merges only when the checks pass. If CI is missing, add it as its own change.
- A private project gets no GitHub Actions CI: hosted-runner minutes for private repos are limited and paid. Its affected tests and lint check run locally before every merge (git-flow steps 3–5). Check the visibility with `gh repo view --json visibility`. Record it in "Agent notes": "Private repo: no CI (GitHub Actions minutes); tests and lint run locally before merge. Add CI as its own change if the repo becomes public or the user asks." Do not add CI to a private repo unless the user asks; when it becomes public, offer to add it.
- Linter and formatter are the stack's usual ones, recorded in "Agent notes": Python `ruff check` + `ruff format --check`; JS/TS `eslint` or `biome` + `prettier --check`; Go `golangci-lint run` + `gofmt -l`; Rust `cargo clippy -- -D warnings` + `cargo fmt --check`; .NET `dotnet format --verify-no-changes`. Use the project's existing tool if it has one; do not add a second.
- A project with CI whose code runs on several systems tests on each of them (for example `ubuntu-latest` and `windows-latest`): paths, letter case, Unicode and line endings differ.
- Releases: the version in the manifest is the source of truth; each new version on `main` gets a tag `v<version>` and a release whose notes are its changelog line.

## Service agents and models
- Service agents: `test-writer`, `code-reviewer` and any later agent of this plugin. Their model is chosen once per machine with `/dev-workflow:setup` and saved in `~/.claude/dev-workflow.json`; it is not asked per project.
- The session note "dev-workflow models: ..." says which `model` to pass when calling each agent; pass it. The `model` of the call overrides the `model:` pinned in the agent file; an agent not listed runs on its default (`haiku`).
- No config yet: before the first service-agent call of a session, offer the user once (once per session, until setup has run) to run `/dev-workflow:setup`; if they decline or cannot answer, call the agents without a model.
- A project that needs another model for one agent says so in "Agent notes"; that wins over the global config.

## Tests
- The test budget is in the `test-writer` agent: every test guards a nameable risk, size follows the change, behaviour not prose, no new tests for docs-only changes, parametrize copies, one test file per module named after it (`test_<module>.py`, `<module>.test.ts`, `<module>_test.go`, ...), so a module's tests are found by name without searching.
- "Agent notes" may tighten these rules, or override them with a stated reason; then they win.
- Existing tests are tidied as files are touched; a whole-project cleanup is `/dev-workflow:prune-tests`, run only when the user asks.
- Lost-test check: when tests are removed or merged (`prune-tests`), compare coverage before and after on the modules in question. Write every coverage file into a temp folder outside the repo (`<tmp>`), never into the working tree. Python (needs `pytest-cov`; install it only with the user's approval if the project lacks it): `COVERAGE_FILE=<tmp>/.coverage pytest --cov=<pkg> --cov-branch --cov-report=json:<tmp>/cov-<before|after>.json` in bash; in PowerShell `$env:COVERAGE_FILE = "<tmp>/.coverage"; pytest --cov=<pkg> --cov-branch --cov-report=json:<tmp>/cov-<before|after>.json; Remove-Item Env:COVERAGE_FILE` (the variable stays in the session until removed); branch coverage. JS/TS `c8` or the runner's `--coverage`, with its report and raw-data folders in `<tmp>`, .NET `dotnet test --collect:"XPlat Code Coverage" --results-directory <tmp>` (coverlet): branch coverage. Go `go test -coverprofile=<tmp>/cover.out`: statement coverage only. Rust `cargo llvm-cov --json --output-path <tmp>/cov.json`: line coverage (branches need nightly `--branch`). A line or branch the old tests covered and the new ones do not is a lost test. It needs no mutation tool and runs on Windows too.
- Hand mutations for weak assertions: on the few conditions that matter most (error, data-loss and security paths), copy the file to `<tmp>`, make one small change (`<` to `<=`, a condition removed, `True` to `False`), run only that module's test file, then copy the file back from `<tmp>`. Do not restore with `git checkout -- <file>`: it also drops uncommitted edits. Never leave a mutation in the tree. A change the tests do not notice is untested behaviour: it gets a test, or a one-line reason why it is harmless (equivalent code, logging).
- Mutation tools run only when the user asks, limited to the modules in question: JS/TS and .NET Stryker, Rust `cargo-mutants`, Python `cosmic-ray`. Python `mutmut` is not used: it does not run on Windows and is slow. Record the command in "Agent notes".

## Subagents and the guard
- Give every subagent its own working tree (or say that nobody else writes in this one) and let it keep scripts and notes only in its own folder; never point it at the shared scratchpad.
- A hook of this plugin refuses calls of subagents that touch what `~/.claude/dev-workflow-guard.json` protects, and logs them in `~/.claude/dev-workflow-guard.log` (README, "Guard for subagents"). After a subagent has finished, look at its lines in the log and tell the user about them.
- Merging, deploying, publishing and restarting services is work of the main session. When an agent reports a refusal, decide on the merits; do not run the refused call only because the agent asks.
- A project with live services, private data or key files gets an entry in the policy file; only the user or the main session changes that file.

## No Claude attribution
- Never add `Co-Authored-By: Claude`, "Generated with Claude Code", session links or similar lines to commits, PRs, issues or comments.
- Commits are authored only by the user's git identity; Claude never appears as a contributor.

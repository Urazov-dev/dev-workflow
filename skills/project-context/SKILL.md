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
- "Agent notes" is how the shared agents learn a project; there are no per-project copies of them. It holds: stack and language, test framework and the exact test command, where tests live and their setup (env vars, fixtures), live services and ports never to touch, what to mock, review focus (shared state, injection points, private data, platform specifics). Write it when the project starts; update it when any of these change. A project that really needs its own agent puts it in its `.claude/agents/`.
- The file is outside git (listed in `.gitignore`): it may hold private paths and plans.
- It has a line index at the top between `<!-- INDEX:START -->` and `<!-- INDEX:END -->`. Read the index first, then only the line ranges you need. Never read the whole file.
- Every `## ` section has a one-line `> ` summary right under the heading; the index is built from them.
- "контекст" from the user means: read the index, then the summary and the sections the task needs. "§N.M" means that section of the context.
- After the work: update the context (status, history, code map, TODO checkboxes with the PR number), then rebuild the index.

## Doc tools (scripts folder of this plugin)
The plugin names its scripts folder in the session context ("dev-workflow plugin: scripts folder is ..."); below it is `<scripts>`.
- `python "<scripts>/update_manual_index.py" <file.md>`: rebuilds the line index. A hook already runs it after every Edit / Write of a `.md` file that has the INDEX markers; run it by hand after edits made another way.
- `python "<scripts>/check_doc_refs.py" [docs] --root <repo>`: names in backticks that no longer exist in the repo (stale docs). JSON output. History goes between `<!-- docrefs:off -->` and `<!-- docrefs:on -->`; external names go to `.docrefs-ignore`.
- `python "<scripts>/verify_quotes.py" REVIEW.md --root <repo>`: checks that every review finding quotes real code.
- Before recommending a name from docs or memory, check that it exists.

## Code structure (any language)
- Plan the module boundary before coding a feature. Build it as small, understandable, reusable components with one responsibility each, reusing existing parts first.
- Size: about 100–400 lines per file (module, class file, component). Smaller only when it does not create import cycles or edits spread over many files; a file past ~400 lines is a candidate for splitting.
- No catch-all files: web endpoints in their own router / controller per feature, UI in components, I/O and external services behind small adapters, pure logic separate from I/O so it can be tested without mocks.
- Settings are read from one config module and looked up through it at use time, so tests can override them.
- Every code file starts with a 5–10 line header comment in the language's usual form (docstring, `//` or `/** */` block, `#`): responsibility, main functions or exports, dependencies, what breaks easily. No line numbers in it.
- The context's code map names every module and what it owns; update it when modules change.

## Git flow (every change)
1. New branch from an up-to-date `main` (`git pull` first; never commit on `main`).
2. Make the change; update README / MANUAL for user-visible changes.
3. Agent `test-writer`: offline pytest tests for the edge cases; fix real bugs it finds.
4. Agent `code-reviewer`: writes `REVIEW.md` with verified quotes; fix the findings or explain why not.
5. Commit, push, open a PR with `REVIEW.md` as the body (`gh pr create --body-file REVIEW.md`), merge it into `main`.
6. Restart the live service only if the project has one and nothing is running in it: check its job queue first; if work is queued or running, ask the user when to restart.
7. Update `PROJECT_CONTEXT.md` and rebuild the index; run `check_doc_refs.py`.

## No Claude attribution
- Never add `Co-Authored-By: Claude`, "Generated with Claude Code", session links or similar lines to commits, PRs, issues or comments.
- Commits are authored only by the user's git identity; Claude never appears as a contributor.

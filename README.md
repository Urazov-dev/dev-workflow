# dev-workflow

A Claude Code plugin with a shared development workflow for small personal projects:
test and review agents, project-context rules and documentation checks.

## What is inside

| Part | Path | What it does |
|---|---|---|
| Agent `test-writer` | `agents/test-writer.md` | Writes and runs offline pytest tests for the edge cases of the pending change (Haiku). |
| Agent `code-reviewer` | `agents/code-reviewer.md` | Reviews the change, writes `REVIEW.md` for the PR; every finding quotes real code (Haiku). |
| Skill `project-context` | `skills/project-context/SKILL.md` | Rules: `PROJECT_CONTEXT.md` with a line index, English docs, git flow, no Claude attribution. |
| Index builder | `scripts/update_manual_index.py` | Line index of `## ` sections at the top of a long `.md` file. |
| Stale-reference check | `scripts/check_doc_refs.py` | Names in backticks that no longer exist in the repo; JSON output. |
| Quote check | `scripts/verify_quotes.py` | Every `Quote: <path> \| <line>` in a review must match the file verbatim; JSON output. |
| Hooks | `hooks/hooks.json` | Name the scripts folder in the session and subagent context; rebuild the index after Claude edits a `.md` that has INDEX markers. |

The agents read project facts (how to run tests, live services to avoid, review focus)
from the "Agent notes" section of the project's `PROJECT_CONTEXT.md`.

## Changes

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
Hooks run `python`, so Python 3.10+ must be on `PATH`.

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
python -m pytest -q tests
```

Tests are offline and run on temporary folders.

## License

MIT, see `LICENSE`.

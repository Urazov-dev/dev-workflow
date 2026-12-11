---
name: setup
description: Chooses the models the dev-workflow service agents (test-writer, code-reviewer and future ones) run on and the private repo that backs up every project's PROJECT_CONTEXT.md, and saves the choice for every project on this machine. Use when the user runs /dev-workflow:setup, asks to change the agents' models, or agrees to the session note's offer to run setup.
---

# dev-workflow setup: models of the service agents

The choice is global (one file per machine, all projects); it is asked once, not per project or session.
Config file: `~/.claude/dev-workflow.json` (or the path in the `DEV_WORKFLOW_CONFIG` environment variable).

```json
{"agents": {"test-writer": "haiku", "code-reviewer": "sonnet"}, "context_backup": "D:/work/contexts"}
```

Steps:
1. Read the config if it exists and show the current choice (an agent not listed runs on `haiku`). If the file exists but is not valid UTF-8 JSON with an `"agents"` object, show the problem and copy it to `dev-workflow.json.bak` before writing a new one, so the user's content is not lost.
2. List the service agents: every agent file in the plugin's `agents/` folder (the folder next to the scripts folder named in the session note). Today: `test-writer`, `code-reviewer`.
3. Ask one question per agent with AskUserQuestion, options in this order:
   - Haiku: cheapest and fastest; the default.
   - Sonnet: stronger reasoning, costs more; a good choice for code-reviewer.
   - Opus: strongest, most expensive.
   - Fable.
   Mark the current value. Allowed values are only `haiku`, `sonnet`, `opus`, `fable`: the Agent tool accepts nothing else. If the user names another vendor or a local model, explain the gateway route below: the gateway maps one of these four aliases to that model, and setup saves that alias, never the model's own name.
4. Context backup: ask once where the private contexts repo is cloned (key `"context_backup"`, an absolute folder path). If the user has none, offer to create one: `gh repo create <owner>/<name> --private --clone` in their projects folder, and confirm with `gh repo view <owner>/<name> --json visibility` that it is PRIVATE before saving the path. Never use a public repo: contexts hold private paths and plans.
5. Write the file as UTF-8 JSON, keeping keys you did not ask about. Create `~/.claude/` only if it is missing.
6. Tell the user (in the language of the conversation) what is saved, and that the change applies from the next session (the session note is built at start); in this session pass the new models by hand.

Other vendors and local models:
- Claude Code sends every request, subagents included, to one endpoint (`ANTHROPIC_BASE_URL`). A per-agent vendor needs a gateway in front of it (for example LiteLLM or claude-code-router) that maps model names to backends: `haiku` to a local model, `opus` to Anthropic, and so on. The plugin cannot install or configure the gateway; setup only picks the alias.
- A local model for these agents needs reliable tool calling (they loop over Bash, Read, Write) and a context window of 64k tokens at least, 128k recommended: the Claude Code system prompt and tool schemas take 10–20k, the agent prompt and "Agent notes" 3–5k, a diff 2–10k, the code read around it 10–30k, test output 5–15k. With Ollama raise `num_ctx`: its default is a few thousand tokens and longer context is cut off silently.

"""
SessionStart / SubagentStart hook of the dev-workflow plugin: adds one short note to the context
that names the plugin's scripts folder, so agents and the main session can run the doc tools
(update_manual_index.py, check_doc_refs.py, verify_quotes.py) without knowing where the plugin is installed.
On SessionStart it also adds the service-agent model note (config read by agent_models.py; main session only).
Run by hooks/hooks.json: python session_context.py <SessionStart|SubagentStart>. Prints hook JSON; never fails.
"""

import json
import sys
from pathlib import Path

import agent_models

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def note():
    s = SCRIPTS.as_posix()
    return (
        f"dev-workflow plugin: scripts folder is {s}. "
        f'Rebuild a doc index: python "{s}/update_manual_index.py" <file.md>. '
        f'Stale doc references: python "{s}/check_doc_refs.py" [docs] --root <repo>. '
        f'Review quotes: python "{s}/verify_quotes.py" REVIEW.md --root <repo>.'
    )


def models_note(agents, error, path):
    """One context note telling the main session which model to pass to each service agent."""
    where = Path(path).as_posix()
    if agents is None and error is None:
        return (
            f"dev-workflow models: no config at {where}. Before the first call of a dev-workflow service "
            f"agent in this session, offer the user once per session (until setup has run) to run "
            f"/dev-workflow:setup; if they decline or "
            f"cannot answer, call the agents without a model (default {agent_models.DEFAULT})."
        )
    parts = [f"dev-workflow models (from {where}):"]
    if agents:
        parts.append(" ".join(f"pass model={m} when calling dev-workflow:{a};" for a, m in sorted(agents.items())))
    parts.append(f"agents not listed run on their default ({agent_models.DEFAULT}).")
    if error:
        parts.append(f"Config problem: {error}; suggest re-running /dev-workflow:setup.")
    return " ".join(parts)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    event = argv[0] if argv else "SessionStart"
    text = note()
    if event == "SessionStart":
        try:
            path = agent_models.config_path()
            text += " " + models_note(*agent_models.load_config(path), path)
        except Exception:  # the hook must never fail; the scripts note still goes out
            pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

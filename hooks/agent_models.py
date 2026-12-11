"""
Model choice for the plugin's service agents (test-writer, code-reviewer and future ones).
Layer: adapter (reads one JSON file); the session note is formatted in session_context.py.
Config: ~/.claude/dev-workflow.json, or the path in DEV_WORKFLOW_CONFIG; written by the setup skill.
Shape: {"agents": {"test-writer": "haiku", "code-reviewer": "sonnet"}}; values are Agent-tool model aliases.
Exports: ALIASES, DEFAULT, config_path(), load_config(path) -> (agents dict | None, error | None).
Breaks easily: unknown aliases and odd agent names must be dropped, never passed on (the names go into the
session context verbatim, the Agent tool rejects unknown aliases); never raises.
"""
import json
import os
import re
from pathlib import Path

ALIASES = ("haiku", "sonnet", "opus", "fable")
DEFAULT = "haiku"
AGENT_NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")


def config_path():
    env = os.environ.get("DEV_WORKFLOW_CONFIG")
    return Path(env) if env else Path.home() / ".claude" / "dev-workflow.json"


def load_config(path):
    """Return (agents, error): agents is None when the file is missing; error is a short text or None."""
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, f"cannot read: {exc.__class__.__name__}"
    except UnicodeError:
        return None, "not UTF-8 text"
    try:
        data = json.loads(raw)
    except ValueError:
        return None, "not valid JSON"
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, dict):
        return None, 'no "agents" object'
    good = {k: v for k, v in agents.items() if AGENT_NAME.fullmatch(k) and isinstance(v, str) and v in ALIASES}
    bad = sorted(repr(k)[:42] if not AGENT_NAME.fullmatch(k) else k for k in agents if k not in good)
    return good, (f"ignored entries: {', '.join(bad)}" if bad else None)


"""
SessionStart / SubagentStart hook of the dev-workflow plugin: adds one short note to the context
that names the plugin's scripts folder, so agents and the main session can run the doc tools
(update_manual_index.py, check_doc_refs.py, verify_quotes.py) without knowing where the plugin is installed.
Run by hooks/hooks.json: python session_context.py <SessionStart|SubagentStart>. Prints hook JSON; never fails.
"""
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def note():
    s = SCRIPTS.as_posix()
    return (f"dev-workflow plugin: scripts folder is {s}. "
            f"Rebuild a doc index: python \"{s}/update_manual_index.py\" <file.md>. "
            f"Stale doc references: python \"{s}/check_doc_refs.py\" [docs] --root <repo>. "
            f"Review quotes: python \"{s}/verify_quotes.py\" REVIEW.md --root <repo>.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    event = argv[0] if argv else "SessionStart"
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": note()}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

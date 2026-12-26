"""
PostToolUse hook (Edit / Write / MultiEdit) of the dev-workflow plugin: after Claude edits a Markdown
file that already has an <!-- INDEX:START --> block, rebuilds its line index with scripts/update_manual_index.py.
Files without the markers are left alone, so the hook never adds an index nobody asked for.
Layer: entry point (hook); the index rules are in scripts/manual_index.py.
Reads the hook JSON from stdin (tool_input.file_path). Never blocks the tool call: errors go to stderr, exit 0.
"""

import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
update_manual_index = None  # imported in main(): a broken scripts folder must not fail the hook


def _load():
    global update_manual_index
    if update_manual_index is None:
        import update_manual_index as m

        update_manual_index = m
    return update_manual_index


def target(payload):
    """The edited .md path that carries an index block, or None."""
    from manual_index import START, markers, split_lines

    path = (payload.get("tool_input") or {}).get("file_path") or ""
    if not path.lower().endswith(".md"):
        return None
    p = Path(path)
    if not p.is_file():
        return None
    lines = split_lines(p.read_text(encoding="utf-8-sig", errors="replace"))
    return p if markers(lines, START) else None


def main(stdin=None):
    try:
        raw = stdin.read() if stdin is not None else sys.stdin.buffer.read().decode("utf-8")  # paths may be Cyrillic
        payload = json.loads(raw or "{}")
        _load()
        p = target(payload)
        if p is None:
            return 0
        with contextlib.redirect_stdout(io.StringIO()):
            update_manual_index.build(p)
    except Exception as e:  # a broken index must not break the edit itself
        print(f"dev-workflow reindex: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

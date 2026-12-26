"""
Rebuilds the index at the top of MANUAL.md (or another .md given as an argument), see manual_index.py.
Layer: entry point that reads and writes the one file; `build` is also called by hooks/reindex_hook.py.
An existing index block (any language) between the INDEX markers is replaced. Line endings (LF / CRLF)
are kept; the file is not rewritten when the index is already up to date.
Run: python update_manual_index.py [path_to_doc.md]   (default: MANUAL.md in the current folder)
"""

import sys
from pathlib import Path

from manual_index import rebuild


def build(path):
    path = Path(path)
    raw = path.read_bytes().decode("utf-8")
    new, sections, lines = rebuild(raw, path.name, path)
    if new != raw:  # an unchanged file keeps its mtime (editors and the reindex hook see no edit)
        path.write_bytes(new.encode("utf-8"))
    print(f"Index updated: {sections} sections, {lines} lines")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "MANUAL.md")

"""
Rebuilds the index at the top of MANUAL.md (or another .md given as an argument): for every "## ..." section,
its line range and a short summary (the section's first line that starts with "> ").
An existing index block (any language) between the INDEX markers is replaced. Line endings (LF / CRLF)
are kept; the file is not rewritten when the index is already up to date.
Run: python update_manual_index.py [path_to_doc.md]   (default: MANUAL.md in the current folder)
"""

import re
import sys
from pathlib import Path

START, END = "<!-- INDEX:START -->", "<!-- INDEX:END -->"
FENCES = ("```", "~~~")  # code fences: headings and markers inside them are examples, not ours
BOM = "\ufeff"
PLAIN_NAME = re.compile(r"[A-Za-z0-9._-]+")  # names safe to show unquoted in a shell command
HEADER = [
    START,
    "## Index",
    "",
    "For AI agents and people: do not read the whole file. Find the section in the table and read only",
    "its lines (e.g. `Read {name} offset=<start> limit=<count>`",
    "or `Get-Content {name} | Select-Object -Skip <start-1> -First <count>`).",
    'Rebuild the index after edits: `python "<scripts>/update_manual_index.py" {cmd_name}`',
    "(`<scripts>` is the scripts folder of the dev-workflow plugin, named at session start).",
    "",
    "| Lines | Section | About |",
    "|---|---|---|",
]


def _cell(text):
    """Escape '|' so it does not add a table column."""
    return text.replace("|", "\\|")


def sections(lines):
    """[(title, start_idx, summary)] for '## ' headings outside the index block and code fences."""
    res, in_index, in_code = [], False, False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(FENCES) and not in_index:
            in_code = not in_code
            continue
        if in_code:  # markers and headings inside a code fence are examples
            continue
        if s == START:
            in_index = True
        elif s == END:
            in_index = False
            continue
        if in_index or not line.startswith("## "):
            continue
        summary = ""
        for nxt in lines[i + 1 : i + 6]:
            if nxt.startswith("> "):
                summary = nxt[2:].strip()
                break
        res.append((line[3:].strip(), i, summary))  # title stripped: trailing spaces are not part of it
    return res


def split_lines(text):
    """Lines split on LF / CRLF only (str.splitlines would also split on U+2028, \\x0b, \\x0c and change the text)."""
    lines = text.replace("\r\n", "\n").split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def markers(lines, marker):
    """Line indexes of marker lines outside code fences (an example index inside a code block is not ours)."""
    res, fence = [], False
    for i, line in enumerate(lines):
        if line.strip().startswith(FENCES):
            fence = not fence
        elif not fence and line.strip() == marker:
            res.append(i)
    return res


def build(path):
    raw = Path(path).read_bytes().decode("utf-8")
    bom = BOM if raw.startswith(BOM) else ""
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = split_lines(raw[len(bom) :])
    starts, ends = markers(lines, START), markers(lines, END)
    if starts or ends:
        if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
            raise ValueError(f"{path}: expected one {START} followed by one {END}; file left unchanged")
        a, b = starts[0], ends[0]
        lines = lines[:a] + lines[b + 1 :]
        insert_at = a
    else:
        if lines and lines[0].startswith("# "):  # after the "# ..." title
            lines.insert(1, "")
            insert_at = 2
        else:
            insert_at = 0

    secs = sections(lines)
    block_len = len(HEADER) + len(secs) + 1  # + END
    shift = block_len
    total = len(lines) + block_len
    rows = []
    for n, (title, start, summary) in enumerate(secs):
        s = start + (shift if start >= insert_at else 0) + 1  # 1-based; sections above the block do not move
        nxt = secs[n + 1][1] if n + 1 < len(secs) else None
        e = (nxt + (shift if nxt >= insert_at else 0)) if nxt is not None else total
        rows.append(f"| {s}–{e} | {_cell(title)} | {_cell(summary)} |")
    name = Path(path).name
    cmd_name = name if PLAIN_NAME.fullmatch(name) else f'"{name}"'  # spaces, &, ( ... stay one shell argument
    block = [h.format(name=name, cmd_name=cmd_name) for h in HEADER] + rows + [END]
    out = lines[:insert_at] + block + lines[insert_at:]
    # self-check before writing: the headings really are on the listed lines
    for row, (title, _, _) in zip(rows, secs, strict=True):
        start = int(row.split("|")[1].split("–")[0])
        line = out[start - 1]
        if not (line.startswith("## ") and line[3:].strip() == title):
            raise ValueError(f"{path}: index row {row!r} points at {line!r}; file left unchanged")
    new = bom + newline.join(out) + newline
    if new != raw:  # an unchanged file keeps its mtime (editors and the reindex hook see no edit)
        Path(path).write_bytes(new.encode("utf-8"))
    print(f"Index updated: {len(secs)} sections, {len(out)} lines")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else Path("MANUAL.md"))

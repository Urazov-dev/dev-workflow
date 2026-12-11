"""Shared test helpers: write files with a chosen line ending, run a plugin script or hook as a subprocess,
make a throwaway git repo, parse index rows. Test code only; imported by the test modules."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOKS = ROOT / "hooks"
ROW = re.compile(r"^\| (\d+)–(\d+) \| (.*?) \| (.*) \|$")


def write(path, text, newline="\n", bom=False):
    """Write UTF-8 text (optionally CRLF and/or with a BOM), creating parent folders."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.replace("\n", newline).encode("utf-8"))
    return path


def run(path, args=(), cwd=None, stdin=None, env=None):
    """Run a Python file as a subprocess; returns CompletedProcess with bytes stdout / stderr."""
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=str(cwd) if cwd else None,
        input=stdin,
        capture_output=True,
        timeout=60,
        env=env,
    )


def git_repo(root, files=None):
    """Create a git repo at root with the given files staged (tracked)."""
    root = Path(root)
    for rel, text in (files or {}).items():
        write(root / rel, text)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
    return root


def rows_of(text):
    """(start, end, title, about) for every index row."""
    return [m.groups() for m in (ROW.match(l) for l in text.splitlines()) if m]


def assert_ranges_point_at_headings(text):
    """Every row starts on its heading and ends right before the next heading (or at the file end)."""
    lines = text.splitlines()
    rows = rows_of(text)
    assert rows, "no index rows"
    heads, fenced = [], False
    for i, l in enumerate(lines):
        if l.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and l.startswith("## ") and l != "## Index":
            heads.append(i + 1)
    assert len(rows) == len(heads), "every heading outside a fence has one row"
    for start, end, title, _ in rows:
        s, e = int(start), int(end)
        assert re.fullmatch(r"##\s+(.*?)\s*", lines[s - 1]).group(1) == title
        after = [h for h in heads if h > s]
        assert e == (after[0] - 1 if after else len(lines))

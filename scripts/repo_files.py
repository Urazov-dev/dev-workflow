"""
The files of a repository: which git tracks, what the code files say, whether a path exists with exactly this letter
case. Layer: adapter (git, disk).
Exports: tracked(root), code_text(root, files), exists_exact(root, rel, listings).
Breaks easily: names are compared in NFC, and Windows and macOS ignore letter case where Linux does not.
"""

import os
import subprocess
import unicodedata
from pathlib import Path

CODE_EXT = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".vue",
    ".svelte",
    ".html",
    ".css",
    ".scss",
    ".go",
    ".rs",
    ".cs",
    ".java",
    ".kt",
    ".swift",
    ".rb",
    ".php",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".sql",
    ".sh",
    ".ps1",
    ".bat",
    ".json",
    ".example",
    ".txt",
    ".toml",
    ".cfg",
    ".yml",
    ".yaml",
    ".xml",
    ".csproj",
}


def tracked(root):
    """Git-tracked files of the repo (falls back to all files when git is unavailable)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotepath=off", "ls-files", "-z"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout
        return [l for l in out.split("\0") if l]  # -z: no quoting of non-ASCII names, no newline splitting
    except (OSError, subprocess.CalledProcessError):
        return [str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file()]


def code_text(root, files):
    """All tracked code files as one text, for a whole-word search."""
    return "\n".join(
        (root / f).read_text(encoding="utf-8", errors="replace")
        for f in files
        if Path(f).suffix in CODE_EXT and (root / f).is_file()
    )


def exists_exact(root, rel, listings=None):
    """Like (root / rel).exists(), but every path part must match letter case (Windows and macOS ignore it).
    Names are compared in NFC (macOS may store NFD). listings caches folder listings across calls."""
    listings = {} if listings is None else listings
    cur = Path(root)
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if cur not in listings:
            try:
                listings[cur] = {unicodedata.normalize("NFC", n): n for n in os.listdir(cur)}
            except OSError:
                listings[cur] = {}
        real = listings[cur].get(unicodedata.normalize("NFC", part))
        if real is None:
            return False
        cur = cur / real
    return cur.exists()  # a broken symlink is listed but does not exist

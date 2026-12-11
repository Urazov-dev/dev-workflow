"""Tests for hooks/commit_scope.py: which changed .md files a shell command commits (pure, no git)."""

from pathlib import Path

import pytest

import commit_scope

ROOT = Path("/repo")
ENTRIES = [
    ("??", "docs/a.md"),  # untracked
    (" M", "docs/b.md"),  # tracked, changed, not staged
    (" M", "README.md"),
    ("A ", "staged.md"),  # staged
]


@pytest.mark.parametrize(
    "command, cwd, expected",
    [
        ("git commit -m x", ROOT, ["staged.md"]),
        ("git add docs/a.md ':/docs/b.md' && git commit -m x", ROOT, ["docs/a.md", "docs/b.md", "staged.md"]),
        ("git commit -ma x", ROOT, ["staged.md"]),  # -m "a" and a pathspec, not -a
        ("git commit -am x", ROOT, ["README.md", "docs/b.md", "staged.md"]),
        # a subshell `cd` is read as a cd: more docs are checked, never fewer, and ")" does not end up in the path
        ("(cd docs) && git add a.md && git commit -m x", ROOT, ["docs/a.md", "staged.md"]),
        ("git -C commit commit ../README.md -m x", ROOT, ["README.md", "staged.md"]),  # folder named "commit"
        ("cd docs && git add . && git commit -m x", ROOT, ["docs/a.md", "docs/b.md", "staged.md"]),
        ("git add ../outside.md && git commit -m x", ROOT, ["staged.md"]),  # outside the repo: ignored
        ("git add DOCS/A.md && git commit -m x", ROOT, ["docs/a.md", "staged.md"]),  # case-insensitive filesystems
        ("cd docs&&git add a.md&&git commit -m x", ROOT, ["docs/a.md", "staged.md"]),  # no spaces around &&
    ],
)
def test_select(command, cwd, expected):
    assert commit_scope.select(command, ENTRIES, ROOT, cwd) == expected


@pytest.mark.parametrize(
    "command, expected",
    [
        ("(cd docs) && git commit -m x", (True, "docs")),
        ("git -C commit commit -m x", (True, "commit")),
        ("git log --grep git commit", (False, None)),
    ],
)
def test_is_commit_edge_cases(command, expected):
    assert commit_scope.is_commit(command) == expected

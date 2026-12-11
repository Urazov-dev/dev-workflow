"""
PreToolUse hook (Bash) of the dev-workflow plugin: before Claude runs `git commit`, checks the Markdown files
that commit will include (staged, staged by `git add` in the same command, or tracked with `commit -a`)
with scripts/check_doc_refs.py and blocks the commit (exit 2, reason on stderr) if they name files or
identifiers that no longer exist.
Layer: entry point (hook) plus its git adapter (`git status`, `rev-parse`); which docs a command commits is decided
in commit_scope.py, what counts as stale in check_doc_refs.py.
Exports: is_commit (from commit_scope), changed_docs(root), commit_docs(command, root, cwd), main(stdin).
Reads the hook JSON (tool_input.command, cwd).
Breaks easily: must never block for its own errors (exit 0); `git add ... && git commit` is checked before the add
runs, so commit_scope reads what it will stage from the command; unrelated unfinished docs must not block.
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import commit_scope  # noqa: E402
from commit_scope import is_commit  # noqa: E402,F401  (re-exported for callers and tests)


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "core.quotepath=off", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=True,
    ).stdout


def _md_status(root):
    """(XY status, path) of every added, modified, renamed or untracked .md (not ignored, not deleted)."""
    out = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    entries, i = [], 0
    while i < len(out):
        entry = out[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if status[0] in "RC":
            i += 1  # the next field is the old name of a rename / copy
        if "D" not in status and path.lower().endswith(".md"):
            entries.append((status, path))
    return entries


def changed_docs(root):
    """Repo-relative .md paths that are added, modified, renamed or untracked (not ignored, not deleted)."""
    return [path for _, path in _md_status(root)]


def commit_docs(command, root, cwd=None):
    """The changed .md files this command will commit (rules in commit_scope.select)."""
    root = Path(root).resolve()
    return commit_scope.select(command, _md_status(root), root, Path(cwd).resolve() if cwd else root)


def main(stdin=None):
    try:
        raw = stdin.read() if stdin is not None else sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw or "{}")
        command = (payload.get("tool_input") or {}).get("command") or ""
        commit, where = is_commit(command)
        if not commit:
            return 0
        cwd = Path(payload.get("cwd") or ".")
        root = Path(_git(cwd / where if where else cwd, "rev-parse", "--show-toplevel").strip())
        docs = commit_docs(command, root, cwd)
        if not docs:
            return 0
        import check_doc_refs

        res = check_doc_refs.check(docs, root)
        if not res["missing"]:  # only stale references block; an unreadable doc is not this hook's business
            return 0
        lines = [f"  {m['doc']}:{m['line']}: `{m['ref']}` ({m['kind']})" for m in res["missing"]]
        print(
            "dev-workflow: commit blocked, changed docs name things that do not exist:\n"
            + "\n".join(lines)
            + "\nFix or remove the references; history goes between <!-- docrefs:off --> and <!-- docrefs:on -->;"
            " external names go to .docrefs-ignore. Then commit again.",
            file=sys.stderr,
        )
        return 2
    except Exception as e:  # the hook's own failure must never block a commit
        print(f"dev-workflow commit check skipped: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())

"""
Backs up a project's PROJECT_CONTEXT.md (kept outside the project's git) into a private git repo of contexts:
<backup>/<project folder name>/PROJECT_CONTEXT.md, then commits and pushes there. --restore copies it back into
a project that has lost its file.
Layer: CLI + adapter (file copy, git in the backup repo); no business rules beyond which path goes where.
The backup folder comes from --to, or from "context_backup" in ~/.claude/dev-workflow.json (or the file named by
DEV_WORKFLOW_CONFIG), set by /dev-workflow:setup.
Output is JSON ({ok, action, path, committed, pushed, ...}); exit 1 only when something went wrong.
A SOURCE file next to each backup names the project it belongs to (its path and origin URL): a second project with the
same folder name is refused unless --force. Push happens only after `gh repo view` confirms the repo is PRIVATE
(a local-path remote counts as private); when that cannot be checked the commit stays local until the next run.
Breaks easily: contexts hold private paths and plans, so the privacy check must never be skipped silently.
Run: python backup_context.py [--project <repo>] [--to <backup clone>] [--restore] [--no-push]
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "PROJECT_CONTEXT.md"
LOCAL_REMOTE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\.{1,2}[\\/]|\\\\|file://)")  # C:\ C:/ / ./ ../ \\server file://
SOURCE = "SOURCE"  # next to the backup: origin URL or path of the project it belongs to


def config_backup_dir():
    """The "context_backup" folder from the plugin config, or None."""
    env = os.environ.get("DEV_WORKFLOW_CONFIG")
    path = Path(env) if env else Path.home() / ".claude" / "dev-workflow.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig")).get("context_backup")
    except (OSError, ValueError, AttributeError):
        return None
    return Path(value) if isinstance(value, str) and value else None


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)


def _identity(project, to):
    """`-c user.name=... -c user.email=...` from the project's git config when the backup repo has no identity
    of its own (no global one either), so the commit is authored like the project's commits."""
    if _git(to, "config", "user.email").stdout.strip():
        return []
    flags = []
    for key in ("user.name", "user.email"):
        value = _git(project, "config", key).stdout.strip()
        if value:
            flags += ["-c", f"{key}={value}"]
    return flags


def source_ids(project):
    """Who a backup belongs to: the project's absolute path and, if it has one, its origin URL."""
    ids = [Path(project).resolve().as_posix()]
    url = _git(project, "remote", "get-url", "origin").stdout.strip()
    return ids + ([url] if url else [])


def _owner_conflict(project, folder):
    """An error text when the backup folder belongs to another project with the same folder name, else None.
    A match on either the path or the origin is enough, so moving the project or changing its origin is fine."""
    owner = folder / SOURCE
    if not owner.is_file():
        return None
    recorded = [line.strip() for line in owner.read_text(encoding="utf-8").splitlines() if line.strip()]
    mine = source_ids(project)
    if set(recorded) & set(mine):
        return None
    return (
        f"{folder} belongs to {', '.join(recorded)}; this project is {', '.join(mine)} (another project with the"
        " same folder name, or this one was moved and its origin changed): pass --force to take it over"
    )


def remote_is_private(to):
    """True / False when the backup repo's origin is known to be private / not private; None when it cannot be
    checked (no gh, no network). A local path remote counts as private: nothing leaves the machine."""
    url = _git(to, "remote", "get-url", "origin").stdout.strip()
    if not url:
        return None
    if LOCAL_REMOTE.match(url):  # only an unmistakably local path; anything else is checked with gh
        return True
    try:
        view = subprocess.run(
            ["gh", "repo", "view", url, "--json", "visibility", "-q", ".visibility"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if view.returncode != 0:
        return None
    return view.stdout.strip().upper() == "PRIVATE"


def backup(project, to, push=True, force=False):
    """Copy the project's context into the backup repo; commit when it changed; push only to a private repo."""
    src = project / NAME
    if not src.is_file():
        return {"ok": False, "action": "backup", "error": f"{src} not found"}
    if not (to / ".git").exists():
        return {"ok": False, "action": "backup", "error": f"{to} is not a git clone of the backup repo"}
    folder = to / project.name
    conflict = None if force else _owner_conflict(project, folder)
    if conflict:
        return {"ok": False, "action": "backup", "error": conflict}
    dest = folder / NAME
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SOURCE).write_text("\n".join(source_ids(project)) + "\n", encoding="utf-8")
    rels = [dest.relative_to(to).as_posix(), (folder / SOURCE).relative_to(to).as_posix()]
    clean = not _git(to, "status", "--porcelain", "--", *rels).stdout.strip()
    result = {"ok": True, "action": "backup", "path": str(dest), "committed": False, "pushed": False}
    if dest.is_file() and dest.read_bytes() == src.read_bytes() and clean:
        result["note"] = "unchanged"
    else:
        shutil.copyfile(src, dest)
        if _git(to, "rev-parse", "-q", "--verify", "HEAD").returncode != 0:  # empty repo: start on main, not master
            _git(to, "symbolic-ref", "HEAD", "refs/heads/main")
        _git(to, "add", "--", *rels)
        msg = f"{project.name}: update {NAME}"
        commit = _git(to, *_identity(project, to), "commit", "-q", "-m", msg, "--", *rels)
        if commit.returncode != 0:
            return {**result, "ok": False, "error": (commit.stderr or commit.stdout).strip()}
        result["committed"] = True
    if push and _unpushed(to):  # also a commit left behind by an earlier failed or skipped push
        private = remote_is_private(to)
        if private is not True:
            why = "the backup repo is not private" if private is False else "could not check that it is private"
            return {**result, "ok": private is None, "note": f"committed locally, push skipped: {why}"}
        pushed = _git(to, "push", "-q", "-u", "origin", "HEAD")  # -u: the first push of a new clone
        result["pushed"] = pushed.returncode == 0
        result.pop("note", None)
        if pushed.returncode != 0:
            result.update(ok=False, error="committed locally, push failed: " + pushed.stderr.strip())
    return result


def _unpushed(to):
    """True when HEAD has commits the upstream lacks, or a first commit with no upstream yet."""
    if _git(to, "rev-parse", "-q", "--verify", "HEAD").returncode != 0:
        return False
    ahead = _git(to, "rev-list", "--count", "@{u}..HEAD")
    return ahead.returncode != 0 or ahead.stdout.strip() not in ("", "0")


def restore(project, to, force=False):
    """Copy the backed-up context into the project. Never overwrites an existing file unless forced, and then keeps
    the old one as PROJECT_CONTEXT.md.bak; refuses a backup that belongs to another project with the same name."""
    pull = _git(to, "pull", "-q", "--ff-only")  # newest copy from another machine
    folder = to / project.name
    src, dest = folder / NAME, project / NAME
    result = {"action": "restore", "pulled": pull.returncode == 0}
    if pull.returncode != 0:
        result["warning"] = "pull failed, restoring the local copy: " + (pull.stderr or pull.stdout).strip()
    if not src.is_file():
        return {**result, "ok": False, "error": f"no backup at {src}"}
    conflict = None if force else _owner_conflict(project, folder)
    if conflict:
        return {**result, "ok": False, "error": conflict}
    if dest.exists():
        if not force:
            return {**result, "ok": False, "error": f"{dest} exists; pass --force to overwrite"}
        bak, n = dest.with_name(NAME + ".bak"), 1
        while bak.exists():  # an earlier .bak may hold edits too: never overwrite it
            bak, n = dest.with_name(f"{NAME}.bak{n}"), n + 1
        shutil.copyfile(dest, bak)
        result["kept"] = str(bak)
    shutil.copyfile(src, dest)
    return {**result, "ok": True, "path": str(dest)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Back up or restore PROJECT_CONTEXT.md")
    ap.add_argument("--project", default=".", help="project root (default: current folder)")
    ap.add_argument("--to", help="local clone of the private backup repo (default: context_backup from config)")
    ap.add_argument("--restore", action="store_true", help="copy the backup into the project")
    ap.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing file on restore (kept as .bak), or take over a same-name backup",
    )
    ap.add_argument("--no-push", action="store_true", help="commit in the backup repo but do not push")
    args = ap.parse_args(argv)
    project = Path(args.project).resolve()
    to = Path(args.to).resolve() if args.to else config_backup_dir()
    if to is None:
        res = {"ok": False, "error": "no backup folder: pass --to or run /dev-workflow:setup"}
    elif not project.name:  # a drive root or "/": its backup would land in the backup repo's root
        res = {"ok": False, "error": f"{project} has no folder name to back up under"}
    else:
        try:
            if args.restore:
                res = restore(project, to.resolve(), args.force)
            else:
                res = backup(project, to.resolve(), push=not args.no_push, force=args.force)
        except subprocess.TimeoutExpired as exc:
            res = {"ok": False, "error": f"git timed out: {exc.cmd}"}
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

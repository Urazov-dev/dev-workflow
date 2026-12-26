"""
What the other repositories on this machine look like, and what changed between two looks. Layer: adapter (runs git,
reads file times); the comparison is pure.
Exports: repositories(folders, but), take(repositories, key_names) -> state, changes(before, after) -> list of lines.
A state holds per repository the commit, the changed and new files with size and time, and the key files by name:
git ignores those, and they matter most. Contents are never read or stored.
Breaks easily: git must not write (`--no-optional-locks`), or the look itself would disturb a running git; ignored
files are not seen, so logs and build output stay quiet; a repository that cannot be read is left out of both looks.
"""

import os
import queue
import subprocess
import threading
import time
from pathlib import Path

GIT_SECONDS = 2
LOOK_SECONDS = 4  # all repositories together: a guard hook that runs out of time lets the call through
LONGEST = 120  # characters of one name in a message
SHOWN = 8  # files of one repository in a message


def repositories(folders, but=()):
    """Every folder that is a repository, and the repositories directly inside the others; without those in `but`.
    Worktrees and submodules (`.git` is a file there) count only when they are named themselves."""
    found, skip = {}, {_same(path) for path in but}
    for folder in map(Path, folders):
        inside = [folder] if (folder / ".git").exists() else _children(folder)
        for place in inside:
            if (place == folder or (place / ".git").is_dir()) and _same(place) not in skip:
                found.setdefault(_same(place), place.as_posix())
    return sorted(found.values())


def take(places, key_names=(), seconds=LOOK_SECONDS):
    """What could be read in time; the rest is left out. The threads are daemons, so a hanging git holds nobody."""
    waiting, done, end = queue.SimpleQueue(), {}, time.monotonic() + seconds
    for place in places:
        waiting.put(place)

    def work():
        while time.monotonic() < end:
            try:
                place = waiting.get_nowait()
            except queue.Empty:
                return
            done[place] = _look(place, key_names)

    workers = [threading.Thread(target=work, daemon=True) for _ in range(min(8, len(places)))]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(max(0, end - time.monotonic()))
    return {place: done[place] for place in places if done.get(place)}


def changes(before, after):
    """One line for every repository that is not as it was; [] when all are."""
    lines = []
    for place in sorted(before.keys() & after.keys()):
        old, new = before[place], after[place]
        files = {
            name
            for name in old["files"].keys() | new["files"].keys()
            if old["files"].get(name) != new["files"].get(name)
        }
        parts = []
        if old["commit"] != new["commit"]:
            parts.append(f"another commit ({old['commit'][:7] or 'none'} to {new['commit'][:7] or 'none'})")
        if files:
            more = f" and {len(files) - SHOWN} more" if len(files) > SHOWN else ""
            parts.append(", ".join(map(_plain, sorted(files)[:SHOWN])) + more)
        if parts:
            lines.append(f"{_plain(place)}: {'; '.join(parts)}")
    return lines


def _plain(name):
    """One line without control characters: a name from a foreign repository must not look like text of the hook."""
    clean = "".join(sign if sign.isprintable() else "?" for sign in name)
    return clean if len(clean) <= LONGEST else clean[:LONGEST] + "..."


def _same(path):
    return os.path.normcase(os.path.realpath(path))


def _children(folder):
    try:
        return [child for child in folder.iterdir() if child.is_dir()]
    except OSError:
        return []


def _look(place, key_names):
    status = _git(place, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    if status is None:
        return None
    commit = _git(place, "rev-parse", "-q", "--verify", "HEAD")
    if commit is None:
        return None
    names = [entry[3:] for entry in status.split("\0") if len(entry) > 3]
    names += [name for name in key_names if (Path(place) / name).is_file()]
    return {"commit": commit.strip(), "files": {name: _mark(place, name) for name in names}}


def _git(place, *arguments):
    """The output; "" when git refused (no commit yet), None when the place cannot be read in time."""
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        done = subprocess.run(
            ["git", "--no-optional-locks", "-C", place, *arguments],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=GIT_SECONDS,
            **options,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode and arguments[0] == "status":
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def _mark(place, name):
    """Size and time of a file, as a list because the state goes through JSON; "gone" for a deleted one."""
    try:
        found = os.stat(os.path.join(place, name))
    except OSError:
        return "gone"  # not None: that is a file git has nothing to say about
    return [found.st_size, found.st_mtime_ns]

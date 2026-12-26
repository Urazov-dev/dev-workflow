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
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GIT_SECONDS = 2  # the guard looks too, and a hook that runs out of time lets the call through
SHOWN = 8  # files of one repository in a message


def repositories(folders, but=()):
    """Every folder that is a repository, and the repositories directly inside the others; without those in `but`."""
    found, skip = {}, {_same(path) for path in but}
    for folder in map(Path, folders):
        inside = [folder] if (folder / ".git").exists() else _children(folder)
        for place in inside:
            if (place / ".git").is_dir() and _same(place) not in skip:
                found.setdefault(_same(place), place.as_posix())
    return sorted(found.values())


def take(places, key_names=()):
    with ThreadPoolExecutor(max_workers=8) as pool:
        states = pool.map(lambda place: _look(place, key_names), places)
        return {place: state for place, state in zip(places, states, strict=True) if state is not None}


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
            parts.append(", ".join(sorted(files)[:SHOWN]) + more)
        if parts:
            lines.append(f"{place}: {'; '.join(parts)}")
    return lines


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
    names = [entry[3:] for entry in status.split("\0") if len(entry) > 3]
    names += [name for name in key_names if (Path(place) / name).is_file()]
    return {
        "commit": (_git(place, "rev-parse", "-q", "--verify", "HEAD") or "").strip(),
        "files": {n: _mark(place, n) for n in names},
    }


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

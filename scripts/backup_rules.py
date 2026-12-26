"""
Owner and privacy rules of the PROJECT_CONTEXT.md backup: whose backup folder it is, when a remote counts as
private, and when a push is refused.
Layer: domain, pure (no files, git or gh): backup_context.py reads the facts and passes them in.
Breaks easily: contexts hold private paths and plans, so only a positive "private" answer may allow a push.
"""

import re

LOCAL_REMOTE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\.{1,2}[\\/]|\\\\|file://)")  # C:\ C:/ / ./ ../ \\server file://


def owner_conflict(folder, source_text, mine):
    """An error text when the backup folder belongs to another project with the same folder name, else None.
    source_text is the folder's SOURCE file, mine the ids of the project at hand. A match on either the path or
    the origin is enough, so moving the project or changing its origin is fine."""
    recorded = [line.strip() for line in source_text.splitlines() if line.strip()]
    if set(recorded) & set(mine):
        return None
    return (
        f"{folder} belongs to {', '.join(recorded)}; this project is {', '.join(mine)} (another project with the"
        " same folder name, or this one was moved and its origin changed): pass --force to take it over"
    )


def is_local_remote(url):
    """True for an unmistakably local path: nothing leaves the machine, so it counts as private."""
    return bool(LOCAL_REMOTE.match(url))


def is_private_visibility(visibility):
    """True when the visibility `gh repo view` printed is PRIVATE."""
    return visibility.strip().upper() == "PRIVATE"


def push_refusal(private):
    """None when the push may go ahead (private is True), else the fields the result gets instead. private is False
    for a repo that is not private (an error) and None when that could not be checked (the next run pushes)."""
    if private is True:
        return None
    why = "the backup repo is not private" if private is False else "could not check that it is private"
    return {"ok": private is None, "note": f"committed locally, push skipped: {why}"}

"""
Which Markdown files a shell command will commit, read from the command text and a `git status` listing.
Layer: service (pure: no subprocess, no file reads; paths are only joined and normalised).
Exports: is_commit(command) -> (bool, folder | None); select(command, entries, root, cwd) -> sorted repo paths.
`entries` are (XY status, repo-relative path) of changed, not deleted .md files, as `git status --porcelain` gives.
Taken: staged docs; docs a `git add` earlier in the command stages (paths, folders, globs, :/ pathspecs, -A, -u,
relative to the folder that add runs in after every `cd` and its own -C); the commit's own pathspecs; tracked
changed docs with `commit -a`. Breaks easily: option values (-m "msg", -am "msg", -C <commit>) must not be read
as paths or as -a; unknown syntax must lead to fewer docs, never to an exception the caller cannot survive.
"""

import fnmatch
import posixpath
import re
import shlex
from pathlib import Path

_ARG = r"(?:\"[^\"]*\"|'[^']*'|[^\s()&;|]+)"  # a quoted word or a bare word without spaces, ( ) & ; |
_START = r"(?:^|[;&|(]\s*)(?:\w+=\S*\s+)*"  # a command start (optional VAR=x prefixes); "echo git commit" is not one
_GIT = rf"{_START}git(?P<opts>(?:\s+(?:-[Cc]\s+{_ARG}|--[\w-]+(?:=\S+)?))*)\s+"
COMMIT_RE = re.compile(rf"{_GIT}commit(?![\w-])(?P<args>[^;&|)]*)")  # not commit-tree
ADD_RE = re.compile(rf"{_GIT}add(?![\w-])(?P<args>[^;&|)]*)")
CD_RE = re.compile(rf"{_START}cd\s+({_ARG})")
C_RE = re.compile(rf"-C\s+({_ARG})")
_VALUE_OPTS = {
    "-m",
    "-F",
    "-C",
    "-c",
    "-t",
    "--message",
    "--file",
    "--author",
    "--date",
    "--template",
    "--reuse-message",
    "--reedit-message",
    "--fixup",
    "--squash",
    "--pathspec-from-file",
    "--chmod",
}
_VALUE_LETTERS = "mFCct"  # short options of `git commit` that take a value


def _unquote(arg):
    return arg[1:-1] if len(arg) > 1 and arg[0] == arg[-1] and arg[0] in "\"'" else arg


def _words(text):
    try:
        return shlex.split(text)
    except ValueError:  # unbalanced quotes: a rough split is enough here
        return text.split()


def _folder(command, match):
    """Path parts (relative to the session cwd) of the folder a matched git command runs in: every earlier `cd`,
    in order, then that command's own -C options."""
    parts = [_unquote(c.group(1)) for c in CD_RE.finditer(command[: match.start() + 1])]
    return parts + [_unquote(c) for c in C_RE.findall(match.group("opts"))]


def is_commit(command):
    """(True, folder or None) when the shell command runs `git commit`; (False, None) otherwise."""
    command = command or ""
    m = COMMIT_RE.search(command)
    if not m:
        return False, None
    parts = _folder(command, m)
    return True, (str(Path(*parts)) if parts else None)


def _short_cluster_has_a(word):
    """`-am` / `-av` mean -a; in `-ma` the `a` is the value of -m."""
    for ch in word[1:]:
        if ch == "a":
            return True
        if ch in _VALUE_LETTERS:
            return False
    return False


def _split_args(text):
    """(options, paths) of a git subcommand's argument text; values of options such as -m are skipped."""
    opts, paths, words, i = [], [], _words(text), 0
    while i < len(words):
        w = words[i]
        if w == "--":
            paths += words[i + 1 :]
            break
        if w.startswith("-") and len(w) > 1:
            opts.append(w)
            if w in _VALUE_OPTS or (not w.startswith("--") and w[-1] in _VALUE_LETTERS and w[1:].isalpha()):
                i += 1  # -m "msg", -am "msg": the next word is a value
        else:
            paths.append(w)
        i += 1
    return opts, paths


def _to_repo(arg, base, root):
    """A pathspec given in folder `base` as a repo-relative posix pattern; None when it points outside the repo."""
    arg = arg.replace("\\", "/")
    for top in (":/", ":(top)"):  # magic pathspecs relative to the repo root
        if arg.startswith(top):
            return posixpath.normpath(arg[len(top) :] or ".")
    full = Path(arg) if Path(arg).is_absolute() else base / arg
    rel = posixpath.normpath(Path(posixpath.normpath(full.as_posix())).as_posix())
    root_s = posixpath.normpath(root.as_posix())
    if rel.lower() == root_s.lower():  # lower(): a drive letter may come in either case on Windows
        return "."
    return rel[len(root_s) + 1 :] if rel.lower().startswith(root_s.lower() + "/") else None


def _matches(path, pattern):
    """Case-insensitive: on Windows and macOS git matches `DOCS/A.md` to docs/a.md; elsewhere checking one more doc
    is harmless."""
    path, pattern = path.lower(), pattern.lower()
    if pattern in ("", "."):
        return True
    if any(c in pattern for c in "*?["):
        return fnmatch.fnmatch(path, pattern)
    return path == pattern or path.startswith(pattern.rstrip("/") + "/")


def select(command, entries, root, cwd):
    """Sorted repo-relative .md paths the command will commit (see the module header)."""
    root, cwd = Path(root), Path(cwd)
    every = {path for _, path in entries}
    tracked_changed = {path for status, path in entries if status != "??"}
    chosen = {path for status, path in entries if status[0] in "AMRC"}
    m = COMMIT_RE.search(command)
    for add in ADD_RE.finditer(command[: m.start() + 1] if m else command):
        opts, paths = _split_args(add.group("args"))
        base = cwd.joinpath(*_folder(command, add))
        if {"-A", "--all"} & set(opts):
            chosen |= every
        elif {"-u", "--update"} & set(opts):
            chosen |= tracked_changed
        for pattern in filter(None, (_to_repo(p, base, root) for p in paths)):
            chosen |= {p for p in every if _matches(p, pattern)}
    if m:
        opts, paths = _split_args(m.group("args"))
        base = cwd.joinpath(*_folder(command, m))
        if "--all" in opts or any(not o.startswith("--") and _short_cluster_has_a(o) for o in opts):
            chosen |= tracked_changed
        for pattern in filter(None, (_to_repo(p, base, root) for p in paths)):  # `git commit README.md`
            chosen |= {p for p in tracked_changed if _matches(p, pattern)}
    return sorted(chosen)

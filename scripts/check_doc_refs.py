"""
Finds stale references in Markdown docs: names in `backticks` that look like code (file paths, snake_case,
UPPER_CASE settings, CamelCase classes, name()) and no longer exist in the repo. A bare file name matches any
tracked file of that name; a path with folders must equal a tracked path or its tail (`jobs/x.py` matches
`app/jobs/x.py`, `old/x.py` does not), so a moved file is reported. Files also pass when present on disk or named
in the code (runtime files: a bare name by name, a path with folders written whole or built from quoted parts).
`./x` and `../x` are resolved from the doc's folder and must name that exact file (outside the repo: skipped).
The disk check matches letter case exactly, so a wrong-case reference fails on Windows as it does on Linux;
identifiers by a whole-word search in tracked code files.
Skipped: fenced code blocks, the generated <!-- INDEX:START --> ... <!-- INDEX:END --> block, absolute or external
paths, text between <!-- docrefs:off --> and <!-- docrefs:on --> (e.g. history), names listed in .docrefs-ignore
(one per line, # comments).
Output is JSON ({ok, checked, missing}); exit code 1 if something is missing.
Run: python check_doc_refs.py [doc.md ...] [--root <repo>]   (default: MANUAL.md README.md PROJECT_CONTEXT.md)
"""

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

DEFAULT_DOCS = ["MANUAL.md", "README.md", "PROJECT_CONTEXT.md"]  # missing defaults are skipped quietly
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
FILE_EXT = (
    r"(?:py|mjs|cjs|js|tsx|ts|jsx|vue|svelte|html|scss|css|go|rs|cs|java|kt|swift|rb|php|cpp|hpp|c|h|sql|sh|"
    r"ps1|bat|json|md|txt|toml|cfg|yml|yaml|xml|csproj|env|example)"
)
FILE_RE = re.compile(rf"^[\w.\-/]+\.{FILE_EXT}$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SPAN_RE = re.compile(r"`([^`\n]+)`")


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


def path_known(name, files, names):
    """A bare name matches any tracked file name; a path with folders must equal a tracked path or its tail."""
    if "/" not in name:
        return name in names
    return name in names or any(f.endswith("/" + name) for f in files)


def resolve_relative(span, doc):
    """(path, exact): `./x` / `../x` resolved from the doc's folder to a repo-relative path, exact=True;
    (None, True) when it leaves the repo; other spans come back unchanged with exact=False."""
    s = span.strip().replace("\\", "/")
    if not s.startswith(("./", "../")):
        return span, False
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(doc.replace("\\", "/")), s))
    return (None if joined == ".." or joined.startswith("../") else joined), True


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


def named_in_code(name, code):
    """A runtime file the code creates: a bare name by name; a path with folders written whole, or built from
    parts (its file name appears and every folder appears as a quoted string, as in os.path.join('data', 'x.json'))."""

    def word(s):
        return re.search(rf"(?<![\w.-]){re.escape(s)}(?![\w-])", code) is not None

    if "/" not in name:
        return word(name)
    *folders, base = name.split("/")
    return word(name) or (word(base) and all(re.search(rf"[\"']{re.escape(f)}[\"']", code) for f in folders))


def kind_of(span):
    """'file', 'ident' or None (not a code reference worth checking)."""
    s = span.strip()
    if "\\" in s and ":" not in s and not s.startswith("\\"):  # relative Windows path app\x.py
        s = s.replace("\\", "/")
    if s.endswith("()"):
        s = s[:-2]
    if any(c in s for c in " :\\<>*{}$\"'=,") or s.startswith(("~", "/", "-", ".")):
        return None, s
    if FILE_RE.match(s):
        return "file", s
    if not IDENT_RE.match(s):
        return None, s
    if span.strip().endswith("()") or ("_" in s.strip("_") and len(s) >= 4):
        return "ident", s
    if re.match(r"^[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+$", s):  # CamelCase: ModelManager, TextLLM
        return "ident", s
    return None, s


def refs(text):
    """[(line_no, span)] of backtick spans outside code fences, the index block and docrefs:off blocks."""
    out, fence, off, index = [], False, False, False
    for n, line in enumerate(text.splitlines(), 1):
        st = line.strip()
        if st.startswith(("```", "~~~")):
            fence = not fence
            continue
        if not fence and st == "<!-- INDEX:START -->":  # generated by update_manual_index.py, names the tool
            index = True
        if not fence and st == "<!-- INDEX:END -->":
            index = False
            continue
        if index:
            continue
        if "<!-- docrefs:off -->" in st:
            off = True
        if "<!-- docrefs:on -->" in st:
            off = False
            continue
        if fence or off:
            continue
        out += [(n, m.group(1)) for m in SPAN_RE.finditer(line)]
    return out


def check(docs, root):
    root = Path(root).resolve()
    files = tracked(root)
    names = {Path(f).name for f in files} | set(files)
    code = "\n".join(
        (root / f).read_text(encoding="utf-8", errors="replace")
        for f in files
        if Path(f).suffix in CODE_EXT and (root / f).is_file()
    )
    ignore_file = root / ".docrefs-ignore"
    ignore = set()
    if ignore_file.is_file():
        ignore = {l.split("#")[0].strip() for l in ignore_file.read_text(encoding="utf-8").splitlines()} - {""}
    missing, checked, seen, absent, listings = [], 0, {}, [], {}
    for doc in docs:
        p = root / doc
        if not p.is_file():
            absent.append(doc)
            continue
        for n, span in refs(p.read_text(encoding="utf-8", errors="replace")):  # a non-UTF-8 doc still gives JSON
            resolved, exact = resolve_relative(span, doc)  # exact: ./ or ../, that file, no name or tail matching
            if resolved is None:  # ../ leaving the repo: external
                continue
            kind, name = kind_of(resolved)
            if exact and kind == "ident":  # ./my_data is a path (file or folder), never an identifier
                kind = "file"
            if not kind or name in ignore or span.strip() in ignore:
                continue
            checked += 1
            key = (name, exact)
            if key not in seen:
                if kind == "file" and exact:
                    seen[key] = name in files or exists_exact(root, name, listings)
                elif kind == "file":  # tracked, present on disk (untracked) or named in code (runtime files)
                    seen[key] = (
                        path_known(name, files, names)
                        or exists_exact(root, name, listings)
                        or named_in_code(name, code)
                    )
                else:
                    seen[key] = re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", code) is not None
            if not seen[key]:
                missing.append({"doc": doc, "line": n, "ref": span.strip() if exact else name, "kind": kind})
    return {
        "ok": not missing and not absent,
        "checked": checked,
        "missing": missing,
        **({"docs_not_found": absent} if absent else {}),
        **(
            {
                "hint": "fix or remove the reference; history: wrap in <!-- docrefs:off/on -->; "
                "external names: add to .docrefs-ignore"
            }
            if missing
            else {}
        ),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("docs", nargs="*")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    docs = a.docs or [d for d in DEFAULT_DOCS if (Path(a.root) / d).is_file()]
    res = check(docs, a.root)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

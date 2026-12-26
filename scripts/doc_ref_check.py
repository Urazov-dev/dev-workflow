"""
Finds stale references in docs: names in backticks (doc_refs.py) that no longer exist in the repo (repo_files.py).
Layer: service that also reads the docs and .docrefs-ignore itself.
Exports: check(docs, root) -> {ok, checked, missing}, printed by check_doc_refs.py and read by
hooks/commit_docrefs_hook.py.
Files pass when tracked, present on disk or named in the code (runtime files: a bare name by name, a path with folders
written whole or built from quoted parts). `./x` and `../x` are resolved from the doc's folder and must name that exact
file (outside the repo: skipped); identifiers by a whole-word search in tracked code files. Names listed in
.docrefs-ignore (one per line, # comments) are skipped.
"""

import re
from pathlib import Path

from doc_refs import kind_of, named_in_code, path_known, refs, resolve_relative
from repo_files import code_text, exists_exact, tracked


def check(docs, root):
    root = Path(root).resolve()
    files = tracked(root)
    names = {Path(f).name for f in files} | set(files)
    code = code_text(root, files)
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

"""
Finds names in the backticks of Markdown docs that no longer exist in the repo.
Layer: entry point (command line); what counts is in doc_ref_check.py.
Output is JSON ({ok, checked, missing}); exit code 1 if something is missing.
Run: python check_doc_refs.py [doc.md ...] [--root <repo>]   (default: MANUAL.md README.md PROJECT_CONTEXT.md)
"""

import argparse
import json
import sys
from pathlib import Path

from doc_ref_check import check

DEFAULT_DOCS = ["MANUAL.md", "README.md", "PROJECT_CONTEXT.md"]  # missing defaults are skipped quietly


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

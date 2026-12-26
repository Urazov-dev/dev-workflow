"""
Checks that every finding in a review cites real code.
Layer: entry point (command line); the comparison is in review_quotes.py.
Output is always JSON ({ok, checked, failed, unquoted}); on a miss it adds a hint (the closest line in the file)
so the reviewer can fix the quote or drop the finding. Exit code 1 if anything failed.
Run: python verify_quotes.py [REVIEW.md] [--root <repo>]
"""

import argparse
import json
import sys
from pathlib import Path

from review_quotes import check


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("review", nargs="?", default="REVIEW.md")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # Windows console: quotes may hold Cyrillic
    if not Path(a.review).is_file():
        print(json.dumps({"ok": False, "error": f"review file not found: {a.review}"}))
        return 1
    res = check(Path(a.review).read_text(encoding="utf-8"), a.root)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

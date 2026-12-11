"""Puts the plugin's scripts/ and hooks/ folders on sys.path so tests import them as modules."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("scripts", "hooks"):
    if str(ROOT / sub) not in sys.path:
        sys.path.insert(0, str(ROOT / sub))

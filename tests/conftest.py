"""Pytest bootstrap: make the V4 app and test support importable."""

from __future__ import annotations

import sys
from pathlib import Path

_V4_ROOT = Path(__file__).resolve().parents[1]
_TESTS_DIR = Path(__file__).resolve().parent
for _path in (_V4_ROOT, _TESTS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

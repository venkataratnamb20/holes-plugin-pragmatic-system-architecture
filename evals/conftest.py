"""Pytest bootstrap for the evals: make ``evals`` and ``pragmatic_arch`` importable."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _path in (_ROOT, _ROOT / "plugins" / "pragmatic-arch" / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

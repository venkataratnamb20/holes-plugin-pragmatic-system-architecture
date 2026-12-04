"""Pytest bootstrap for ``tests/plugin``: helper import path and shared fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


@pytest.fixture
def private_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the plugin data directory (``PRAGMATIC_ARCH_HOME``) at a private dir."""
    data = tmp_path / "plugin-data"
    monkeypatch.setenv("PRAGMATIC_ARCH_HOME", str(data))
    return data

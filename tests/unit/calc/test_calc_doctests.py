"""Run the docstring examples of the calculator modules as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest

MODULES = (
    "pragmatic_arch.calc",
    "pragmatic_arch.calc.common",
    "pragmatic_arch.calc.expr",
    "pragmatic_arch.calc.sla",
    "pragmatic_arch.calc.capacity",
    "pragmatic_arch.calc.economics",
    "pragmatic_arch.calc.sheet",
    "pragmatic_arch.calc.present",
    "pragmatic_arch.calc.cli",
)


@pytest.mark.parametrize("name", MODULES)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0

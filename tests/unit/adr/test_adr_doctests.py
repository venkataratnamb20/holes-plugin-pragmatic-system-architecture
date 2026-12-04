"""Run the docstring examples of the ADR modules as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest

MODULES = (
    "pragmatic_arch.adr",
    "pragmatic_arch.adr.adl",
    "pragmatic_arch.adr.template",
    "pragmatic_arch.adr.lint",
    "pragmatic_arch.adr.ops",
    "pragmatic_arch.adr.index",
    "pragmatic_arch.adr.store",
    "pragmatic_arch.adr.cli",
)


@pytest.mark.parametrize("name", MODULES)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0

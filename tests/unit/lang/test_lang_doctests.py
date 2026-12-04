"""Run the docstring examples of the MODULES-owned modules as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest

MODULES = (
    "pragmatic_arch.lang",
    "pragmatic_arch.lang.discovery",
    "pragmatic_arch.lang.imports",
    "pragmatic_arch.lang.imports.resolve",
    "pragmatic_arch.lang.imports.python",
    "pragmatic_arch.lang.imports.typescript",
    "pragmatic_arch.lang.imports.java",
    "pragmatic_arch.lang.imports.csharp",
    "pragmatic_arch.analyzers.modules",
)


@pytest.mark.parametrize("name", MODULES)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0

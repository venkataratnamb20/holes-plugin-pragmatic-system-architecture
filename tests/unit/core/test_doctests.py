"""Run the docstring examples of the CORE-owned modules as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest

MODULES = (
    "pragmatic_arch",
    "pragmatic_arch.cli",
    "pragmatic_arch.review",
    "pragmatic_arch.analyzers",
    "pragmatic_arch.core.model",
    "pragmatic_arch.core.fs",
    "pragmatic_arch.core.config",
    "pragmatic_arch.core.gitio",
    "pragmatic_arch.core.graph",
    "pragmatic_arch.core.suppress",
    "pragmatic_arch.core.render",
    "pragmatic_arch.core.registry",
    "pragmatic_arch.core.textutil",
)


@pytest.mark.parametrize("name", MODULES)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0

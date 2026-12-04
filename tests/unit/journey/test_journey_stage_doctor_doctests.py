"""Run the docstring examples of ``journey``, ``stage`` and ``doctor`` as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest


@pytest.mark.parametrize(
    "name", ["pragmatic_arch.journey", "pragmatic_arch.stage", "pragmatic_arch.doctor"]
)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.attempted > 0
    assert result.failed == 0

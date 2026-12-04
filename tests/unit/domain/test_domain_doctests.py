"""Run the docstring examples of the domain modules as tests."""

from __future__ import annotations

import doctest
import importlib

import pytest

MODULES = (
    "pragmatic_arch.domain",
    "pragmatic_arch.domain.lexicon",
    "pragmatic_arch.domain.coverage",
    "pragmatic_arch.domain.mermaid",
    "pragmatic_arch.domain.context_map",
    "pragmatic_arch.domain.context_map_lint",
    "pragmatic_arch.domain.context_map_render",
    "pragmatic_arch.domain.board_lint",
    "pragmatic_arch.domain.story_lint",
    "pragmatic_arch.domain.report",
    "pragmatic_arch.domain.workshop",
    "pragmatic_arch.domain.cli",
)


@pytest.mark.parametrize("name", MODULES)
def test_docstring_examples(name: str) -> None:
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0

"""Run the docstring examples of ``pragmatic_arch.analyzers.holism``."""

from __future__ import annotations

import doctest

from pragmatic_arch.analyzers import holism


def test_docstring_examples() -> None:
    result = doctest.testmod(holism, optionflags=doctest.ELLIPSIS)
    assert result.attempted > 0
    assert result.failed == 0

"""Run the docstring examples of ``pragmatic_arch.analyzers.domain_model``."""

from __future__ import annotations

import doctest

from pragmatic_arch.analyzers import domain_model


def test_docstring_examples() -> None:
    result = doctest.testmod(domain_model, optionflags=doctest.ELLIPSIS)
    assert result.attempted > 0
    assert result.failed == 0

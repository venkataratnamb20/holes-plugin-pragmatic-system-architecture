"""Test-shape analyzer (Book Step 6: Focus on testing).

Discovers and counts tests (Python, JS/TS, Java/Kotlin, C#, Gherkin, load-test scripts),
classifies each file in four tiers (markers, path/project tokens, imports, default),
labels the suite's shape (pyramid, diamond, inverted ...), compares it with the shape
the book recommends for this codebase and reports test pitfalls.

Public surface:

* :data:`ANALYZER` — the registered :class:`~pragmatic_arch.core.registry.AnalyzerSpec`;
* :func:`classify_test_file` — ``(path, text) -> label`` for hooks;
* :func:`pitfalls` — ``(path, text) -> findings`` (retries, skips, ordering, in-memory
  infrastructure in integration tests) for hooks.

Modules: :mod:`.signals` (data registries), :mod:`.classify` (discovery, counting,
tiers), :mod:`.shape` (labels, recommendations, judgements), :mod:`.pitfalls`,
:mod:`.inputs` (repository-level facts), :mod:`.rules`, :mod:`.analyzer` (pipeline).
"""

from __future__ import annotations

from .analyzer import ANALYZER, THRESHOLDS
from .classify import classify, classify_test_file
from .pitfalls import pitfalls
from .rules import RULES
from .shape import SHAPES, shape_of

__all__ = [
    "ANALYZER",
    "RULES",
    "SHAPES",
    "THRESHOLDS",
    "classify",
    "classify_test_file",
    "pitfalls",
    "shape_of",
]

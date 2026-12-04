"""Shape labels, recommended shapes and per-module judgements (pure functions).

Book Step 6: a suite's *shape* is the ordering of its unit, integration and E2E counts.
The book gives only relative orderings and no percentages, so every number here (the
minimum sample, the "comparable" band, the unit-share floor) is a plugin default:

* pyramid: unit tests outnumber integration tests ("unit > integration means you are
  in a pyramid") and are at least as many as E2E tests;
* diamond: integration tests are the largest group (API-centric and CRUD code);
* inverted: E2E tests are the largest group (legacy safety net, otherwise a smell);
* unit-only / integration-only: a single layer;
* hourglass (plugin addition): unit and E2E both clearly exceed integration;
* insufficient-data: fewer cases than the minimum sample.

Examples:
    >>> shape_of(38, 17, 2)
    'pyramid'
    >>> shape_of(0, 0, 2)
    'insufficient-data'
    >>> composition(0, 0, 2)
    'inverted'
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from pragmatic_arch.core.model import Severity

from .classify import words

SHAPES: tuple[str, ...] = (
    "none",
    "pyramid",
    "diamond",
    "inverted",
    "unit-only",
    "integration-only",
    "hourglass",
    "insufficient-data",
)
"""Every shape label (SPEC section 4.3)."""

TARGET_SHAPES: frozenset[str] = frozenset({"pyramid", "diamond", "inverted", "per-module"})
"""Shapes a testing block or the heuristics may recommend."""

COMPLEX = frozenset({"complicated", "complex"})
"""Module complexities that call for a unit-test base (book: balance unit and integration)."""

CRUD = "crud"
"""Module complexity that suits a diamond with a thin unit layer."""

STOPWORDS = frozenset(
    {"the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "with", "by", "from", "as"}
)
"""Words ignored when matching a critical process to E2E test names."""


def composition(  # noqa: PLR0911 - one return per shape label reads as the book's table
    unit: int, integration: int, e2e: int, *, wide: float = 1.5
) -> str:
    """Label a distribution by its ordering alone (no minimum sample).

    Args:
        unit: Unit-test cases.
        integration: Integration-test cases.
        e2e: E2E-test cases.
        wide: Factor by which unit and E2E must exceed integration for ``hourglass``
            (plugin default: the upper end of the "comparable" band).

    Returns:
        One of :data:`SHAPES` except ``insufficient-data``.
    """
    if unit == integration == e2e == 0:
        return "none"
    if integration == 0 and e2e == 0:
        return "unit-only"
    if unit == 0 and e2e == 0:
        return "integration-only"
    if e2e > unit and e2e > integration:
        return "inverted"
    if integration >= unit and integration >= e2e:
        return "diamond"
    if e2e > wide * integration and unit > wide * integration:
        return "hourglass"
    return "pyramid"


def shape_of(
    unit: int, integration: int, e2e: int, *, min_cases: int = 10, wide: float = 1.5
) -> str:
    """Label a test suite, refusing to judge tiny samples.

    Args:
        unit: Unit-test cases.
        integration: Integration-test cases.
        e2e: E2E-test cases.
        min_cases: Smallest total worth a label (plugin default 10).
        wide: See :func:`composition`.

    Returns:
        One of :data:`SHAPES`.
    """
    total = unit + integration + e2e
    if total == 0:
        return "none"
    if total < min_cases:
        return "insufficient-data"
    return composition(unit, integration, e2e, wide=wide)


@dataclass(frozen=True)
class Recommendation:
    """Recommended shape and why.

    Attributes:
        shape: One of :data:`TARGET_SHAPES`.
        reason: Short rationale (book-grounded).
    """

    shape: str
    reason: str


def recommended_shape(  # noqa: PLR0911 - ordered decision table (first rule wins)
    *,
    target: str | None = None,
    legacy: bool = False,
    complexities: Iterable[str] = (),
    api_centric: bool = False,
    distributed: bool = False,
) -> Recommendation:
    """Pick the shape the book recommends for this codebase.

    Args:
        target: ``target_shape`` from the testing block (wins when valid).
        legacy: Legacy code (tangled, untested): an E2E safety net is acceptable.
        complexities: Known module complexities (``crud``/``complicated``/``complex``).
        api_centric: HTTP API without a UI package.
        distributed: Several independently deployed services.

    Returns:
        The recommendation.
    """
    if target in TARGET_SHAPES:
        return Recommendation(str(target), "target shape recorded in the testing strategy")
    if legacy:
        return Recommendation("inverted", "legacy code: E2E is a temporary safety net")
    known = [c for c in complexities if c == CRUD or c in COMPLEX]
    if known and all(c == CRUD for c in known):
        return Recommendation("diamond", "every module is CRUD")
    if known and all(c in COMPLEX for c in known):
        return Recommendation("pyramid", "modules hold complicated or complex logic")
    if known:
        return Recommendation("per-module", "module complexity differs: judge each module")
    if api_centric or distributed:
        return Recommendation("diamond", "API-centric code: integration tests dominate")
    return Recommendation("pyramid", "default for applications with business logic")


@dataclass(frozen=True)
class Judgement:
    """Verdict for one module's test mix.

    Attributes:
        verdict: ``match``, ``acceptable``, ``mismatch`` or ``unknown``.
        problem: What is wrong (empty unless ``mismatch``).
        severity: Finding severity for a mismatch (distance from the recommendation).
    """

    verdict: str
    problem: str = ""
    severity: Severity | None = None


UNKNOWN = Judgement("unknown")
"""Verdict when complexity is unknown or the sample is too small."""


class Mix(NamedTuple):
    """Test cases per tier.

    Attributes:
        unit: Unit-test cases.
        integration: Integration-test cases.
        e2e: E2E-test cases.
    """

    unit: int
    integration: int
    e2e: int


def judge_module(  # noqa: PLR0911 - one return per verdict keeps the book rules readable
    complexity: str | None,
    mix: Mix,
    *,
    min_cases: int = 5,
    unit_share_floor: float = 0.25,
) -> Judgement:
    """Judge a module's test mix against its complexity (book: per-module shapes).

    Args:
        complexity: ``crud``, ``complicated``, ``complex`` or ``None``.
        mix: Cases attributed to the module per tier.
        min_cases: Smallest sample worth judging (plugin default).
        unit_share_floor: Minimum unit share of unit+integration in complex modules
            (plugin default).

    Returns:
        The judgement.
    """
    unit, integration, e2e = mix
    if complexity not in COMPLEX and complexity != CRUD:
        return UNKNOWN
    if unit + integration + e2e < min_cases:
        return UNKNOWN
    label = composition(unit, integration, e2e)
    if label == "inverted":
        return Judgement("mismatch", "end-to-end tests dominate", Severity.MEDIUM)
    if complexity == CRUD:
        # Book: CRUD modules have little behaviour to unit-test; a low unit count is fine.
        if integration == 0:
            return Judgement(
                "mismatch", "no integration tests: parts pass alone but may fail together",
                Severity.MEDIUM,
            )  # fmt: skip
        return Judgement("match" if label in {"diamond", "integration-only"} else "acceptable")
    share = unit / (unit + integration)
    if share < unit_share_floor:
        # Diary lesson: integration-over-unit keeps endpoints stable but structure decays.
        return Judgement(
            "mismatch",
            f"only {share:.0%} of unit+integration cases are unit tests (plugin floor "
            f"{unit_share_floor:.0%})",
            Severity.MEDIUM,
        )
    if integration == 0:
        return Judgement(
            "mismatch", "no integration tests: parts pass alone but may fail together",
            Severity.LOW,
        )  # fmt: skip
    return Judgement("acceptable" if label == "diamond" else "match")


_TITLE = re.compile(
    r"""(?<![\w.$])(?:it|test)\s*\(\s*['"`]([^'"`\n]{1,200})|\bdef\s+(test\w{0,120})"""
    r"""|\b(?:void|Task|fun)\s+`?([\w ]{1,120}?)`?\s*\("""
    r"""|^[ \t]*Scenario[^:\n]{0,20}:([^\n]{1,200})""",
    re.MULTILINE,
)


def case_titles(text: str) -> tuple[str, ...]:
    """Extract test names and titles (JS titles, Python/JVM/.NET names, scenarios).

    Args:
        text: Test file content.

    Returns:
        Titles in order of appearance.
    """
    return tuple(next(g for g in m.groups() if g) for m in _TITLE.finditer(text))


def _significant(name: str) -> tuple[str, ...]:
    """Return the matching words of a process name.

    Args:
        name: Process name such as ``Place an order``.

    Returns:
        Lowercase words of length >= 3 that are not stopwords.
    """
    return tuple(w for w in words(name) if len(w) >= 3 and w not in STOPWORDS)


def _word_match(wanted: str, found: Iterable[str]) -> bool:
    """Match one process word against title words (shared 4-letter stem).

    Args:
        wanted: Process word.
        found: Words of the E2E titles and paths.

    Returns:
        ``True`` when some word shares the stem (``order`` ~ ``ordering``).
    """
    stem = wanted[:4]
    return any(w.startswith(stem) for w in found)


def process_coverage(
    processes: Sequence[str], e2e_texts: Mapping[str, str]
) -> dict[str, list[str]]:
    """Check which critical processes have an E2E/smoke test (book: E2E = critical only).

    Args:
        processes: Business-critical process names (testing or domain block).
        e2e_texts: E2E test path to its titles text.

    Returns:
        ``{"covered": [...], "missing": [...]}`` in input order.
    """
    found = {w for path, titles in e2e_texts.items() for w in words(f"{path} {titles}")}
    covered: list[str] = []
    missing: list[str] = []
    for name in processes:
        wanted = _significant(name)
        hit = bool(wanted) and all(_word_match(w, found) for w in wanted)
        (covered if hit else missing).append(name)
    return {"covered": covered, "missing": missing}

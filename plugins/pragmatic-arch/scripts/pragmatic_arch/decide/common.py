"""Value objects and helpers shared by the decision helpers.

Every reason and threshold carries a ``source``: ``book`` when *Master Software
Architecture* states it, ``plugin-default`` when the plugin added it to make the book's
guidance computable (SPEC v1.1 section E, [DECIDE]).

Examples:
    >>> majority(3, 5)
    True
    >>> format_duration(31_536)
    '8h 45m 36s'
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

Source = Literal["book", "plugin-default"]
"""Where a rule or threshold comes from."""
SOURCES: frozenset[str] = frozenset({"book", "plugin-default"})
"""Allowed :data:`Source` values."""

_UNITS: tuple[tuple[str, int], ...] = (("d", 86_400), ("h", 3_600), ("m", 60))


def _check_source(source: str) -> None:
    """Reject an unknown source label.

    Args:
        source: Candidate source.

    Raises:
        ValueError: When the source is not ``book`` or ``plugin-default``.
    """
    if source not in SOURCES:
        raise ValueError(f"source {source!r} must be one of {sorted(SOURCES)}")


@dataclass(frozen=True)
class Reason:
    """One line of explanation behind a verdict, elimination or caution.

    Attributes:
        text: Paraphrased, specific explanation.
        source: ``book`` or ``plugin-default``.
    """

    text: str
    source: Source = "book"

    def __post_init__(self) -> None:
        """Validate the source.

        Raises:
            ValueError: For an unknown source.
        """
        _check_source(self.source)


@dataclass(frozen=True)
class Threshold:
    """A number or condition the helper applies, with its provenance.

    Attributes:
        id: Stable identifier (kebab-case).
        description: What the threshold decides.
        value: The value as displayed (``"2"``, ``"50%"``).
        source: ``book`` or ``plugin-default``.
    """

    id: str
    description: str
    value: str
    source: Source

    def __post_init__(self) -> None:
        """Validate the source.

        Raises:
            ValueError: For an unknown source.
        """
        _check_source(self.source)


def majority(competent: int, members: int) -> bool:
    """Apply the Step 3 competency rule: a skill is viable when most people have it.

    Args:
        competent: People rated OK or expert.
        members: Team size.

    Returns:
        ``True`` when ``competent`` is more than half of ``members``.
    """
    # Book Step 3 (competency matrix): viable direction = majority green or yellow.
    return competent * 2 > members


def format_duration(seconds: float) -> str:
    """Render a duration as ``1d 19h 48m`` (zero parts omitted).

    Args:
        seconds: Non-negative duration.

    Returns:
        Compact text; fractional seconds keep up to two decimals.
    """
    rest = round(max(seconds, 0.0), 2)
    parts: list[str] = []
    for unit, size in _UNITS:
        whole = int(rest // size)
        if whole:
            parts.append(f"{whole}{unit}")
            rest = round(rest - whole * size, 2)
    if rest or not parts:
        parts.append(f"{rest:.2f}".rstrip("0").rstrip(".") + "s")
    return " ".join(parts)


def _as_int(value: object) -> int:
    """Coerce a validated number or flag to ``int`` (anything else counts as 0).

    Args:
        value: Number, ``bool`` or other value.

    Returns:
        The integer value.
    """
    return int(value) if isinstance(value, int | float) else 0


def score_and_evidence(value: object) -> tuple[int, str]:
    """Read a matrix answer in either form (bare value or object with evidence).

    Args:
        value: ``int`` score, ``bool`` gate, ``{"score": n, "evidence": s}``,
            ``{"pass": b, "evidence": s}`` or ``None``.

    Returns:
        ``(score, evidence)``; gates map to 1 (pass) or 0 (fail).
    """
    if isinstance(value, Mapping):
        raw = value.get("score", value.get("pass", 0))
        return _as_int(raw), str(value.get("evidence", "")).strip()
    return _as_int(value), ""

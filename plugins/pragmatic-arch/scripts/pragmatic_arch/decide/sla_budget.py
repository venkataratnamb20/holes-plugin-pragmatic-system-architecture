"""The single adapter between the release rules and ``pragmatic_arch.calc.sla`` (Adapter).

``calc.sla.allowed_downtime(availability_pct, convention="365")`` (older drafts named it
``downtime``) is owned by another module. Its result is a ``Downtime`` object whose
``seconds("year")`` gives the yearly figure; this adapter also accepts a mapping, a
dataclass with a year field, or a plain number, sanity-checks the figure against the
book's formula, and otherwise falls back to ``(1 - A) x 365 days`` (Step 3: allowed
downtime = (1 - availability) x period). Nothing else in ``decide`` imports ``calc``.
The operating-window arithmetic (:func:`window_share`, :func:`window_gap_minutes`) is
plain and mirrors ``calc.sla.OperatingWindow``.

Examples:
    >>> seconds, source = yearly_downtime(99.9, downtime=None)
    >>> round(seconds), source
    (31536, 'fallback')
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Final

YEAR_365_S: Final = 365 * 86_400
"""Seconds in the exact 365-day year (the default convention of ``calc``)."""
CALC_MODULE = "pragmatic_arch.calc.sla"
CALC_FUNCTIONS = ("allowed_downtime", "downtime")
"""Calculator function names, preferred first."""
_YEAR_KEYS = ("year", "year_s", "year_seconds", "per_year", "yearly")
_TOLERANCE = 0.01  # a relative mismatch above 1% means a different unit or convention

DowntimeFn = Callable[..., object]
"""Shape of ``calc.sla.downtime``."""


class _Unset:
    """Sentinel type: "load the calculator yourself"."""


_UNSET: Final = _Unset()


def fallback_year_seconds(availability_pct: float) -> float:
    """Allowed downtime per 365-day year (book Step 3 formula).

    Args:
        availability_pct: Availability in percent, e.g. 99.9.

    Returns:
        Seconds of downtime per year.
    """
    return (1.0 - availability_pct / 100.0) * YEAR_365_S


def window_share(hours_per_day: float, days_per_week: float) -> float:
    """Share of the calendar an SLA's operating window covers.

    Mirrors ``calc.sla.OperatingWindow.share`` (a property test keeps them equal).

    Args:
        hours_per_day: Operating hours per day, ``0 < h <= 24``.
        days_per_week: Operating days per week, ``0 < d <= 7``.

    Returns:
        ``(h / 24) x (d / 7)``.

    Examples:
        >>> window_share(14, 6)
        0.5
    """
    return (hours_per_day / 24.0) * (days_per_week / 7.0)


def window_gap_minutes(hours_per_day: float, days_per_week: float) -> float:
    """Shortest regular gap outside the window (the night between operating days).

    Mirrors ``calc.sla.OperatingWindow.gap_minutes``.

    Args:
        hours_per_day: Operating hours per day.
        days_per_week: Operating days per week.

    Returns:
        Minutes; with 24-hour days, the free days of the week.

    Examples:
        >>> window_gap_minutes(14, 6), window_gap_minutes(24, 5)
        (600, 2880)
    """
    if hours_per_day < 24:
        return (24 - hours_per_day) * 60
    return (7 - days_per_week) * 1440


def load_calc_downtime(
    import_module: Callable[[str], ModuleType] = importlib.import_module,
) -> DowntimeFn | None:
    """Import the calculator's downtime function if the module is available.

    Args:
        import_module: Importer (injected in tests).

    Returns:
        ``allowed_downtime`` (or ``downtime``), or ``None`` when the module or function is
        missing or broken.
    """
    try:
        module = import_module(CALC_MODULE)
    except Exception:  # absent or broken calculator: the fallback formula still works
        return None
    found = (getattr(module, name, None) for name in CALC_FUNCTIONS)
    return next((fn for fn in found if callable(fn)), None)


def _number(value: object) -> float | None:
    """Return a finite float, or ``None``.

    Args:
        value: Candidate.

    Returns:
        The number when it is a finite int/float (not bool).
    """
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _year_seconds(result: object, depth: int = 0) -> float | None:
    """Find the yearly seconds in a calculator result of unknown shape.

    Args:
        result: Number, mapping (possibly nested once) or object with a year attribute.
        depth: Current nesting depth (only one level of nesting is searched).

    Returns:
        The yearly figure, or ``None``.
    """
    direct = _number(result)
    if direct is not None:
        return direct
    per_period = getattr(result, "seconds", None)
    if callable(per_period):  # calc.sla.Downtime
        return _number(per_period("year"))
    if isinstance(result, Mapping):
        for key in _YEAR_KEYS:
            if key in result:
                return _number(result[key])
        if depth:
            return None
        nested = (v for v in result.values() if isinstance(v, Mapping))
        return next((y for y in (_year_seconds(v, depth + 1) for v in nested) if y), None)
    return next(
        (_number(getattr(result, k)) for k in _YEAR_KEYS if hasattr(result, k)),
        None,
    )


def yearly_downtime(
    availability_pct: float, *, downtime: DowntimeFn | _Unset | None = _UNSET
) -> tuple[float, str]:
    """Return the yearly downtime budget and where the figure came from.

    Args:
        availability_pct: Availability in percent (50 < A < 100).
        downtime: Calculator function; omitted means "import ``calc.sla``", ``None``
            forces the fallback.

    Returns:
        ``(seconds, "calc.sla" | "fallback")``.
    """
    expected = fallback_year_seconds(availability_pct)
    fn = load_calc_downtime() if isinstance(downtime, _Unset) else downtime
    if fn is None:
        return expected, "fallback"
    try:
        found = _year_seconds(fn(availability_pct, convention="365"))
    except Exception:  # a calculator bug must not break the release advice
        found = None
    if found is None or abs(found - expected) > _TOLERANCE * expected:
        return expected, "fallback"
    return found, "calc.sla"

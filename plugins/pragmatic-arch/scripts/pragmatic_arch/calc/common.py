"""Shared building blocks for the calculators: provenance labels, validation, parsing, format.

Every calculator result says where its numbers come from. :class:`Note` carries a
``source`` of :data:`BOOK` (the method's own formula, example or threshold) or
:data:`PLUGIN` (a default or generalisation this plugin added), so users can tell the
book's guidance from our conventions.

Validation helpers raise :class:`CalcInputError` (a ``ValueError``) with the
quantity's CLI-style name, e.g. ``latency-ms must be greater than 0 (got -5)``; the CLI
maps it to exit status 2.

Examples:
    >>> fmt_num(5_220_000.0)
    '5,220,000'
    >>> fmt_duration(31_536.0)
    '8h 45m 36s'
    >>> fmt_bytes(parse_bytes("2.5MB") * 30_000_000)
    '75 TB'
    >>> positive("rps", -5.0)
    Traceback (most recent call last):
    ...
    pragmatic_arch.calc.common.CalcInputError: rps must be greater than 0 (got -5)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction

BOOK = "book"
"""Source label: formula, example or threshold from *Master Software Architecture*."""
PLUGIN = "plugin-default"
"""Source label: a default, band or generalisation added by this plugin."""
_SOURCE_LABELS = {BOOK: "book", PLUGIN: "plugin default"}
TIMES = "\u00d7"
"""Multiplication sign used in worked formulas."""
MINUS = "\u2212"
"""Minus sign used in worked formulas."""
EN_DASH = "\u2013"
"""En dash used for ranges such as 77-83 %."""


class CalcInputError(ValueError):
    """Invalid calculator input (negative, zero, out of range or malformed)."""


@dataclass(frozen=True)
class Note:
    """One explanatory line attached to a result, tagged with its provenance.

    Attributes:
        source: :data:`BOOK` or :data:`PLUGIN`.
        text: One paraphrased sentence (never book prose).
    """

    source: str
    text: str

    @property
    def label(self) -> str:
        """Return the human label of the source (``book`` or ``plugin default``).

        Returns:
            Display label.
        """
        return _SOURCE_LABELS.get(self.source, self.source)


# --- validation -----------------------------------------------------------------------


def _raw(value: float) -> str:
    """Render an offending input compactly for error messages.

    Args:
        value: The rejected number.

    Returns:
        ``%g`` text, e.g. ``-5`` or ``0.5``.
    """
    return f"{value:g}"


def _finite(name: str, value: float) -> float:
    """Reject NaN and infinities.

    Args:
        name: Quantity name for the message.
        value: Input value.

    Returns:
        The value as a float.

    Raises:
        CalcInputError: When the value is not finite.
    """
    number = float(value)
    if not math.isfinite(number):
        raise CalcInputError(f"{name} must be a finite number (got {_raw(number)})")
    return number


def positive(name: str, value: float) -> float:
    """Require a finite value greater than zero.

    Args:
        name: Quantity name for the message.
        value: Input value.

    Returns:
        The value.

    Raises:
        CalcInputError: When the value is not finite or not above zero.
    """
    number = _finite(name, value)
    if number <= 0:
        raise CalcInputError(f"{name} must be greater than 0 (got {_raw(number)})")
    return number


def non_negative(name: str, value: float) -> float:
    """Require a finite value of zero or more.

    Args:
        name: Quantity name for the message.
        value: Input value.

    Returns:
        The value.

    Raises:
        CalcInputError: When the value is not finite or negative.
    """
    number = _finite(name, value)
    if number < 0:
        raise CalcInputError(f"{name} must be 0 or more (got {_raw(number)})")
    return number


def within(name: str, value: float, low: float, high: float) -> float:
    """Require a finite value in the closed range ``[low, high]``.

    Args:
        name: Quantity name for the message.
        value: Input value.
        low: Smallest allowed value.
        high: Largest allowed value.

    Returns:
        The value.

    Raises:
        CalcInputError: When the value is not finite or out of range.
    """
    number = _finite(name, value)
    if not low <= number <= high:
        raise CalcInputError(
            f"{name} must be between {_raw(low)} and {_raw(high)} (got {_raw(number)})"
        )
    return number


def at_least(name: str, value: float, minimum: float) -> float:
    """Require a finite value of at least ``minimum``.

    Args:
        name: Quantity name for the message.
        value: Input value.
        minimum: Smallest allowed value.

    Returns:
        The value.

    Raises:
        CalcInputError: When the value is not finite or too small.
    """
    number = _finite(name, value)
    if number < minimum:
        raise CalcInputError(f"{name} must be at least {_raw(minimum)} (got {_raw(number)})")
    return number


def whole(name: str, value: float, minimum: int = 1) -> int:
    """Require a whole number of at least ``minimum``.

    Args:
        name: Quantity name for the message.
        value: Input value (``int`` or integral ``float``).
        minimum: Smallest allowed value.

    Returns:
        The value as an ``int``.

    Raises:
        CalcInputError: When the value is fractional, not finite or too small.
    """
    number = float(value)
    if not math.isfinite(number) or number != int(number) or number < minimum:
        raise CalcInputError(
            f"{name} must be a whole number of at least {minimum} (got {_raw(number)})"
        )
    return int(number)


def exact(value: Fraction | float) -> Fraction:
    """Convert to an exact fraction, reading floats by their shortest decimal text.

    ``0.999`` becomes exactly 999/1000 rather than the nearest binary double, so
    products of availabilities stay exact.

    Args:
        value: Fraction, int or float.

    Returns:
        Exact fraction.

    Examples:
        >>> exact(0.999)
        Fraction(999, 1000)
    """
    return value if isinstance(value, Fraction) else Fraction(repr(float(value)))


def ceil_count(value: float) -> int:
    """Round a count up, ignoring binary floating-point noise.

    ``73.0000000001`` threads should need 73 workers, not 74, so the value is first
    rounded to nine decimals.

    Args:
        value: Non-negative quantity.

    Returns:
        Smallest whole number not below the (de-noised) value.
    """
    return math.ceil(round(value, 9))


# --- parsing --------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_BYTES_RE = re.compile(
    r"(?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(?:(?P<prefix>[KMGTP])(?P<bin>i)?)?B?",
    re.IGNORECASE,
)
_PREFIX_POWER = {"": 0, "K": 1, "M": 2, "G": 3, "T": 4, "P": 5}


def parse_number(text: str) -> float:
    """Parse a CLI number, tolerating thousands separators and a trailing ``%``.

    Args:
        text: E.g. ``"99.9"``, ``"99.9%"``, ``"1,000,000"``, ``"1_000"`` or ``"2.5e3"``.

    Returns:
        The finite float value.

    Raises:
        CalcInputError: When the text is not a finite number.

    Examples:
        >>> parse_number("1,000,000")
        1000000.0
    """
    cleaned = text.strip().replace(",", "").replace("_", "").removesuffix("%").strip()
    if not _NUMBER_RE.fullmatch(cleaned):
        raise CalcInputError(f"expected a number, got {text!r}")
    return float(cleaned)


def parse_bytes(text: str) -> float:
    """Parse a byte size with optional decimal (KB, MB…) or binary (KiB, MiB…) unit.

    Decimal units follow the book (1 GB = 1,000 MB).

    Args:
        text: E.g. ``"512"``, ``"400KB"``, ``"2.5 MB"``, ``"5M"`` or ``"1GiB"``.

    Returns:
        Size in bytes.

    Raises:
        CalcInputError: When the text is not a non-negative size.

    Examples:
        >>> parse_bytes("400KB")
        400000.0
    """
    match = _BYTES_RE.fullmatch(text.strip().replace(",", "").replace("_", ""))
    if not match:
        raise CalcInputError(f"invalid byte size {text!r} (examples: 512, 400KB, 2.5MB, 1GiB)")
    prefix = (match["prefix"] or "").upper()
    base = 1024.0 if match["bin"] else 1000.0
    return float(match["num"]) * base ** _PREFIX_POWER[prefix]


# --- formatting -----------------------------------------------------------------------


def fmt_num(value: float, decimals: int = 2) -> str:
    """Format a number with thousands separators and trimmed trailing zeros.

    Values below 1 keep ``decimals`` significant digits so small rates stay readable.

    Args:
        value: Number to format.
        decimals: Decimal places (significant digits below 1).

    Returns:
        Display text, e.g. ``"5,220,000"``, ``"11.57"`` or ``"0.0069"``.
    """
    places = decimals
    magnitude = abs(value)
    if 0 < magnitude < 1:
        places = min(12, decimals - 1 - math.floor(math.log10(magnitude)))
    text = f"{value:,.{places}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def fmt_pct(value: float, decimals: int = 2) -> str:
    """Format a percentage.

    Args:
        value: Percentage (``99.9`` means 99.9 %).
        decimals: Decimal places.

    Returns:
        E.g. ``"99.9%"``.
    """
    return f"{fmt_num(value, decimals)}%"


def fmt_money(value: float) -> str:
    """Format an amount of money (currency-agnostic, two decimals at most).

    Args:
        value: Amount.

    Returns:
        E.g. ``"5,220,000"``.
    """
    return fmt_num(value, 2)


def fmt_duration(seconds: float) -> str:
    """Format a duration as days, hours, minutes and seconds.

    Seconds keep up to two decimals (three below ten seconds); zero parts are omitted.

    Args:
        seconds: Non-negative duration.

    Returns:
        E.g. ``"1d 19h 28m 8.76s"``, ``"3h 36m"`` or ``"0.864s"``.
    """
    places = 3 if seconds < 10 else 2
    rounded = round(seconds, places)
    whole_seconds = math.floor(rounded)
    fraction = rounded - whole_seconds
    days, rest = divmod(whole_seconds, 86_400)
    hours, rest = divmod(rest, 3_600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{n}{unit}" for n, unit in ((days, "d"), (hours, "h"), (minutes, "m")) if n]
    second_text = f"{secs + fraction:.{places}f}".rstrip("0").rstrip(".")
    if second_text != "0":
        parts.append(f"{second_text}s")
    return " ".join(parts) or "0s"


_BYTE_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def fmt_bytes(n: float) -> str:
    """Format a byte count with the largest decimal unit that keeps the value >= 1.

    Args:
        n: Bytes.

    Returns:
        E.g. ``"345.6 GB"`` or ``"75 TB"``.
    """
    value, index = float(n), 0
    while abs(value) >= 1000 and index < len(_BYTE_UNITS) - 1:
        value /= 1000
        index += 1
    return f"{fmt_num(value)} {_BYTE_UNITS[index]}"

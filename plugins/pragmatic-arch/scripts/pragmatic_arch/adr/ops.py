"""Pure planning of ``adr init``/``new``/``supersede``: what to write, never how.

The CLI loads the log, asks this module for :class:`PlannedFile` objects and writes them.
Numbering follows the book: four-digit numbers, ``max + 1`` per record, and the log
starts with ``0001-record-architecture-decisions`` (a ``new`` on an empty log therefore
creates that record first, so the decision log starts on day one).

Examples:
    >>> [p.filename for p in plan_new([], title="Use Postgres", date="2026-01-15", fmt="md")]
    ['0001-record-architecture-decisions.md', '0002-use-postgres.md']
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from pragmatic_arch.adr.adl import AdrRecord
from pragmatic_arch.adr.template import (
    FORMATS,
    AdrDraft,
    clean_title,
    filename_for,
    first_record,
    render,
)
from pragmatic_arch.core.errors import ConfigError

__all__ = [
    "PlannedFile",
    "dominant_format",
    "next_number",
    "parse_drivers_arg",
    "parse_supersedes_arg",
    "plan_init",
    "plan_new",
    "today",
]

_RECORD_REF = re.compile(r"^(?:adr[-_ ]?|#)?([0-9]{1,6})$", re.I)
_DRIVER = re.compile(r"^(?:FR|QA|TC|BC)-[0-9]{1,9}$")


@dataclass(frozen=True)
class PlannedFile:
    """A record file to create.

    Attributes:
        filename: File name inside the log directory.
        text: Full content.
        number: Record number.
        title: Record title.
    """

    filename: str
    text: str
    number: int
    title: str


def next_number(records: Iterable[AdrRecord]) -> int:
    """Return the next record number (highest existing number + 1; gaps are not reused).

    Args:
        records: Existing records.

    Returns:
        The number for a new record.
    """
    return max((r.number for r in records), default=0) + 1


def dominant_format(records: Iterable[AdrRecord]) -> str:
    """Pick the record format the log already uses most (``md`` for a new log).

    Args:
        records: Existing records.

    Returns:
        ``md``, ``adoc`` or ``txt`` (ties resolved in that order).
    """
    counts = Counter(r.ext for r in records if r.ext in FORMATS)
    if not counts:
        return "md"
    return max(FORMATS, key=lambda fmt: (counts[fmt], -FORMATS.index(fmt)))


def _planned(draft: AdrDraft, fmt: str, links: dict[int, str]) -> PlannedFile:
    """Render a draft into a planned file.

    Args:
        draft: Content.
        fmt: Record format.
        links: Number → file name of existing records.

    Returns:
        The planned file.
    """
    return PlannedFile(
        filename=filename_for(draft.number, draft.title, fmt),
        text=render(draft, fmt, links=links),
        number=draft.number,
        title=draft.title,
    )


def plan_init(records: Sequence[AdrRecord], *, date: str, fmt: str) -> tuple[PlannedFile, ...]:
    """Plan ``adr init``: record 0001 for an empty log, nothing otherwise (idempotent).

    Args:
        records: Existing records.
        date: ISO date for the record.
        fmt: Record format.

    Returns:
        Files to create (empty when the log already has records).
    """
    if records:
        return ()
    return (_planned(first_record(date), fmt, {}),)


def plan_new(  # noqa: PLR0913 - mirrors the CLI options one to one
    records: Sequence[AdrRecord],
    *,
    title: str,
    date: str,
    fmt: str,
    supersedes: Sequence[int] = (),
    drivers: Sequence[str] = (),
) -> tuple[PlannedFile, ...]:
    """Plan ``adr new`` (and ``supersede``): the next record, pre-linked; never edits.

    Args:
        records: Existing records.
        title: Raw title.
        date: ISO date.
        fmt: Record format.
        supersedes: Numbers of records the new one replaces.
        drivers: Driver ids that forced the decision.

    Returns:
        Files to create: record 0001 first when the log is empty, then the new record.

    Raises:
        ConfigError: For an empty title or a superseded number that does not exist.
    """
    cleaned = clean_title(title)
    known = {r.number: r.filename for r in records}
    missing = [n for n in supersedes if n not in known]
    if missing:
        names = ", ".join(f"ADR-{n:04d}" for n in missing)
        raise ConfigError(f"--supersedes: {names} not found in the decision log")
    started = plan_init(records, date=date, fmt=fmt)
    draft = AdrDraft(
        number=next_number(records) + len(started),
        title=cleaned,
        date=date,
        drivers=tuple(drivers),
        supersedes=tuple(supersedes),
    )
    return (*started, _planned(draft, fmt, known))


def _tokens(values: Iterable[str]) -> list[str]:
    """Split comma-separated option values into stripped, non-empty tokens.

    Args:
        values: Option values (each may hold several comma-separated items).

    Returns:
        Tokens.
    """
    return [token.strip() for value in values for token in value.split(",") if token.strip()]


def parse_supersedes_arg(values: Sequence[str]) -> tuple[int, ...]:
    """Parse ``--supersedes`` values (``3``, ``0003``, ``ADR-0003``, ``3,4``).

    Args:
        values: Raw option values.

    Returns:
        Unique record numbers in order.

    Raises:
        ConfigError: For anything that is not a positive record number.
    """
    numbers: list[int] = []
    for value in values:
        tokens = _tokens([value])
        if not tokens:
            raise ConfigError(f"--supersedes: expected record numbers, got {value!r}")
        for token in tokens:
            match = _RECORD_REF.match(token)
            if not match or int(match.group(1)) < 1:
                raise ConfigError(f"--supersedes: {token!r} is not a record number")
            numbers.append(int(match.group(1)))
    return tuple(dict.fromkeys(numbers))


def parse_drivers_arg(values: Sequence[str]) -> tuple[str, ...]:
    """Parse ``--drivers`` values (``QA-1,FR-2``; case-insensitive).

    Args:
        values: Raw option values.

    Returns:
        Unique upper-case driver ids in order.

    Raises:
        ConfigError: For ids outside the FR-/QA-/TC-/BC- scheme.
    """
    ids = [token.upper() for token in _tokens(values)]
    bad = [token for token in ids if not _DRIVER.match(token)]
    if bad:
        raise ConfigError(f"--drivers: {', '.join(bad)} not of the form FR-1, QA-2, TC-3 or BC-4")
    return tuple(dict.fromkeys(ids))


def today(override: datetime | None, local_now: Callable[[], datetime]) -> str:
    """Return the decision date.

    An explicit clock override (``--now`` / ``PRAGMATIC_ARCH_NOW``) is used as given, in
    UTC, so tests and evals are reproducible; otherwise the user's local date is used.

    Args:
        override: Clock override, if any.
        local_now: Local clock.

    Returns:
        ISO date.
    """
    moment = override if override is not None else local_now()
    return moment.date().isoformat()

"""Decision-log linter: the book's record format as rules (Registry of pure checks).

Every check is a pure function over parsed records; findings are built only through
:meth:`Rule.at`. Severity follows the book's emphasis: things a record *must* have
(number, title, date, problem, decision, consequences; immutability) are errors
(MEDIUM, ``pa adr lint`` exits 1), recommendations (cons, considered alternatives,
naming, numbering gaps, date order) are warnings. Plugin additions (driver links,
``Supersedes`` targets, the typo threshold) are labelled "plugin default" and never run
under ``--strict-book``, which instead tightens the book's own naming rules.

Examples:
    >>> lint([], directory="architecture-decision-log", exists=False)[0].rule_id
    'ADR-NO-LOG'
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from types import MappingProxyType

from pragmatic_arch.adr.adl import AdrRecord
from pragmatic_arch.core.model import Finding, Severity, at_least
from pragmatic_arch.core.rules import Rule, rule_table

__all__ = [
    "MAX_TYPO_CHARS",
    "REQUIRED_SECTIONS",
    "RULE",
    "RULES",
    "LintOptions",
    "edit_size",
    "is_error",
    "lint",
    "summarize",
]

STEP = 7
MAX_TYPO_CHARS = 16
"""Changed characters tolerated in a committed record (plugin default: typo fixes)."""

REQUIRED_SECTIONS: tuple[tuple[str, str], ...] = (
    ("problem", "Problem"),
    ("decision", "Decision"),
    ("consequences", "Consequences"),
)
"""Sections every record needs (key, display name); aliases come from the parser."""

_META_RECORD = "record-architecture-decisions"
_MAX_LISTED_GAPS = 10
_CHAR_DIFF_LIMIT = 20_000
_IGNORABLE_LINE = re.compile(r"^[\s>*_+\-]*(?:status|superseded[ -]by)\b", re.I)


def _rule(  # noqa: PLR0913 - a compact constructor for the catalogue below
    rule_id: str,
    severity: Severity,
    message: str,
    remedy: str,
    *,
    category: str = "adr-format",
    step: int = STEP,
    confidence: str = "high",
    added: bool = False,
) -> Rule:
    """Build one ADR rule.

    Args:
        rule_id: ``ADR-`` id.
        severity: Default severity.
        message: Default message.
        remedy: Book-grounded fix.
        category: ``adr-format`` or ``no-adr``.
        step: Book step.
        confidence: Match confidence.
        added: Whether the rule is a plugin addition.

    Returns:
        The rule.
    """
    return Rule(
        rule_id, category, severity, step, message, remedy,
        confidence=confidence, added=added,  # type: ignore[arg-type]
    )  # fmt: skip


RULES: tuple[Rule, ...] = (
    _rule(
        "ADR-NO-LOG", Severity.MEDIUM, "No architecture decision log was found.",
        "Start the log on day one with `pa adr init` (record 0001 is the decision to keep "
        "a log), then add one numbered record per architecture decision, committed with "
        "the change it describes.",
        category="no-adr",
    ),
    _rule(
        "ADR-FILENAME", Severity.LOW,
        "Record file name does not follow NNNN-kebab-title.(md|adoc|txt).",
        "Name records with the next four-digit number and a lowercase kebab-case title so "
        "that alphabetical order is chronological order.",
    ),
    _rule(
        "ADR-DUPLICATE-NUMBER", Severity.MEDIUM, "Two records share the same number.",
        "Give the later record the next free number; one number identifies one decision.",
    ),
    _rule(
        "ADR-NUMBER-GAP", Severity.LOW, "Record numbers are not consecutive.",
        "Numbers grow by one per record. Restore a deleted record from history, or explain "
        "the gap in the log's README.",
    ),
    _rule(
        "ADR-TITLE-MISSING", Severity.MEDIUM, "Record has no title heading.",
        "Start the record with its number and a short sentence-case title, for example "
        "`# 4. Use db schema per module`.",
    ),
    _rule(
        "ADR-HEADING-MISMATCH", Severity.MEDIUM,
        "Title heading number differs from the file number.",
        "Make the heading number equal to the file number so references stay unambiguous.",
    ),
    _rule(
        "ADR-HEADING-FORMAT", Severity.LOW, "Title heading is not in the `N. Title` form.",
        "Write the title heading as the record number, a dot and a short sentence-case "
        "title.",
    ),
    _rule(
        "ADR-DATE-MISSING", Severity.MEDIUM, "Record has no date.",
        "Add `Date: YYYY-MM-DD` with the day the decision was made.",
    ),
    _rule(
        "ADR-DATE-INVALID", Severity.MEDIUM, "Record date is not an ISO date (YYYY-MM-DD).",
        "Write the date in ISO form so records sort and compare reliably.",
    ),
    _rule(
        "ADR-DATE-ORDER", Severity.LOW, "Record is dated before the previous record.",
        "Number records in the order decisions are made; when an old decision is logged "
        "late, say so in its text instead of renumbering.",
        added=True,
    ),
    _rule(
        "ADR-SECTION-MISSING", Severity.MEDIUM, "Record lacks a required section.",
        "Every record states the Problem (or Context) that triggered it, the Decision and "
        "its Consequences.",
    ),
    _rule(
        "ADR-SECTION-EMPTY", Severity.MEDIUM, "A required section is empty.",
        "Fill in the section: the triggering problem, what was decided and what follows "
        "from it.",
    ),
    _rule(
        "ADR-NO-CONS", Severity.LOW, "Consequences list no downsides.",
        "List the cons as well as the pros: every decision has a cost, and hiding it hides "
        "the trade-off.",
        confidence="medium",
    ),
    _rule(
        "ADR-NO-ALTERNATIVES", Severity.LOW, "Record lists no considered alternatives.",
        "Add each option that was discussed and why it was rejected, so the question is not "
        "reopened later.",
    ),
    _rule(
        "ADR-BAD-SUPERSEDES", Severity.MEDIUM,
        "Supersedes points at a missing or newer record.",
        "Point Supersedes at an existing, older record number; never edit the old record.",
        added=True,
    ),
    _rule(
        "ADR-EDITED", Severity.MEDIUM, "Record was edited after its first commit.",
        "Records are immutable: revert the edit and add a new record that supersedes this "
        "one (`pa adr supersede N \"<title>\"`). Typo-size fixes are tolerated.",
        confidence="medium", added=True,
    ),
    _rule(
        "ADR-NO-DRIVER-REF", Severity.INFO,
        "Record references no architectural driver id (FR-, QA-, TC-, BC-).",
        "Name the drivers that forced the decision (`Drivers: QA-1, FR-2`) so it can be "
        "re-checked when they change.",
        step=1, added=True,
    ),
    _rule(
        "ADR-UNKNOWN-DRIVER", Severity.LOW,
        "Record references a driver id missing from the drivers register.",
        "Use ids from the drivers register or add the missing driver there.",
        step=1, added=True,
    ),
    _rule(
        "ADR-UNREADABLE", Severity.LOW, "Record could not be read as text.",
        "Store records as UTF-8 text files smaller than 1 MB.",
        added=True,
    ),
)  # fmt: skip
"""Every rule ``pa adr lint`` can report."""

RULE: Mapping[str, Rule] = rule_table(RULES)
"""Rules by id."""


def _no_history() -> Mapping[str, tuple[str, str]]:
    """Return an empty read-only history (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


@dataclass(frozen=True)
class LintOptions:
    """Lint switches and inputs gathered by the I/O edge.

    Attributes:
        strict_book: Enforce the book's naming strictly and skip plugin-added checks.
        known_drivers: Driver ids from the drivers register, or ``None`` when absent.
        history: File name → (first committed text, current text) for the
            immutability check; empty when ``--git-immutability`` is off.
        max_typo_chars: Changed characters tolerated by the immutability check.
    """

    strict_book: bool = False
    known_drivers: frozenset[str] | None = None
    history: Mapping[str, tuple[str, str]] = field(default_factory=_no_history)
    max_typo_chars: int = MAX_TYPO_CHARS


@dataclass(frozen=True)
class _Ctx:
    """Shared inputs of the record checks."""

    directory: str
    options: LintOptions
    numbers: frozenset[int]

    def path(self, record: AdrRecord) -> str:
        """Return a record's display path.

        Args:
            record: Record.

        Returns:
            ``<directory>/<file>`` (or the file name at the root).
        """
        return f"{self.directory}/{record.filename}" if self.directory else record.filename


def is_error(finding: Finding) -> bool:
    """Tell whether a finding fails the lint (MEDIUM or worse).

    Args:
        finding: Finding.

    Returns:
        ``True`` for errors, ``False`` for warnings.
    """
    return at_least(finding.severity, Severity.MEDIUM)


# --- per-record checks --------------------------------------------------------------------


def _filename(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check the ``NNNN-kebab-title.(md|adoc|txt)`` convention.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    if not record.strict_filename:
        severity = Severity.MEDIUM if ctx.options.strict_book else None
        yield RULE["ADR-FILENAME"].at(ctx.path(record), evidence=record.filename, severity=severity)


def _title(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check the ``N. Title`` heading and that its number matches the file.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    path, line = ctx.path(record), record.heading_line
    if line is None:
        yield RULE["ADR-TITLE-MISSING"].at(path)
    elif record.heading_number is None:
        severity = Severity.MEDIUM if ctx.options.strict_book else None
        message = "Title heading has no record number."
        yield RULE["ADR-HEADING-FORMAT"].at(path, line, message=message, severity=severity)
    elif record.number and record.heading_number != record.number:
        message = (
            f"Heading number {record.heading_number} differs from file number {record.number}."
        )
        yield RULE["ADR-HEADING-MISMATCH"].at(path, line, message=message)
    elif ctx.options.strict_book and not record.book_heading:
        yield RULE["ADR-HEADING-FORMAT"].at(path, line, severity=Severity.MEDIUM)


def _date(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check that the record carries a valid ISO date.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    if record.date is None:
        yield RULE["ADR-DATE-MISSING"].at(ctx.path(record), record.heading_line)
    elif record.iso_date is None:
        yield RULE["ADR-DATE-INVALID"].at(ctx.path(record), record.date_line, evidence=record.date)


def _sections(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check the required sections exist and are filled in.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    for key, name in REQUIRED_SECTIONS:
        section = record.section(key)
        if section is None:
            message = f"Record has no {name} section."
            yield RULE["ADR-SECTION-MISSING"].at(
                ctx.path(record), record.heading_line, key=key, message=message
            )
        elif not section.text:
            message = f"The {section.name} section is empty."
            yield RULE["ADR-SECTION-EMPTY"].at(
                ctx.path(record), section.line, key=key, message=message
            )


def _cons_and_alternatives(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Warn when a record hides its downsides or its rejected options.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    consequences = record.section("consequences")
    if consequences is not None and consequences.text and record.cons_evidence == "none":
        yield RULE["ADR-NO-CONS"].at(ctx.path(record), consequences.line)
    alternatives = record.section("alternatives")
    if alternatives is None or not alternatives.items:
        line = alternatives.line if alternatives else record.heading_line
        yield RULE["ADR-NO-ALTERNATIVES"].at(ctx.path(record), line)


def _supersedes(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check ``Supersedes`` targets exist and are older.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    for target in record.supersedes:
        if target not in ctx.numbers:
            message = f"Supersedes ADR-{target:04d}, which does not exist."
        elif target >= record.number:
            message = f"Supersedes ADR-{target:04d}, which is not older than this record."
        else:
            continue
        yield RULE["ADR-BAD-SUPERSEDES"].at(
            ctx.path(record), record.heading_line, key=str(target), message=message
        )


def _drivers(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Check driver links (plugin addition; skipped under ``--strict-book``).

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    if ctx.options.strict_book:
        return
    if not record.driver_refs and record.slug != _META_RECORD:
        yield RULE["ADR-NO-DRIVER-REF"].at(ctx.path(record), record.heading_line)
    known = ctx.options.known_drivers
    for driver in record.driver_refs:
        if known is not None and driver not in known:
            message = f"Driver {driver} is not in the drivers register."
            yield RULE["ADR-UNKNOWN-DRIVER"].at(
                ctx.path(record), record.heading_line, key=driver, message=message
            )


def _immutability(record: AdrRecord, ctx: _Ctx) -> Iterator[Finding]:
    """Flag records edited after their first commit beyond typo size.

    Args:
        record: Record.
        ctx: Lint context.

    Yields:
        Findings.
    """
    texts = ctx.options.history.get(record.filename)
    if texts is None:
        return
    changed = edit_size(*texts)
    if changed > ctx.options.max_typo_chars:
        message = (
            f"Record was edited after its first commit ({changed} characters changed, "
            f"more than {ctx.options.max_typo_chars})."
        )
        yield RULE["ADR-EDITED"].at(ctx.path(record), record.heading_line, message=message)


RecordCheck = Callable[[AdrRecord, _Ctx], Iterator[Finding]]

RECORD_CHECKS: tuple[RecordCheck, ...] = (
    _filename,
    _title,
    _date,
    _sections,
    _cons_and_alternatives,
    _supersedes,
    _drivers,
    _immutability,
)
"""Per-record checks, run in order (Registry: add a function to add a check)."""


# --- log-level checks -----------------------------------------------------------------------


def _duplicates(records: Sequence[AdrRecord], ctx: _Ctx) -> Iterator[Finding]:
    """Flag every record after the first that reuses a number.

    Args:
        records: Records.
        ctx: Lint context.

    Yields:
        Findings.
    """
    by_number: defaultdict[int, list[AdrRecord]] = defaultdict(list)
    for record in records:
        if record.number:
            by_number[record.number].append(record)
    for number, group in sorted(by_number.items()):
        first, *rest = sorted(group, key=lambda r: r.filename)
        for record in rest:
            message = f"Number {number} is also used by {first.filename}."
            yield RULE["ADR-DUPLICATE-NUMBER"].at(
                ctx.path(record), key=str(number), message=message
            )


def _missing_numbers(numbers: frozenset[int], limit: int) -> tuple[list[int], int]:
    """Find numbers missing from ``1..max`` without materialising the range.

    Date-style names (``20230415-x.md``) produce huge numbers, so the scan stops after
    ``limit`` listed gaps and counts the rest arithmetically.

    Args:
        numbers: Record numbers (positive).
        limit: Most gaps to list.

    Returns:
        ``(first missing numbers, total missing count)``.
    """
    ordered = sorted(numbers)
    listed: list[int] = []
    expected = 1
    for number in ordered:
        while expected < number and len(listed) < limit:
            listed.append(expected)
            expected += 1
        expected = number + 1
    total = ordered[-1] - len(ordered) if ordered else 0
    return listed, total


def _gaps(_records: Sequence[AdrRecord], ctx: _Ctx) -> Iterator[Finding]:
    """Flag missing numbers between 1 and the highest record number.

    Args:
        _records: Unused; the numbers come from ``ctx``.
        ctx: Lint context.

    Yields:
        At most one finding.
    """
    listed, total = _missing_numbers(ctx.numbers, _MAX_LISTED_GAPS)
    if total:
        more = ", …" if total > len(listed) else ""
        message = f"Record numbers skip {', '.join(str(n) for n in listed)}{more}."
        yield RULE["ADR-NUMBER-GAP"].at(ctx.directory or ".", key="gaps", message=message)


def _date_order(records: Sequence[AdrRecord], ctx: _Ctx) -> Iterator[Finding]:
    """Flag a valid date earlier than the previous (lower-numbered) record's date.

    Comparing neighbours, not a running maximum, keeps one misdated record from
    flagging every record after it.

    Args:
        records: Records.
        ctx: Lint context.

    Yields:
        Findings.
    """
    previous: tuple[date, AdrRecord] | None = None
    for record in sorted(records, key=lambda r: (r.number, r.filename)):
        when = record.iso_date
        if when is None:
            continue
        if previous is not None and when < previous[0]:
            message = (
                f"Dated {when.isoformat()}, before ADR-{previous[1].number:04d} "
                f"({previous[0].isoformat()})."
            )
            yield RULE["ADR-DATE-ORDER"].at(ctx.path(record), record.date_line, message=message)
        previous = (when, record)


LogCheck = Callable[[Sequence[AdrRecord], _Ctx], Iterator[Finding]]

LOG_CHECKS: tuple[LogCheck, ...] = (_duplicates, _gaps, _date_order)
"""Checks over the whole log."""


def _sort_key(finding: Finding) -> tuple[str, int, str, str]:
    """Order findings deterministically (path, line, rule, key).

    Args:
        finding: Finding.

    Returns:
        Sort key.
    """
    location = finding.location
    path = location.path if location else ""
    line = location.line if location and location.line is not None else 0
    return path, line, finding.rule_id, finding.key


def lint(
    records: Sequence[AdrRecord],
    *,
    directory: str,
    exists: bool,
    options: LintOptions | None = None,
) -> tuple[Finding, ...]:
    """Lint a decision log.

    Args:
        records: Parsed records of the log.
        directory: Display path of the log directory (repository-relative, POSIX).
        exists: Whether the directory exists.
        options: Switches and git history.

    Returns:
        Findings sorted by path, line and rule id.
    """
    ctx = _Ctx(
        directory, options or LintOptions(), frozenset(r.number for r in records if r.number)
    )
    if not records:
        message = (
            f"Decision log {directory or '.'} has no records."
            if exists
            else f"No decision log directory ({directory or '.'})."
        )
        return (RULE["ADR-NO-LOG"].at(directory or ".", message=message),)
    findings: list[Finding] = []
    for record in records:
        if not record.readable:
            findings.append(RULE["ADR-UNREADABLE"].at(ctx.path(record)))
            continue
        findings.extend(f for check in RECORD_CHECKS for f in check(record, ctx))
    readable = [r for r in records if r.readable]
    findings.extend(f for check in LOG_CHECKS for f in check(readable, ctx))
    return tuple(sorted(findings, key=_sort_key))


# --- immutability diff ----------------------------------------------------------------------


def _words(text: str) -> list[str]:
    """Split text into words, ignoring status/superseded-by lines.

    Status and ``Superseded by`` lines are the one edit some ADR tools make to old
    records; they are plugin-tolerated metadata, not decision content.

    Args:
        text: Record text.

    Returns:
        Words.
    """
    return [
        w for line in text.splitlines() if not _IGNORABLE_LINE.match(line) for w in line.split()
    ]


def _char_changes(old: str, new: str) -> int:
    """Count characters that differ between two short strings.

    Args:
        old: Old text.
        new: New text.

    Returns:
        ``max(len) - matched`` (or ``max(len)`` for very large blocks).
    """
    longest = max(len(old), len(new))
    if len(old) + len(new) > _CHAR_DIFF_LIMIT:
        return longest
    blocks = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    return longest - sum(block.size for block in blocks)


def edit_size(old: str, new: str) -> int:
    """Measure how much a record changed, ignoring whitespace, reflow and status lines.

    Words are diffed first; each changed word run is then compared character by
    character, so fixing a typo costs one or two characters.

    Args:
        old: First committed text.
        new: Current text.

    Returns:
        Number of changed characters.
    """
    before, after = _words(old), _words(new)
    total = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after).get_opcodes():
        if tag != "equal":
            total += _char_changes(" ".join(before[i1:i2]), " ".join(after[j1:j2]))
    return total


def summarize(findings: Sequence[Finding]) -> tuple[int, int]:
    """Count errors and warnings.

    Args:
        findings: Findings.

    Returns:
        ``(errors, warnings)``.
    """
    errors = sum(1 for f in findings if is_error(f))
    return errors, len(findings) - errors

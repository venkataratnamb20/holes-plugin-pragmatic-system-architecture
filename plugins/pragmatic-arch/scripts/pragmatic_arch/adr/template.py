r"""Record drafts, slugs and the book-format templates (Markdown, AsciiDoc, plain text).

A record is rendered in the book's order: ``N. Title`` heading, Date, then Problem,
Decision, Consequences (Pros and Cons) and Considered alternatives (book Step 7, ADR
format). ``Supersedes`` and ``Drivers`` lines are plugin additions that keep records
traceable without ever editing an older record. Empty sections get TODO placeholders the
parser ignores, so a fresh record lints as "not filled in yet" rather than as content.

Rendering is a Strategy per format (:class:`_Style`); everything here is pure.

Examples:
    >>> filename_for(4, "Use DB schema per module", "adoc")
    '0004-use-db-schema-per-module.adoc'
    >>> slugify("Use C# & Postgres")
    'use-c-sharp-and-postgres'
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import quote

from pragmatic_arch.adr.adl import BOOK_EXTENSIONS, AdrRecord
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.textutil import sanitize_line

__all__ = [
    "FORMATS",
    "MAX_SLUG",
    "MAX_TITLE",
    "AdrDraft",
    "clean_title",
    "draft_of",
    "filename_for",
    "first_record",
    "render",
    "slugify",
]

FORMATS: tuple[str, ...] = BOOK_EXTENSIONS
"""Record formats the plugin can write (``md``, ``adoc``, ``txt``)."""

MAX_SLUG = 60
"""Longest file-name slug (plugin default): keeps paths short on every OS."""

MAX_TITLE = 200
"""Longest accepted title (plugin default)."""

_TRANSLIT: Mapping[str, str] = MappingProxyType(
    {"ß": "ss", "æ": "ae", "ø": "o", "œ": "oe", "ł": "l", "đ": "d", "þ": "th", "ð": "d"}
)
_SYMBOLS = (
    (re.compile(r"(?<=[a-z0-9])#"), " sharp "),
    (re.compile(r"(?<=[a-z0-9])\+\+"), " plus plus "),
    (re.compile(r"&"), " and "),
)
_WORD = re.compile(r"[a-z0-9]+")
_FALLBACK_SLUG = "decision"


@dataclass(frozen=True)
class AdrDraft:
    """Content of a record to render (the parser's view of a record, minus layout).

    Attributes:
        number: Record number.
        title: Short sentence-case title.
        date: ISO date of the decision.
        problem: What triggered the decision.
        decision: What was decided.
        pros: Benefits.
        cons: Costs, risks and limitations.
        alternatives: Rejected options, each with the reason.
        drivers: Driver ids that forced the decision (plugin addition).
        supersedes: Numbers of records this one replaces (plugin addition).
    """

    number: int
    title: str
    date: str
    problem: str = ""
    decision: str = ""
    pros: tuple[str, ...] = ()
    cons: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    drivers: tuple[str, ...] = ()
    supersedes: tuple[int, ...] = ()


def slugify(title: str, *, max_len: int = MAX_SLUG) -> str:
    """Turn a title into a lowercase ASCII kebab-case slug (idempotent, file-system safe).

    Accents are stripped, a few letters are transliterated, ``C#``/``C++``/``&`` become
    words, everything else outside ``[a-z0-9]`` separates words. Long slugs are cut at a
    word boundary when possible. An empty result becomes ``decision`` (capped too).

    Args:
        title: Free-text title.
        max_len: Maximum slug length.

    Returns:
        The slug.
    """
    text = unicodedata.normalize("NFKD", title.lower())
    text = "".join(_TRANSLIT.get(c, c) for c in text if not unicodedata.combining(c))
    for pattern, replacement in _SYMBOLS:
        text = pattern.sub(replacement, text)
    slug = "-".join(_WORD.findall(text.encode("ascii", "ignore").decode("ascii")))
    if len(slug) > max_len:
        cut = slug[:max_len]
        if slug[max_len] != "-" and "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        slug = cut.strip("-")
    return slug or _FALLBACK_SLUG[: max(max_len, 1)]


def clean_title(raw: str) -> str:
    """Normalise a user-supplied title to one safe line.

    Args:
        raw: Title as typed.

    Returns:
        The cleaned title.

    Raises:
        ConfigError: When nothing printable is left.
    """
    title = sanitize_line(raw, max_len=MAX_TITLE)
    if not title:
        raise ConfigError("title: expected a non-empty decision title")
    return title


def _check_format(fmt: str) -> None:
    """Reject formats the plugin cannot write.

    Args:
        fmt: Record format.

    Raises:
        ValueError: For an unknown format.
    """
    if fmt not in FORMATS:
        raise ValueError(f"unknown record format {fmt!r} (choose from {', '.join(FORMATS)})")


def filename_for(number: int, title: str, fmt: str) -> str:
    """Build the book's file name ``NNNN-kebab-title.<ext>``.

    Args:
        number: Record number (zero-padded to four digits).
        title: Title.
        fmt: Record format.

    Returns:
        File name.

    Raises:
        ValueError: For an unknown format.
    """
    _check_format(fmt)
    return f"{number:04d}-{slugify(title)}.{fmt}"


@dataclass(frozen=True)
class _Style:
    """Format-specific syntax (Strategy)."""

    heading: Callable[[int, str], list[str]]
    placeholder: Callable[[str], str]
    link: Callable[[int, str], str]


def _setext(level: int, text: str) -> list[str]:
    """Render a plain-text heading: underlined for levels 1-2, a label below.

    Args:
        level: Heading level.
        text: Heading text.

    Returns:
        Lines.
    """
    if level > 2:
        return [f"{text}:"]
    return [text, ("=" if level == 1 else "-") * max(3, len(text))]


_STYLES: Mapping[str, _Style] = MappingProxyType(
    {
        "md": _Style(
            heading=lambda level, text: [f"{'#' * level} {text}"],
            placeholder=lambda text: f"<!-- TODO: {text} -->",
            link=lambda n, name: f"[ADR-{n:04d}]({quote(name)})",
        ),
        "adoc": _Style(
            heading=lambda level, text: [f"{'=' * level} {text}"],
            placeholder=lambda text: f"// TODO: {text}",
            link=lambda n, name: f"xref:{quote(name)}[ADR-{n:04d}]",
        ),
        "txt": _Style(
            heading=_setext,
            placeholder=lambda text: f"[TODO: {text}]",
            link=lambda n, name: f"ADR-{n:04d} ({name})",
        ),
    }
)

_HINTS: Mapping[str, str] = MappingProxyType(
    {
        "problem": "What issue or force triggered this decision?",
        "decision": "State clearly what the team decided.",
        "pros": "Benefits gained with this decision.",
        "cons": "Costs, risks and limitations accepted with this decision.",
        "alternatives": "Each option discussed, with the reason it was rejected.",
    }
)


def _block(style: _Style, level: int, heading: str, body: list[str]) -> list[str]:
    """Render a heading followed by its body.

    Args:
        style: Format style.
        level: Heading level.
        heading: Heading text.
        body: Body lines.

    Returns:
        Lines including the separating blank lines.
    """
    return ["", *style.heading(level, heading), "", *body]


def _text_or_hint(style: _Style, text: str, hint: str) -> list[str]:
    """Return a text body, or the placeholder when empty.

    Args:
        style: Format style.
        text: Section text.
        hint: Placeholder hint.

    Returns:
        Body lines.
    """
    return text.split("\n") if text else [style.placeholder(hint)]


def _items_or_hint(style: _Style, items: tuple[str, ...], hint: str) -> list[str]:
    """Return a bullet list, or the placeholder when empty.

    Args:
        style: Format style.
        items: Items.
        hint: Placeholder hint.

    Returns:
        Body lines.
    """
    return [f"- {item}" for item in items] if items else [style.placeholder(hint)]


def render(draft: AdrDraft, fmt: str, *, links: Mapping[int, str] | None = None) -> str:
    r"""Render a draft in the book's record format.

    Args:
        draft: Content.
        fmt: ``md``, ``adoc`` or ``txt``.
        links: Record number → file name, used to link superseded records.

    Returns:
        The record text (LF line endings, trailing newline).

    Raises:
        ValueError: For an unknown format.
    """
    _check_format(fmt)
    style = _STYLES[fmt]
    known = links or {}
    lines = [*style.heading(1, f"{draft.number}. {draft.title}"), "", f"Date: {draft.date}"]
    if draft.supersedes:
        refs = (style.link(n, known[n]) if n in known else f"ADR-{n:04d}" for n in draft.supersedes)
        lines += ["", f"Supersedes: {', '.join(refs)}"]
    if draft.drivers:
        lines += ["", f"Drivers: {', '.join(draft.drivers)}"]
    lines += _block(style, 2, "Problem", _text_or_hint(style, draft.problem, _HINTS["problem"]))
    lines += _block(style, 2, "Decision", _text_or_hint(style, draft.decision, _HINTS["decision"]))
    lines += ["", *style.heading(2, "Consequences")]
    lines += _block(style, 3, "Pros", _items_or_hint(style, draft.pros, _HINTS["pros"]))
    lines += _block(style, 3, "Cons", _items_or_hint(style, draft.cons, _HINTS["cons"]))
    lines += _block(
        style,
        2,
        "Considered alternatives",
        _items_or_hint(style, draft.alternatives, _HINTS["alternatives"]),
    )
    return "\n".join(lines) + "\n"


def first_record(date: str) -> AdrDraft:
    """Return record 0001, the decision to keep a decision log (paraphrased).

    Args:
        date: ISO date of the decision.

    Returns:
        The draft for ``0001-record-architecture-decisions``.
    """
    return AdrDraft(
        number=1,
        title="Record architecture decisions",
        date=date,
        problem=(
            "Architecture decisions, small and large, are made all the time and the reasons "
            "behind them fade quickly. Documents kept outside the repository drift out of "
            "date, so later readers cannot tell why the system looks the way it does."
        ),
        decision=(
            "Keep an Architecture Decision Log in this directory, next to the code. Each "
            "architecture decision gets its own numbered file (NNNN-kebab-title) holding a "
            "title, date, problem, decision, consequences (pros and cons) and the "
            "alternatives considered. Records are never edited: a changed decision gets a "
            "new record that supersedes the old one, committed together with the change it "
            "describes."
        ),
        pros=(
            "Decisions and their reasons are versioned with the code they shape.",
            "Newcomers can read the history of the architecture in order.",
            "Short records make it cheap to capture small decisions as well.",
        ),
        cons=(
            "Every decision costs a few minutes of writing.",
            "The log only helps while the team keeps adding to it.",
        ),
        alternatives=(
            "No written record - reasons are forgotten and settled questions get reopened.",
            "A wiki or shared document outside the repository - drifts away from the code.",
            "One large architecture document that is edited in place - loses the history "
            "of why decisions changed.",
        ),
    )


def draft_of(record: AdrRecord) -> AdrDraft:
    """Extract the renderable content of a parsed record (inverse of :func:`render`).

    Args:
        record: Parsed record.

    Returns:
        The draft; the heading number wins over the file number.
    """
    return AdrDraft(
        number=record.heading_number or record.number,
        title=record.title,
        date=record.date or "",
        problem=record.text("problem"),
        decision=record.text("decision"),
        pros=record.items("pros"),
        cons=record.items("cons"),
        alternatives=record.items("alternatives"),
        drivers=record.drivers,
        supersedes=record.supersedes,
    )

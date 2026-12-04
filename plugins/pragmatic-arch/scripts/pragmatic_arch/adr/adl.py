r"""Pure model and parser of the Architecture Decision Log (book Step 7, ADL).

The book keeps one immutable, numbered record per architecture decision in an in-repo
folder. A record has a title heading ``N. Title``, a date, a problem, the decision, its
consequences (pros *and* cons) and, recommended, the alternatives considered. Real logs
drift from that shape (Nygard ``Context``/``Status`` sections, ``ADR-0003:`` headings,
list-style metadata, AsciiDoc or plain text), so :func:`parse_record` is a tolerant,
line-based scanner (linear time, no backtracking-prone patterns) that maps aliases to
canonical section keys and never raises.

Nothing here touches the file system: ``store`` reads files and hands their text in.

Examples:
    >>> rec = parse_record("# 2. Use one project\n\nDate: 2023-04-15\n", "0002-use-one-project.md")
    >>> rec.number, rec.title, rec.date
    (2, 'Use one project', '2023-04-15')
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

__all__ = [
    "BOOK_EXTENSIONS",
    "META_KEYS",
    "RECORD_EXTENSIONS",
    "SECTION_ALIASES",
    "AdrRecord",
    "BodyLine",
    "ConsEvidence",
    "FileName",
    "Section",
    "canonical_key",
    "is_record_name",
    "parse_driver_ids",
    "parse_filename",
    "parse_record",
    "parse_refs",
]

BOOK_EXTENSIONS: tuple[str, ...] = ("md", "adoc", "txt")
"""Record formats the plugin writes (the book allows any; its figures use AsciiDoc)."""

RECORD_EXTENSIONS: frozenset[str] = frozenset(
    {"md", "markdown", "adoc", "asciidoc", "asc", "txt", "text", "rst", "org", ""}
)
"""Extensions recognised as records when a numbered file sits in the log directory."""

_ADOC_EXTENSIONS = frozenset({"adoc", "asciidoc", "asc"})
_MD_EXTENSIONS = frozenset({"md", "markdown"})

SECTION_ALIASES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "problem": (
            "problem", "problem description", "context", "problem statement",
            "context and problem statement", "context and problem",
        ),
        "decision": ("decision", "decision outcome"),
        "consequences": ("consequences",),
        "pros": ("pros", "positive consequences", "positive", "benefits", "advantages"),
        "cons": (
            "cons", "negative consequences", "negative", "drawbacks", "downsides",
            "disadvantages", "trade-offs", "tradeoffs",
        ),
        "alternatives": (
            "considered alternatives", "alternatives", "alternatives considered",
            "considered options", "options considered", "possible solutions", "options",
        ),
        "date": ("date",),
        "status": ("status",),
        "supersedes": ("supersedes",),
        "superseded_by": ("superseded by", "superseded-by"),
        "drivers": ("drivers", "driver", "architectural drivers", "related drivers"),
    }
)  # fmt: skip
"""Canonical section key → accepted heading/label spellings (normalised, lowercase)."""

META_KEYS: frozenset[str] = frozenset({"date", "status", "supersedes", "superseded_by", "drivers"})
"""Keys that may also appear as ``Key: value`` metadata lines."""

_ALIAS_TO_KEY: Mapping[str, str] = MappingProxyType(
    {alias: key for key, aliases in SECTION_ALIASES.items() for alias in aliases}
)
RECORD_NUMBER = "[0-9]{4,15}"
"""ASCII record number of a canonical file name (shared with the hooks)."""
STRICT_FILENAME_PATTERN = rf"^({RECORD_NUMBER})-([a-z0-9]+(?:-[a-z0-9]+)*)\.(?:md|adoc|txt)$"
"""Canonical record file name ``NNNN-kebab-title.md``: number and slug are groups 1 and 2."""
_STRICT_FILENAME = re.compile(STRICT_FILENAME_PATTERN)
_NUMBERED_STEM = re.compile(r"^([0-9]{1,15})(?:[-_ .]+(.*))?$", re.DOTALL)
_MD_ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*?)(?:[ \t]+#+)?[ \t]*$")
_ADOC_ATX = re.compile(r"^(={1,6})[ \t]+(\S.*?)[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(={3,}|-{3,})[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_ADOC_DELIMITER = re.compile(r"^(-{4,}|\.{4,}|\+{4,})[ \t]*$")
_TODO = re.compile(r"^\[TODO:.*\]$")
_BULLET = re.compile(r"^(?:[-*+\u2022]|[0-9]{1,3}[.)]|\*{2,5}|\.{1,5})[ \t]+(.*)$")
_UNORDERED_ITEM = re.compile(r"^[-*+\u2022][ \t]")
_LEADING_LIST = re.compile(r"^(?:>[ \t]*)*(?:[-*+][ \t]+)?")
_LABEL = re.compile(
    r"^[*_]{0,2}(?P<label>[A-Za-z][A-Za-z0-9 /-]{0,40}?)[*_]{0,2}[ \t]*:[*_ \t]*(?P<value>.*)$"
)
_EMPHASIS_LABEL = re.compile(r"^(\*\*|__)(?P<label>[A-Za-z][A-Za-z0-9 /-]{0,40})(?:\1)$")
_HEADING_NUMBER = re.compile(
    r"^(?:ADR[-_ ]?)?([0-9]{1,15})(?![0-9])[ \t]*[.:)\u2013\u2014-]?[ \t]+(\S.*)$", re.I
)
_BOOK_HEADING = re.compile(r"^[0-9]+\.[ \t]+\S")
_SECTION_NUMBERING = re.compile(r"^[0-9]+(?:\.[0-9]+)*[.)]?[ \t]+")
_ISO_DATE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?![0-9])")
_FILE_REF = re.compile(
    r"(?<![\w-])([0-9]{1,15})-[\w.-]*?\.(?:md|markdown|adoc|asciidoc|asc|txt|text|rst|org)\b", re.I
)
_ADR_REF = re.compile(r"(?<!\w)adr[-_ #]?0*([0-9]{1,15})(?![0-9])", re.I)
_BARE_REF = re.compile(r"(?<![\w.#-])#?0*([0-9]{1,6})(?![\w-])")
_DRIVER_ID = re.compile(r"(?<![\w-])((?:FR|QA|TC|BC)-[0-9]{1,9})(?!\w)")
# Plugin heuristic (added): words that usually introduce a downside when a record lists
# consequences without separate Pros/Cons headings (the book asks for both).
_NEGATIVE_CUE = re.compile(
    r"\b(?:cons?|drawbacks?|downsides?|negative(?:ly)?|risks?|risky|costs?|costly|expensive"
    r"|harder|hard|difficult(?:y|ies)?|complex(?:ity)?|complicated|overhead|slow(?:er)?"
    r"|lose|loses|losing|loss|lack(?:s|ing)?|cannot|can't|must|require[sd]?|requiring"
    r"|need(?:s|ed)? to|may|might|could|however|but|although|though|trade-?offs?|worse"
    r"|increase[sd]?|limit(?:s|ed|ations?)?|manual(?:ly)?|more (?:work|effort|code|time)"
    r"|less)\b",
    re.I,
)
_PROS_CONS_LEVEL = 8
_LABEL_LEVEL = 7

ConsEvidence = Literal["explicit", "implicit", "none"]
"""How a record shows its downsides: a Cons section, cue words, or not at all."""


@dataclass(frozen=True)
class FileName:
    """Parts of a numbered record file name.

    Attributes:
        number: Leading number (``0`` when the name has none).
        slug: Text between the number and the extension.
        ext: Extension without the dot (may be empty).
        strict: Whether the name matches ``NNNN-kebab-title.(md|adoc|txt)``.
    """

    number: int
    slug: str
    ext: str
    strict: bool


@dataclass(frozen=True)
class BodyLine:
    """One line of a section body.

    Attributes:
        number: 1-based line number in the file.
        text: Line text (stripped, except inside code blocks); empty for blank lines.
        code: Whether the line sits inside a fenced/listing block.
    """

    number: int
    text: str
    code: bool = False


@dataclass(frozen=True)
class Section:
    """A heading (or ``Label:`` pseudo-heading) and the content below it.

    Attributes:
        key: Canonical key from :data:`SECTION_ALIASES`, or ``None`` when unknown.
        name: Heading text as written (cleaned).
        level: Heading level (1-6 headings, 7 labels, 8 Pros/Cons labels).
        line: 1-based line of the heading.
        lines: Body lines, including nested sub-sections (their headings become blanks).
    """

    key: str | None
    name: str
    level: int
    line: int
    lines: tuple[BodyLine, ...] = ()

    @property
    def text(self) -> str:
        """Return the body as text with blank runs collapsed and ends trimmed.

        Returns:
            Body text (``""`` when the section has no content).
        """
        out: list[str] = []
        for body in self.lines:
            if body.text or (out and out[-1]):
                out.append(body.text)
        while out and not out[-1]:
            out.pop()
        return "\n".join(out)

    @property
    def items(self) -> tuple[str, ...]:
        """Split the body into list items (bullets, numbered items or paragraphs).

        Returns:
            Item texts; continuation lines are joined with a space.
        """
        items: list[str] = []
        open_item = False
        for body in self.lines:
            if not body.text:
                open_item = False
                continue
            bullet = _BULLET.match(body.text.strip())
            if bullet:
                items.append(bullet.group(1).strip())
                open_item = True
            elif open_item:
                items[-1] = f"{items[-1]} {body.text.strip()}".strip()
            else:
                items.append(body.text.strip())
                open_item = True
        return tuple(item for item in items if item)


@dataclass(frozen=True)
class AdrRecord:
    """A parsed decision record.

    Attributes:
        filename: File name (no directory).
        number: Number from the file name (``0`` when absent).
        slug: Title part of the file name.
        ext: Extension (lowercase, no dot).
        strict_filename: Whether the name follows ``NNNN-kebab-title.(md|adoc|txt)``.
        title: Title text without its number (falls back to the slug).
        heading_number: Number written in the title heading, if any.
        heading_line: Line of the title heading, if any.
        book_heading: Whether the heading has the book's ``N. Title`` form.
        date: Raw date value, if any.
        date_line: Line of the date value, if any.
        status: Optional status value (never required: the book has no status field).
        sections: Sections in document order (the title heading excluded).
        supersedes: Record numbers this record replaces.
        superseded_by: Record numbers declared to replace this one.
        drivers: Driver ids declared in ``Drivers`` metadata or section.
        driver_refs: Every driver id mentioned outside code and comments.
        readable: ``False`` when the file could not be read as text.
    """

    filename: str
    number: int
    slug: str
    ext: str
    strict_filename: bool
    title: str
    heading_number: int | None = None
    heading_line: int | None = None
    book_heading: bool = False
    date: str | None = None
    date_line: int | None = None
    status: str | None = None
    sections: tuple[Section, ...] = ()
    supersedes: tuple[int, ...] = ()
    superseded_by: tuple[int, ...] = ()
    drivers: tuple[str, ...] = ()
    driver_refs: tuple[str, ...] = ()
    readable: bool = True

    def section(self, key: str) -> Section | None:
        """Return the first section with a canonical key.

        Args:
            key: Canonical key (``problem``, ``decision``, ``cons`` ...).

        Returns:
            The section or ``None``.
        """
        return next((s for s in self.sections if s.key == key), None)

    def text(self, key: str) -> str:
        """Return the body text of the first section with a key.

        Args:
            key: Canonical key.

        Returns:
            Text, or ``""`` when the section is missing or empty.
        """
        found = self.section(key)
        return found.text if found else ""

    def items(self, key: str) -> tuple[str, ...]:
        """Return the list items of the first section with a key.

        Args:
            key: Canonical key.

        Returns:
            Items, or ``()`` when the section is missing.
        """
        found = self.section(key)
        return found.items if found else ()

    @property
    def iso_date(self) -> dt.date | None:
        """Return the date when it is a valid ISO ``YYYY-MM-DD`` value.

        Returns:
            The date, or ``None`` when missing or invalid.
        """
        match = _ISO_DATE.match((self.date or "").strip())
        if not match:
            return None
        try:
            return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None

    @property
    def cons_evidence(self) -> ConsEvidence:
        """Tell how the record states its downsides.

        ``explicit``: a non-empty Cons section/label. ``implicit``: no Pros/Cons split but
        the consequences contain cue words (plugin heuristic). ``none`` otherwise.

        Returns:
            The evidence level.
        """
        if self.section("cons") is not None:
            return "explicit" if self.text("cons") else "none"
        if self.section("pros") is not None:
            return "none"
        consequences = self.text("consequences")
        return "implicit" if _NEGATIVE_CUE.search(consequences) else "none"


# --- names and references -----------------------------------------------------------------


def parse_filename(name: str) -> FileName | None:
    """Split a numbered record file name.

    Args:
        name: File name without directory.

    Returns:
        The parts, or ``None`` when the name does not start with a number.

    Examples:
        >>> parse_filename("0004-use-db-schema-per-module.adoc")
        FileName(number=4, slug='use-db-schema-per-module', ext='adoc', strict=True)
    """
    stem, dot, ext = name.rpartition(".")
    if not dot or not ext.isalnum() or not stem:
        stem, ext = name, ""
    match = _NUMBERED_STEM.match(stem)
    if not match:
        return None
    return FileName(
        number=int(match.group(1)),
        slug=match.group(2) or "",
        ext=ext,
        strict=bool(_STRICT_FILENAME.match(name)),
    )


def is_record_name(name: str) -> bool:
    """Tell whether a file in the log directory is a decision record.

    Number ``0`` is the conventional template slot and is not a record; images and
    other attachments are skipped by extension.

    Args:
        name: File name without directory.

    Returns:
        ``True`` for numbered text files with a number above zero.
    """
    parsed = parse_filename(name)
    return parsed is not None and parsed.number > 0 and parsed.ext.lower() in RECORD_EXTENSIONS


def _ordered_unique(values: Iterable[tuple[int, int]]) -> tuple[int, ...]:
    """Order ``(position, number)`` pairs by position and drop duplicates and zeros.

    Args:
        values: Pairs of text position and number.

    Returns:
        Unique positive numbers in position order.
    """
    seen: dict[int, None] = {}
    for _, number in sorted(values):
        if number > 0:
            seen.setdefault(number, None)
    return tuple(seen)


def parse_refs(text: str) -> tuple[int, ...]:
    """Extract referenced record numbers from a ``Supersedes``-style value.

    Explicit references (record file names, ``ADR-N``) win; bare numbers are used only
    when there are none, so link texts such as ``3. Use 2 DBs`` add no false numbers.

    Args:
        text: Value text.

    Returns:
        Unique positive numbers in order of appearance.

    Examples:
        >>> parse_refs("[ADR-0003](0003-use-x.md), ADR-0004")
        (3, 4)
    """
    explicit = [(m.start(), int(m.group(1))) for m in _FILE_REF.finditer(text)]
    explicit += [(m.start(), int(m.group(1))) for m in _ADR_REF.finditer(text)]
    if explicit:
        return _ordered_unique(explicit)
    return _ordered_unique((m.start(), int(m.group(1))) for m in _BARE_REF.finditer(text))


def parse_driver_ids(text: str) -> tuple[str, ...]:
    """Extract driver ids (``FR-``, ``QA-``, ``TC-``, ``BC-``; book Step 1 groups).

    Args:
        text: Any text.

    Returns:
        Unique ids in order of appearance.
    """
    return tuple(dict.fromkeys(_DRIVER_ID.findall(text)))


def canonical_key(heading: str) -> str | None:
    """Map a heading or label text to its canonical section key.

    Section numbering (``2.1``), emphasis, code ticks and a trailing colon are ignored.

    Args:
        heading: Heading or label text.

    Returns:
        The key, or ``None`` for unknown headings.
    """
    text = heading.replace("*", "").replace("`", "").replace("_", " ").strip()
    text = _SECTION_NUMBERING.sub("", text).rstrip(":").strip().lower()
    return _ALIAS_TO_KEY.get(" ".join(text.split()))


# --- scanner ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Heading:
    """A heading token."""

    level: int
    text: str
    line: int
    key: str | None
    label: bool = False
    inline: str = ""


@dataclass(frozen=True)
class _Meta:
    """A ``Key: value`` metadata token."""

    key: str
    value: str
    line: int


_Token = _Heading | _Meta | BodyLine


def _label(line: str) -> tuple[str, str] | None:
    """Recognise ``Label: value`` and ``**Label**`` lines whose label is a known alias.

    Args:
        line: Stripped line.

    Returns:
        ``(key, inline value)`` or ``None``.
    """
    text = _LEADING_LIST.sub("", line, count=1)
    match = _LABEL.match(text) or _EMPHASIS_LABEL.match(text)
    if not match:
        return None
    key = canonical_key(match.group("label"))
    if key is None:
        return None
    value = match.groupdict().get("value") or ""
    return key, value.strip().strip("*_").strip()


@dataclass
class _Scanner:
    """Line classifier (Pipeline stage 1): text → headings, metadata and body lines."""

    lines: list[str]
    ext: str
    tokens: list[_Token] = field(default_factory=list)

    @property
    def adoc(self) -> bool:
        """Return whether the record is AsciiDoc."""
        return self.ext in _ADOC_EXTENSIONS

    def run(self) -> list[_Token]:
        """Classify every line.

        Returns:
            Tokens in document order (comments dropped).
        """
        index = self._front_matter()
        while index < len(self.lines):
            index = self._step(index)
        return self.tokens

    def _front_matter(self) -> int:
        """Read YAML front matter (``---`` … ``---``) as metadata only.

        Returns:
            Index of the first line after the front matter.
        """
        if self.adoc or not self.lines or self.lines[0].strip() != "---":
            return 0
        for index in range(1, len(self.lines)):
            stripped = self.lines[index].strip()
            if stripped in {"---", "..."}:
                return index + 1
            self._meta_only(stripped, index + 1)
        return len(self.lines)

    def _meta_only(self, stripped: str, number: int) -> None:
        """Record a metadata token when a front-matter line holds one.

        Args:
            stripped: Stripped line.
            number: 1-based line number.
        """
        found = _label(stripped)
        if found and found[0] in META_KEYS and found[1]:
            self.tokens.append(_Meta(found[0], found[1], number))

    def _skip_block(self, start: int, closes: re.Pattern[str]) -> int:
        """Emit lines up to a closing delimiter as code lines.

        Args:
            start: Index of the opening delimiter.
            closes: Pattern matching the closing line.

        Returns:
            Index after the closing line (or the end of the text).
        """
        self.tokens.append(BodyLine(start + 1, self.lines[start].rstrip(), code=True))
        for index in range(start + 1, len(self.lines)):
            self.tokens.append(BodyLine(index + 1, self.lines[index].rstrip(), code=True))
            if closes.match(self.lines[index]):
                return index + 1
        return len(self.lines)

    def _skip_comment(self, start: int, end_marker: str, *, same_line: bool) -> int:
        """Drop a (possibly multi-line) comment.

        Args:
            start: Index of the opening line.
            end_marker: Text closing the comment.
            same_line: Whether the opening line itself may close the comment.

        Returns:
            Index after the comment.
        """
        opening = self.lines[start].strip()
        if same_line and end_marker in opening[4:]:
            return start + 1
        for index in range(start + 1, len(self.lines)):
            closing = self.lines[index]
            if (end_marker in closing) if same_line else closing.strip() == end_marker:
                return index + 1
        return len(self.lines)

    def _block(self, index: int, stripped: str) -> int | None:
        """Handle code blocks and comments starting at a line.

        Args:
            index: Line index.
            stripped: Stripped line.

        Returns:
            The next index when a block was consumed, else ``None``.
        """
        raw = self.lines[index]
        fence = _FENCE.match(raw)
        if fence:
            marker = fence.group(1)
            closes = re.compile(rf"^ {{0,3}}{re.escape(marker[0])}{{{len(marker)},}}[ \t]*$")
            return self._skip_block(index, closes)
        if self.adoc and _ADOC_DELIMITER.match(stripped):
            return self._skip_block(index, re.compile(rf"^{re.escape(stripped)}[ \t]*$"))
        if stripped.startswith("<!--"):
            return self._skip_comment(index, "-->", same_line=True)
        if self.adoc and stripped == "////":
            return self._skip_comment(index, "////", same_line=False)
        if (self.adoc and stripped.startswith("//")) or _TODO.match(stripped):
            return index + 1
        return None

    def _atx(self, raw: str) -> tuple[int, str] | None:
        """Match an ATX-style heading for the record's format.

        Args:
            raw: Line.

        Returns:
            ``(level, text)`` or ``None``.
        """
        match = _MD_ATX.match(raw)
        if match is None and self.ext not in _MD_EXTENSIONS:
            match = _ADOC_ATX.match(raw)
        return (len(match.group(1)), match.group(2)) if match else None

    def _setext(self, index: int, stripped: str) -> int | None:
        """Match a setext heading (text line underlined with ``===`` or ``---``).

        Args:
            index: Line index.
            stripped: Stripped line.

        Returns:
            The heading level, or ``None``.
        """
        if self.adoc or index + 1 >= len(self.lines) or _UNORDERED_ITEM.match(stripped):
            return None
        underline = _SETEXT.match(self.lines[index + 1])
        if underline is None:
            return None
        return 1 if underline.group(1).startswith("=") else 2

    def _step(self, index: int) -> int:
        """Classify the line at ``index``.

        Args:
            index: Line index.

        Returns:
            Index of the next unprocessed line.
        """
        raw = self.lines[index]
        stripped = raw.strip()
        number = index + 1
        consumed = self._block(index, stripped)
        if consumed is not None:
            return consumed
        if not stripped:
            self.tokens.append(BodyLine(number, ""))
            return index + 1
        atx = self._atx(raw)
        if atx is not None:
            self.tokens.append(_Heading(atx[0], atx[1], number, canonical_key(atx[1])))
            return index + 1
        setext = self._setext(index, stripped)
        if setext is not None:
            self.tokens.append(_Heading(setext, stripped, number, canonical_key(stripped)))
            return index + 2
        self._content(stripped, number)
        return index + 1

    def _content(self, stripped: str, number: int) -> None:
        """Classify a non-heading line as metadata, a label heading or body text.

        Args:
            stripped: Stripped line.
            number: 1-based line number.
        """
        found = _label(stripped)
        if found is None:
            self.tokens.append(BodyLine(number, stripped))
            return
        key, value = found
        if key in META_KEYS and value:
            self.tokens.append(_Meta(key, value, number))
            return
        level = _PROS_CONS_LEVEL if key in {"pros", "cons"} else _LABEL_LEVEL
        self.tokens.append(_Heading(level, stripped, number, key, label=True, inline=value))


# --- record assembly (Pipeline stage 2) -----------------------------------------------------


def _section_lines(tokens: list[_Token], start: int, heading: _Heading) -> tuple[BodyLine, ...]:
    """Collect the body of a section, including nested sub-sections.

    Args:
        tokens: All tokens.
        start: Index of the section's heading token.
        heading: The heading.

    Returns:
        Body lines (nested headings become blank lines plus their inline value).
    """
    lines: list[BodyLine] = []
    if heading.inline:
        lines.append(BodyLine(heading.line, heading.inline))
    for token in tokens[start + 1 :]:
        if isinstance(token, _Heading):
            if token.level <= heading.level:
                break
            lines.append(BodyLine(token.line, ""))
            if token.inline:
                lines.append(BodyLine(token.line, token.inline))
        elif isinstance(token, BodyLine):
            lines.append(token)
    return tuple(lines)


def _title_from_slug(slug: str, fallback: str) -> str:
    """Turn a file slug into a readable title.

    Args:
        slug: File-name slug.
        fallback: Text used when the slug is empty.

    Returns:
        Sentence-case title.
    """
    words = " ".join(slug.replace("-", " ").replace("_", " ").split())
    return (words[:1].upper() + words[1:]) if words else fallback


def _first_content(section: Section | None) -> tuple[str, int] | None:
    """Return the first non-blank body line of a section.

    Args:
        section: Section or ``None``.

    Returns:
        ``(text, line)`` or ``None``.
    """
    if section is None:
        return None
    return next(((b.text, b.number) for b in section.lines if b.text), None)


def _values(
    metas: list[_Meta], sections: tuple[Section, ...], key: str
) -> Iterator[tuple[int, str]]:
    """Yield ``(line, text)`` for a key from metadata lines and same-key sections.

    Args:
        metas: Metadata tokens.
        sections: Sections.
        key: Canonical key.

    Yields:
        Line numbers and texts in document order.
    """
    found = [(m.line, m.value) for m in metas if m.key == key]
    for section in sections:
        if section.key == key:
            found += [(b.number, b.text) for b in section.lines if b.text and not b.code]
    yield from sorted(found)


def _numbers(pairs: Iterable[tuple[int, str]]) -> tuple[int, ...]:
    """Collect record references from several values, unique, in order.

    Args:
        pairs: ``(line, text)`` pairs in document order.

    Returns:
        Unique numbers.
    """
    return tuple(dict.fromkeys(n for _, text in pairs for n in parse_refs(text)))


def _title_fields(heading: _Heading | None) -> tuple[str | None, int | None, int | None, bool]:
    """Derive title text, heading number, heading line and form from the title heading.

    Args:
        heading: Title heading or ``None``.

    Returns:
        ``(title or None, heading number, heading line, book form)``.
    """
    if heading is None:
        return None, None, None, False
    numbered = _HEADING_NUMBER.match(heading.text)
    if numbered is None:
        return heading.text, None, heading.line, False
    book = bool(_BOOK_HEADING.match(heading.text))
    return numbered.group(2).strip(), int(numbered.group(1)), heading.line, book


def _is_title(heading: _Heading) -> bool:
    """Tell whether a heading can be the record title.

    Unknown headings qualify; so does a numbered level-1 heading even when its text
    reads like a section name (a decision titled ``2. Options``).

    Args:
        heading: Heading token.

    Returns:
        ``True`` for title candidates.
    """
    if heading.label:
        return False
    return heading.key is None or (heading.level == 1 and bool(_HEADING_NUMBER.match(heading.text)))


def _driver_refs(tokens: list[_Token]) -> tuple[str, ...]:
    """Collect driver ids mentioned anywhere outside code and comments.

    Args:
        tokens: All tokens.

    Returns:
        Unique ids in order of appearance.
    """
    texts: list[str] = []
    for token in tokens:
        if isinstance(token, _Heading):
            texts.append(token.text)
        elif isinstance(token, _Meta):
            texts.append(token.value)
        elif not token.code:
            texts.append(token.text)
    return parse_driver_ids("\n".join(texts))


def parse_record(text: str, filename: str) -> AdrRecord:
    """Parse one decision record (Markdown, AsciiDoc or plain text).

    Args:
        text: File content.
        filename: File name (the extension selects AsciiDoc/Markdown rules).

    Returns:
        The parsed record; never raises.
    """
    name = parse_filename(filename)
    stem, _, ext = filename.rpartition(".")
    parts = name or FileName(0, stem or filename, ext if stem else "", strict=False)
    normalised = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    tokens = _Scanner(normalised.split("\n"), parts.ext.lower()).run()
    headings = [(i, t) for i, t in enumerate(tokens) if isinstance(t, _Heading)]
    title = next((t for _, t in headings if _is_title(t)), None)
    sections = tuple(
        Section(h.key, h.text, h.level, h.line, _section_lines(tokens, i, h))
        for i, h in headings
        if h is not title
    )
    metas = [t for t in tokens if isinstance(t, _Meta)]
    dated = _meta_or_section(metas, sections, "date")
    status = _meta_or_section(metas, sections, "status")
    title_text, heading_number, heading_line, book = _title_fields(title)
    return AdrRecord(
        filename=filename,
        number=parts.number,
        slug=parts.slug,
        ext=parts.ext.lower(),
        strict_filename=parts.strict,
        title=title_text or _title_from_slug(parts.slug, filename),
        heading_number=heading_number,
        heading_line=heading_line,
        book_heading=book,
        date=dated[0] if dated else None,
        date_line=dated[1] if dated else None,
        status=status[0] if status else None,
        sections=sections,
        supersedes=_numbers(_values(metas, sections, "supersedes")),
        superseded_by=_numbers(_values(metas, sections, "superseded_by")),
        drivers=tuple(
            dict.fromkeys(
                d for _, v in _values(metas, sections, "drivers") for d in parse_driver_ids(v)
            )
        ),
        driver_refs=_driver_refs(tokens),
    )


def _meta_or_section(
    metas: list[_Meta], sections: tuple[Section, ...], key: str
) -> tuple[str, int] | None:
    """Return a single-valued field from its first metadata line, else its section.

    Args:
        metas: Metadata tokens.
        sections: Sections.
        key: Canonical key (``date``, ``status``).

    Returns:
        ``(value, line)`` or ``None``.
    """
    meta = next((m for m in metas if m.key == key), None)
    if meta is not None:
        return meta.value, meta.line
    return _first_content(next((s for s in sections if s.key == key), None))

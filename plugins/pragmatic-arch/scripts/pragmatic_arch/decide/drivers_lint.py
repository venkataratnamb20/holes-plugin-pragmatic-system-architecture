"""Step 1 drivers-register lint for ``docs/architecture/drivers.md`` (rule ids ``DRV-...``).

The register lists architectural drivers in the book's four groups: functional
requirements (``FR-``), quality attributes (``QA-``), technical constraints (``TC-``)
and business constraints (``BC-``). It may be written as the machine-readable
``pragmatic-arch drivers`` block (SPEC v1.1 section D, authoritative when valid), a
Markdown table, or a list (bullets, numbered items or headings starting with an id).

Checks (book Step 1): quality attributes carry a number, a unit and a condition; FRs say
*what*, not *how* (no technology names); business and technical constraints carry a
sub-type; vague adjectives are flagged. Key drivers that are principles rather than
measurable qualities (Simplicity, Cost-efficiency; book Step 4 case) are accepted. A
deliberately deprioritised quality attribute (``key: false``, or a ``deprioritised`` /
``low priority`` note) gets its measurability findings at INFO only: it steers no decision
yet, so a missing measure is a reminder, not a gap (plugin default).

Parsing is a Chain of Responsibility (block, then Markdown table and list parsers); it
is line-based with linear regexes and never raises on arbitrary text.

Examples:
    >>> [f.rule_id for f in lint("- QA-1 (performance): fast pages")]
    ['DRV-MISSING-GROUP', 'DRV-MISSING-GROUP', 'DRV-MISSING-GROUP', 'DRV-QA-UNMEASURABLE']
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import takewhile
from types import MappingProxyType

from pragmatic_arch.core.artifacts import Block, parse_blocks
from pragmatic_arch.core.model import Confidence, Finding, Severity, sort_findings
from pragmatic_arch.core.rules import Rule

__all__ = ["DEFAULT_PATH", "RULES", "Driver", "ParseResult", "Problem", "lint", "parse_drivers"]

DEFAULT_PATH = "docs/architecture/drivers.md"
"""Where the register lives by default (``Config.docs_dir`` + ``drivers.md``)."""
GROUPS: tuple[str, ...] = ("FR", "QA", "TC", "BC")
"""The book's four driver groups."""
GROUP_NAMES: Mapping[str, str] = MappingProxyType(
    {
        "FR": "Functional Requirements",
        "QA": "Quality Attributes",
        "TC": "Technical Constraints",
        "BC": "Business Constraints",
    }
)

_STEP = 1


def _rule(  # noqa: PLR0913 - compact catalogue rows
    rule_id: str,
    category: str,
    severity: Severity,
    message: str,
    remedy: str,
    *,
    confidence: Confidence = "high",
    added: bool = False,
) -> Rule:
    """Build one catalogue rule for Step 1.

    Args:
        rule_id: ``DRV-...`` id.
        category: ``holism-gap`` or ``config``.
        severity: Default severity.
        message: Default message.
        remedy: Book-grounded fix.
        confidence: Match confidence.
        added: Whether the rule is a plugin addition.

    Returns:
        The rule.
    """
    return Rule(
        rule_id, category, severity, _STEP, message, remedy,
        confidence=confidence, added=added,
    )  # fmt: skip


RULES: Mapping[str, Rule] = MappingProxyType(
    {
        r.id: r
        for r in (
            _rule("DRV-NONE", "holism-gap", Severity.MEDIUM,
                  "No architectural drivers (FR-, QA-, TC-, BC- ids) were found.",
                  "Build the drivers register in the four groups (or the pragmatic-arch "
                  "drivers block); run /pragmatic-arch:drivers."),
            _rule("DRV-BLOCK-INVALID", "config", Severity.MEDIUM,
                  "The pragmatic-arch drivers block is invalid.",
                  "Make the block a JSON object with a drivers list of {id, type, subtype, "
                  "statement, measure, key} entries."),
            _rule("DRV-UNKNOWN-TYPE", "config", Severity.LOW,
                  "A driver has a type outside FR, QA, TC and BC.",
                  "Use one of the four groups: FR, QA, TC or BC."),
            _rule("DRV-DUPLICATE-ID", "config", Severity.LOW,
                  "Two drivers share one id.",
                  "Give every driver a unique id so decisions can reference it."),
            _rule("DRV-QA-UNMEASURABLE", "holism-gap", Severity.MEDIUM,
                  "A quality attribute has no measurable target.",
                  "Give it a number, a unit and a condition, e.g. '>= 99.5% per year' or "
                  "'<= 7 s at peak' (Step 1: measurable quality attributes)."),
            _rule("DRV-QA-NO-CONDITION", "holism-gap", Severity.LOW,
                  "A quality attribute target has no condition.",
                  "Say when the target holds (at peak, per year, p95, during business hours) "
                  "so it can be tested."),
            _rule("DRV-FR-IMPLEMENTATION", "holism-gap", Severity.LOW,
                  "A functional requirement names an implementation detail.",
                  "State what the system must do, not how; move technology choices to "
                  "technical constraints or ADRs.", confidence="medium"),
            _rule("DRV-SUBTYPE-MISSING", "holism-gap", Severity.LOW,
                  "A constraint has no sub-type.",
                  "Tag business constraints as time, resource, budget, regulation, market or "
                  "org-rule, and technical constraints as platform, language, infra, "
                  "compatibility or standard."),
            _rule("DRV-SUBTYPE-UNKNOWN", "holism-gap", Severity.INFO,
                  "A constraint sub-type is not one of the book's sub-types.",
                  "Use a book sub-type so later steps can map the constraint.",
                  confidence="low"),
            _rule("DRV-VAGUE", "holism-gap", Severity.LOW,
                  "A driver uses a vague word without a number.",
                  "Replace vague words (fast, scalable, robust, ASAP ...) with a measurable "
                  "target or a date.", confidence="medium"),
            _rule("DRV-MISSING-GROUP", "holism-gap", Severity.LOW,
                  "A driver group is missing from the register.",
                  "Elicit the missing group: all four groups shape the architecture (Step 1)."),
            _rule("DRV-NO-KEY", "holism-gap", Severity.INFO,
                  "No driver is marked as a key driver.",
                  "Mark the key drivers (e.g. Simplicity, Cost-efficiency, Availability) that "
                  "steer Steps 4 and 5.", added=True),
        )
    }
)  # fmt: skip
"""The lint's rule catalogue, keyed by id."""

BC_SUBTYPES: frozenset[str] = frozenset(
    {"time", "resource", "resources", "budget", "regulation", "regulatory", "legal",
     "compliance", "market", "org-rule", "organisation", "organization", "internal-rule"}
)  # fmt: skip
"""Business-constraint sub-types (book Step 1 plus close synonyms)."""
TC_SUBTYPES: frozenset[str] = frozenset(
    {"platform", "language", "infra", "infrastructure", "compatibility", "standard",
     "standards", "integration", "hosting", "technology", "tooling"}
)  # fmt: skip
"""Technical-constraint sub-types (book Step 1 plus close synonyms)."""
KEY_PRINCIPLES: frozenset[str] = frozenset(
    {"simplicity", "cost-efficiency", "cost efficiency", "cost-effectiveness", "cost"}
)
"""Key drivers that are principles, exempt from the measurability check (Step 4 case)."""

_TYPE_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "fr": "FR", "functional": "FR", "functional requirement": "FR",
        "functional requirements": "FR", "qa": "QA", "quality attribute": "QA",
        "quality attributes": "QA", "nfr": "QA", "non-functional requirement": "QA",
        "tc": "TC", "technical constraint": "TC", "technical constraints": "TC",
        "bc": "BC", "business constraint": "BC", "business constraints": "BC",
    }
)  # fmt: skip
_ROLES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "id": frozenset({"id", "#", "driver id", "driver", "ref", "code"}),
        "type": frozenset({"type", "category", "group", "kind", "driver type", "driver group"}),
        "subtype": frozenset({"subtype", "sub-type", "sub type"}),
        "statement": frozenset(
            {"statement", "description", "requirement", "consideration", "text", "name",
             "summary", "title"}
        ),
        "measure": frozenset(
            {"measure", "target", "metric", "measurable target", "measure / target",
             "measure/target", "threshold"}
        ),
        "key": frozenset({"key", "key driver", "key?", "focus"}),
    }
)  # fmt: skip
_TRUE_CELLS = frozenset({"yes", "y", "true", "x", "key", "✓", "✔", "★", "*"})

_ID = r"(?:FR|QA|TC|BC)-[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*"
_ID_ONLY = re.compile(rf"^[*_`]*({_ID})[*_`]*$")
_LIST_ITEM = re.compile(
    r"^\s{0,3}(?:[-*+]|\d{1,3}[.)]|#{1,6})\s+(?:\[[ xX]\]\s+)?"
    rf"[*_`]*(?P<id>{_ID})[*_`]*"
    r"\s*(?:\((?P<paren>[^()]{0,60})\)|\[(?P<bracket>[^\[\]]{0,60})\])?"
    r"\s*[:|\u2013\u2014-]?\s*(?P<rest>.*)$"
)
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_ENTRY_ID = re.compile(r'"id"\s*:\s*"([^"]{1,80})"')
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_PAREN = re.compile(r"\(([^()]{1,60})\)")
_KEY_MARK = re.compile(r"\s*(?:\(key\)|\[key\]|\(key driver\))", re.IGNORECASE)
_MEASURE = re.compile(r"\s*[-\u2013\u2014,;]?\s*\b(?:measure|target|metric)\s*[:=]\s*", re.I)
_DEPRIORITISED = re.compile(r"\bde-?prioriti[sz]|\blow[- ]priority\b", re.IGNORECASE)
_NOTE_FIELDS = ("status", "priority", "note", "notes")
"""Block entry fields that may say a driver is deprioritised."""

_UNITS = (
    r"%|percent|nines?|ms|msec|milliseconds?|s|secs?|seconds?|mins?|minutes?|h|hrs?|hours?|"
    r"days?|weeks?|months?|years?|rps|rpm|tps|qps|req/s|requests?|req|users?|sessions?|"
    r"tenants?|calls?|transactions?|events?|messages?|records?|items?|orders?|bookings?|"
    r"devices?|[kmgtp]?i?b(?:ps|/s)?|x|\u00d7"
)
_QUANTITY = re.compile(
    r"[$€£]\s?\d[\d,.]*\s?[kmb]?"
    rf"|\d[\d,.]*\s?(?:[kmb]\s)?(?:[a-z-]{{2,20}}\s)?(?:{_UNITS})(?![a-z])",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\b(?:at\s+(?:peak|\d)|peak|under\s+(?:load|peak)|"
    r"per\s+(?:year|month|week|day|request|user|tenant|call|transaction)|"
    r"p\d{2}(?:\.\d+)?|percentile|during|within|while|when|for\s+\d|with\s+\d|"
    r"of\s+(?:requests|calls|the\s+(?:time|year|month)|transactions|users)|"
    r"concurrent|simultaneous|monthly|yearly|annually|daily|weekly|business\s+hours|"
    r"working\s+hours|office\s+hours|a\s+(?:year|month|week|day))\b"
    r"|24/7|/\s?(?:year|yr|month|mo|week|wk|day)\b",
    re.IGNORECASE,
)
_VAGUE = re.compile(
    r"\b(?:fast|quick(?:ly)?|rapid(?:ly)?|speedy|responsive|scalable|robust|"
    r"user[- ]friendly|easy\s+to\s+use|intuitive|seamless(?:ly)?|highly\s+available|"
    r"high\s+availability|high[- ]performance|performant|efficient(?:ly)?|reliable|flexible|"
    r"asap|as\s+soon\s+as\s+possible|state[- ]of[- ]the[- ]art|best[- ]in[- ]class|"
    r"world[- ]class|blazing(?:ly)?|lightning[- ]fast|instant(?:ly)?)\b",
    re.IGNORECASE,
)
_IMPLEMENTATION = re.compile(
    r"(?<![A-Za-z0-9_])(?:postgres(?:ql)?|mysql|mariadb|mongo(?:db)?|redis|memcached|kafka|"
    r"rabbitmq|activemq|elasticsearch|opensearch|cassandra|dynamodb|cosmos\s?db|sql\s+server|"
    r"sqlite|nosql|sql|kubernetes|k8s|docker|helm|terraform|aws|azure|gcp|google\s+cloud|s3|"
    r"aws\s+lambda|react(?:\.js|js)|react\s+native|angular|vue(?:\.js|js)|svelte|next\.js|"
    r"node(?:\.js|js)|express\.js|django|flask|fastapi|spring\s+(?:boot|framework)|asp\.net|"
    r"\.net|ruby\s+on\s+rails|laravel|graphql|grpc|rest(?:ful)?\s+api|soap|websockets?|"
    r"microservices?|serverless|hibernate|entity\s+framework|orm|"
    r"(?:built|implemented)\s+(?:with|on|in|using)|written\s+in)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Driver:
    """One parsed driver.

    Attributes:
        id: Driver id (``QA-1``).
        type: ``FR``, ``QA``, ``TC``, ``BC`` or ``None`` when unknown.
        subtype: Sub-type, lowercase, if given.
        statement: What the driver says.
        measure: Measurable target, if given separately.
        key: Key-driver flag (``None`` when the source does not say).
        line: 1-based line in the file.
        deprioritised: Marked not-key (``key: false``) or noted as deprioritised.
    """

    id: str
    type: str | None
    subtype: str | None
    statement: str
    measure: str | None
    key: bool | None
    line: int
    deprioritised: bool = False


@dataclass(frozen=True)
class Problem:
    """A parse problem that becomes a ``config`` finding.

    Attributes:
        rule: ``DRV-BLOCK-INVALID`` or ``DRV-UNKNOWN-TYPE``.
        line: 1-based line.
        message: Specific message.
        key: Fingerprint disambiguator.
    """

    rule: str
    line: int
    message: str
    key: str = ""


@dataclass(frozen=True)
class ParseResult:
    """Drivers found in a register and the problems met on the way.

    Attributes:
        drivers: Drivers in document order.
        problems: Parse problems.
        source: ``block``, ``markdown`` or ``none``.
    """

    drivers: tuple[Driver, ...]
    problems: tuple[Problem, ...]
    source: str


# --------------------------------------------------------------------------- helpers


def _norm(text: str) -> str:
    """Normalise a header, type or sub-type cell.

    Args:
        text: Raw cell.

    Returns:
        Lowercase text without emphasis markers and with single spaces.
    """
    return " ".join(text.strip().strip("*_`").lower().replace("_", " ").split())


def _type_of(raw: str | None, ident: str) -> str | None:
    """Resolve a driver type from an explicit value, else from the id prefix.

    Args:
        raw: Explicit type text, if any.
        ident: Driver id.

    Returns:
        The group, or ``None``.
    """
    if raw:
        found = _TYPE_ALIASES.get(_norm(_PAREN.sub("", raw)))
        if found:
            return found
    prefix = ident.split("-", 1)[0]
    return prefix if prefix in GROUPS else None


def _subtype(text: str | None) -> str | None:
    """Normalise a sub-type (empty means absent).

    Args:
        text: Raw sub-type.

    Returns:
        Lowercase, dash-joined sub-type, or ``None``.
    """
    clean = _norm(text or "").replace(" ", "-")
    return clean or None


def _split_key(text: str) -> tuple[str, bool]:
    """Strip key-driver markers such as ``(key)`` from text.

    Args:
        text: Statement text.

    Returns:
        ``(text without markers, whether a marker was found)``.
    """
    stripped, count = _KEY_MARK.subn("", text)
    return stripped.strip(), bool(count)


def _split_measure(text: str) -> tuple[str, str | None]:
    """Split ``statement - target: X`` into statement and measure.

    Args:
        text: List-item text.

    Returns:
        ``(statement, measure or None)``.
    """
    match = _MEASURE.search(text)
    if match is None:
        return text.strip(), None
    statement = text[: match.start()].strip(" -\u2013\u2014:,;")
    return statement, text[match.end() :].strip() or None


# --------------------------------------------------------------------------- block


def _entry_lines(lines: Sequence[str], start: int) -> dict[str, int]:
    """Find the line of each ``"id": "..."`` inside a block.

    Args:
        lines: All lines of the file.
        start: 1-based line of the opening fence.

    Returns:
        Id to 1-based line (first occurrence).
    """
    found: dict[str, int] = {}
    body = takewhile(lambda item: not _FENCE.match(item[1]), enumerate(lines[start:], start + 1))
    for number, line in body:
        match = _ENTRY_ID.search(line)
        if match:
            found.setdefault(match.group(1), number)
    return found


def _text(value: object) -> str | None:
    """Return a stripped string field, or ``None``.

    Args:
        value: JSON value.

    Returns:
        The text or ``None`` for non-strings and blanks.
    """
    return value.strip() or None if isinstance(value, str) else None


def _deprioritised(key: bool | None, *notes: str | None) -> bool:
    """Tell whether a driver is deliberately deprioritised.

    Args:
        key: Key-driver flag (``False`` = explicitly not a key driver).
        *notes: Statement, status, priority or note texts.

    Returns:
        ``True`` for ``key: false``, a ``low`` priority or a deprioritised note.
    """
    if key is False:
        return True
    texts = [n for n in notes if n]
    return any(_DEPRIORITISED.search(t) or _norm(t) == "low" for t in texts)


def _block_driver(
    index: int, entry: object, block: Block, lines: Mapping[str, int]
) -> Driver | Problem | tuple[Driver, Problem]:
    """Convert one block entry.

    Args:
        index: 1-based entry number.
        entry: Decoded entry.
        block: The block.
        lines: Entry lines by id.

    Returns:
        A driver, a problem, or both (a driver with an unknown type).
    """
    if not isinstance(entry, Mapping):
        message = f"Drivers block entry {index} is not an object."
        return Problem("DRV-BLOCK-INVALID", block.line, message, str(index))
    ident = _text(entry.get("id"))
    if ident is None:
        message = f"Drivers block entry {index} has no id."
        return Problem("DRV-BLOCK-INVALID", block.line, message, str(index))
    raw_type = _text(entry.get("type"))
    raw_key = entry.get("key")
    key = raw_key if isinstance(raw_key, bool) else None
    statement = _text(entry.get("statement")) or ""
    notes = (_text(entry.get(name)) for name in _NOTE_FIELDS)
    driver = Driver(
        id=ident,
        type=_type_of(raw_type, ident),
        subtype=_subtype(_text(entry.get("subtype"))),
        statement=statement,
        measure=_text(entry.get("measure")),
        key=key,
        line=lines.get(ident, block.line),
        deprioritised=_deprioritised(key, statement, *notes),
    )
    if raw_type is not None and _TYPE_ALIASES.get(_norm(raw_type)) is None:
        problem = Problem(
            "DRV-UNKNOWN-TYPE",
            driver.line,
            f"{ident} has type {raw_type!r}; use FR, QA, TC or BC.",
            ident,
        )
        return driver, problem
    return driver


def _from_block(block: Block, lines: Sequence[str]) -> tuple[list[Driver], list[Problem]]:
    """Parse a decoded drivers block.

    Args:
        block: A drivers block with data.
        lines: All lines of the file.

    Returns:
        ``(drivers, problems)``.
    """
    entries = (block.data or {}).get("drivers")
    if not isinstance(entries, list):
        message = "The drivers block needs a drivers list."
        return [], [Problem("DRV-BLOCK-INVALID", block.line, message, "drivers")]
    by_id = _entry_lines(lines, block.line)
    drivers: list[Driver] = []
    problems: list[Problem] = []
    for index, entry in enumerate(entries, 1):
        result = _block_driver(index, entry, block, by_id)
        parts = result if isinstance(result, tuple) else (result,)
        drivers += [p for p in parts if isinstance(p, Driver)]
        problems += [p for p in parts if isinstance(p, Problem)]
    return drivers, problems


# --------------------------------------------------------------------------- markdown


def _cells(line: str) -> list[str]:
    """Split a Markdown table row into unescaped, stripped cells.

    Args:
        line: Table row.

    Returns:
        Cells (outer pipes removed).
    """
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip().replace("\\|", "|") for c in _CELL_SPLIT.split(inner)]


def _roles(header: Sequence[str]) -> dict[str, int]:
    """Map table columns to driver fields by header name (first match wins).

    Args:
        header: Header cells.

    Returns:
        Role to column index.
    """
    roles: dict[str, int] = {}
    for index, cell in enumerate(header):
        name = _norm(cell)
        for role, names in _ROLES.items():
            if name in names and role not in roles:
                roles[role] = index
    return roles


def _cell(cells: Sequence[str], roles: Mapping[str, int], role: str) -> str | None:
    """Read one role's cell from a row.

    Args:
        cells: Row cells.
        roles: Column roles.
        role: Wanted role.

    Returns:
        The stripped cell text, or ``None`` when absent or empty.
    """
    index = roles.get(role)
    if index is None or index >= len(cells):
        return None
    return cells[index].strip() or None


def _table_driver(cells: Sequence[str], roles: Mapping[str, int], line: int) -> Driver | None:
    """Convert one table row (rows without a driver id are skipped).

    Args:
        cells: Row cells.
        roles: Column roles.
        line: 1-based line.

    Returns:
        The driver or ``None``.
    """
    id_index = roles.get("id", 0)
    match = _ID_ONLY.match(cells[id_index].strip()) if id_index < len(cells) else None
    if match is None:
        return None
    ident = match.group(1)
    raw_type = _cell(cells, roles, "type")
    subtype = _cell(cells, roles, "subtype")
    if subtype is None and raw_type:
        found = _PAREN.search(raw_type)
        subtype = found.group(1) if found else None
    statement = _cell(cells, roles, "statement")
    if statement is None:
        used = {i for r, i in roles.items() if r != "statement"} | {id_index}
        rest = [c for i, c in enumerate(cells) if i not in used and c]
        statement = max(rest, key=len, default="")
    key_cell = _cell(cells, roles, "key")
    key = None if "key" not in roles else _norm(key_cell or "") in _TRUE_CELLS
    return Driver(
        ident,
        _type_of(raw_type, ident),
        _subtype(subtype),
        statement,
        _cell(cells, roles, "measure"),
        key,
        line,
        _deprioritised(key, statement),
    )


def _list_driver(line: str, number: int) -> Driver | None:
    """Convert one list item or heading starting with a driver id.

    Args:
        line: Source line.
        number: 1-based line number.

    Returns:
        The driver or ``None``.
    """
    match = _LIST_ITEM.match(line)
    if match is None:
        return None
    ident = match.group("id")
    marker = match.group("paren") or match.group("bracket")
    rest, keyed = _split_key(match.group("rest"))
    key: bool | None = True if keyed else None
    subtype = None
    if marker and _norm(marker) in ("key", "key driver"):
        key = True
    elif marker:
        subtype = marker
    statement, measure = _split_measure(rest)
    return Driver(
        ident,
        _type_of(None, ident),
        _subtype(subtype),
        statement,
        measure,
        key,
        number,
        _deprioritised(key, statement),
    )


def _from_markdown(lines: Sequence[str]) -> list[Driver]:
    """Parse drivers from Markdown tables and lists, skipping fenced code.

    Args:
        lines: All lines.

    Returns:
        Drivers in document order.
    """
    drivers: list[Driver] = []
    fenced = False
    roles: dict[str, int] | None = None
    for index, line in enumerate(lines):
        if _FENCE.match(line):
            fenced, roles = not fenced, None
            continue
        if fenced:
            continue
        if "|" not in line:
            roles = None
            found = _list_driver(line, index + 1)
            drivers += [found] if found else []
        elif _TABLE_SEPARATOR.match(line):
            roles = _roles(_cells(lines[index - 1])) if index else {}
        elif roles is not None:
            found = _table_driver(_cells(line), roles, index + 1)
            drivers += [found] if found else []
        else:
            found = _list_driver(line, index + 1)
            drivers += [found] if found else []
    return drivers


def parse_drivers(text: str) -> ParseResult:
    """Parse a drivers register (block first, then Markdown tables and lists).

    Args:
        text: File content.

    Returns:
        Drivers, parse problems and which source was used.
    """
    lines = text.splitlines()
    problems: list[Problem] = []
    for block in (b for b in parse_blocks(text) if b.kind == "drivers"):
        if block.data is None:
            message = f"The drivers block is invalid: {block.error}."
            problems.append(Problem("DRV-BLOCK-INVALID", block.line, message, f"{block.line}"))
            continue
        drivers, found = _from_block(block, lines)
        problems += found
        if drivers:
            return ParseResult(tuple(drivers), tuple(problems), "block")
    markdown = _from_markdown(lines)
    return ParseResult(tuple(markdown), tuple(problems), "markdown" if markdown else "none")


# --------------------------------------------------------------------------- checks


def _is_principle(driver: Driver) -> bool:
    """Tell whether a QA is a key principle such as Simplicity (Step 4 case).

    Args:
        driver: Driver.

    Returns:
        ``True`` when its sub-type or leading word names a principle.
    """
    head = re.split(r"[:\u2013\u2014(]|\s-\s", driver.statement, maxsplit=1)[0]
    candidates = {_norm(driver.subtype or "").replace("-", " "), _norm(head).replace("-", " ")}
    return any(c.replace(" ", "-") in KEY_PRINCIPLES or c in KEY_PRINCIPLES for c in candidates)


def _vague_words(text: str) -> list[str]:
    """List distinct vague words in text, lowercased, in order.

    Args:
        text: Text.

    Returns:
        Vague words.
    """
    return list(dict.fromkeys(m.group(0).lower() for m in _VAGUE.finditer(text)))


def _quality_findings(driver: Driver, path: str) -> list[Finding]:
    """Check a quality attribute for number, unit and condition.

    Args:
        driver: A ``QA`` driver.
        path: File path for findings.

    Returns:
        Findings.
    """
    if _is_principle(driver):
        return []
    text = f"{driver.statement} {driver.measure or ''}"
    # A deprioritised QA steers no decision yet: report the gap, never fail on it.
    severity = Severity.INFO if driver.deprioritised else None
    note = (
        " It is deprioritised (not a key driver): add a measure before it steers a decision."
        if driver.deprioritised
        else ""
    )
    if not _QUANTITY.search(text):
        vague = _vague_words(text)
        detail = f" ({', '.join(repr(v) for v in vague)} is vague)" if vague else ""
        message = f"{driver.id} has no measurable target (number, unit, condition){detail}.{note}"
        return [_at("DRV-QA-UNMEASURABLE", driver, path, message, severity=severity)]
    if not _CONDITION.search(text):
        message = f"{driver.id} has a target but no condition (at peak, per year, p95 ...).{note}"
        return [_at("DRV-QA-NO-CONDITION", driver, path, message, severity=severity)]
    return []


def _constraint_findings(driver: Driver, path: str) -> list[Finding]:
    """Check a business or technical constraint's sub-type.

    Args:
        driver: A ``BC`` or ``TC`` driver.
        path: File path for findings.

    Returns:
        Findings.
    """
    known = BC_SUBTYPES if driver.type == "BC" else TC_SUBTYPES
    if driver.subtype is None:
        return [_at("DRV-SUBTYPE-MISSING", driver, path, f"{driver.id} has no sub-type.")]
    if driver.subtype not in known:
        message = f"{driver.id} sub-type {driver.subtype!r} is not a book sub-type."
        return [_at("DRV-SUBTYPE-UNKNOWN", driver, path, message)]
    return []


def _at(
    rule_id: str,
    driver: Driver,
    path: str,
    message: str,
    *,
    severity: Severity | None = None,
) -> Finding:
    """Build a finding about one driver.

    Args:
        rule_id: Rule id.
        driver: Driver.
        path: File path.
        message: Specific message.
        severity: Severity replacing the rule's default (``None`` keeps it).

    Returns:
        The finding.
    """
    snippet = f"{driver.id}: {driver.statement} {driver.measure or ''}"
    return RULES[rule_id].at(
        path, driver.line, evidence=snippet, key=driver.id, message=message, severity=severity
    )


def _driver_findings(driver: Driver, path: str) -> list[Finding]:
    """Run the per-driver checks.

    Args:
        driver: Driver.
        path: File path.

    Returns:
        Findings.
    """
    findings: list[Finding] = []
    text = f"{driver.statement} {driver.measure or ''}"
    if driver.type == "QA":
        return _quality_findings(driver, path)
    if driver.type == "FR":
        terms = list(dict.fromkeys(m.group(0) for m in _IMPLEMENTATION.finditer(text)))
        if terms:
            message = f"{driver.id} names an implementation detail ({', '.join(terms)})."
            findings.append(_at("DRV-FR-IMPLEMENTATION", driver, path, message))
    if driver.type in ("BC", "TC"):
        findings += _constraint_findings(driver, path)
    vague = _vague_words(text)
    if driver.type is not None and vague and not _QUANTITY.search(text):
        message = f"{driver.id} uses vague wording ({', '.join(repr(v) for v in vague)})."
        findings.append(_at("DRV-VAGUE", driver, path, message))
    return findings


def _register_findings(drivers: Sequence[Driver], path: str) -> list[Finding]:
    """Run the register-level checks (empty, duplicates, groups, key drivers).

    Args:
        drivers: Parsed drivers.
        path: File path.

    Returns:
        Findings.
    """
    if not drivers:
        return [RULES["DRV-NONE"].at(path)]
    findings: list[Finding] = []
    seen: set[str] = set()
    for driver in drivers:
        if driver.id in seen:
            message = f"{driver.id} is defined more than once."
            findings.append(_at("DRV-DUPLICATE-ID", driver, path, message))
        seen.add(driver.id)
    present = {d.type for d in drivers}
    for group in sorted(set(GROUPS) - present):
        message = f"No {GROUP_NAMES[group]} ({group}-) in the register."
        findings.append(RULES["DRV-MISSING-GROUP"].at(path, key=group, message=message))
    keys = [d.key for d in drivers if d.key is not None]
    if keys and not any(keys):
        findings.append(RULES["DRV-NO-KEY"].at(path))
    return findings


def _problem_findings(problems: Iterable[Problem], path: str) -> list[Finding]:
    """Turn parse problems into ``config`` findings.

    Args:
        problems: Parse problems.
        path: File path.

    Returns:
        Findings.
    """
    return [
        RULES[p.rule].at(path, p.line, key=p.key, message=p.message, evidence=p.message)
        for p in problems
    ]


def lint(text: str, *, path: str = DEFAULT_PATH) -> tuple[Finding, ...]:
    """Lint a drivers register.

    Args:
        text: Content of ``drivers.md``.
        path: Repository-relative path used in findings.

    Returns:
        Findings sorted by path, line and rule id (never raises).
    """
    parsed = parse_drivers(text)
    findings = _problem_findings(parsed.problems, path)
    findings += _register_findings(parsed.drivers, path)
    for driver in parsed.drivers:
        findings += _driver_findings(driver, path)
    return sort_findings(findings)

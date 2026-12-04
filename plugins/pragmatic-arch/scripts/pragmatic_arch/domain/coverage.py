r"""Kickoff process lists and the discovery-coverage check (Book Step 2).

The kickoff meeting yields a list of process areas; high-level workshops must end
with a swim lane (Event Storming) or a group (Domain Storytelling) for each of them.
The book's own case shows why the check matters: the coarse story produced only three
groups and two whole areas (drug prescription, medical records) were missed until the
in-depth workshop. :func:`check_coverage` fuzzy-matches the process list against lane
or group names and returns the uncovered areas with probing questions.

Process lists come from a ``## Processes`` section (any heading level; list items,
optional ``(critical)`` marker) or from the ``processes`` key of a ``domain`` block /
``context-map.json``.

Examples:
    >>> refs = parse_processes_section("## Processes\n- Invoicing (critical)\n")
    >>> refs[0].name, refs[0].critical
    ('Invoicing', True)
    >>> result = check_coverage(refs, ("Billing",), source="x", basis="lanes")
    >>> [item.process for item in result.uncovered]
    ['Invoicing']
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pragmatic_arch.domain.lexicon import names_match, stems, strip_markup

HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
"""Markdown ATX heading (level marks, title)."""

LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,6}[.)])\s+(.*)$")
"""Bulleted or numbered list item."""

_PROCESS_TITLE = re.compile(r"^(?:kickoff\s+)?process(?:es|\s+list)\b", re.IGNORECASE)
# ``(?<!\s)``: start at a whitespace run's first character (quadratic on long runs otherwise).
_MARKER = re.compile(
    r"(?<!\s)\s*(?:[(\[]\s*(critical|normal)\s*[)\]]|[-:—]\s*(critical|normal))\s*$",
    re.IGNORECASE,
)
MENTIONED = "(mentioned in text)"
"""Pseudo-area recorded when a process is only mentioned in the text (no lanes/groups)."""


@dataclass(frozen=True)
class ProcessRef:
    """One process area from the kickoff list.

    Attributes:
        name: Process name.
        critical: Whether it was marked critical (model it first).
        line: 1-based line in the source document, when known.
    """

    name: str
    critical: bool = False
    line: int | None = None


@dataclass(frozen=True)
class CoverageItem:
    """Coverage verdict for one process.

    Attributes:
        process: Process name.
        matched: Lane or group names matching it (empty when uncovered).
        questions: Probing questions to ask in the next workshop (uncovered only).
        line: Line of the process in its source, when known.
    """

    process: str
    matched: tuple[str, ...] = ()
    questions: tuple[str, ...] = ()
    line: int | None = None


@dataclass(frozen=True)
class Coverage:
    """Result of comparing a process list with workshop lanes or groups.

    Attributes:
        source: Where the process list came from.
        basis: ``lanes``, ``groups`` or ``text`` (mentions, when nothing is grouped).
        covered: Processes with at least one matching area.
        uncovered: Processes without a match, with probing questions.
    """

    source: str
    basis: str
    covered: tuple[CoverageItem, ...]
    uncovered: tuple[CoverageItem, ...]


def _heading_title(line: str) -> str | None:
    """Return a heading's plain title, or ``None`` for non-heading lines.

    Args:
        line: One line of Markdown.

    Returns:
        Title without markup.
    """
    match = HEADING.match(line)
    return strip_markup(match.group(2)) if match else None


def _process_item(text: str, line: int) -> ProcessRef | None:
    """Turn a list item into a process reference.

    Args:
        text: Item text without the bullet.
        line: 1-based line.

    Returns:
        The reference, or ``None`` for an empty item.
    """
    marker = _MARKER.search(text)
    level = (marker.group(1) or marker.group(2)).lower() if marker else ""
    name = strip_markup(text[: marker.start()] if marker else text)
    return ProcessRef(name, level == "critical", line) if name else None


def parse_processes_section(text: str) -> tuple[ProcessRef, ...]:
    """Read the list items of the first ``Processes`` section of a document.

    Args:
        text: Markdown text.

    Returns:
        Processes in document order (empty when there is no such section).
    """
    found: list[ProcessRef] = []
    inside = False
    for number, line in enumerate(text.splitlines(), 1):
        title = _heading_title(line)
        if title is not None:
            if inside:
                break
            inside = bool(_PROCESS_TITLE.match(title))
            continue
        item = LIST_ITEM.match(line) if inside else None
        ref = _process_item(item.group(1), number) if item else None
        if ref is not None:
            found.append(ref)
    return tuple(found)


def processes_from_domain(data: Mapping[str, object]) -> tuple[ProcessRef, ...]:
    """Read the process list of a ``domain`` block or ``context-map.json`` object.

    Args:
        data: Decoded JSON object.

    Returns:
        Processes with non-empty names; malformed entries are skipped.
    """
    raw = data.get("processes")
    found: list[ProcessRef] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            name, critical = item, False
        elif isinstance(item, Mapping) and isinstance(item.get("name"), str):
            name, critical = str(item["name"]), item.get("criticality") == "critical"
        else:
            continue
        if name.strip():
            found.append(ProcessRef(name.strip(), critical))
    return tuple(found)


def probing_questions(process: str) -> tuple[str, ...]:
    """Return questions that probe an area the workshop has not covered (02a §4).

    Args:
        process: Process name.

    Returns:
        Open (not yes/no) questions for the storyteller or the room.
    """
    return (
        f"Where does '{process}' happen in this flow, and which step or event starts it?",
        f"Who takes part in '{process}', and what do they hand over to whom?",
        f"Which business fact ends '{process}', and how hard is it to reverse?",
        f"Which document or external system does '{process}' use or produce?",
        f"If '{process}' is out of scope here, park it as a hot spot and plan an "
        "in-depth workshop for it.",
    )


def _mentioned(process: str, text_stems: frozenset[str]) -> bool:
    """Tell whether most words of a process name appear in the text.

    Args:
        process: Process name.
        text_stems: Stems of the whole document.

    Returns:
        ``True`` when at least half of the name's stems (rounded up) are present.
    """
    wanted = stems(process)
    return bool(wanted) and len(wanted & text_stems) >= math.ceil(len(wanted) / 2)


def check_coverage(
    processes: Sequence[ProcessRef],
    areas: Sequence[str],
    *,
    source: str,
    basis: str,
    text: str = "",
) -> Coverage:
    """Compare the kickoff process list with lane or group names.

    Args:
        processes: Kickoff processes.
        areas: Lane or group names; when empty, mentions in ``text`` are used instead.
        source: Where the process list came from (reported).
        basis: ``lanes``, ``groups`` or ``text``.
        text: Whole document, used only when ``areas`` is empty.

    Returns:
        Covered and uncovered processes, in input order.
    """
    text_stems = stems(text)
    covered: list[CoverageItem] = []
    uncovered: list[CoverageItem] = []
    for ref in processes:
        matched = tuple(a for a in areas if names_match(ref.name, a))
        if not areas and _mentioned(ref.name, text_stems):
            matched = (MENTIONED,)
        if matched:
            covered.append(CoverageItem(ref.name, matched, (), ref.line))
        else:
            uncovered.append(CoverageItem(ref.name, (), probing_questions(ref.name), ref.line))
    return Coverage(source, basis, tuple(covered), tuple(uncovered))


def coverage_to_dict(result: Coverage) -> dict[str, object]:
    """Convert a coverage result into plain JSON data.

    Args:
        result: Coverage result.

    Returns:
        ``{"source", "basis", "covered": [...], "uncovered": [...]}``.
    """
    return {
        "source": result.source,
        "basis": result.basis,
        "covered": [{"process": i.process, "matched": list(i.matched)} for i in result.covered],
        "uncovered": [
            {"process": i.process, "questions": list(i.questions)} for i in result.uncovered
        ],
    }


def coverage_markdown(result: Coverage) -> str:
    """Render a coverage result as a Markdown checklist with probing questions.

    Args:
        result: Coverage result.

    Returns:
        Markdown section ending with a newline.
    """
    lines = [
        "## Discovery coverage",
        "",
        f"Kickoff processes from `{result.source}` compared with {result.basis}.",
        "",
    ]
    lines += [f"- [x] {i.process} ({', '.join(i.matched)})" for i in result.covered]
    for item in result.uncovered:
        lines.append(f"- [ ] {item.process}")
        lines += [f"  - {q}" for q in item.questions]
    return "\n".join(lines) + "\n"

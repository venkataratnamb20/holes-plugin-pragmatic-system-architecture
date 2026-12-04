"""Worksheet model for calculator output, rendered as plain text or Markdown.

A :class:`Sheet` is a format-neutral view of a result: a title, labelled facts (each
optionally tagged with its provenance), tables, a verdict and provenance-tagged notes.
Presenters (:mod:`pragmatic_arch.calc.present`) build sheets; :func:`render` picks the
renderer for ``--format text`` or ``--format md`` (Strategy). JSON output never goes
through a sheet: it is the raw result dataclass in the CLI envelope.

Examples:
    >>> print(render_text(Sheet("RPS", facts=(Fact("Average", "11.57 req/s"),))), end="")
    RPS
    ===
    Average  11.57 req/s
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.calc.common import Note
from pragmatic_arch.core.render import METHOD_CREDIT

_SOURCE_LABELS = MappingProxyType({"book": "book", "plugin-default": "plugin default"})


@dataclass(frozen=True)
class Fact:
    """One labelled value.

    Attributes:
        label: What the value is.
        value: Pre-formatted value.
        source: ``book``, ``plugin-default`` or empty for inputs and computed values.
    """

    label: str
    value: str
    source: str = ""


@dataclass(frozen=True)
class Table:
    """A captioned table of pre-formatted cells.

    Attributes:
        caption: Table title.
        headers: Column headers.
        rows: Rows of cells (same length as ``headers``).
    """

    caption: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Sheet:
    """A calculator worksheet.

    Attributes:
        title: Heading.
        facts: Labelled values, in display order.
        tables: Tables, in display order.
        verdict: One-line conclusion (empty when the calculation has none).
        notes: Provenance-tagged explanations.
    """

    title: str
    facts: tuple[Fact, ...] = ()
    tables: tuple[Table, ...] = ()
    verdict: str = ""
    notes: tuple[Note, ...] = ()


def _source_label(source: str) -> str:
    """Return the display label of a provenance tag.

    Args:
        source: ``book`` or ``plugin-default`` (other values pass through).

    Returns:
        Display label.
    """
    return _SOURCE_LABELS.get(source, source)


def _aligned(rows: Sequence[Sequence[str]], indent: str) -> list[str]:
    """Left-align cells into columns separated by two spaces.

    Args:
        rows: Rows of cells (header first).
        indent: Prefix for every line.

    Returns:
        Lines without trailing spaces.
    """
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return [
        (indent + "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True))).rstrip()
        for row in rows
    ]


def render_text(sheet: Sheet) -> str:
    """Render a sheet as aligned plain text.

    Args:
        sheet: Worksheet.

    Returns:
        Text ending in a newline.
    """
    lines = [sheet.title, "=" * len(sheet.title)]
    if sheet.facts:
        cells = [
            (f.label, f.value + (f"  [{_source_label(f.source)}]" if f.source else ""))
            for f in sheet.facts
        ]
        lines += _aligned(cells, "")
    for table in sheet.tables:
        lines += ["", table.caption, *_aligned([table.headers, *table.rows], "  ")]
    if sheet.verdict:
        lines += ["", f"Verdict: {sheet.verdict}"]
    if sheet.notes:
        lines += ["", "Notes", *(f"  [{n.label}] {n.text}" for n in sheet.notes)]
    return "\n".join(lines) + "\n"


def _md_cell(text: str) -> str:
    """Escape a value for a Markdown table cell or inline text.

    Args:
        text: Raw text.

    Returns:
        Text with ``|`` escaped.
    """
    return text.replace("|", "\\|")


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """Render a Markdown table.

    Args:
        headers: Column headers.
        rows: Rows of cells.

    Returns:
        Table lines.
    """
    return [
        "| " + " | ".join(_md_cell(h) for h in headers) + " |",
        "|" + "---|" * len(headers),
        *("| " + " | ".join(_md_cell(c) for c in row) + " |" for row in rows),
    ]


def render_markdown(sheet: Sheet) -> str:
    """Render a sheet as Markdown (tables, verdict, notes and the method credit).

    Args:
        sheet: Worksheet.

    Returns:
        Markdown ending in a newline.
    """
    lines = [f"## {sheet.title}", ""]
    if sheet.facts:
        if any(f.source for f in sheet.facts):
            rows = [(f.label, f.value, _source_label(f.source)) for f in sheet.facts]
            lines += [*_md_table(("Item", "Value", "Source"), rows), ""]
        else:
            rows2 = [(f.label, f.value) for f in sheet.facts]
            lines += [*_md_table(("Item", "Value"), rows2), ""]
    for table in sheet.tables:
        lines += [f"### {table.caption}", "", *_md_table(table.headers, table.rows), ""]
    if sheet.verdict:
        lines += [f"**Verdict:** {_md_cell(sheet.verdict)}", ""]
    if sheet.notes:
        lines += ["**Notes**", "", *(f"- *({n.label})* {n.text}" for n in sheet.notes), ""]
    lines.append(METHOD_CREDIT)
    return "\n".join(lines) + "\n"


_RENDERERS: Mapping[str, Callable[[Sheet], str]] = MappingProxyType(
    {"text": render_text, "md": render_markdown}
)


def render(sheet: Sheet, fmt: str) -> str:
    """Render a sheet in a human format.

    Args:
        sheet: Worksheet.
        fmt: ``text`` or ``md``.

    Returns:
        Rendered output.

    Raises:
        ValueError: For any other format (JSON is emitted from the raw result).
    """
    try:
        renderer = _RENDERERS[fmt]
    except KeyError:
        raise ValueError(f"unsupported sheet format {fmt!r}") from None
    return renderer(sheet)

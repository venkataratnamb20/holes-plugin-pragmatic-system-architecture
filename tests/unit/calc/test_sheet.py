"""Unit tests for the calculator worksheet renderer (pragmatic_arch.calc.sheet)."""

from __future__ import annotations

import pytest

from pragmatic_arch.calc.common import BOOK, PLUGIN, Note
from pragmatic_arch.calc.sheet import Fact, Sheet, Table, render, render_markdown, render_text
from pragmatic_arch.core.render import METHOD_CREDIT

SHEET = Sheet(
    title="Allowed downtime",
    facts=(
        Fact("Convention", "365-day year", PLUGIN),
        Fact("Availability", "99.9%"),
        Fact("Year", "8h 45m 36s", BOOK),
    ),
    tables=(
        Table(
            "Per period",
            ("Availability", "Year", "Day"),
            (("99.9%", "8h 45m 36s", "1m 26.4s"), ("99.99%", "52m 33.6s", "8.64s")),
        ),
    ),
    verdict="fits | comfortably",
    notes=(Note(BOOK, "Validate at 3\u00d7."), Note(PLUGIN, "Month = year / 12.")),
)


def test_render_text_aligns_columns_and_tags_sources() -> None:
    text = render_text(SHEET)
    lines = text.splitlines()
    assert lines[0] == "Allowed downtime"
    assert lines[1] == "=" * len("Allowed downtime")
    assert "Convention    365-day year  [plugin default]" in text
    assert "Availability  99.9%" in text
    assert "Year          8h 45m 36s  [book]" in text
    assert "Per period" in text
    assert "  Availability  Year        Day" in text
    assert "  99.99%        52m 33.6s   8.64s" in text
    assert "Verdict: fits | comfortably" in text
    assert "  [book] Validate at 3\u00d7." in text
    assert "  [plugin default] Month = year / 12." in text
    assert text.endswith("\n")
    assert METHOD_CREDIT not in text


def test_render_markdown_tables_escape_pipes_and_credit() -> None:
    md = render_markdown(SHEET)
    assert md.startswith("## Allowed downtime\n")
    assert "| Item | Value | Source |" in md
    assert "| Convention | 365-day year | plugin default |" in md
    assert "| Availability | 99.9% |  |" in md
    assert "### Per period" in md
    assert "| Availability | Year | Day |\n|---|---|---|" in md
    assert "**Verdict:** fits \\| comfortably" in md
    assert "- *(book)* Validate at 3\u00d7." in md
    assert md.rstrip().endswith(METHOD_CREDIT)


def test_minimal_sheet_renders_without_optional_sections() -> None:
    sheet = Sheet(title="Bare", facts=(Fact("A", "1"),))
    text = render_text(sheet)
    assert "Verdict" not in text
    assert "Notes" not in text
    md = render_markdown(sheet)
    assert "| Item | Value |\n|---|---|\n| A | 1 |" in md
    assert "Notes" not in md
    assert render_markdown(Sheet(title="Empty")).startswith("## Empty\n")
    assert render_text(Sheet(title="Empty")) == "Empty\n=====\n"


@pytest.mark.parametrize(("fmt", "renderer"), [("text", render_text), ("md", render_markdown)])
def test_render_dispatches_by_format(fmt: str, renderer: object) -> None:
    assert render(SHEET, fmt) == renderer(SHEET)  # type: ignore[operator]


def test_render_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        render(SHEET, "json")

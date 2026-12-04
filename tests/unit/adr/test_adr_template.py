"""Unit tests for record rendering and slugs (``pragmatic_arch.adr.template``)."""

from __future__ import annotations

import re

import pytest

from pragmatic_arch.adr.adl import parse_record
from pragmatic_arch.adr.template import (
    FORMATS,
    MAX_SLUG,
    AdrDraft,
    clean_title,
    draft_of,
    filename_for,
    first_record,
    render,
    slugify,
)
from pragmatic_arch.core.errors import ConfigError

SAFE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("Use db schema per module", "use-db-schema-per-module"),
        ("  Use   Postgres!!  ", "use-postgres"),
        ("Use C# & F# services", "use-c-sharp-and-f-sharp-services"),
        ("Adopt C++ core", "adopt-c-plus-plus-core"),
        ("Café für Ärzte", "cafe-fur-arzte"),
        ("Straße, Æon, Øre, Œuvre, Łódź", "strasse-aeon-ore-oeuvre-lodz"),
        ("数据库", "decision"),
        ("", "decision"),
        ("#1 priority", "1-priority"),
        ("snake_case_title", "snake-case-title"),
    ],
)
def test_slugify(title: str, slug: str) -> None:
    assert slugify(title) == slug


def test_slugify_caps_length_at_a_word_boundary() -> None:
    slug = slugify("word " * 40)
    assert len(slug) <= MAX_SLUG
    assert slug.endswith("word")
    assert SAFE.match(slug)


def test_slugify_hard_cuts_a_single_long_word() -> None:
    assert slugify("x" * 100) == "x" * MAX_SLUG
    assert slugify("x" * 100, max_len=5) == "xxxxx"


def test_slugify_keeps_exact_length_and_word_ending_on_boundary() -> None:
    assert slugify("ab cd", max_len=5) == "ab-cd"
    assert slugify("ab cde", max_len=5) == "ab"


@pytest.mark.parametrize(
    ("number", "fmt", "expected"),
    [
        (4, "md", "0004-use-x.md"),
        (12, "adoc", "0012-use-x.adoc"),
        (12345, "txt", "12345-use-x.txt"),
    ],
)
def test_filename_for(number: int, fmt: str, expected: str) -> None:
    assert filename_for(number, "Use X", fmt) == expected


def test_filename_for_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="format"):
        filename_for(1, "x", "docx")


def test_clean_title_sanitises_and_rejects_empty() -> None:
    assert clean_title("  Use\tqueues\x1b[31m now ") == "Use queues now"
    with pytest.raises(ConfigError, match="title"):
        clean_title(" \n\t ")


def test_clean_title_caps_length() -> None:
    assert len(clean_title("x" * 500)) <= 200


def _draft(**overrides: object) -> AdrDraft:
    base: dict[str, object] = {
        "number": 4,
        "title": "Use db schema per module",
        "date": "2024-09-02",
        "problem": "Modules share tables.",
        "decision": "One schema per module.",
        "pros": ("No data entanglement.", "Schemas can move later."),
        "cons": ("Migration effort per schema.",),
        "alternatives": ("Separate database per module - too complex for now.",),
        "drivers": ("QA-1", "FR-2"),
        "supersedes": (3,),
    }
    base.update(overrides)
    return AdrDraft(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize("fmt", FORMATS)
def test_render_round_trips_through_the_parser(fmt: str) -> None:
    draft = _draft()
    text = render(draft, fmt, links={3: "0003-old.md"})
    record = parse_record(text, filename_for(draft.number, draft.title, fmt))
    assert draft_of(record) == draft
    assert record.book_heading is True
    assert text.endswith("\n")
    assert "\r" not in text


@pytest.mark.parametrize("fmt", FORMATS)
def test_render_empty_draft_uses_placeholders_that_parse_as_empty(fmt: str) -> None:
    draft = AdrDraft(number=7, title="Use queues", date="2026-01-15")
    text = render(draft, fmt)
    assert "TODO" in text
    record = parse_record(text, filename_for(7, "Use queues", fmt))
    assert draft_of(record) == draft
    assert record.text("problem") == ""
    assert record.section("consequences") is not None
    assert record.section("alternatives") is not None


def test_render_markdown_layout() -> None:
    text = render(_draft(), "md", links={3: "0003-use x.md"})
    assert text.startswith("# 4. Use db schema per module\n\nDate: 2024-09-02\n")
    assert "Supersedes: [ADR-0003](0003-use%20x.md)" in text
    assert "Drivers: QA-1, FR-2" in text
    assert "## Problem" in text
    assert "### Cons" in text
    assert "## Considered alternatives" in text


def test_render_asciidoc_and_text_layouts() -> None:
    adoc = render(_draft(), "adoc", links={3: "0003-old.adoc"})
    assert adoc.startswith("= 4. Use db schema per module\n")
    assert "Supersedes: xref:0003-old.adoc[ADR-0003]" in adoc
    assert "=== Pros" in adoc
    txt = render(_draft(supersedes=(3, 9)), "txt", links={3: "0003-old.txt"})
    assert txt.startswith("4. Use db schema per module\n===========================\n")
    assert "Supersedes: ADR-0003 (0003-old.txt), ADR-0009" in txt
    assert "Problem\n-------" in txt
    assert "\nPros:\n" in txt


def test_render_without_link_target_uses_plain_ids() -> None:
    assert "Supersedes: ADR-0003\n" in render(_draft(), "md")


def test_render_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="format"):
        render(_draft(), "rst")


def test_first_record_content_and_lint_relevant_shape() -> None:
    draft = first_record("2026-01-15")
    assert (draft.number, draft.title, draft.date) == (
        1,
        "Record architecture decisions",
        "2026-01-15",
    )
    assert draft.problem
    assert draft.decision
    assert draft.pros
    assert draft.cons
    assert draft.alternatives
    record = parse_record(render(draft, "md"), filename_for(1, draft.title, "md"))
    assert record.filename == "0001-record-architecture-decisions.md"
    assert record.cons_evidence == "explicit"


def test_draft_of_prefers_heading_number_and_falls_back_to_file_number() -> None:
    record = parse_record("Just text\n", "0009-x.md")
    draft = draft_of(record)
    assert (draft.number, draft.title, draft.date) == (9, "X", "")


def test_slugify_fallback_respects_the_cap() -> None:
    assert slugify("", max_len=3) == "dec"
    assert slugify("dec", max_len=3) == "dec"

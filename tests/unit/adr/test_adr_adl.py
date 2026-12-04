"""Unit tests for the pure ADL parser (``pragmatic_arch.adr.adl``)."""

from __future__ import annotations

from datetime import date

import pytest

from pragmatic_arch.adr import adl
from pragmatic_arch.adr.adl import (
    AdrRecord,
    is_record_name,
    parse_driver_ids,
    parse_filename,
    parse_record,
    parse_refs,
)

BOOK_MD = """\
# 4. Use db schema per module

Date: 2024-09-02

Drivers: QA-1, FR-2

## Problem

Modules must not share tables.

## Decision

One schema per module.

## Consequences

### Pros

- No data entanglement.
- Schemas can move to separate databases later.

### Cons

- Migration effort per schema.

## Considered alternatives

- Separate database per module - too complex for the start.
"""


# --- file names -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "number", "slug", "ext", "strict"),
    [
        ("0001-record-architecture-decisions.md", 1, "record-architecture-decisions", "md", True),
        ("0012-use-x.adoc", 12, "use-x", "adoc", True),
        ("0003-use-y.txt", 3, "use-y", "txt", True),
        ("12345-big.md", 12345, "big", "md", True),
        ("001-short.md", 1, "short", "md", False),
        ("0002-use_modular-monolith.md", 2, "use_modular-monolith", "md", False),
        ("0021-from-inmemory -to-x.adoc", 21, "from-inmemory -to-x", "adoc", False),
        ("0023-Inbox-Outbox.adoc", 23, "Inbox-Outbox", "adoc", False),
        ("0004-use-x.rst", 4, "use-x", "rst", False),
        ("0005-no-extension", 5, "no-extension", "", False),
        ("0006.md", 6, "", "md", False),
        ("0007-trailing-dot.", 7, "trailing-dot.", "", False),
    ],
)
def test_parse_filename_variants(name: str, number: int, slug: str, ext: str, strict: bool) -> None:
    parsed = parse_filename(name)
    assert parsed is not None
    assert (parsed.number, parsed.slug, parsed.ext, parsed.strict) == (number, slug, ext, strict)


@pytest.mark.parametrize("name", ["README.md", "template.md", "adr-001.md", ".0001-x.md", ""])
def test_parse_filename_rejects_unnumbered(name: str) -> None:
    assert parse_filename(name) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("0001-x.md", True),
        ("0001-x.adoc", True),
        ("0001-x", True),
        ("0000-template.md", False),  # number 0 is the conventional template
        ("0001-diagram.png", False),
        ("README.md", False),
        (".0001-x.md", False),
    ],
)
def test_is_record_name(name: str, expected: bool) -> None:
    assert is_record_name(name) is expected


# --- references ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[ADR-0003](0003-use-x.md)", (3,)),
        ("xref:0003-use-x.adoc[ADR-0003]", (3,)),
        ("ADR-0003 (0003-use-x.txt)", (3,)),
        ("ADR 7, adr-0009", (7, 9)),
        ("3, 4", (3, 4)),
        ("#5", (5,)),
        ("[3. Use 2 DBs](0003-use-2-dbs.md)", (3,)),
        ("nothing here", ()),
        ("0000", ()),
        ("ADR-0002, ADR-0002", (2,)),
    ],
)
def test_parse_refs(text: str, expected: tuple[int, ...]) -> None:
    assert parse_refs(text) == expected


def test_parse_driver_ids_dedupes_in_order() -> None:
    assert parse_driver_ids("QA-1, FR-2 and QA-1; TC-10 BC-3 xQA-4") == (
        "QA-1",
        "FR-2",
        "TC-10",
        "BC-3",
    )


# --- book format record ------------------------------------------------------------------------


def test_parse_book_markdown_record() -> None:
    rec = parse_record(BOOK_MD, "0004-use-db-schema-per-module.md")
    assert isinstance(rec, AdrRecord)
    assert (rec.number, rec.heading_number, rec.title) == (4, 4, "Use db schema per module")
    assert rec.book_heading is True
    assert rec.heading_line == 1
    assert (rec.date, rec.date_line, rec.iso_date) == ("2024-09-02", 3, date(2024, 9, 2))
    assert rec.drivers == ("QA-1", "FR-2")
    assert rec.text("problem") == "Modules must not share tables."
    assert rec.items("pros") == (
        "No data entanglement.",
        "Schemas can move to separate databases later.",
    )
    assert rec.items("cons") == ("Migration effort per schema.",)
    assert rec.items("alternatives") == (
        "Separate database per module - too complex for the start.",
    )
    assert rec.cons_evidence == "explicit"
    assert rec.strict_filename is True
    assert rec.section("decision") is not None
    assert rec.section("status") is None
    assert rec.text("status") == ""


def test_consequences_body_includes_nested_pros_and_cons() -> None:
    rec = parse_record(BOOK_MD, "0004-x.md")
    body = rec.text("consequences")
    assert "No data entanglement." in body
    assert "Migration effort per schema." in body
    assert "Separate database" not in body


def test_parse_asciidoc_record_from_the_authors_example_shape() -> None:
    text = (
        "= 2. Use one project\n\nDate: 2023-04-15\n\n== Problem\n\nWe need a structure.\n\n"
        "== Decision\n\nOne project.\n\n== Consequences\n\n- Simple to navigate\n"
        "- If not managed properly it could become cluttered\n"
    )
    rec = parse_record(text, "0002-use-one-project.adoc")
    assert (rec.heading_number, rec.title, rec.date) == (2, "Use one project", "2023-04-15")
    assert rec.items("consequences")[1].startswith("If not managed")
    assert rec.cons_evidence == "implicit"


def test_parse_nygard_style_with_status_and_context() -> None:
    text = (
        "# 1.  Record architecture decisions\n\nDate: 2019-10-28\n\n## Status\n\nAccepted\n\n"
        "## Context\n\nWe need a log.\n\n## Decision\n\nUse ADRs.\n\n## Consequences\n\n"
        "All decisions are logged.\n"
    )
    rec = parse_record(text, "0001-record-architecture-decisions.md")
    assert rec.status == "Accepted"
    assert rec.text("problem") == "We need a log."
    assert rec.section("problem") is not None
    assert rec.section("problem").name == "Context"  # type: ignore[union-attr]
    assert rec.cons_evidence == "none"


def test_parse_adr_prefixed_heading_and_list_metadata() -> None:
    text = (
        "# ADR-0003: One database schema per module\n\n- Status: accepted\n- Date: 2026-03-16\n"
        "- Deciders: Ines\n\n## Context\n\nx\n"
    )
    rec = parse_record(text, "0003-schema-per-module.md")
    assert (rec.heading_number, rec.title, rec.book_heading) == (
        3,
        "One database schema per module",
        False,
    )
    assert (rec.status, rec.date, rec.date_line) == ("accepted", "2026-03-16", 4)


def test_parse_heading_without_number() -> None:
    rec = parse_record("# Use Postgres\n\nDate: 2024-01-01\n", "0005-use-postgres.md")
    assert (rec.heading_number, rec.title, rec.book_heading) == (None, "Use Postgres", False)


def test_parse_record_without_any_heading_falls_back_to_slug() -> None:
    rec = parse_record("just text\n", "0007-use-small-services.md")
    assert rec.title == "Use small services"
    assert rec.heading_line is None
    assert rec.heading_number is None


def test_parse_record_unnumbered_filename() -> None:
    rec = parse_record("# 1. X\n", "notes.md")
    assert (rec.number, rec.slug, rec.ext, rec.strict_filename) == (0, "notes", "md", False)


def test_title_heading_need_not_be_first_line() -> None:
    rec = parse_record("<!-- generated -->\n\n# 2. Use queues\n", "0002-use-queues.md")
    assert (rec.heading_line, rec.title) == (3, "Use queues")


def test_setext_headings_in_plain_text() -> None:
    text = (
        "3. Use queues\n=============\n\nDate: 2025-01-02\n\nProblem\n-------\n\nSlow jobs.\n\n"
        "Decision\n--------\n\nQueue them.\n"
    )
    rec = parse_record(text, "0003-use-queues.txt")
    assert (rec.heading_number, rec.title, rec.heading_line) == (3, "Use queues", 1)
    assert rec.text("problem") == "Slow jobs."
    assert rec.text("decision") == "Queue them."


def test_asciidoc_does_not_use_setext_and_treats_listing_blocks_as_code() -> None:
    text = (
        "= 1. Title\n\n== Decision\n\n----\n# not a heading\n== nor this\n----\n\n"
        "....\nliteral\n....\n"
    )
    rec = parse_record(text, "0001-title.adoc")
    assert [s.key for s in rec.sections] == ["decision"]
    assert "# not a heading" in rec.text("decision")


def test_markdown_fenced_code_hides_headings() -> None:
    text = "# 1. T\n\n## Decision\n\n```python\n# comment\n## Problem\n```\n~~~\nx\n~~~\n"
    rec = parse_record(text, "0001-t.md")
    assert [s.key for s in rec.sections] == ["decision"]
    assert "# comment" in rec.text("decision")


def test_unterminated_fence_runs_to_end_of_file() -> None:
    rec = parse_record("# 1. T\n\n## Decision\n\n```\n## Problem\n", "0001-t.md")
    assert rec.section("problem") is None


def test_comments_and_todo_placeholders_are_not_content() -> None:
    text = (
        "# 1. T\n\n## Problem\n\n<!-- TODO: fill -->\n\n## Decision\n\n<!--\nmulti\nline\n-->\n"
        "[TODO: later]\n\n## Consequences\n\n<!-- a --> still a comment line\n"
    )
    rec = parse_record(text, "0001-t.md")
    assert rec.text("problem") == ""
    assert rec.text("decision") == ""
    assert rec.text("consequences") == ""


def test_asciidoc_comments() -> None:
    text = "= 1. T\n\n== Problem\n\n// TODO: fill\n////\nblock\n////\n\n== Decision\n\nGo.\n"
    rec = parse_record(text, "0001-t.adoc")
    assert rec.text("problem") == ""
    assert rec.text("decision") == "Go."


def test_front_matter_metadata_is_read_but_not_parsed_as_headings() -> None:
    text = "---\nstatus: accepted\ndate: 2024-05-06\n---\n\n# 9. Use X\n\n## Context\n\ny\n"
    rec = parse_record(text, "0009-use-x.md")
    assert (rec.date, rec.status, rec.title) == ("2024-05-06", "accepted", "Use X")


def test_unterminated_front_matter_is_all_metadata() -> None:
    rec = parse_record("---\ndate: 2024-05-06\n# 1. Not a title\n", "0001-x.md")
    assert rec.date == "2024-05-06"
    assert rec.heading_line is None


def test_label_lines_act_as_sections_with_inline_values() -> None:
    text = (
        "1. Use cache\n\nDate: 2025-02-03\n\nProblem: reads are slow.\n\n**Decision**\n\n"
        "Add a cache.\n\nConsequences:\n\nPros: fast\nCons: invalidation is hard\n"
        "Alternatives:\n- bigger DB - costly\n"
    )
    rec = parse_record(text, "0001-use-cache.txt")
    assert rec.text("problem") == "reads are slow."
    assert rec.text("decision") == "Add a cache."
    assert rec.items("pros") == ("fast",)
    assert rec.items("cons") == ("invalidation is hard",)
    assert rec.items("alternatives") == ("bigger DB - costly",)
    assert rec.cons_evidence == "explicit"


def test_section_heading_numbering_and_emphasis_are_normalised() -> None:
    text = "# 1. T\n\n## 2.1 **Problem description:**\n\nx\n\n## `Decision Outcome`\n\ny\n"
    rec = parse_record(text, "0001-t.md")
    assert rec.text("problem") == "x"
    assert rec.text("decision") == "y"


def test_unknown_sections_are_kept_without_key() -> None:
    rec = parse_record("# 1. T\n\n## Notes\n\nn\n", "0001-t.md")
    assert [(s.key, s.name) for s in rec.sections] == [(None, "Notes")]


def test_date_section_and_status_section() -> None:
    text = "# 1. T\n\n## Date\n\n2024-01-02\n\n## Status\n\n\nSuperseded\n"
    rec = parse_record(text, "0001-t.md")
    assert (rec.date, rec.date_line, rec.status) == ("2024-01-02", 5, "Superseded")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-09-02", date(2024, 9, 2)),
        ("2024-09-02 (decided in workshop)", date(2024, 9, 2)),
        ("2024-13-02", None),
        ("02/09/2024", None),
        ("2024-9-2", None),
    ],
)
def test_iso_date_validation(value: str, expected: date | None) -> None:
    rec = parse_record(f"# 1. T\n\nDate: {value}\n", "0001-t.md")
    assert rec.iso_date == expected


def test_missing_date() -> None:
    rec = parse_record("# 1. T\n", "0001-t.md")
    assert (rec.date, rec.date_line, rec.iso_date) == (None, None, None)


def test_emphasised_metadata_and_log_date_is_ignored() -> None:
    text = "# 1. T\n\nLog date: 2020-01-01\n\n**Date:** 2019-07-01\n"
    rec = parse_record(text, "0001-t.md")
    assert rec.date == "2019-07-01"


def test_supersedes_and_superseded_by_metadata_and_sections() -> None:
    text = (
        "# 5. T\n\nSupersedes: [ADR-0003](0003-x.md), ADR-0004\n\nSuperseded by: ADR-0009\n\n"
        "## Supersedes\n\n- ADR-0002\n\n## Drivers\n\n- QA-7\n\n## Problem\n\nSee QA-8 and FR-1.\n"
    )
    rec = parse_record(text, "0005-t.md")
    assert rec.supersedes == (3, 4, 2)
    assert rec.superseded_by == (9,)
    assert rec.drivers == ("QA-7",)
    assert rec.driver_refs == ("QA-7", "QA-8", "FR-1")


def test_driver_ids_in_code_or_comments_do_not_count() -> None:
    text = "# 1. T\n\n<!-- QA-1 -->\n\n```\nFR-2\n```\n"
    assert parse_record(text, "0001-t.md").driver_refs == ()


def test_crlf_and_bom_are_normalised() -> None:
    rec = parse_record("﻿# 1. T\r\n\r\nDate: 2024-01-01\r\n", "0001-t.md")
    assert (rec.title, rec.date) == ("T", "2024-01-01")


def test_items_paragraphs_and_continuations() -> None:
    text = (
        "# 1. T\n\n## Consequences\n\n- first item\n  continues here\n* second\n1. third\n\n"
        "A paragraph item\nwith two lines.\n\nAnother paragraph.\n"
    )
    rec = parse_record(text, "0001-t.md")
    assert rec.items("consequences") == (
        "first item continues here",
        "second",
        "third",
        "A paragraph item with two lines.",
        "Another paragraph.",
    )
    assert rec.items("pros") == ()


def test_cons_evidence_rules() -> None:
    explicit_pros_only = "# 1. T\n\n## Consequences\n\n### Pros\n\n- could be faster\n"
    empty_cons = "# 1. T\n\n## Consequences\n\n- may break\n\n### Cons\n\n"
    no_consequences = "# 1. T\n\n## Decision\n\nGo.\n"
    assert parse_record(explicit_pros_only, "0001-t.md").cons_evidence == "none"
    assert parse_record(empty_cons, "0001-t.md").cons_evidence == "none"
    assert parse_record(no_consequences, "0001-t.md").cons_evidence == "none"


def test_body_blank_runs_are_collapsed() -> None:
    rec = parse_record("# 1. T\n\n## Decision\n\na\n\n\n\nb\n\n", "0001-t.md")
    assert rec.text("decision") == "a\n\nb"


def test_md_closing_hashes_and_csharp_title() -> None:
    assert parse_record("# 1. Use C#\n", "0001-x.md").title == "Use C#"
    assert parse_record("# 1. Use X ##\n", "0001-x.md").title == "Use X"


def test_deeply_indented_hash_line_is_not_a_heading() -> None:
    rec = parse_record("    # 1. code\n", "0001-x.md")
    assert rec.heading_line is None


def test_adoc_accepts_markdown_style_headings_but_md_ignores_equals() -> None:
    assert parse_record("# 1. T\n", "0001-t.adoc").title == "T"
    assert parse_record("= 1. T\n", "0001-t.md").heading_line is None


def test_module_exports() -> None:
    assert "parse_record" in adl.__all__


def test_numbered_level_one_heading_is_the_title_even_if_it_reads_like_a_section() -> None:
    rec = parse_record("# 2. Options\n\n## Problem\n\nx\n", "0002-options.md")
    assert (rec.title, rec.heading_number) == ("Options", 2)
    assert [s.key for s in rec.sections] == ["problem"]
    unnumbered = parse_record("# Problem\n\nx\n", "0003-x.md")
    assert unnumbered.heading_line is None
    assert unnumbered.text("problem") == "x"


@pytest.mark.parametrize("name", ["٣٣-x.md", "1234567890123456-x.md"])
def test_only_ascii_numbers_of_sane_length_name_records(name: str) -> None:
    assert parse_filename(name) is None
    assert not is_record_name(name)


def test_huge_numbers_in_text_do_not_crash() -> None:
    digits = "9" * 5000
    rec = parse_record(f"# {digits}. T\n\nSupersedes: ADR-{digits}, {digits}\n", "0001-t.md")
    assert rec.heading_number is None
    assert rec.supersedes == ()


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("# 1. T\n\n## Decision\n\nGo.\n\n<!-- never closed\n## Problem\n", "0001-t.md"),
        ("= 1. T\n\n== Decision\n\nGo.\n\n////\n== Problem\n", "0001-t.adoc"),
    ],
)
def test_unterminated_comments_run_to_end_of_file(text: str, name: str) -> None:
    rec = parse_record(text, name)
    assert rec.section("problem") is None
    assert rec.text("decision") == "Go."


def test_metadata_lines_inside_a_section_are_not_body_text() -> None:
    rec = parse_record("# 1. T\n\n## Problem\n\nDate: 2024-01-01\n\nSlow.\n", "0001-t.md")
    assert (rec.text("problem"), rec.date, rec.date_line) == ("Slow.", "2024-01-01", 5)

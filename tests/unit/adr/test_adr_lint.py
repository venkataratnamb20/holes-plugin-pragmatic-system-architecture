"""Unit tests for the ADL linter (``pragmatic_arch.adr.lint``)."""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from pragmatic_arch.adr.adl import AdrRecord, parse_record
from pragmatic_arch.adr.lint import (
    MAX_TYPO_CHARS,
    RULES,
    LintOptions,
    edit_size,
    is_error,
    lint,
)
from pragmatic_arch.adr.template import AdrDraft, filename_for, render
from pragmatic_arch.core.model import Severity

DIR = "architecture-decision-log"


def _good(number: int, date: str = "2026-01-10", **extra: object) -> AdrRecord:
    fields: dict[str, object] = {
        "number": number,
        "title": f"Decide thing {number}",
        "date": date,
        "problem": "A force.",
        "decision": "We decide.",
        "pros": ("Faster.",),
        "cons": ("Costs more.",),
        "alternatives": ("Other - rejected.",),
        "drivers": ("QA-1",),
    }
    fields.update(extra)
    draft = AdrDraft(**fields)  # type: ignore[arg-type]
    return parse_record(render(draft, "md"), filename_for(number, draft.title, "md"))


def _ids(findings: Iterable[object]) -> list[str]:
    return [f.rule_id for f in findings]  # type: ignore[attr-defined]


def test_clean_log_has_no_findings() -> None:
    records = [_good(1), _good(2, "2026-01-11"), _good(3, "2026-01-11")]
    assert lint(records, directory=DIR, exists=True) == ()


def test_rules_are_adr_prefixed_and_use_adr_categories() -> None:
    assert all(r.id.startswith("ADR-") for r in RULES)
    assert {r.category for r in RULES} == {"adr-format", "no-adr"}
    assert len({r.id for r in RULES}) == len(RULES)


@pytest.mark.parametrize("exists", [True, False])
def test_empty_or_missing_log(exists: bool) -> None:
    (finding,) = lint([], directory=DIR, exists=exists)
    assert finding.rule_id == "ADR-NO-LOG"
    assert finding.category == "no-adr"
    assert finding.location is not None
    assert finding.location.path == DIR
    assert ("no records" in finding.message) is exists
    assert is_error(finding)


def test_missing_log_at_repository_root_reports_dot() -> None:
    (finding,) = lint([], directory="", exists=False)
    assert finding.location is not None
    assert finding.location.path == "."


def test_filename_rule_is_a_warning_unless_strict_book() -> None:
    record = parse_record(render(_draft(2), "md"), "0002-use_x.md")
    normal = list(lint([_good(1), record], directory=DIR, exists=True))
    assert _ids(normal) == ["ADR-FILENAME"]
    assert normal[0].severity is Severity.LOW
    assert normal[0].location is not None
    assert normal[0].location.path == f"{DIR}/0002-use_x.md"
    strict = lint([_good(1), record], directory=DIR, exists=True, options=LintOptions(True))
    assert strict[0].severity is Severity.MEDIUM


def _draft(number: int, **extra: object) -> AdrDraft:
    fields: dict[str, object] = {
        "number": number,
        "title": "X",
        "date": "2026-01-10",
        "problem": "p",
        "decision": "d",
        "pros": ("a",),
        "cons": ("b",),
        "alternatives": ("c",),
        "drivers": ("QA-1",),
    }
    fields.update(extra)
    return AdrDraft(**fields)  # type: ignore[arg-type]


def test_duplicate_numbers_and_gaps() -> None:
    a = _good(1)
    b = parse_record(render(_draft(1), "md"), "0001-other.md")
    c = _good(4)
    findings = lint([a, b, c], directory=DIR, exists=True)
    assert _ids(findings) == ["ADR-NUMBER-GAP", "ADR-DUPLICATE-NUMBER"]
    gap, dup = findings
    assert "2, 3" in gap.message
    assert gap.severity is Severity.LOW
    assert gap.location is not None
    assert gap.location.path == DIR
    assert dup.location is not None
    assert dup.location.path.endswith("0001-other.md")
    assert is_error(dup)
    assert not is_error(gap)


def test_many_gaps_are_summarised() -> None:
    findings = lint([_good(1), _good(30)], directory=DIR, exists=True)
    assert "…" in findings[0].message


def test_title_rules() -> None:
    no_heading = parse_record("Date: 2026-01-01\n", "0001-x.md")
    unnumbered = parse_record("# Use X\n\nDate: 2026-01-01\n", "0001-use-x.md")
    mismatch = parse_record("# 7. Use X\n\nDate: 2026-01-01\n", "0001-use-x.md")
    prefixed = parse_record("# ADR-0001: Use X\n\nDate: 2026-01-01\n", "0001-use-x.md")
    for record, rule in [
        (no_heading, "ADR-TITLE-MISSING"),
        (unnumbered, "ADR-HEADING-FORMAT"),
        (mismatch, "ADR-HEADING-MISMATCH"),
    ]:
        assert rule in _ids(lint([record], directory=DIR, exists=True))
    assert "ADR-HEADING-FORMAT" not in _ids(lint([prefixed], directory=DIR, exists=True))
    strict = lint([prefixed], directory=DIR, exists=True, options=LintOptions(strict_book=True))
    heading = [f for f in strict if f.rule_id == "ADR-HEADING-FORMAT"]
    assert heading
    assert heading[0].severity is Severity.MEDIUM


def test_date_rules() -> None:
    missing = parse_record("# 1. X\n", "0001-x.md")
    invalid = parse_record("# 1. X\n\nDate: 15/04/2023\n", "0001-x.md")
    assert "ADR-DATE-MISSING" in _ids(lint([missing], directory=DIR, exists=True))
    found = [
        f for f in lint([invalid], directory=DIR, exists=True) if f.rule_id == "ADR-DATE-INVALID"
    ]
    assert found
    assert found[0].location is not None
    assert found[0].location.line == 3
    assert found[0].evidence == "15/04/2023"


def test_dates_must_not_decrease_with_numbers() -> None:
    records = [_good(1, "2026-02-01"), _good(2, "2026-01-01"), _good(3, "bad"), _good(4, "2026-03")]
    order = [f for f in lint(records, directory=DIR, exists=True) if f.rule_id == "ADR-DATE-ORDER"]
    assert len(order) == 1
    assert "ADR-0001" in order[0].message
    assert order[0].added


def test_one_misdated_record_yields_one_date_warning_not_a_cascade() -> None:
    records = [_good(1, "2026-03-01"), _good(2, "2026-01-01"), _good(3, "2026-01-02")]
    order = [f for f in lint(records, directory=DIR, exists=True) if f.rule_id == "ADR-DATE-ORDER"]
    assert [f.location.path.split("/")[-1][:4] for f in order] == ["0002"]  # type: ignore[union-attr]


def test_required_sections_missing_and_empty() -> None:
    text = "# 1. X\n\nDate: 2026-01-01\n\n## Context\n\n<!-- TODO -->\n\n## Decision\n\nGo.\n"
    findings = lint([parse_record(text, "0001-x.md")], directory=DIR, exists=True)
    ids = _ids(findings)
    assert ids.count("ADR-SECTION-EMPTY") == 1
    assert ids.count("ADR-SECTION-MISSING") == 1
    missing = next(f for f in findings if f.rule_id == "ADR-SECTION-MISSING")
    assert "Consequences" in missing.message
    assert missing.key == "consequences"
    assert "ADR-NO-CONS" not in ids  # consequences missing is already reported


def test_fresh_template_fails_until_filled_in() -> None:
    record = parse_record(render(AdrDraft(2, "Use X", "2026-01-02"), "md"), "0002-use-x.md")
    ids = _ids(lint([_good(1), record], directory=DIR, exists=True))
    assert ids.count("ADR-SECTION-EMPTY") == 3
    assert "ADR-NO-ALTERNATIVES" in ids


def test_cons_and_alternatives_are_warnings() -> None:
    text = (
        "# 1. X\n\nDate: 2026-01-01\n\nDrivers: QA-1\n\n## Problem\n\np\n\n## Decision\n\nd\n\n"
        "## Consequences\n\n- Simple.\n"
    )
    findings = lint([parse_record(text, "0001-x.md")], directory=DIR, exists=True)
    assert _ids(findings) == ["ADR-NO-ALTERNATIVES", "ADR-NO-CONS"]
    assert not any(is_error(f) for f in findings)
    assert findings[1].confidence == "medium"


def test_implicit_cons_are_accepted() -> None:
    text = (
        "# 1. X\n\nDate: 2026-01-01\n\nDrivers: QA-1\n\n## Problem\n\np\n\n## Decision\n\nd\n\n"
        "## Consequences\n\n- Simple.\n- Migrations could be harder.\n\n## Alternatives\n\n- y\n"
    )
    assert lint([parse_record(text, "0001-x.md")], directory=DIR, exists=True) == ()


def test_supersedes_must_point_to_an_existing_older_record() -> None:
    records = [_good(1), _good(2, supersedes=(1, 5)), _good(3, supersedes=(3,))]
    bad = [
        f for f in lint(records, directory=DIR, exists=True) if f.rule_id == "ADR-BAD-SUPERSEDES"
    ]
    assert [f.key for f in bad] == ["5", "3"]
    assert "does not exist" in bad[0].message
    assert "not older" in bad[1].message


def test_driver_reference_rules_are_skipped_in_strict_book_mode() -> None:
    record = _good(2, drivers=())
    meta = parse_record(
        render(
            AdrDraft(
                1, "Record architecture decisions", "2026-01-10", "p", "d", ("a",), ("b",), ("c",)
            ),
            "md",
        ),
        "0001-record-architecture-decisions.md",
    )
    findings = lint([meta, record], directory=DIR, exists=True)
    assert _ids(findings) == ["ADR-NO-DRIVER-REF"]
    assert findings[0].severity is Severity.INFO
    assert findings[0].added
    assert lint([meta, record], directory=DIR, exists=True, options=LintOptions(True)) == ()


def test_unknown_driver_ids_warn_only_when_a_register_exists() -> None:
    record = _good(1, drivers=("QA-1", "FR-9"))
    known = LintOptions(known_drivers=frozenset({"QA-1"}))
    found = lint([record], directory=DIR, exists=True, options=known)
    assert _ids(found) == ["ADR-UNKNOWN-DRIVER"]
    assert found[0].key == "FR-9"
    assert found[0].severity is Severity.LOW
    assert lint([record], directory=DIR, exists=True) == ()
    strict = LintOptions(strict_book=True, known_drivers=frozenset({"QA-1"}))
    assert lint([record], directory=DIR, exists=True, options=strict) == ()


def test_unreadable_record_is_reported_and_skipped() -> None:
    record = AdrRecord("0001-x.md", 1, "x", "md", True, "X", readable=False)
    assert _ids(lint([record], directory=DIR, exists=True)) == ["ADR-UNREADABLE"]


def test_records_without_a_number_get_no_heading_mismatch() -> None:
    record = parse_record("# 3. X\n\nDate: 2026-01-01\n", "x.md")
    assert "ADR-HEADING-MISMATCH" not in _ids(lint([record], directory=DIR, exists=True))


# --- immutability ------------------------------------------------------------------------------


def test_edit_size_ignores_whitespace_reflow_and_status_lines() -> None:
    old = "# 1. X\n\n## Status\n\nAccepted\n\nThe quick brown fox jumps.\n"
    new = (
        "# 1. X\n\n## Status\n\nSuperseded by ADR-0005\n\nThe quick\n   brown fox jumps.\n\n"
        "- Status: superseded\n"
    )
    assert edit_size(old, old) == 0
    assert edit_size(old, new) == len("Accepted")
    assert edit_size("We use postgress.", "We use postgres.") == 1


def test_edit_size_counts_real_edits_and_caps_big_blocks() -> None:
    assert edit_size("Decision: A.", "Decision: B, with caching and a queue.") > MAX_TYPO_CHARS
    big_old, big_new = "a " * 6000, "b " * 6000
    assert edit_size(big_old, big_new) == len(("a " * 6000).strip())


def test_git_immutability_flags_edits_beyond_typo_size() -> None:
    a, b = _good(1), _good(2)
    history = {
        a.filename: ("We decide.", "We decide!"),
        b.filename: ("We decide.", "We decided to adopt Kafka for everything instead."),
    }
    findings = lint([a, b], directory=DIR, exists=True, options=LintOptions(history=history))
    assert _ids(findings) == ["ADR-EDITED"]
    assert findings[0].location is not None
    assert findings[0].location.path.endswith(b.filename)
    assert is_error(findings[0])


def test_gap_check_is_cheap_for_date_style_numbers() -> None:
    records = [parse_record(render(_draft(1), "md"), "20230415-a.md"), _good(2)]
    (gap,) = [f for f in lint(records, directory=DIR, exists=True) if f.rule_id == "ADR-NUMBER-GAP"]
    assert gap.message.startswith("Record numbers skip 1, 3, 4, 5")
    assert "…" in gap.message

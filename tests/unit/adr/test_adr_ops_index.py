"""Unit tests for record planning (``adr.ops``) and the index/list views (``adr.index``)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from pragmatic_arch.adr.adl import AdrRecord, parse_record
from pragmatic_arch.adr.index import (
    BEGIN,
    END,
    IndexRow,
    index_rows,
    list_markdown,
    list_text,
    merge_readme,
    render_table,
    rows_to_json,
)
from pragmatic_arch.adr.lint import lint
from pragmatic_arch.adr.ops import (
    PlannedFile,
    dominant_format,
    next_number,
    parse_drivers_arg,
    parse_supersedes_arg,
    plan_init,
    plan_new,
    today,
)
from pragmatic_arch.core.errors import ConfigError


def _parse(files: tuple[PlannedFile, ...]) -> list[AdrRecord]:
    return [parse_record(f.text, f.filename) for f in files]


# --- ops ------------------------------------------------------------------------------------


def test_next_number_is_max_plus_one() -> None:
    assert next_number([]) == 1
    records = [parse_record("", "0002-a.md"), parse_record("", "0007-b.md")]
    assert next_number(records) == 8


def test_dominant_format_follows_the_existing_log() -> None:
    assert dominant_format([]) == "md"
    adoc = [parse_record("", "0001-a.adoc"), parse_record("", "0002-b.adoc")]
    assert dominant_format([*adoc, parse_record("", "0003-c.md")]) == "adoc"
    assert dominant_format([parse_record("", "0001-a.rst")]) == "md"
    tie = [parse_record("", "0001-a.txt"), parse_record("", "0002-b.md")]
    assert dominant_format(tie) == "md"


def test_plan_init_writes_record_one_only_for_an_empty_log() -> None:
    (planned,) = plan_init([], date="2026-01-15", fmt="adoc")
    assert planned.filename == "0001-record-architecture-decisions.adoc"
    assert planned.number == 1
    (record,) = _parse((planned,))
    assert lint([record], directory="adl", exists=True) == ()
    assert plan_init([record], date="2026-01-15", fmt="md") == ()


def test_plan_new_on_an_empty_log_starts_the_log_first() -> None:
    planned = plan_new([], title="Use Postgres", date="2026-01-15", fmt="md")
    assert [p.filename for p in planned] == [
        "0001-record-architecture-decisions.md",
        "0002-use-postgres.md",
    ]
    assert planned[1].title == "Use Postgres"
    assert planned[1].text.startswith("# 2. Use Postgres\n")


def test_plan_new_links_superseded_records_and_drivers() -> None:
    existing = _parse(plan_new([], title="Use MySQL", date="2026-01-01", fmt="md"))
    (planned,) = plan_new(
        existing,
        title="  Use\tPostgres ",
        date="2026-01-15",
        fmt="md",
        supersedes=(2,),
        drivers=("QA-1",),
    )
    record = parse_record(planned.text, planned.filename)
    assert (record.number, record.title, record.supersedes, record.drivers) == (
        3,
        "Use Postgres",
        (2,),
        ("QA-1",),
    )
    assert "(0002-use-mysql.md)" in planned.text


def test_plan_new_rejects_unknown_supersedes_targets_and_empty_titles() -> None:
    with pytest.raises(ConfigError, match="ADR-0004"):
        plan_new([], title="X", date="2026-01-15", fmt="md", supersedes=(4,))
    with pytest.raises(ConfigError, match="title"):
        plan_new([], title="   ", date="2026-01-15", fmt="md")


@pytest.mark.parametrize(
    ("values", "expected"),
    [([], ()), (["3"], (3,)), (["3,4", "0005"], (3, 4, 5)), (["ADR-0007", "7"], (7,))],
)
def test_parse_supersedes_arg(values: list[str], expected: tuple[int, ...]) -> None:
    assert parse_supersedes_arg(values) == expected


@pytest.mark.parametrize("value", ["x", "0", "-1", "3;4", ""])
def test_parse_supersedes_arg_rejects_garbage(value: str) -> None:
    with pytest.raises(ConfigError, match="supersedes"):
        parse_supersedes_arg([value])


def test_parse_drivers_arg() -> None:
    assert parse_drivers_arg(["qa-1, FR-2", "QA-1", " "]) == ("QA-1", "FR-2")
    with pytest.raises(ConfigError, match="drivers"):
        parse_drivers_arg(["perf"])


def test_today_uses_the_override_in_utc_else_the_local_clock() -> None:
    override = datetime(2026, 1, 15, 23, 30, tzinfo=timezone.utc)
    local = datetime(2026, 1, 16, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    assert today(override, lambda: local) == "2026-01-15"
    assert today(None, lambda: local) == "2026-01-16"


# --- index ----------------------------------------------------------------------------------


def _log() -> list[AdrRecord]:
    first = _parse(plan_new([], title="Use MySQL", date="2026-01-01", fmt="md"))
    third = _parse(
        plan_new(
            first, title="Use Postgres | not MySQL", date="2026-01-15", fmt="md", supersedes=(2,)
        )
    )
    legacy = parse_record("# 4. Old\n\nSuperseded by: ADR-0009\n", "0004-old file.md")
    return [*first, *third, legacy]


def test_index_rows_compute_superseded_by() -> None:
    rows = index_rows(_log())
    assert [r.number for r in rows] == [1, 2, 3, 4]
    assert rows[1].superseded_by == (3,)
    assert rows[2].supersedes == (2,)
    assert rows[3].superseded_by == (9,)
    assert rows[3].date == ""


def test_render_table_escapes_and_links() -> None:
    table = render_table(index_rows(_log()))
    assert table.splitlines()[0] == "| # | Title | Date | Supersedes | Superseded by |"
    assert "[Use Postgres \\| not MySQL](0003-use-postgres-not-mysql.md)" in table
    assert "| [0002](0002-use-mysql.md) |" in table
    assert "[Old](0004-old%20file.md)" in table
    assert "| 0009 |" in table  # unknown record: plain number, no link


def test_render_table_empty() -> None:
    assert "_No records yet._" in render_table(())


def test_merge_readme_creates_appends_and_replaces() -> None:
    rows = index_rows(_log())
    fresh = merge_readme(None, rows)
    assert fresh.startswith("# Architecture Decision Log\n")
    assert BEGIN in fresh
    assert END in fresh
    handwritten = "# Our decisions\n\nRead these first.\n"
    appended = merge_readme(handwritten, rows)
    assert appended.startswith(handwritten)
    assert appended.endswith(f"{END}\n")
    edited = appended.replace("Read these first.", "Read these first!") + "\nFooter.\n"
    replaced = merge_readme(edited, rows[:1])
    assert "Read these first!" in replaced
    assert replaced.endswith("Footer.\n")
    assert "0002-use-mysql.md" not in replaced
    assert merge_readme(replaced, rows[:1]) == replaced
    assert merge_readme(edited.replace("\n", "\r\n"), rows[:1]) == replaced


@pytest.mark.parametrize(
    "text",
    [f"x\n{BEGIN}\nold\n", f"x\n{END}\n", f"{END}\n{BEGIN}\n", f"{BEGIN}\n{BEGIN}\n{END}\n"],
)
def test_merge_readme_rejects_unbalanced_markers(text: str) -> None:
    with pytest.raises(ConfigError, match="marker"):
        merge_readme(text, ())


def test_list_views() -> None:
    rows = index_rows(_log())
    text = list_text(rows)
    assert text.splitlines()[0].startswith("0001  2026-01-01  Record architecture decisions")
    assert "superseded by 0003" in text
    assert "supersedes 0002" in text
    assert list_text(()) == "No records.\n"
    md = list_markdown(rows)
    assert (
        "| 0003 | Use Postgres \\| not MySQL | 2026-01-15 | `0003-use-postgres-not-mysql.md`" in md
    )
    assert list_markdown(()) == "_No records._\n"
    data = rows_to_json(rows)
    assert data[1] == {
        "number": 2,
        "title": "Use MySQL",
        "date": "2026-01-01",
        "file": "0002-use-mysql.md",
        "supersedes": [],
        "superseded_by": [3],
    }


def test_index_row_titles_are_sanitised() -> None:
    record = parse_record("# 1. \x1b[31mEvil\x1b[0m title\n", "0001-x.md")
    (row,) = index_rows([record])
    assert row == IndexRow(1, "Evil title", "", "0001-x.md", (), ())

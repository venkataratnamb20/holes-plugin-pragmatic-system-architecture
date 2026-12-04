"""Unit tests for the workshop Facade and the shared lint report renderers."""

from __future__ import annotations

import json

import pytest

from pragmatic_arch.domain import workshop as ws
from pragmatic_arch.domain.coverage import ProcessRef
from pragmatic_arch.domain.report import (
    LintReport,
    report_markdown,
    report_text,
    report_to_dict,
    summary_line,
)


@pytest.mark.parametrize(
    ("path", "text", "kind"),
    [
        ("a.story.md", "E: x happened\n", "story"),
        ("a.BOARD.md", "1. Patient makes call\n", "board"),
        ("notes.md", "1. Patient makes call\n2. Doctor reads it\n", "story"),
        ("notes.md", "E: Invoice sent\n1. Patient pays\n", "board"),
        ("notes.md", "", "board"),
    ],
)
def test_detect_kind(path: str, text: str, kind: str) -> None:
    assert ws.detect_kind(path, text) == kind


def test_processes_from_markdown_section_block_and_json() -> None:
    section = "## Processes\n- Invoicing (critical)\n"
    assert ws.processes_from_source("case-profile.md", section) == (ProcessRef("Invoicing", True),)
    block = '```pragmatic-arch domain\n{"processes": [{"name": "Billing"}]}\n```\n'
    assert ws.processes_from_source("context-map.md", block) == (ProcessRef("Billing"),)
    empty_block = '```pragmatic-arch domain\n{"processes": []}\n```\n'
    assert ws.processes_from_source("context-map.md", empty_block) == ()
    data = json.dumps({"processes": [{"name": "Claims", "criticality": "critical"}]})
    assert ws.processes_from_source("context-map.json", data) == (ProcessRef("Claims", True),)
    assert ws.processes_from_source("context-map.json", "not json") == ()
    assert ws.processes_from_source("context-map.json", "[1]") == ()
    assert ws.processes_from_source("x.md", "") == ()


def test_lint_and_render_document_dispatch() -> None:
    board = ws.lint_document("b.md", "## Lane: Billing\nE: Invoice sent\n", kind="board")
    assert board.kind == "board"
    story = ws.lint_document(
        "s.md", "1. Patient pays the invoice\n", processes=(ProcessRef("Invoicing"),), source="p"
    )
    assert story.kind == "story"
    assert story.coverage is not None
    assert story.coverage.source == "p"
    assert ws.render_document("s.story.md", "1. Patient pays the invoice\n")[0] == "story"
    kind, source = ws.render_document("b.md", "E: Invoice sent\n", kind="board")
    assert kind == "board"
    assert source.startswith("flowchart LR")
    assert "Event Storming board" in ws.FORMAT_HELP


def test_report_renderers() -> None:
    report = ws.lint_document(
        "b.board.md", "## Processes\n- Shipping\n## Lane: Billing\nE: Schedule it\n"
    )
    data = report_to_dict(report)
    assert data["kind"] == "board"
    assert data["coverage"]["uncovered"][0]["process"] == "Shipping"  # type: ignore[index]
    assert {f["rule_id"] for f in data["findings"]} >= {"ES-NOT-PAST-TENSE", "ES-COVERAGE-GAP"}  # type: ignore[union-attr]
    md = report_markdown(report)
    assert md.startswith("# Event Storming board lint: `b.board.md`")
    assert "## Discovery coverage" in md
    text = report_text(report)
    assert "Uncovered processes:" in text
    assert "  - Shipping: Where does 'Shipping' happen" in text


def test_report_renderers_without_coverage_or_path() -> None:
    report = LintReport("story", "", {"state": None, "groups": [], "notes": {}, "n": 2}, ())
    assert summary_line(report) == "state: unknown; groups: none; notes: none; n: 2"
    assert report_to_dict(report)["coverage"] is None
    assert "`-`" in report_markdown(report)
    assert report_text(report).startswith("Domain story -: ")
    assert "Uncovered" not in report_text(report)

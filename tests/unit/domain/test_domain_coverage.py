"""Unit tests for kickoff process lists and the discovery-coverage check (02a P4.9)."""

from __future__ import annotations

from pragmatic_arch.domain import coverage as cov
from pragmatic_arch.domain.coverage import ProcessRef

CASE_PROCESSES = (
    ProcessRef("Appointment scheduling", critical=False),
    ProcessRef("Medical records management"),
    ProcessRef("Patient treatment", critical=True),
    ProcessRef("Drug prescription"),
    ProcessRef("Invoicing"),
)


def test_parse_processes_section_reads_list_items_and_criticality() -> None:
    text = (
        "# Case profile\n"
        "Intro\n"
        "## Processes\n"
        "- **Patient treatment** (critical)\n"
        "* Appointment scheduling [normal]\n"
        "1. Invoicing - critical\n"
        "- \n"
        "not a list item\n"
        "## Other\n"
        "- Ignored\n"
    )
    found = cov.parse_processes_section(text)
    assert found == (
        ProcessRef("Patient treatment", critical=True, line=4),
        ProcessRef("Appointment scheduling", critical=False, line=5),
        ProcessRef("Invoicing", critical=True, line=6),
    )


def test_parse_processes_section_accepts_kickoff_heading_variants() -> None:
    assert cov.parse_processes_section("### Kickoff process list\n- A\n")[0].name == "A"
    assert cov.parse_processes_section("## Process list ##\n- B\n")[0].name == "B"
    assert cov.parse_processes_section("## Processing notes\n- C\n") == ()
    assert cov.parse_processes_section("no headings\n- D\n") == ()


def test_processes_from_domain_block() -> None:
    data = {
        "processes": [
            {"name": "Invoicing", "criticality": "normal"},
            {"name": "Patient treatment", "criticality": "critical"},
            "Drug prescription",
            {"criticality": "critical"},
            {"name": "  "},
            3,
        ]
    }
    assert cov.processes_from_domain(data) == (
        ProcessRef("Invoicing"),
        ProcessRef("Patient treatment", critical=True),
        ProcessRef("Drug prescription"),
    )
    assert cov.processes_from_domain({"processes": "x"}) == ()
    assert cov.processes_from_domain({}) == ()


def test_coverage_against_story_groups_finds_the_books_two_missed_areas() -> None:
    groups = ("Appointment Scheduling", "Patient Treatment", "Invoicing")
    result = cov.check_coverage(CASE_PROCESSES, groups, source="case-profile.md", basis="groups")
    assert [i.process for i in result.uncovered] == [
        "Medical records management",
        "Drug prescription",
    ]
    assert [i.process for i in result.covered] == [
        "Appointment scheduling",
        "Patient treatment",
        "Invoicing",
    ]
    assert result.covered[0].matched == ("Appointment Scheduling",)
    assert all(len(i.questions) >= 3 for i in result.uncovered)
    assert "Drug prescription" in result.uncovered[1].questions[0]
    assert result.source == "case-profile.md"
    assert result.basis == "groups"


def test_coverage_falls_back_to_text_mentions_without_areas() -> None:
    text = "Patient makes a call. Front desk sends the invoice to the patient for treatment."
    result = cov.check_coverage(
        (ProcessRef("Patient treatment"), ProcessRef("Drug prescription"), ProcessRef("the")),
        (),
        source="story",
        basis="text",
        text=text,
    )
    assert [i.process for i in result.covered] == ["Patient treatment"]
    assert result.covered[0].matched == ("(mentioned in text)",)
    assert [i.process for i in result.uncovered] == ["Drug prescription", "the"]


def test_coverage_to_dict() -> None:
    result = cov.check_coverage((ProcessRef("A"),), ("A",), source="s", basis="lanes")
    assert cov.coverage_to_dict(result) == {
        "source": "s",
        "basis": "lanes",
        "covered": [{"process": "A", "matched": ["A"]}],
        "uncovered": [],
    }


def test_coverage_markdown_lists_questions() -> None:
    result = cov.check_coverage((ProcessRef("Invoicing"),), (), source="s", basis="lanes")
    md = cov.coverage_markdown(result)
    assert "## Discovery coverage" in md
    assert "Invoicing" in md
    assert "- [ ] Invoicing" in md
    covered = cov.coverage_markdown(
        cov.check_coverage((ProcessRef("A"),), ("A",), source="s", basis="lanes")
    )
    assert "- [x] A (A)" in covered

"""Unit tests for the Event Storming board parser, rules and Mermaid export."""

from __future__ import annotations

import pytest

from pragmatic_arch.core.model import Severity
from pragmatic_arch.domain import board_lint as bl
from pragmatic_arch.domain.coverage import ProcessRef
from pragmatic_arch.domain.mermaid import lint_flowchart

BIG_PICTURE = """\
# Board: Patient treatment (as-is)
Level: Big Picture
State: as-is

## Processes
- Appointment scheduling
- Patient treatment (critical)
- Drug prescription
- Medical records management
- Invoicing

## Lane: Appointment Scheduling
E: Appointment requested
E: Appointment confirmed
E: Appointment scheduled [p]
~~E: Confirmation request sent to API~~

## Lane: Patient Treatment
E: Treatment plan prepared
E: Treatment plan agreed (p)
HS: When is a treatment considered complete?
E: Treatment completed [pivotal]

## Lane: Invoicing
E: Invoice prepared
E: Invoice sent to patient
HS: [x] Who reviews invoices?
"""


def _ids(text: str, **kwargs: object) -> list[str]:
    report = bl.lint_board(bl.parse_board(text, path="b.board.md"), **kwargs)  # type: ignore[arg-type]
    return [f.rule_id for f in report.findings]


def test_parse_big_picture_board() -> None:
    board = bl.parse_board(BIG_PICTURE, path="x.board.md")
    assert board.declared_level == "big-picture"
    assert board.level == "big-picture"
    assert board.state == "as-is"
    assert [lane.name for lane in board.lanes] == [
        "Appointment Scheduling",
        "Patient Treatment",
        "Invoicing",
    ]
    assert board.removed == 1
    events = [n for n in board.notes if n.kind == "event"]
    assert len(events) == 8
    assert [n.text for n in events if n.pivotal] == [
        "Appointment scheduled",
        "Treatment plan agreed",
        "Treatment completed",
    ]
    hot = [n for n in board.notes if n.kind == "hot_spot"]
    assert [(n.text, n.resolved) for n in hot] == [
        ("When is a treatment considered complete?", False),
        ("Who reviews invoices?", True),
    ]
    assert events[0].lane == "Appointment Scheduling"
    assert events[0].line == 13
    assert next(p.name for p in board.processes) == "Appointment scheduling"


def test_big_picture_board_reports_coverage_gaps_and_suggestions() -> None:
    report = bl.lint_board(bl.parse_board(BIG_PICTURE, path="b.board.md"))
    by_rule: dict[str, list[str]] = {}
    for f in report.findings:
        by_rule.setdefault(f.rule_id, []).append(f.message)
    assert len(by_rule["ES-COVERAGE-GAP"]) == 2
    assert any("Drug prescription" in m for m in by_rule["ES-COVERAGE-GAP"])
    assert "ES-OPEN-HOT-SPOTS" in by_rule
    assert any("Invoice sent to patient" in m for m in by_rule["ES-PIVOTAL-CANDIDATE"])
    assert "ES-NOT-PAST-TENSE" not in by_rule
    assert "ES-TECHNICAL-EVENT" not in by_rule
    assert report.coverage is not None
    assert [i.process for i in report.coverage.uncovered] == [
        "Drug prescription",
        "Medical records management",
    ]
    assert report.summary["open_hot_spots"] == 1
    assert report.summary["level"] == "big-picture"
    gap = next(f for f in report.findings if f.rule_id == "ES-COVERAGE-GAP")
    assert gap.location is not None
    assert gap.location.line == 8
    assert gap.severity is Severity.MEDIUM


def test_event_naming_rules() -> None:
    text = "## Lane: A\nE: Schedule appointment\nE: Review button clicked\nE: Row inserted\n"
    ids = _ids(text)
    assert ids.count("ES-NOT-PAST-TENSE") == 1
    assert ids.count("ES-TECHNICAL-EVENT") == 2


def test_near_duplicates_same_and_different_lanes() -> None:
    same = "## Lane: A\nE: Appointment scheduled\nE: Appointment sheduled\n"
    report = bl.lint_board(bl.parse_board(same))
    dup = [f for f in report.findings if f.rule_id == "ES-NEAR-DUPLICATE"]
    assert len(dup) == 1
    assert dup[0].severity is Severity.LOW
    other = "## Lane: A\nE: Invoice sent\n## Lane: B\nE: Invoice sent\n"
    dup = [
        f for f in bl.lint_board(bl.parse_board(other)).findings if f.rule_id == "ES-NEAR-DUPLICATE"
    ]
    assert [f.severity for f in dup] == [Severity.INFO]
    assert "ES-NEAR-DUPLICATE" not in _ids("## Lane: A\nE: Invoice sent\nE: Patient admitted\n")


def test_lane_rules() -> None:
    assert "ES-NO-LANES" in _ids("E: A happened\nE: B happened\nE: C happened\n")
    assert "ES-NO-LANES" not in _ids("E: A happened\nE: B happened\n")
    outside = (
        "E: Stray event happened\n## Lane: A\nE: Inside happened\n## Lane:\nE: Unnamed happened\n"
    )
    ids = _ids(outside)
    assert ids.count("ES-EVENT-OUTSIDE-LANE") == 1
    assert ids.count("ES-UNNAMED-LANE") == 1
    closing = "# Board\n## Lane: A\nE: Inside happened\n## Notes\nE: After happened\n"
    assert _ids(closing).count("ES-EVENT-OUTSIDE-LANE") == 1
    nested = "## Lane: A\n### 1 Step\nE: Inside happened\n"
    assert "ES-EVENT-OUTSIDE-LANE" not in _ids(nested)


def test_unattached_notes() -> None:
    text = "## Lane: A\nHS: Why?\nX: Registry\nE: Thing happened\nN: fine\n"
    ids = _ids(text)
    assert ids.count("ES-UNATTACHED-NOTE") == 2


def test_empty_board() -> None:
    assert _ids("# Nothing here\nJust prose.\n") == ["ES-EMPTY"]


def test_coverage_unknown_and_external_processes() -> None:
    text = "## Lane: Invoicing\nE: Invoice sent\n"
    assert "ES-COVERAGE-UNKNOWN" in _ids(text)
    report = bl.lint_board(
        bl.parse_board(text, path="b.board.md"),
        processes=(ProcessRef("Invoicing", line=3), ProcessRef("Shipping")),
        source="case-profile.md",
    )
    gaps = [f for f in report.findings if f.rule_id == "ES-COVERAGE-GAP"]
    assert len(gaps) == 1
    assert gaps[0].location is not None
    assert gaps[0].location.line is None
    assert report.coverage is not None
    assert report.coverage.source == "case-profile.md"


def test_coverage_without_lanes_uses_event_text() -> None:
    text = "## Processes\n- Invoicing\n- Shipping\nE: Invoice sent\n"
    report = bl.lint_board(bl.parse_board(text))
    assert report.coverage is not None
    assert report.coverage.basis == "text"
    assert [i.process for i in report.coverage.uncovered] == ["Shipping"]


PROCESS_LEVEL = """\
Level: process
## Lane: Appointment Scheduling
### 1 Request
RM: Doctor availability
A: Front desk
C: Book examination room
E: Appointment scheduled
P: No insurance, no appointment
C: Notify patient
E: Patient notified
### 2 Prepare plan
C: Prepare treatment plan
X: Lab system
E: Treatment plan prepared
A: Doctor
C: Order drugs
C: Cancel order
P: Orphan policy
"""


def test_process_level_rules() -> None:
    report = bl.lint_board(bl.parse_board(PROCESS_LEVEL))
    found: dict[str, list[int | None]] = {}
    for f in report.findings:
        found.setdefault(f.rule_id, []).append(f.location.line if f.location else None)
    ids = set(found)
    assert "ES-COMMAND-NO-ACTOR" in ids
    assert "ES-COMMAND-ECHO" in ids
    assert "ES-COMMAND-NO-EVENT" in ids
    assert "ES-POLICY-NOT-AFTER-EVENT" in ids
    report_no_path = [f for f in report.findings if f.rule_id == "ES-COMMAND-NO-ACTOR"]
    assert len(report_no_path) == 2  # "Prepare treatment plan" and "Cancel order"
    assert len([f for f in report.findings if f.rule_id == "ES-COMMAND-NO-EVENT"]) == 2
    assert report.summary["level"] == "process"
    assert report.summary["notes"]["command"] == 5  # type: ignore[index]


def test_policy_triggered_command_needs_no_actor() -> None:
    text = (
        "Level: process\n## Lane: A\nA: Clerk\nC: Book room\nE: Room booked\n"
        "P: Always notify\nRM: Contact\nC: Notify patient\nE: Patient notified\n"
    )
    ids = _ids(text)
    assert "ES-COMMAND-NO-ACTOR" not in ids
    assert "ES-POLICY-NOT-AFTER-EVENT" not in ids


def test_big_picture_board_skips_process_rules_but_flags_level_mismatch() -> None:
    text = "Level: big picture\n## Lane: A\nC: Do it\nE: Thing happened\n"
    ids = _ids(text)
    assert "ES-LEVEL-MISMATCH" in ids
    assert "ES-COMMAND-NO-ACTOR" not in ids
    inferred = bl.parse_board("## Lane: A\nA: Clerk\nC: Book\nE: Booked\n")
    assert inferred.level == "process"
    assert inferred.declared_level is None


DESIGN = """\
Level: design
## Lane: Prescription
A: Doctor
C: Add drug
R: Only before provision
AG: Prescription
E: Drug added
A: Doctor
C: Provide prescription
R: Valid insurance
E: Prescription provided
A: Doctor
C: Cancel prescription
AG: Prescription
AG: Invoice
E: Prescription cancelled
"""


def test_design_level_rules() -> None:
    report = bl.lint_board(bl.parse_board(DESIGN))
    findings = {f.rule_id: f for f in report.findings}
    assert findings["ES-NO-AGGREGATE"].step == 7
    assert "Provide prescription" in findings["ES-NO-AGGREGATE"].message
    assert "ES-MULTI-AGGREGATE" in findings
    assert bl.parse_board(DESIGN).level == "design"


def test_design_notes_on_process_board_suggest_new_board() -> None:
    text = "Level: process\n## Lane: A\nA: Doc\nC: Add drug\nAG: Prescription\nE: Drug added\n"
    assert "ES-LEVEL-MISMATCH" in _ids(text)


@pytest.mark.parametrize(
    ("raw", "level"),
    [
        ("Big Picture", "big-picture"),
        ("process level", "process"),
        ("Design-Level", "design"),
        ("odd", None),
    ],
)
def test_level_names(raw: str, level: str | None) -> None:
    assert bl.normalise_level(raw) == level


def test_note_syntax_variants() -> None:
    text = (
        "- E: Bulleted event happened\n"
        "* e: lower case happened\n"
        "E: ~~Struck event~~\n"
        "CM: a comment\n"
        "HS: [ ] still open\n"
        "HS: (resolved) closed one\n"
        "HS: ✓ done one\n"
        "Process: metadata, not a policy\n"
        "E:\n"
    )
    board = bl.parse_board(text)
    kinds = [(n.kind, n.text, n.resolved) for n in board.notes]
    assert kinds == [
        ("event", "Bulleted event happened", False),
        ("event", "lower case happened", False),
        ("comment", "a comment", False),
        ("hot_spot", "still open", False),
        ("hot_spot", "closed one", True),
        ("hot_spot", "done one", True),
    ]
    assert board.removed == 1


def test_board_mermaid_is_wellformed() -> None:
    board = bl.parse_board(BIG_PICTURE + "E: Outside happened\nX: Registry\n")
    source = bl.board_mermaid(board)
    assert lint_flowchart(source) == ()
    assert 'subgraph lane_1["Appointment Scheduling"]' in source
    assert "class n13 event" in source
    assert "Appointment scheduled (p)" in source
    design = bl.board_mermaid(bl.parse_board(DESIGN + "## Lane:\nHS: q\n"))
    assert lint_flowchart(design) == ()
    assert "(unnamed lane)" in design
    assert "class n6 aggregate" in design


def test_rules_catalogue() -> None:
    ids = [r.id for r in bl.RULES]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("ES-") for i in ids)


ECHO_PAIR = "## Lane: A\nA: Doctor\nC: Prepare treatment plan\n{middle}E: Treatment plan prepared\n"


def test_command_echo_is_flagged_on_process_level_boards() -> None:
    text = "Level: process\n" + ECHO_PAIR.format(middle="")
    assert "ES-COMMAND-ECHO" in _ids(text)


def test_command_echo_is_not_flagged_on_design_level_boards() -> None:
    declared = "Level: design\n" + ECHO_PAIR.format(middle="AG: Treatment plan\n")
    assert "ES-COMMAND-ECHO" not in _ids(declared)
    inferred = ECHO_PAIR.format(middle="R: Patient must agree\nAG: Treatment plan\n")
    assert bl.parse_board(inferred).level == "design"
    assert "ES-COMMAND-ECHO" not in _ids(inferred)
    assert "ES-COMMAND-ECHO" not in _ids(DESIGN)

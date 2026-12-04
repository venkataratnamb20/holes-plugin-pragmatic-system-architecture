"""Unit tests for the Domain Storytelling parser, rules and Mermaid export."""

from __future__ import annotations

import pytest

from pragmatic_arch.core.model import Severity
from pragmatic_arch.domain import story_lint as sl
from pragmatic_arch.domain.coverage import ProcessRef
from pragmatic_arch.domain.mermaid import lint_flowchart

BOOK_STORY = """\
# Story: Patient treatment
Granularity: coarse
State: as-is

## Actors
- Patient
- Front desk (group)
- Doctor

## Processes
1. Appointment scheduling
2. Patient treatment (critical)
3. Drug prescription
4. Medical records management
5. Invoicing

## Group: Appointment Scheduling
1. Patient makes a call to the Front desk.
2. Front desk schedules an appointment
3. Patient comes to the appointment

## Group: Patient Treatment
4. Doctor performs an examination on the patient
5. Patient starts treatment
Annotation 5: when the treatment does not work, the doctor adjusts it
6. Front desk schedules a follow-up appointment
7. Patient comes to the follow-up appointment
8. Doctor reviews treatment results
9. Patient completes treatment

## Group: Invoicing
10. Front desk prepares the invoice
11. Front desk sends the invoice to the patient
"""


def _report(text: str, **kwargs: object) -> sl.LintReport:
    return sl.lint_story(sl.parse_story(text, path="s.story.md"), **kwargs)  # type: ignore[arg-type]


def _ids(text: str) -> list[str]:
    return [f.rule_id for f in _report(text).findings]


def test_parse_book_story() -> None:
    story = sl.parse_story(BOOK_STORY, path="s.story.md")
    assert story.granularity == "coarse"
    assert story.state == "as-is"
    assert story.actors == ("Patient", "Front desk", "Doctor")
    assert [g.name for g in story.groups] == [
        "Appointment Scheduling",
        "Patient Treatment",
        "Invoicing",
    ]
    assert len(story.sentences) == 11
    first = story.sentences[0]
    assert (first.actor, first.verb, first.work_object, first.preposition, first.target) == (
        "Patient",
        "makes",
        "call",
        "to",
        "Front desk",
    )
    third = story.sentences[2]
    assert (third.verb, third.work_object, third.target) == ("comes to", "appointment", "")
    last = story.sentences[-1]
    assert (last.actor, last.work_object, last.target, last.group) == (
        "Front desk",
        "invoice",
        "patient",
        "Invoicing",
    )
    assert story.annotations[0].attached_to == 5
    assert [p.name for p in story.processes][2] == "Drug prescription"


def test_book_story_misses_two_areas_and_is_otherwise_clean() -> None:
    report = _report(BOOK_STORY)
    ids = [f.rule_id for f in report.findings]
    assert ids.count("DS-COVERAGE-GAP") == 2
    assert set(ids) == {"DS-COVERAGE-GAP"}
    assert report.coverage is not None
    assert [i.process for i in report.coverage.uncovered] == [
        "Drug prescription",
        "Medical records management",
    ]
    assert report.summary["sentences"] == 11
    assert report.summary["groups"] == ["Appointment Scheduling", "Patient Treatment", "Invoicing"]


def test_numbering_gaps_and_duplicates() -> None:
    text = "1. Patient makes call\n3. Patient sends letter\n3. Doctor reads letter\n"
    report = _report(text)
    numbering = [f for f in report.findings if f.rule_id == "DS-NUMBERING"]
    assert len(numbering) == 2
    assert all(f.severity is Severity.MEDIUM for f in numbering)


def test_incomplete_sentences() -> None:
    text = "1. Patient\n2. Doctor examines\n3. sends the invoice to the patient\n"
    msgs = [f.message for f in _report(text).findings if f.rule_id == "DS-INCOMPLETE"]
    assert len(msgs) == 3
    assert "verb" in msgs[0]
    assert "work object" in msgs[0]
    assert "work object" in msgs[1]
    assert "actor" in msgs[2]


def test_personal_names_and_undeclared_actors() -> None:
    text = (
        "## Actors\n- Doctor\n## Story\n"
        "1. James sends the invoice to Sophie\n2. Doctor reviews results\n"
    )
    ids = _ids(text)
    assert ids.count("DS-PERSONAL-NAME") == 2
    assert ids.count("DS-UNDECLARED-ACTOR") == 1


def test_conditionals_depend_on_granularity() -> None:
    coarse = "1. Insurer rejects the claim if it is late\n"
    assert "DS-CONDITIONAL" in _ids(coarse)
    fine = "Granularity: fine\n1. Insurer rejects the claim if it is late\n"
    assert "DS-CONDITIONAL" not in _ids(fine)


def test_group_hints_when_no_groups() -> None:
    text = (
        "1. Patient makes a call to the Front desk\n"
        "2. Front desk schedules an appointment\n"
        "3. Front desk confirms the appointment\n"
        "4. Doctor examines the patient\n"
    )
    report = _report(text)
    hint = next(f for f in report.findings if f.rule_id == "DS-NO-GROUPS")
    assert "1-2" in hint.message
    assert "3-4" in hint.message
    assert report.summary["group_hints"] == ["1-2", "3-4"]


def test_ungrouped_sentences() -> None:
    text = (
        "1. Patient makes call\n## Group: Later\n2. Doctor reads letter\n"
        "## Notes\n3. Clerk files letter\n"
    )
    assert _ids(text).count("DS-UNGROUPED") == 2


def test_dangling_annotation_and_blockquote() -> None:
    text = "1. Patient makes call\n> callers sometimes hang up\nNote 7: nothing here\n"
    story = sl.parse_story(text)
    assert [a.attached_to for a in story.annotations] == [1, 7]
    assert "DS-DANGLING-ANNOTATION" in _ids(text)
    orphan = sl.parse_story("> before any sentence\n")
    assert orphan.annotations[0].attached_to is None


def test_empty_story() -> None:
    assert _ids("# Nothing\n") == ["DS-EMPTY"]


def test_coverage_with_external_processes_and_mentions() -> None:
    text = "1. Patient sends the invoice to the clinic\n"
    report = _report(
        text, processes=(ProcessRef("Invoicing"), ProcessRef("Shipping")), source="p.md"
    )
    assert report.coverage is not None
    assert report.coverage.basis == "text"
    assert [i.process for i in report.coverage.uncovered] == ["Shipping"]
    assert "DS-COVERAGE-UNKNOWN" in _ids(text)


@pytest.mark.parametrize(
    ("sentence", "parts"),
    [
        (
            "Front desk | schedules | appointment",
            ("Front desk", "schedules", "appointment", "", ""),
        ),
        (
            "Doctor | sends | prescription | to | Registry",
            ("Doctor", "sends", "prescription", "to", "Registry"),
        ),
        (
            "[Front desk] sends invoice to [Patient]",
            ("Front desk", "sends", "invoice", "to", "Patient"),
        ),
        ("The doctor sets up a plan", ("doctor", "sets up", "plan", "", "")),
        (
            "Sales clerks send quote to customer",
            ("Sales clerks", "send", "quote", "to", "customer"),
        ),
        ("Doctor auscultates the patient", ("Doctor", "auscultates", "patient", "", "")),
        ("Patient", ("Patient", "", "", "", "")),
        ("[Front desk sends invoice", ("[Front desk", "sends", "invoice", "", "")),
        ("", ("", "", "", "", "")),
    ],
)
def test_split_sentence_forms(sentence: str, parts: tuple[str, ...]) -> None:
    assert sl.split_sentence(sentence, ()) == parts


def test_split_sentence_prefers_declared_actors() -> None:
    assert sl.split_sentence("Order desk orders supplies", ("Order desk",))[:3] == (
        "Order desk",
        "orders",
        "supplies",
    )


def test_story_mermaid_is_wellformed() -> None:
    source = sl.story_mermaid(sl.parse_story(BOOK_STORY))
    assert lint_flowchart(source) == ()
    assert 'act_patient(["Patient"])' in source
    assert '-->|"1. makes"|' in source
    assert 'subgraph grp_1["Appointment Scheduling"]' in source
    odd = sl.story_mermaid(
        sl.parse_story('1. "Quoted" [x] | | \n> note\n2. Patient\n3. sends the invoice\n')
    )
    assert lint_flowchart(odd) == ()


def test_rules_catalogue() -> None:
    ids = [r.id for r in sl.RULES]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("DS-") for i in ids)

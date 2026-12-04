"""Property tests: workshop linters and renderers never crash and emit valid Mermaid."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.domain import board_lint as bl
from pragmatic_arch.domain import lexicon as lx
from pragmatic_arch.domain import story_lint as sl
from pragmatic_arch.domain.coverage import ProcessRef, check_coverage, parse_processes_section
from pragmatic_arch.domain.mermaid import label, lint_flowchart, make_ids

PREFIXES = st.sampled_from(
    [
        "E:",
        "C:",
        "A:",
        "P:",
        "RM:",
        "X:",
        "HS:",
        "HS: [x]",
        "N:",
        "AG:",
        "R:",
        "~~E:",
        "- E:",
        "## Lane:",
        "### ",
        "## Processes",
        "- ",
        "1.",
        "Level:",
        "State:",
        "Granularity:",
        "## Group:",
        "## Actors",
        "Annotation 2:",
        "> ",
        "",
        "#",
    ]
)
WORDS = st.lists(
    st.sampled_from([*'abcXYZ "<>|#`[](){}~*_-.:éß\t', "sent", " ed", " if ", " Patient", " to "]),
    max_size=12,
).map("".join)
LINES = st.lists(st.tuples(PREFIXES, WORDS).map(lambda t: f"{t[0]} {t[1]}"), max_size=40)


@given(st.text())
def test_board_lint_never_crashes_on_arbitrary_text(text: str) -> None:
    board = bl.parse_board(text, path="x.board.md")
    report = bl.lint_board(board, (ProcessRef("Invoicing"),))
    assert all(f.rule_id.startswith("ES-") for f in report.findings)
    assert lint_flowchart(bl.board_mermaid(board)) == ()


@given(LINES)
def test_board_lint_on_structured_noise(lines: list[str]) -> None:
    board = bl.parse_board("\n".join(lines))
    bl.lint_board(board)
    assert lint_flowchart(bl.board_mermaid(board)) == ()
    assert board.level in bl.LEVELS


@given(st.text())
def test_story_lint_never_crashes_on_arbitrary_text(text: str) -> None:
    story = sl.parse_story(text, path="x.story.md")
    report = sl.lint_story(story, (ProcessRef("Invoicing"),))
    assert all(f.rule_id.startswith("DS-") for f in report.findings)
    assert lint_flowchart(sl.story_mermaid(story)) == ()


@given(LINES)
def test_story_lint_on_structured_noise(lines: list[str]) -> None:
    story = sl.parse_story("\n".join(lines))
    sl.lint_story(story)
    assert lint_flowchart(sl.story_mermaid(story)) == ()


@given(st.lists(st.integers(1, 30), min_size=1, max_size=15))
def test_contiguous_numbering_has_no_numbering_findings(order: list[int]) -> None:
    text = "".join(f"{n}. Patient pays the invoice\n" for n in range(1, len(order) + 1))
    report = sl.lint_story(sl.parse_story(text))
    assert "DS-NUMBERING" not in {f.rule_id for f in report.findings}
    shuffled = "".join(f"{n}. Patient pays the invoice\n" for n in order)
    flagged = {f.rule_id for f in sl.lint_story(sl.parse_story(shuffled)).findings}
    assert ("DS-NUMBERING" in flagged) == (order != list(range(1, len(order) + 1)))


@given(st.text(), st.text())
def test_lexicon_helpers_are_total(a: str, b: str) -> None:
    lx.names_match(a, b)
    assert 0.0 <= lx.similarity(a, b) <= 1.0
    lx.has_past_tense(a)
    lx.technical_terms(a)
    lx.conditional_words(a)
    lx.looks_like_personal_name(a)
    sl.split_sentence(a, (b,))
    assert bl.near_duplicate(a, a)


@given(st.text())
def test_labels_and_ids_are_mermaid_safe(text: str) -> None:
    escaped = label(text)
    assert '"' not in escaped
    assert "\n" not in escaped
    assert "|" not in escaped
    ids = make_ids([text, text + "x"], "ctx_")
    assert all(i.startswith("ctx_") and i.replace("_", "").isalnum() for i in ids.values())


@given(st.lists(st.text(max_size=20), max_size=8), st.lists(st.text(max_size=20), max_size=8))
def test_coverage_partitions_the_process_list(processes: list[str], areas: list[str]) -> None:
    refs = tuple(ProcessRef(p) for p in processes)
    result = check_coverage(refs, areas, source="s", basis="lanes", text=" ".join(areas))
    assert len(result.covered) + len(result.uncovered) == len(refs)
    parse_processes_section("## Processes\n" + "\n".join(f"- {p}" for p in processes))

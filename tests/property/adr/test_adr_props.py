"""Property tests for the decision-log tooling (numbering, slugs, round-trip, robustness)."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from pragmatic_arch.adr.adl import AdrRecord, parse_record
from pragmatic_arch.adr.index import BEGIN, END, index_rows, merge_readme
from pragmatic_arch.adr.lint import edit_size, lint
from pragmatic_arch.adr.ops import plan_new
from pragmatic_arch.adr.store import create_file, load_log
from pragmatic_arch.adr.template import (
    FORMATS,
    MAX_SLUG,
    AdrDraft,
    clean_title,
    draft_of,
    filename_for,
    render,
    slugify,
)
from pragmatic_arch.core.errors import ConfigError

SAFE_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
STRICT_NAME = re.compile(r"^\d{4,}-[a-z0-9]+(?:-[a-z0-9]+)*\.(?:md|adoc|txt)$")
NUMBERING_RULES = {
    "ADR-NUMBER-GAP",
    "ADR-DUPLICATE-NUMBER",
    "ADR-FILENAME",
    "ADR-HEADING-MISMATCH",
    "ADR-TITLE-MISSING",
    "ADR-DATE-ORDER",
}

formats = st.sampled_from(FORMATS)
words = st.from_regex(r"[A-Za-z0-9]{1,8}[,.;!?)]?", fullmatch=True)
sentences = st.lists(words, min_size=1, max_size=8).map(" ".join)
paragraphs = st.lists(sentences, min_size=1, max_size=3).map("\n".join)
titles = st.lists(
    st.from_regex(r"[A-Za-z0-9][A-Za-z0-9.,'()&+-]{0,10}", fullmatch=True), min_size=1, max_size=6
).map(" ".join)
driver_ids = st.from_regex(r"(FR|QA|TC|BC)-[1-9][0-9]{0,2}", fullmatch=True)


def _title(raw: str) -> str | None:
    try:
        return clean_title(raw)
    except ConfigError:
        return None


@st.composite
def drafts(draw: st.DrawFn) -> AdrDraft:
    number = draw(st.integers(min_value=1, max_value=99_999))
    return AdrDraft(
        number=number,
        title=draw(titles),
        date=draw(st.dates()).isoformat(),
        problem=draw(st.one_of(st.just(""), paragraphs)),
        decision=draw(st.one_of(st.just(""), paragraphs)),
        pros=tuple(draw(st.lists(sentences, max_size=3))),
        cons=tuple(draw(st.lists(sentences, max_size=3))),
        alternatives=tuple(draw(st.lists(sentences, max_size=3))),
        drivers=tuple(draw(st.lists(driver_ids, max_size=3, unique=True))),
        supersedes=tuple(draw(st.lists(st.integers(1, number), max_size=3, unique=True))),
    )


@given(drafts(), formats)
def test_render_then_parse_round_trips(draft: AdrDraft, fmt: str) -> None:
    text = render(draft, fmt)
    record = parse_record(text, filename_for(draft.number, draft.title, fmt))
    assert draft_of(record) == draft
    assert record.number == draft.number
    assert record.strict_filename


@given(st.text(max_size=200))
def test_slug_is_idempotent_and_filesystem_safe(title: str) -> None:
    slug = slugify(title)
    assert SAFE_SLUG.match(slug)
    assert len(slug) <= MAX_SLUG
    assert slugify(slug) == slug


@given(st.text(max_size=80), st.integers(min_value=1, max_value=30))
def test_slug_respects_any_length_cap(title: str, cap: int) -> None:
    slug = slugify(title, max_len=cap)
    assert len(slug) <= cap
    assert slugify(slug, max_len=cap) == slug


@given(st.lists(st.tuples(st.text(min_size=1, max_size=40), formats), min_size=1, max_size=12))
def test_numbering_is_gap_free_and_monotonic_under_any_sequence_of_new(
    steps: list[tuple[str, str]],
) -> None:
    records: list[AdrRecord] = []
    for raw, fmt in steps:
        if _title(raw) is None:
            continue
        for planned in plan_new(records, title=raw, date="2026-01-15", fmt=fmt):
            records.append(parse_record(planned.text, planned.filename))
    assume(records)
    numbers = [r.number for r in records]
    assert numbers == list(range(1, len(records) + 1))
    assert all(STRICT_NAME.match(r.filename) for r in records)
    assert len({r.filename for r in records}) == len(records)
    found = {f.rule_id for f in lint(records, directory="adl", exists=True)}
    assert not found & NUMBERING_RULES


@settings(max_examples=20)
@given(st.lists(titles, min_size=1, max_size=6), formats)
def test_numbering_holds_through_the_file_system(names: list[str], fmt: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        directory = root / "architecture-decision-log"
        for name in names:
            log = load_log(root, directory)
            for planned in plan_new(log.records, title=name, date="2026-01-15", fmt=fmt):
                create_file(directory / planned.filename, planned.text)
        final = load_log(root, directory)
        assert [r.number for r in final.records] == list(range(1, len(names) + 2))


@given(st.text(max_size=400), st.text(max_size=30))
def test_parser_and_linter_never_crash_on_arbitrary_text(text: str, name: str) -> None:
    record = parse_record(text, name)
    assert isinstance(record.title, str)
    lint([record], directory="adl", exists=True)
    index_rows([record])


@given(st.text(max_size=300))
def test_edit_size_is_zero_for_identical_and_respaced_text(text: str) -> None:
    assert edit_size(text, text) == 0
    assert edit_size(text, text.replace(" ", "  ")) == 0


@given(st.text(max_size=200), st.text(max_size=200))
def test_edit_size_is_non_negative_and_bounded(old: str, new: str) -> None:
    assert 0 <= edit_size(old, new) <= len(old) + len(new)


@given(
    st.text(max_size=300).filter(lambda t: BEGIN not in t and END not in t),
    st.lists(drafts(), max_size=4),
)
def test_index_merge_is_idempotent_and_keeps_handwritten_text(
    handwritten: str, items: list[AdrDraft]
) -> None:
    records = [parse_record(render(d, "md"), filename_for(d.number, d.title, "md")) for d in items]
    rows = index_rows(records)
    once = merge_readme(handwritten, rows)
    assert merge_readme(once, rows) == once
    assert once.startswith(handwritten.replace("\r\n", "\n").rstrip("\n"))
    assert once.count(BEGIN) == once.count(END) == 1

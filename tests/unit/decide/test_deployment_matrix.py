"""Unit tests for pragmatic_arch.decide.deployment_matrix (Step 4 matrices A/B/C)."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from pragmatic_arch.decide import deployment_matrix as dm
from pragmatic_arch.decide.schemas import AnswersError

ALL_GATES = dict.fromkeys(dm.GATE_IDS, True)
STRONG_ALL = dict.fromkeys(dm.COUNTER_FORCE_IDS, 2)

# Book running case (Step 4 "Our case"): no factor present, every counter-force present.
CLINIC = {
    "factors": dict.fromkeys(dm.FACTOR_IDS, 0),
    "counter_forces": STRONG_ALL,
    "readiness": {"RG1": False, "RG7": False, "RG8": False},
    "heavy_operations": False,
}


def _gates(passed: int) -> dict[str, bool]:
    return {g: i < passed for i, g in enumerate(dm.GATE_IDS)}


def _reason_texts(verdict: dm.Verdict) -> str:
    return "\n".join(r.text for r in verdict.reasons)


def test_book_case_is_a_single_unit_with_every_counter_force_listed() -> None:
    verdict = dm.score(CLINIC)
    assert verdict.verdict == "single-unit"
    assert verdict.factors_present == 0
    assert verdict.strong_counter_forces == 7
    assert [c.id for c in verdict.counter_forces] == list(dm.COUNTER_FORCE_IDS)
    assert "at least 2" in verdict.book_rule
    assert "part by part" in verdict.book_rule
    assert "P&L" in verdict.book_rule or "profit and loss" in verdict.book_rule
    assert verdict.heavy_operation.applies is False
    assert "15 minutes" in verdict.heavy_operation.note
    assert verdict.heavy_operation.source == "book"
    assert any(t.startswith("MS3 ") for t in verdict.revisit_triggers)
    assert len([t for t in verdict.revisit_triggers if t.startswith("MS")]) == 6
    assert verdict.reasons[0].source == "book"
    assert "0 of 6 factors" in verdict.reasons[0].text


def test_empty_answers_default_to_single_unit_and_list_unanswered() -> None:
    verdict = dm.score({})
    assert verdict.verdict == "single-unit"
    assert "factors.MS1" in verdict.unanswered
    assert "counter_forces.MM7" in verdict.unanswered
    assert "readiness.RG8" in verdict.unanswered
    assert "heavy_operations" in verdict.unanswered
    assert "modules" in verdict.unanswered
    assert verdict.heavy_operation.applies is None
    assert verdict.readiness_pct == 0.0
    assert any("8 readiness gate(s) unanswered" in w for w in verdict.warnings)


def test_two_factors_and_three_strong_counter_forces_prepare_to_extract() -> None:
    verdict = dm.score(
        {
            "factors": {"MS3": {"score": 2, "evidence": "billing 3x median"}, "MS6": 1},
            "counter_forces": {"MM3": 2, "MM4": 2, "MM5": 2},
            "readiness": ALL_GATES,
        }
    )
    assert verdict.verdict == "monolith-prepare-to-extract"
    text = _reason_texts(verdict)
    assert "3 counter-force(s) scored 2" in text
    assert any(r.source == "plugin-default" and "counter-force" in r.text for r in verdict.reasons)
    assert any("outbox" in r.text and r.source == "book" for r in verdict.reasons)
    assert any(t.startswith("MM3 ") and "no longer holds" in t for t in verdict.revisit_triggers)


def test_low_readiness_prepares_to_extract() -> None:
    verdict = dm.score({"factors": {"MS3": 1, "MS4": 1}, "readiness": _gates(3)})
    assert verdict.verdict == "monolith-prepare-to-extract"
    assert verdict.readiness_pct == 37.5
    assert "readiness 37.5% is below 50%" in _reason_texts(verdict)
    assert any(t.startswith("RG4 ") and "passes" in t for t in verdict.revisit_triggers)


def test_readiness_between_thresholds_prepares_first() -> None:
    verdict = dm.score({"factors": {"MS3": 1, "MS4": 1}, "readiness": _gates(5)})
    assert verdict.verdict == "monolith-prepare-to-extract"
    assert verdict.readiness_pct == 62.5
    assert "between 50% and 75%" in _reason_texts(verdict)


def test_half_readiness_is_not_low() -> None:
    verdict = dm.score({"factors": {"MS3": 1, "MS4": 1}, "readiness": _gates(4)})
    assert "between 50% and 75%" in _reason_texts(verdict)


def test_high_readiness_extracts_the_triggering_modules() -> None:
    verdict = dm.score(
        {
            "factors": {"MS4": {"score": 2, "evidence": "tax 60% of RPS"}},
            "readiness": _gates(6),
            "modules": [
                {"name": "tax", "factors": {"MS4": 2, "MS3": 1}},
                {"name": "catalog", "factors": {"MS3": {"score": 1, "evidence": "churn"}}},
                {"name": "invoicing"},
            ],
        }
    )
    assert verdict.verdict == "extract-triggering-modules"
    assert verdict.factors_present == 2
    ms3 = next(f for f in verdict.factors if f.id == "MS3")
    assert ms3.score == 1
    assert ms3.evidence == "module catalog: churn"
    assert [m.name for m in verdict.extraction_candidates] == ["tax", "catalog", "invoicing"]
    assert [m.candidate for m in verdict.extraction_candidates] == [True, True, False]
    assert "tax" in _reason_texts(verdict)


def test_extract_without_modules_asks_for_them() -> None:
    verdict = dm.score({"factors": {"MS3": 1, "MS4": 1}, "readiness": ALL_GATES})
    assert verdict.verdict == "extract-triggering-modules"
    assert any("modules" in w for w in verdict.warnings)


def test_microservices_need_measured_numbers_teams_four_factors_and_all_gates() -> None:
    answers = {
        "factors": {"MS1": 2, "MS2": 1, "MS3": 1, "MS6": 2},
        "readiness": ALL_GATES,
    }
    verdict = dm.score(answers)
    assert verdict.verdict == "microservices"
    assert any("churn" in w for w in verdict.warnings)
    one_gate_short = dm.score({**answers, "readiness": _gates(7)})
    assert one_gate_short.verdict == "extract-triggering-modules"


def test_strong_counter_forces_win_over_microservices_criteria() -> None:
    verdict = dm.score(
        {
            "factors": {"MS1": 2, "MS2": 2, "MS3": 2, "MS6": 2},
            "counter_forces": {"MM1": 2, "MM6": 2, "MM7": 2},
            "readiness": ALL_GATES,
        }
    )
    assert verdict.verdict == "monolith-prepare-to-extract"


def test_heavy_operation_exception_neutralises_average_numbers() -> None:
    base = {
        "factors": {"MS2": 1, "MS4": 1},
        "counter_forces": {"MM2": 2, "MM3": 2, "MM5": 2},
        "readiness": ALL_GATES,
    }
    assert dm.score(base).verdict == "monolith-prepare-to-extract"
    heavy = dm.score({**base, "heavy_operations": True})
    assert heavy.verdict == "extract-triggering-modules"
    assert heavy.strong_counter_forces == 2
    assert heavy.heavy_operation.applies is True
    assert any("heavy" in w.lower() for w in heavy.warnings)
    mm2 = next(c for c in heavy.counter_forces if c.id == "MM2")
    assert "heavy-operation exception" in mm2.evidence


def test_heavy_operations_on_a_single_unit_still_warn() -> None:
    verdict = dm.score({"heavy_operations": True})
    assert verdict.verdict == "single-unit"
    assert any("may not fit" in w for w in verdict.warnings)


def test_factors_without_evidence_are_flagged() -> None:
    verdict = dm.score({"factors": {"MS3": 1, "MS5": {"score": 1, "evidence": "PCI"}}})
    assert any("MS3" in w and "evidence" in w and "MS5" not in w for w in verdict.warnings)


def test_rank_modules_is_score_then_factor_sum_then_name() -> None:
    modules = (
        dm.ModuleAnswer("c", {}, ("b",)),
        dm.ModuleAnswer("d", {"MS5": dm.Score(1)}),
        dm.ModuleAnswer("b", {"MS4": dm.Score(2)}),
        dm.ModuleAnswer("a", {"MS3": dm.Score(2), "MS4": dm.Score(1)}),
    )
    ranked = dm.rank_modules(modules)
    assert [(m.rank, m.name, m.factor_sum, m.score) for m in ranked] == [
        (1, "a", 3, 3),
        (2, "b", 2, 1),
        (3, "d", 1, 1),
        (4, "c", 0, -1),
    ]
    b, c = ranked[1], ranked[3]
    assert b.chatty_with == ("c",)
    assert c.chatty_with == ("b",)
    assert "merge" in b.note
    assert ranked[0].triggered == ("MS3", "MS4")
    assert "no module-scope factor" in c.note
    assert ranked[2].note == "triggers MS5"


@pytest.mark.parametrize(
    ("modules", "fragment"),
    [
        ([{"name": "a"}, {"name": "a"}], "duplicate module name 'a'"),
        ([{"name": "a", "chatty_with": ["zz"]}], "chatty_with names unknown module 'zz'"),
        ([{"name": "a", "chatty_with": ["a"]}], "lists itself"),
    ],
)
def test_module_semantics_are_validated(modules: list[Mapping[str, object]], fragment: str) -> None:
    with pytest.raises(AnswersError, match=fragment):
        dm.parse_answers({"modules": modules})


def test_schema_errors_raise_answers_error() -> None:
    with pytest.raises(AnswersError, match=r"\$\.factors\.MS1: must be <= 2"):
        dm.score({"factors": {"MS1": 9}})


def test_score_accepts_parsed_answers() -> None:
    parsed = dm.parse_answers(CLINIC)
    assert dm.score(parsed) == dm.score(CLINIC)


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ((1, 2, 2, 0, 8), "single-unit"),
        ((2, 0, 0, 3, 8), "monolith-prepare-to-extract"),
        ((2, 0, 0, 0, 3), "monolith-prepare-to-extract"),
        ((2, 0, 0, 0, 5), "monolith-prepare-to-extract"),
        ((2, 0, 0, 0, 6), "extract-triggering-modules"),
        ((4, 2, 2, 0, 8), "microservices"),
        ((3, 2, 2, 0, 8), "extract-triggering-modules"),
        ((4, 1, 2, 0, 8), "extract-triggering-modules"),
        ((4, 2, 1, 0, 8), "extract-triggering-modules"),
    ],
)
def test_classify_branches(counts: tuple[int, int, int, int, int], expected: str) -> None:
    verdict, reasons = dm.classify(dm.Tally(*counts))
    assert verdict == expected
    assert reasons


def test_thresholds_are_tagged_with_their_source() -> None:
    sources = {t.id: t.source for t in dm.THRESHOLDS}
    assert sources["factors-min"] == "book"
    assert sources["strong-counter-forces"] == "plugin-default"
    assert sources["readiness-extract"] == "plugin-default"
    assert sources["microservices-from-start"] == "plugin-default"
    assert dm.score({}).thresholds == dm.THRESHOLDS


def test_counter_force_provenance_follows_the_digest() -> None:
    # Book Step 4 (04b §10.1): MM1-MM5 and MM7 are the book's; MM4's cut-off and MM6 are added.
    forces = {i.id: i for i in dm.COUNTER_FORCES}
    assert {k: v.source for k, v in forces.items()} == {
        "MM1": "book",
        "MM2": "book",
        "MM3": "book",
        "MM4": "book",
        "MM5": "book",
        "MM6": "plugin-default",
        "MM7": "book",
    }
    assert forces["MM4"].threshold_source == "plugin-default"
    assert all(forces[i].threshold_source is None for i in forces if i != "MM4")
    scored = {s.id: s for s in dm.score({"counter_forces": {"MM4": 2}}).counter_forces}
    assert (scored["MM4"].source, scored["MM4"].threshold_source) == ("book", "plugin-default")
    gates = {g.id: g for g in dm.score({}).readiness}
    assert (gates["RG7"].source, gates["RG7"].threshold_source) == ("plugin-default", None)


def test_catalogue_items_carry_sources() -> None:
    assert {i.id for i in dm.FACTORS} == set(dm.FACTOR_IDS)
    assert next(i for i in dm.COUNTER_FORCES if i.id == "MM6").source == "plugin-default"
    assert next(i for i in dm.GATES if i.id == "RG7").source == "plugin-default"
    assert next(i for i in dm.GATES if i.id == "RG1").source == "book"
    assert dm.VERDICT_RANK["single-unit"] < dm.VERDICT_RANK["microservices"]
    assert dm.VERDICT_LABELS.keys() == set(dm.VERDICTS)


def test_modules_scoring_zero_do_not_count_as_triggering() -> None:
    verdict = dm.score({"modules": [{"name": "a", "factors": {"MS3": 0}}]})
    ms3 = next(f for f in verdict.factors if f.id == "MS3")
    assert ms3.answered is True
    assert ms3.modules == ()
    assert "factors.MS3" not in verdict.unanswered

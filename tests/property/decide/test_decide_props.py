"""Property tests for the decision helpers (monotonic verdicts, stable ranking, no crashes)."""

from __future__ import annotations

from collections.abc import Mapping

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.calc.sla import OperatingWindow
from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.core.model import CATEGORIES, sort_findings
from pragmatic_arch.decide import deployment_matrix as dm
from pragmatic_arch.decide import docs
from pragmatic_arch.decide import release_rules as rr
from pragmatic_arch.decide.drivers_lint import lint, parse_drivers
from pragmatic_arch.decide.schemas import (
    DEPLOYMENT_ANSWERS_SCHEMA,
    PLATFORMS,
    RELEASE_ANSWERS_SCHEMA,
    AnswersError,
    validate,
)
from pragmatic_arch.decide.sla_budget import window_gap_minutes, window_share, yearly_downtime

_scores = st.integers(min_value=0, max_value=2)
_module_names = st.sampled_from(["a", "b", "c", "d", "e"])


@st.composite
def _deployment_answers(draw: st.DrawFn) -> dict[str, object]:
    names = draw(st.lists(_module_names, unique=True, max_size=5))
    modules = [
        {
            "name": name,
            "factors": draw(st.dictionaries(st.sampled_from(dm.MODULE_FACTOR_IDS), _scores)),
            "chatty_with": draw(st.lists(st.sampled_from([n for n in names if n != name] or ["x"]),
                                         max_size=2).filter(lambda p: "x" not in p)),
        }
        for name in names
    ]  # fmt: skip
    answers: dict[str, object] = {
        "factors": draw(st.dictionaries(st.sampled_from(dm.FACTOR_IDS), _scores)),
        "counter_forces": draw(st.dictionaries(st.sampled_from(dm.COUNTER_FORCE_IDS), _scores)),
        "readiness": draw(st.dictionaries(st.sampled_from(dm.GATE_IDS), st.booleans())),
        "modules": modules,
    }
    heavy = draw(st.none() | st.booleans())
    if heavy is not None:
        answers["heavy_operations"] = heavy
    return answers


def _rank(answers: Mapping[str, object]) -> int:
    return dm.VERDICT_RANK[dm.score(answers).verdict]


@given(answers=_deployment_answers(), factor=st.sampled_from(dm.FACTOR_IDS), bump=_scores)
def test_adding_factors_never_moves_toward_a_single_unit(
    answers: dict[str, object], factor: str, bump: int
) -> None:
    factors = dict(answers["factors"])  # type: ignore[call-overload]
    raised = {**answers, "factors": {**factors, factor: max(factors.get(factor, 0), bump)}}
    assert _rank(raised) >= _rank(answers)


@given(answers=_deployment_answers(), factor=st.sampled_from(dm.MODULE_FACTOR_IDS))
def test_module_factors_never_move_toward_a_single_unit(
    answers: dict[str, object], factor: str
) -> None:
    modules = list(answers["modules"])  # type: ignore[call-overload]
    if not modules:
        modules = [{"name": "z"}]
    first = dict(modules[0])
    first["factors"] = {**first.get("factors", {}), factor: 2}
    raised = {**answers, "modules": [first, *modules[1:]]}
    assert _rank(raised) >= _rank({**answers, "modules": [modules[0], *modules[1:]]})


@given(answers=_deployment_answers(), force=st.sampled_from(dm.COUNTER_FORCE_IDS))
def test_adding_counter_forces_never_moves_toward_microservices(
    answers: dict[str, object], force: str
) -> None:
    forces = dict(answers["counter_forces"])  # type: ignore[call-overload]
    raised = {**answers, "counter_forces": {**forces, force: 2}}
    assert _rank(raised) <= _rank(answers)


@given(answers=_deployment_answers(), gate=st.sampled_from(dm.GATE_IDS))
def test_passing_a_gate_never_moves_toward_a_single_unit(
    answers: dict[str, object], gate: str
) -> None:
    gates = dict(answers["readiness"])  # type: ignore[call-overload]
    raised = {**answers, "readiness": {**gates, gate: True}}
    assert _rank(raised) >= _rank(answers)


@given(answers=_deployment_answers())
def test_verdict_invariants(answers: dict[str, object]) -> None:
    verdict = dm.score(answers)
    assert verdict.verdict in dm.VERDICTS
    assert len(verdict.counter_forces) == 7
    assert verdict.book_rule == dm.BOOK_RULE
    assert verdict.heavy_operation.note == dm.HEAVY_OPERATION_NOTE
    assert 0.0 <= verdict.readiness_pct <= 100.0
    if verdict.factors_present < 2:
        assert verdict.verdict == "single-unit"
    assert all(r.source in {"book", "plugin-default"} for r in verdict.reasons)


@given(answers=_deployment_answers(), seed=st.randoms(use_true_random=False))
def test_ranking_is_stable_under_input_order(answers: dict[str, object], seed: object) -> None:
    modules = list(answers["modules"])  # type: ignore[call-overload]
    shuffled = modules[:]
    seed.shuffle(shuffled)  # type: ignore[attr-defined]
    first = dm.score(answers).extraction_candidates
    second = dm.score({**answers, "modules": shuffled}).extraction_candidates
    assert first == second
    keys = [(-m.score, -m.factor_sum, m.name) for m in first]
    assert keys == sorted(keys)
    assert [m.rank for m in first] == list(range(1, len(first) + 1))


_scalars = st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8)
_json = st.recursive(
    _scalars,
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=12,
)


@given(raw=_json)
def test_parsers_only_raise_answers_errors(raw: object) -> None:
    for parse in (dm.parse_answers, rr.parse_answers):
        problems: tuple[str, ...] = ("ok",)
        try:
            parse(raw)
        except AnswersError as exc:
            problems = exc.problems
        assert problems
    assert isinstance(validate(raw, DEPLOYMENT_ANSWERS_SCHEMA), tuple)


def _consistent_window(answers: Mapping[str, object]) -> bool:
    """Drop contradictory window answers (parse_answers rejects them by design)."""
    if not answers.get("deploy_outside_window"):
        return True
    window = answers.get("operating_window")
    if not isinstance(window, Mapping) or answers.get("off_hours_window") is False:
        return False
    hours, days = window.get("hours_per_day", 24), window.get("days_per_week", 7)
    return window_gap_minutes(float(hours), float(days)) > 0


_release = st.fixed_dictionaries(
    {},
    optional={
        "instances": st.integers(1, 5),
        "sla": st.sampled_from([95.0, 99.0, 99.5, 99.9, 99.95, 99.99]),
        "users": st.integers(0, 100_000),
        "time_zones": st.integers(1, 6),
        "off_hours_window": st.booleans(),
        "existing_infra": st.booleans(),
        "compliance": st.booleans(),
        "risk_averse": st.booleans(),
        "db_changes": st.booleans(),
        "canary_business_gain": st.booleans(),
        "observability": st.booleans(),
        "deploys_per_month": st.integers(0, 60),
        "downtime_per_deploy_min": st.integers(0, 240),
        "platform": st.sampled_from(PLATFORMS),
        "operating_window": st.fixed_dictionaries(
            {}, optional={"hours_per_day": st.integers(1, 24), "days_per_week": st.integers(1, 7)}
        ),
        "deploy_outside_window": st.booleans(),
    },
).filter(_consistent_window)


def _fallback(pct: float) -> tuple[float, str]:
    return yearly_downtime(pct, downtime=None)


def _allowed(advice: rr.ReleaseAdvice) -> set[str]:
    return {o.name for o in (*advice.strategies, *advice.automation) if o.allowed}


@given(answers=_release)
def test_release_always_recommends_an_allowed_simplest_option(answers: dict[str, object]) -> None:
    assert validate(answers, RELEASE_ANSWERS_SCHEMA) == ()
    advice = rr.evaluate(answers, downtime=_fallback)
    allowed = [o for o in advice.strategies if o.allowed]
    assert advice.recommended == allowed[0].name
    assert [o.complexity for o in allowed] == sorted(o.complexity for o in allowed)
    assert {"blue-green", "continuous-delivery"} <= _allowed(advice)
    assert advice.strategies[0].name != "canary"


@given(
    answers=_release,
    flag=st.sampled_from(["compliance", "risk_averse"]),
    zones=st.integers(3, 9),
)
def test_more_constraints_never_allow_more_options(
    answers: dict[str, object], flag: str, zones: int
) -> None:
    base = _allowed(rr.evaluate(answers, downtime=_fallback))
    tighter = {**answers, flag: True, "time_zones": zones, "instances": 1}
    assert _allowed(rr.evaluate(tighter, downtime=_fallback)) <= base


_driverish = st.lists(
    st.sampled_from(
        [
            "- FR-1: Book a visit using Redis",
            "- QA-1 (performance): fast",
            "| ID | Type | Measure |",
            "|---|---|---|",
            "| QA-2 | QA | 99.9% per month |",
            "```pragmatic-arch drivers",
            '{"drivers": [{"id": "BC-1", "type": "BC"}]}',
            "```",
            "### TC-1 [platform]: AWS",
            "| | | |",
            "|",
            "- [x] BC-2 (time) — target: 2 months",
        ]
    )
    | st.text(max_size=40),
    max_size=20,
)


@given(text=st.text(max_size=2000))
def test_lint_never_crashes_on_arbitrary_text(text: str) -> None:
    findings = lint(text)
    assert findings == sort_findings(findings)
    assert all(f.category in CATEGORIES and f.rule_id.startswith("DRV-") for f in findings)


@given(lines=_driverish)
def test_lint_never_crashes_on_register_like_text(lines: list[str]) -> None:
    text = "\n".join(lines)
    parsed = parse_drivers(text)
    findings = lint(text, path="d.md")
    assert all(f.location is not None and f.location.path == "d.md" for f in findings)
    assert bool(parsed.drivers) != any(f.rule_id == "DRV-NONE" for f in findings)


@given(env=_json, domain=_json, drivers=_json, deployment=_json)
def test_docs_inference_never_crashes_and_yields_valid_answers(
    env: object, domain: object, drivers: object, deployment: object
) -> None:
    found = {
        kind: (Block(kind, data if isinstance(data, dict) else None, 1, f"{kind}.md", "x"),)
        for kind, data in (
            ("environment", env),
            ("domain", domain),
            ("drivers", drivers),
            ("deployment", deployment),
        )
    }
    deployment_inference = docs.infer_deployment(found)
    release_inference = docs.infer_release(found)
    assert validate(deployment_inference.answers, DEPLOYMENT_ANSWERS_SCHEMA) == ()
    assert validate(release_inference.answers, RELEASE_ANSWERS_SCHEMA) == ()


@given(st.floats(0.01, 24), st.floats(0.01, 7))
def test_window_arithmetic_matches_the_calculator(hours: float, days: float) -> None:
    window = OperatingWindow(hours, days)
    assert abs(window_share(hours, days) - window.share) <= 1e-12
    assert window_gap_minutes(hours, days) == window.gap_minutes


@given(answers=_release)
def test_deploying_outside_the_window_never_eliminates_more(answers: dict[str, object]) -> None:
    windowed = {**answers, "operating_window": {"hours_per_day": 14, "days_per_week": 6}}
    windowed.pop("deploy_outside_window", None)
    if windowed.get("off_hours_window") is False:
        windowed.pop("off_hours_window")
    inside = _allowed(rr.evaluate(windowed, downtime=_fallback))
    outside = _allowed(rr.evaluate({**windowed, "deploy_outside_window": True}, downtime=_fallback))
    assert inside <= outside

"""Unit tests for pragmatic_arch.decide.release_rules (Step 5 elimination rules)."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from pragmatic_arch.decide import release_rules as rr
from pragmatic_arch.decide.schemas import AnswersError
from pragmatic_arch.decide.sla_budget import yearly_downtime

# Book running case (Step 5 "Our case"): one instance, 99.5% SLA, ~1,600 users in Europe,
# no infrastructure, skill totals basic 5, blue-green 4, CD 3, canary 2, continuous dep. 1.
CLINIC = {
    "instances": 1,
    "sla": 99.5,
    "users": 1600,
    "time_zones": 1,
    "off_hours_window": True,
    "existing_infra": False,
    "team_size": 5,
    "skills": {
        "basic": 5,
        "blue-green": 4,
        "continuous-delivery": 3,
        "canary": 2,
        "continuous-deployment": 1,
    },
}


def _fallback(pct: float) -> tuple[float, str]:
    return yearly_downtime(pct, downtime=None)


def _evaluate(answers: Mapping[str, object]) -> rr.ReleaseAdvice:
    return rr.evaluate(answers, downtime=_fallback)


def _option(advice: rr.ReleaseAdvice, name: str) -> rr.Option:
    return next(o for o in (*advice.strategies, *advice.automation) if o.name == name)


def _rules(option: rr.Option) -> set[str]:
    return {e.rule for e in option.eliminated_by}


def test_book_case_recommends_basic_then_blue_green() -> None:
    advice = _evaluate(CLINIC)
    assert advice.recommended == "basic"
    assert [o.name for o in advice.strategies if o.allowed] == ["basic", "blue-green"]
    assert [o.rank for o in advice.strategies] == [1, 2, None, None]
    assert _rules(_option(advice, "rolling")) == {"single-instance"}
    assert _rules(_option(advice, "canary")) == {"low-skill-canary", "no-infra", "canary-no-gain"}
    assert _rules(_option(advice, "continuous-deployment")) == {"low-skill-cd", "no-infra"}
    assert advice.recommended_automation == "continuous-delivery"
    assert any("blue-green" in step for step in advice.evolution_path)
    assert any("acceptable" in r.text for r in _option(advice, "basic").fits)
    budget = advice.downtime_budget
    assert budget is not None
    assert budget.year_seconds == pytest.approx(157_680.0)
    assert budget.year_text == "1d 19h 48m"
    assert budget.source == "fallback"
    assert budget.fits is None


def test_book_eliminations_are_tagged_book_and_derived_ones_plugin_default() -> None:
    sources = {r.id: r.source for r in rr.RULES}
    assert sources["single-instance"] == "book"
    assert sources["low-skill-canary"] == "book"
    assert sources["low-skill-cd"] == "book"
    assert sources["no-infra"] == "book"
    for derived in ("compliance", "risk-appetite", "strict-sla", "many-time-zones",
                    "no-off-hours-window", "canary-no-gain", "canary-no-observability",
                    "downtime-budget"):  # fmt: skip
        assert sources[derived] == "plugin-default"
    advice = _evaluate(CLINIC)
    assert advice.rules == rr.RULES
    elimination = _option(advice, "rolling").eliminated_by[0]
    assert elimination.source == "book"
    assert "1 production instance" in elimination.reason


def test_strict_sla_eliminates_basic_and_canary_never_ranks_first() -> None:
    advice = _evaluate({"sla": 99.99, "instances": 2, "time_zones": 1, "team_size": 6})
    assert "strict-sla" in _rules(_option(advice, "basic"))
    assert advice.recommended == "blue-green"
    assert [o.name for o in advice.strategies if o.allowed] == ["blue-green", "rolling"]
    assert _option(advice, "rolling").fits[0].text.startswith("Reuses your 2 instances")


@pytest.mark.parametrize(
    ("answers", "rule"),
    [
        ({"time_zones": 3}, "many-time-zones"),
        ({"off_hours_window": False}, "no-off-hours-window"),
        (
            {"sla": 99.5, "deploys_per_month": 30, "downtime_per_deploy_min": 60},
            "downtime-budget",
        ),
    ],
)
def test_basic_eliminations(answers: Mapping[str, object], rule: str) -> None:
    advice = _evaluate(answers)
    assert rule in _rules(_option(advice, "basic"))
    assert advice.recommended == "blue-green"


def test_downtime_budget_check() -> None:
    advice = _evaluate({"sla": 99.5, "deploys_per_month": 4, "downtime_per_deploy_min": 30})
    budget = advice.downtime_budget
    assert budget is not None
    assert budget.deploy_seconds == pytest.approx(86_400.0)
    assert budget.used_pct == pytest.approx(54.8, abs=0.05)
    assert budget.fits is True
    basic = _option(advice, "basic")
    assert basic.allowed
    assert any("54.8%" in c.text for c in basic.cautions)


def test_budget_needs_an_sla() -> None:
    advice = _evaluate({"deploys_per_month": 4, "downtime_per_deploy_min": 30})
    assert advice.downtime_budget is None
    assert any("SLA" in w for w in advice.warnings)


@pytest.mark.parametrize(
    ("flag", "rule"), [("compliance", "compliance"), ("risk_averse", "risk-appetite")]
)
def test_compliance_and_risk_appetite_keep_continuous_delivery(flag: str, rule: str) -> None:
    advice = _evaluate({flag: True})
    assert rule in _rules(_option(advice, "continuous-deployment"))
    assert advice.recommended_automation == "continuous-delivery"
    assert [o.name for o in advice.automation if o.allowed] == ["continuous-delivery"]


def test_canary_needs_business_gain_skills_infra_and_observability() -> None:
    ready = {
        "instances": 3,
        "sla": 99.95,
        "existing_infra": True,
        "team_size": 4,
        "skills": {"canary": 3, "continuous-deployment": 3},
        "canary_business_gain": True,
        "observability": True,
    }
    advice = _evaluate(ready)
    assert [o.name for o in advice.strategies if o.allowed] == ["blue-green", "rolling", "canary"]
    assert advice.strategies[-1].rank is None  # basic is eliminated (strict SLA)
    assert _option(advice, "canary").rank == 3
    assert [o.name for o in advice.automation if o.allowed] == [
        "continuous-delivery",
        "continuous-deployment",
    ]
    blind = _evaluate({**ready, "observability": False})
    assert "canary-no-observability" in _rules(_option(blind, "canary"))


def test_db_changes_add_cautions_to_multi_version_strategies() -> None:
    advice = _evaluate({"db_changes": True, "instances": 2})
    for name in ("blue-green", "rolling"):
        assert any("parallel-change" in c.text for c in _option(advice, name).cautions)
    assert not _option(advice, "basic").cautions


def test_large_user_base_and_weak_skills_are_cautions_not_eliminations() -> None:
    advice = _evaluate({"users": 20_000, "team_size": 4, "skills": {"basic": 1, "blue-green": 1}})
    basic = _option(advice, "basic")
    assert basic.allowed
    assert {c.source for c in basic.cautions} == {"plugin-default"}
    assert any("20000 users" in c.text for c in basic.cautions)
    assert any("1 of 4" in c.text for c in _option(advice, "blue-green").cautions)
    assert not any("acceptable" in r.text for r in basic.fits)


def test_empty_answers_rank_basic_first_and_report_unanswered() -> None:
    advice = _evaluate({})
    assert advice.recommended == "basic"
    assert "sla" in advice.unanswered
    assert "skills" in advice.unanswered
    assert "canary-no-gain" in _rules(_option(advice, "canary"))
    assert any("instances" in w for w in advice.warnings)


@pytest.mark.parametrize(
    ("answers", "fragment"),
    [
        ({"skills": {"canary": 1}}, "team_size is required"),
        (
            {"team_size": 2, "skills": {"canary": 3}},
            r"skills\.canary \(3\) exceeds team_size \(2\)",
        ),
        ({"instances": 0}, r"\$\.instances: must be >= 1"),
    ],
)
def test_invalid_answers(answers: Mapping[str, object], fragment: str) -> None:
    with pytest.raises(AnswersError, match=fragment):
        rr.parse_answers(answers)


def test_evaluate_accepts_parsed_answers_and_uses_the_default_provider() -> None:
    parsed = rr.parse_answers(CLINIC)
    assert rr.evaluate(parsed, downtime=_fallback) == _evaluate(CLINIC)
    advice = rr.evaluate(parsed)
    assert advice.downtime_budget is not None
    assert advice.downtime_budget.year_seconds == pytest.approx(157_680.0, rel=0.01)


def test_practices_and_evolution_paths_per_recommendation() -> None:
    assert all(p.source == "book" for p in _evaluate({}).practices)
    paths = {
        "blue-green": _evaluate({"sla": 99.9}).evolution_path[0],
        "rolling": rr.evolution_path("rolling", "continuous-delivery", ())[0],
        "canary": rr.evolution_path("canary", "continuous-deployment", ())[0],
    }
    assert "canary" in paths["blue-green"]
    assert "1/N" in paths["rolling"]
    assert "abort" in paths["canary"]
    deployment_path = rr.evolution_path("canary", "continuous-deployment", ())[1]
    assert "already" in deployment_path
    blocked = rr.evolution_path("basic", "continuous-delivery", ("compliance",))[1]
    assert "compliance" in blocked


# --------------------------------------------------------------------------- operating window

# Business-hours SLA: Monday-Saturday 06:00-20:00 = 14 h x 6 days = half the calendar.
SHOP_WINDOW = {"hours_per_day": 14, "days_per_week": 6}


def test_operating_window_scopes_the_budget() -> None:
    advice = _evaluate({"sla": 99.9, "operating_window": SHOP_WINDOW})
    budget = advice.downtime_budget
    assert budget is not None
    assert budget.year_seconds == pytest.approx(15_768.0)  # half of the 24/7 31,536 s
    assert budget.window == "14 h a day, 6 days a week (50% of the calendar)"
    assert budget.deploys_outside_window is False
    plain = _evaluate({"sla": 99.9}).downtime_budget
    assert plain is not None
    assert plain.window is None


def test_deploys_outside_the_window_do_not_consume_the_budget() -> None:
    # The greenfield case: 20 basic deploys of 5 min a month against a 99.9% business-hours SLA.
    answers = {
        "sla": 99.9,
        "instances": 2,
        "operating_window": SHOP_WINDOW,
        "deploys_per_month": 20,
        "downtime_per_deploy_min": 5,
    }
    inside = _evaluate(answers)
    assert inside.downtime_budget is not None
    assert inside.downtime_budget.fits is False
    assert {"strict-sla", "downtime-budget"} <= _rules(_option(inside, "basic"))
    outside = _evaluate({**answers, "deploy_outside_window": True})
    budget = outside.downtime_budget
    assert budget is not None
    assert (budget.deploy_seconds, budget.used_pct, budget.fits) == (0.0, 0.0, True)
    assert budget.deploys_outside_window is True
    basic = _option(outside, "basic")
    assert basic.allowed
    assert outside.recommended == "basic"
    assert any("acceptable" in r.text for r in basic.fits)  # off-hours window implied
    assert any("overruns" in c.text for c in basic.cautions)
    assert "deploy_outside_window" not in outside.unanswered
    assert "off_hours_window" not in outside.unanswered
    # Overrunning the 10 h nightly gap: the excess counts again.
    long = _evaluate({**answers, "deploy_outside_window": True, "downtime_per_deploy_min": 660})
    assert long.downtime_budget is not None
    assert long.downtime_budget.deploy_seconds == pytest.approx(20 * 12 * 60 * 60.0)


def test_unanswered_window_questions_depend_on_the_window() -> None:
    assert "operating_window" in _evaluate({}).unanswered
    assert "deploy_outside_window" not in _evaluate({}).unanswered
    windowed = _evaluate({"operating_window": SHOP_WINDOW})
    assert "deploy_outside_window" in windowed.unanswered
    assert "operating_window" not in windowed.unanswered


@pytest.mark.parametrize(
    ("answers", "fragment"),
    [
        ({"deploy_outside_window": True}, "deploy_outside_window needs an operating_window"),
        (
            {"deploy_outside_window": True, "operating_window": {"hours_per_day": 24}},
            "deploy_outside_window needs an operating_window",
        ),
        (
            {"deploy_outside_window": True, "off_hours_window": False,
             "operating_window": SHOP_WINDOW},
            "contradicts off_hours_window",
        ),
        ({"operating_window": {"hours_per_day": 0}}, r"hours_per_day: must be > 0"),
        ({"operating_window": {"days_per_week": 8}}, r"days_per_week: must be <= 7"),
        ({"platform": "mainframe"}, r"\$\.platform: must be one of"),
    ],
)  # fmt: skip
def test_invalid_window_and_platform_answers(answers: Mapping[str, object], fragment: str) -> None:
    with pytest.raises(AnswersError, match=fragment):
        rr.parse_answers(answers)


# --------------------------------------------------------------------------- platform


@pytest.mark.parametrize("platform", ["kubernetes", "ecs", "app-service"])
def test_native_rolling_ranks_before_blue_green(platform: str) -> None:
    advice = _evaluate({"sla": 99.9, "instances": 2, "platform": platform, "db_changes": False})
    assert [o.name for o in advice.strategies if o.allowed] == ["rolling", "blue-green"]
    assert advice.recommended == "rolling"
    rolling = _option(advice, "rolling")
    assert rolling.complexity < _option(advice, "blue-green").complexity
    assert any(platform in r.text and r.source == "plugin-default" for r in rolling.fits)
    assert "rolling" in advice.evolution_path[0].lower()


def test_simplest_sufficient_basic_still_comes_first_on_native_platforms() -> None:
    answers = {"sla": 99.5, "instances": 3, "platform": "kubernetes", "db_changes": False}
    advice = _evaluate(answers)
    assert [o.name for o in advice.strategies if o.allowed][:3] == [
        "basic",
        "rolling",
        "blue-green",
    ]
    assert not any("db_changes" in w for w in advice.warnings)


def test_unanswered_db_changes_keeps_blue_green_first_and_asks() -> None:
    advice = _evaluate({"sla": 99.5, "instances": 3, "platform": "kubernetes"})
    assert [o.name for o in advice.strategies if o.allowed][:3] == [
        "basic",
        "blue-green",
        "rolling",
    ]
    warning = next(w for w in advice.warnings if "db_changes" in w)
    assert "rolling would rank before blue-green on kubernetes" in warning
    assert "db_changes" in advice.unanswered


@pytest.mark.parametrize(
    "answers",
    [
        {"platform": "kubernetes", "instances": 2, "db_changes": True},
        {"platform": "kubernetes", "instances": 1, "db_changes": False},
        {"platform": "kubernetes"},
        {"platform": "vm", "instances": 4, "db_changes": False},
        {"platform": "paas-single", "instances": 2},
        {"platform": "unknown", "instances": 2},
        {"instances": 2},
    ],
)
def test_blue_green_keeps_its_place_without_native_rolling(answers: Mapping[str, object]) -> None:
    advice = _evaluate({"sla": 99.9, **answers})
    allowed = [o.name for o in advice.strategies if o.allowed]
    assert allowed[0] == "blue-green"
    assert not any("db_changes" in w for w in advice.warnings)


def test_blue_green_wording_follows_the_platform() -> None:
    def blue_green(platform: str | None) -> str:
        answers = {"sla": 99.9} if platform is None else {"sla": 99.9, "platform": platform}
        return _option(_evaluate(answers), "blue-green").fits[0].text

    assert "PaaS slots" in blue_green(None)
    assert "PaaS slots" in blue_green("unknown")
    assert "deployment slots" in blue_green("app-service")
    for platform in ("kubernetes", "ecs", "vm"):
        assert "second environment and a traffic switch" in blue_green(platform)
    assert "platform" in _evaluate({}).unanswered
    assert "platform" not in _evaluate({"platform": "vm"}).unanswered


def test_every_strategy_eliminated_is_impossible_but_handled() -> None:
    options = rr.rank_options(
        (
            rr.Option("a", "strategy", 1, False, None, "", (), (), ()),
            rr.Option("b", "strategy", 2, False, None, "", (), (), ()),
        )
    )
    assert [o.rank for o in options] == [None, None]
    assert rr.first_allowed(options, "fallback") == "fallback"

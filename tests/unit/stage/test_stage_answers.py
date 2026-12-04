"""Unit tests for ``stage.parse_answers`` and ``stage.observe`` (defensive inputs)."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.model import Report
from pragmatic_arch.stage import Answers, observe, parse_answers


def test_given_full_answers_when_parsed_then_typed_and_normalised() -> None:
    answers = parse_answers(
        {
            "$schema": "x",
            "_note": "ignored",
            "team_size": 14,
            "team_size_previous": 4,
            "rps_avg": 15,
            "rps_peak": 40.5,
            "rps_trend": "rising",
            "infra_cost_pct_revenue": 16,
            "hottest_module": "  billing ",
            "hottest_module_traffic_share": 40,
            "redeploys_per_day": 5,
            "complaints": "slow pages",
            "regulation_changes": True,
            "lost_events_per_day": 30,
            "surprise": 1,
            "rps_avg_unused": None,
        }
    )
    assert answers.team_size == 14
    assert answers.team_size_previous == 4
    assert answers.rps_peak == 40.5
    assert answers.hottest_module == "billing"
    assert answers.hottest_module_traffic_share == 0.4
    assert answers.complaints == ("slow pages",)
    assert answers.regulation_changes == ("*",)
    assert answers.lost_events_per_day == 30
    assert answers.warnings == (
        "answers.rps_avg_unused: unknown key ignored",
        "answers.surprise: unknown key ignored",
    )
    assert answers.given


def test_given_fraction_share_and_lists_when_parsed_then_kept() -> None:
    answers = parse_answers(
        {
            "hottest_module_traffic_share": 0.25,
            "complaints": ["merge conflicts", " "],
            "regulation_changes": False,
            "team_size": None,
        }
    )
    assert answers.hottest_module_traffic_share == 0.25
    assert answers.complaints == ("merge conflicts",)
    assert answers.regulation_changes == ()
    assert answers.team_size is None
    assert parse_answers({"complaints": "  "}).complaints == ()


def test_given_no_answers_when_checked_then_not_given() -> None:
    assert not Answers().given
    assert not parse_answers({}).given


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "answers: expected a JSON object"),
        ({"team_size": -1}, "answers.team_size: expected a non-negative integer"),
        ({"team_size": 2.5}, "answers.team_size: expected a non-negative integer"),
        ({"team_size": True}, "answers.team_size: expected a non-negative integer"),
        ({"rps_avg": "fast"}, "answers.rps_avg: expected a non-negative number"),
        ({"infra_cost_pct_revenue": 120}, "expected a percentage 0-100"),
        ({"hottest_module_traffic_share": 101}, "expected 0-1 or 0-100"),
        ({"rps_trend": "up"}, "answers.rps_trend: expected one of rising, flat, falling"),
        ({"hottest_module": " "}, "answers.hottest_module: expected a non-empty string"),
        ({"complaints": [1]}, "answers.complaints: expected a string"),
        ({"lost_events_per_day": -3}, "answers.lost_events_per_day"),
    ],
)
def test_given_invalid_answers_when_parsed_then_config_error(data: object, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_answers(data)


def test_given_badly_typed_metrics_when_observed_then_ignored(
    make_report: Callable[..., Report],
) -> None:
    obs = observe(
        make_report(
            {
                "modules": {"module_loc": "nope", "modules": {"a": {}, "b": {}}, "cycles": "x"},
                "history": {
                    "active_authors_90d": True,
                    "commits_90d": 12,
                    "releases_per_month": math.nan,
                    "module_churn": {"a": 3, "b": True, "c": -1, "d": math.inf, "e": 2.0},
                },
                "deployment": {"deployable_count": "2", "infra_components": ["redis", 3, ""]},
                "messaging": {"brokers": ("kafka", "redis")},
                "tests_shape": {"shape": 7},
                "domain_model": {"complex_methods": 4},
            }
        )
    )
    assert obs.module_names == ("a", "b")
    assert obs.cycles == ()
    assert obs.authors is None
    assert obs.commits == 12
    assert obs.releases_per_month is None
    assert obs.module_churn == {"a": 3, "e": 2}
    assert obs.deployables is None
    assert obs.infra == ("kafka", "redis")
    assert obs.shape is None
    assert obs.complex_methods == 4
    assert obs.analyzers >= {"modules", "history", "deployment"}
    assert "misc" not in obs.analyzers


def test_given_cycles_and_rates_when_observed_then_read(
    make_report: Callable[..., Report],
) -> None:
    obs = observe(
        make_report(
            {
                "modules": {"module_loc": {"x": 1}, "cycles": [["a", "b", 3], [], "bad", [4]]},
                "history": {"releases_per_month": 2, "module_churn": ["not", "a", "map"]},
                "tests_shape": {"shape": "pyramid"},
            }
        )
    )
    assert obs.module_names == ("x",)
    assert obs.cycles == (("a", "b"),)
    assert obs.releases_per_month == 2.0
    assert obs.module_churn == {}
    assert obs.shape == "pyramid"
    assert obs.count("NOPE") == 0


def test_given_skill_answers_file_when_parsed_then_aliases_mapped() -> None:
    answers = parse_answers(
        {
            "live_in_production": True,
            "months_in_production": 14,
            "team_size": 14,
            "merge_conflicts_per_week": 6,
            "latency_ms_p95": 50,
            "instances": 1,
            "performance_complaints": True,
            "infra_cost_monthly": 4000,
            "revenue_monthly": 20000,
            "hot_module": {"name": "patient-treatment", "traffic_share": 0.4, "deploys_per_day": 3},
            "lost_events_per_week": 70,
            "complex_modules": ["patient-treatment"],
            "crud_modules": ["reporting", "patient-treatment"],
            "regulation_module": "prescriptions",
            "maintainability_concerns": ["endpoint classes too long"],
        }
    )
    assert answers.warnings == ()
    assert answers.merge_conflicts_per_week == 6
    assert answers.infra_cost_pct_revenue == 20
    assert answers.hottest_module == "patient-treatment"
    assert answers.hottest_module_traffic_share == 0.4
    assert answers.redeploys_per_day == 3
    assert answers.lost_events_per_day == 10
    assert answers.complaints == (
        "performance complaints: the system is slow",
        "maintainability: endpoint classes too long",
    )
    assert answers.regulation_changes == ("prescriptions",)
    assert answers.module_complexity == {"reporting": "crud", "patient-treatment": "complex"}


def test_given_canonical_and_alias_keys_when_parsed_then_canonical_wins() -> None:
    answers = parse_answers(
        {
            "infra_cost_pct_revenue": 5,
            "infra_cost_monthly": 9,
            "revenue_monthly": 0,
            "regulation_changes": ["a"],
            "regulation_module": "b",
            "hot_module": {"name": "x"},
            "hottest_module": "y",
            "performance_complaints": False,
            "complex_modules": ["m"],
        }
    )
    assert answers.infra_cost_pct_revenue == 5
    assert answers.regulation_changes == ("a",)
    assert answers.hottest_module == "y"
    assert answers.complaints == ()
    assert parse_answers({"complex_modules": ["m"]}).given
    capped = parse_answers({"infra_cost_monthly": 50, "revenue_monthly": 10})
    assert capped.infra_cost_pct_revenue == 100
    assert (
        parse_answers({"infra_cost_monthly": 50, "revenue_monthly": 0}).infra_cost_pct_revenue
        is None
    )


def test_given_bad_hot_module_when_parsed_then_config_error() -> None:
    with pytest.raises(ConfigError, match=r"answers\.hot_module"):
        parse_answers({"hot_module": "billing"})

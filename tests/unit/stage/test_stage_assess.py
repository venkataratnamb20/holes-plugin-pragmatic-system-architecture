"""Unit tests for ``stage.assess``: stage choice, confidence, record, actions, rendering."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import journey, stage
from pragmatic_arch.core.artifacts import Block, render_block
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.model import Finding, Report
from pragmatic_arch.core.render import to_plain
from pragmatic_arch.stage import Answers, assess

MakeReport = Callable[..., Report]
Finder = Callable[..., Finding]

CORE = {
    "modules": {"module_loc": {"billing": 100, "catalog": 50, "orders": 70}},
    "history": {"active_authors_90d": 3, "module_churn": {"billing": 10, "catalog": 10}},
    "deployment": {"deployable_count": 1},
}


def test_given_empty_report_when_assessed_then_stage1_low_confidence(
    make_report: MakeReport,
) -> None:
    result = assess(make_report(), Config(), blocks={})
    assert (result.stage, result.label, result.confidence) == (1, "Simplicity", "low")
    assert result.focus_driver is None
    assert result.record.focus_driver is None
    assert result.record.what_changed == ()
    assert result.record.rps is None
    assert result.per_module == {}
    assert not result.answers_used
    assert result.next_actions[-1].startswith("Repository metrics are only proxies")
    assert result.pressure == {
        "maintainability": 0,
        "performance": 0,
        "complexity": 0,
        "coupling": 0,
    }
    assert "(plugin default)" in result.tie_break
    assert "coupling" in result.tie_break


def test_given_core_metrics_without_answers_when_assessed_then_capped_medium(
    make_report: MakeReport,
) -> None:
    result = assess(make_report(CORE), Config(), blocks={})
    assert result.stage == 1
    assert result.confidence == "medium"
    assert result.per_module == {"billing": 1, "catalog": 1, "orders": 1}
    assert result.record.what_changed[0].startswith("baseline: active authors (90 days) 3")


def test_given_strong_growth_answers_when_assessed_then_stage3_high(
    make_report: MakeReport,
) -> None:
    answers = {
        "team_size": 6,
        "infra_cost_pct_revenue": 18,
        "hottest_module": "billing",
        "hottest_module_traffic_share": 0.42,
        "rps_avg": 730,
        "rps_peak": 2000,
    }
    result = assess(make_report(CORE), Config(), answers, blocks={})
    assert (result.stage, result.confidence, result.focus_driver) == (3, "high", "performance")
    assert result.record.rps == {"avg": 730.0, "peak": 2000.0, "source": "answers"}
    assert result.record.module_shares["billing"] == {"churn_share": 0.5, "traffic_share": 0.42}
    assert result.per_module["billing"] == 3
    assert any("`pa economics payback`" in a for a in result.next_actions)
    assert [d.area for d in result.record.decisions] == ["Performance", "Deployment strategy"]
    assert result.record.drivers["performance"].level == "low"
    assert result.missing_answers == ("rps_trend", "complaints", "regulation_changes")


def test_given_weak_answers_when_assessed_then_medium(make_report: MakeReport) -> None:
    # Strong answer but a close second driver: margin below 1 keeps confidence medium.
    close = {"infra_cost_pct_revenue": 20, "team_size": 14}
    assert assess(make_report(), Config(), close, blocks={}).confidence == "medium"
    # Stage 2 reached only through a weaker answer signal.
    lost = {"lost_events_per_day": 40}
    result = assess(make_report(), Config(), lost, blocks={})
    assert (result.stage, result.confidence) == (2, "medium")
    # Stage 1 with some (sub-threshold) pressure.
    trend = {"rps_trend": "rising"}
    assert assess(make_report(), Config(), trend, blocks={}).confidence == "medium"
    # Stage 1 with no pressure at all and answers given.
    quiet = {"team_size": 3, "rps_avg": 2.5}
    calm = assess(make_report(), Config(), quiet, blocks={})
    assert (calm.stage, calm.confidence) == (1, "high")


def test_given_tied_pressure_when_assessed_then_lower_stage(make_report: MakeReport) -> None:
    answers = Answers(team_size=14, infra_cost_pct_revenue=20)
    result = assess(make_report(), Config(), answers, blocks={})
    assert result.pressure["maintainability"] == result.pressure["performance"] == 2.0
    assert result.stage == 2


def test_given_regulation_when_assessed_then_stage4_actions_name_module(
    make_report: MakeReport,
) -> None:
    result = assess(make_report(CORE), Config(), {"regulation_changes": ["orders"]}, blocks={})
    assert result.stage == 4
    assert result.per_module["orders"] == 4
    assert "Design Level Event Storming session on orders" in result.next_actions[0]
    assert result.record.decisions[0].decision == "Redesign orders with the Domain Model"


def test_given_unnamed_complexity_when_assessed_then_stage4_module_from_findings(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = tuple(make_finding("DOM-COMPLEX-METHOD", "src/orders/x.py") for _ in range(3))
    result = assess(make_report(CORE, findings), Config(), blocks={})
    assert result.stage == 4
    assert "session on orders" in result.next_actions[0]
    generic = assess(make_report({}, findings), Config(), {"regulation_changes": True}, blocks={})
    assert "the module whose rules grew" in generic.next_actions[0]


def test_given_team_only_pressure_when_assessed_then_team_split_action(
    make_report: MakeReport,
) -> None:
    result = assess(make_report(), Config(), {"team_size": 14}, blocks={})
    assert result.stage == 2
    assert result.next_actions[0].startswith("Split the team by bounded context (14 people")
    assert [d.area for d in result.record.decisions] == ["Team structure"]


def test_given_code_and_messaging_pressure_when_assessed_then_stage2_actions(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (make_finding("MSG-DUAL-WRITE"),)
    metrics = {
        "modules": {"module_loc": {"a": 1, "b": 1}, "cycles": [["a", "b"], ["b", "c"]]},
        "history": {"active_authors_90d": 9},
    }
    result = assess(make_report(metrics, findings), Config(), blocks={})
    assert result.stage == 2
    assert result.next_actions[0].startswith("Extract the most problematic module (the hottest")
    assert any("outbox and inbox" in a for a in result.next_actions)
    assert any("9 people = 36" in a for a in result.next_actions)
    areas = [d.area for d in result.record.decisions]
    assert areas == ["Code structure", "Team structure", "Communication"]


def test_given_healthy_modular_monolith_when_assessed_then_stage1(
    make_report: MakeReport, make_finding: Finder
) -> None:
    # The book's own stage-1 design: one unit, module folders, an in-process event bus.
    findings = (
        *(make_finding("MSG-DUAL-WRITE") for _ in range(4)),
        make_finding("MSG-NO-IDEMPOTENCY"),
    )
    metrics = {
        "modules": {"module_loc": {"billing": 1, "loans": 1}, "cycles": [["billing", "loans"]]},
        "messaging": {"transport": "in-process", "outbox_present": True, "inbox_present": False},
        "deployment": {"deployable_count": 1},
    }
    result = assess(make_report(metrics, findings), Config(), blocks={})
    assert result.stage == 1
    assert result.pressure["maintainability"] == 0.5


def test_given_split_services_when_assessed_then_stage3_with_decoupling_action(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (
        make_finding("DEP-DISTRIBUTED-MONOLITH"),
        *(make_finding("DEP-SYNC-CHAIN") for _ in range(2)),
        *(make_finding("MSG-DUAL-WRITE") for _ in range(2)),
    )
    metrics = {
        "deployment": {"deployable_count": 3, "infra_components": ["kubernetes", "rabbitmq"]},
        "messaging": {"transport": "external", "brokers": ["rabbitmq"]},
    }
    result = assess(make_report(metrics, findings), Config(), blocks={})
    # A deployment-shape position marker is coupling pressure, not a performance problem.
    assert (result.stage, result.focus_driver) == (3, "coupling")
    assert result.record.focus_driver == "coupling"
    assert (result.pressure["performance"], result.pressure["coupling"]) == (0, 1.0)
    assert result.record.drivers["performance"].level == "high"
    assert result.over_engineering.level == "low"
    assert result.next_actions[0].startswith("Measure before deciding")
    assert any(
        a.startswith("The units already run apart: make each one") for a in result.next_actions
    )
    assert any("`pa decide deployment`" in a for a in result.next_actions)
    assert not any("database ladder" in a for a in result.next_actions)
    assert not any("latency percentiles per component" in a for a in result.next_actions)
    assert [d.area for d in result.record.decisions] == ["Deployment strategy"]
    assert result.record.decisions[0].decision.startswith("Measure first, then decouple")
    assert not any("before extracting" in a for a in result.next_actions)


def test_given_split_services_and_performance_evidence_when_assessed_then_performance_focus(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (make_finding("DEP-DISTRIBUTED-MONOLITH"), make_finding("DEP-SYNC-CHAIN"))
    metrics = {"deployment": {"deployable_count": 3}}
    answers = {"infra_cost_pct_revenue": 18}
    result = assess(make_report(metrics, findings), Config(), answers, blocks={})
    assert (result.stage, result.focus_driver) == (3, "performance")
    assert (result.pressure["performance"], result.pressure["coupling"]) == (2.0, 1.0)
    assert result.next_actions[0].startswith("Measure latency percentiles per component")
    assert any(a.startswith("The units already run apart") for a in result.next_actions)
    assert [d.area for d in result.record.decisions] == ["Performance", "Deployment strategy"]
    assert result.record.decisions[1].decision.startswith("Decouple the deployed units")


def test_given_big_ball_of_mud_when_assessed_then_stage2_debt_first(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = tuple(
        make_finding(rule) for rule in ("TST-INVERTED", "HIS-CADENCE", "REL-NO-CI", "HOL-NO-ADR")
    )
    metrics = {
        "modules": {"cycles": [["app", "billing"]]},
        "history": {"active_authors_90d": 3},
        "tests_shape": {"shape": "insufficient-data"},
        "deployment": {"deployable_count": 1},
    }
    result = assess(make_report(metrics, findings), Config(), blocks={})
    assert (result.stage, result.under_evolution.level) == (2, "high")
    assert result.next_actions[0].startswith("Repay the MVP debt step by step")
    assert result.record.drivers["maintainability"].level == "low"


def test_given_messaging_only_when_assessed_then_no_code_actions(make_report: MakeReport) -> None:
    result = assess(make_report(), Config(), {"lost_events_per_day": 50}, blocks={})
    assert result.next_actions[0].startswith("Add outbox and inbox")


def test_given_overbuilt_and_neglected_when_assessed_then_pitfall_actions_first(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (make_finding("DEP-OVERENGINEERING"), make_finding("DEP-DISTRIBUTED-MONOLITH"))
    metrics = {
        "deployment": {"deployable_count": 5, "infra_components": ["kafka", "redis"]},
        "history": {"active_authors_90d": 2, "releases_per_month": 0.1},
        "tests_shape": {"shape": "none"},
        "modules": {"module_loc": {"a": 1}, "cycles": [["a", "b"]]},
    }
    result = assess(make_report(metrics, findings), Config(), blocks={})
    assert result.stage == 1
    assert result.over_engineering.level in {"medium", "high"}
    assert result.under_evolution.level == "medium"
    assert result.next_actions[0].startswith("React at the first rise in problems")
    assert result.next_actions[1].startswith("Pause new components")
    assert len(result.next_actions) == 5
    assert result.record.decisions[-1].decision == "Remove or defer components without a driver"
    deployment_rows = [p for p in result.record.problems if p.category == "deployment-strategy"]
    assert deployment_rows
    assert result.record.drivers["complexity"].level == "high"


def test_given_previous_record_when_assessed_then_changes_and_trends(
    make_report: MakeReport,
) -> None:
    previous = {
        "stage": 1,
        "date": "2025-01-01",
        "snapshot": {"active_authors_90d": 3, "deployables": 1, "team_size": "n/a"},
        "drivers": {
            "performance": {"level": "medium"},
            "complexity": "weird",
            "maintainability": {"level": "low"},
        },
    }
    blocks = {"stage": (Block("stage", previous, 1, "docs/architecture/evolution.md"),)}
    metrics = {"history": {"active_authors_90d": 12}, "deployment": {"deployable_count": 1}}
    answers = {"team_size": 14, "team_size_previous": 4}
    result = assess(make_report(metrics), Config(), answers, blocks=blocks)
    assert result.record.what_changed == (
        "team size: 4 → 14 (answers)",
        "active authors (90 days): 3 → 12",
    )
    drivers = result.record.drivers
    assert drivers["performance"].trend == "up"
    assert drivers["maintainability"].trend == "flat"
    assert drivers["complexity"].trend == "unknown"
    lower = {**previous, "drivers": {"maintainability": {"level": "high"}}}
    again = assess(
        make_report(metrics),
        Config(),
        answers,
        blocks={"stage": (Block("stage", lower, 1, "e.md"),)},
    )
    assert again.record.drivers["maintainability"].trend == "down"


def test_given_environment_block_when_assessed_then_docs_numbers_used(
    make_report: MakeReport,
) -> None:
    env = {"team_size": 12, "rps_avg": 3, "rps_peak": 30}
    blocks = {"environment": (Block("environment", env, 1, "docs/architecture/environment.md"),)}
    result = assess(make_report(), Config(), blocks=blocks)
    assert result.stage == 2
    assert result.record.rps == {"avg": 3.0, "peak": 30.0, "source": "docs"}
    assert "team_size" not in result.missing_answers
    assert result.confidence == "low"


def test_given_answers_object_with_warnings_when_assessed_then_kept(
    make_report: MakeReport,
) -> None:
    parsed = stage.parse_answers({"team_size": 2, "colour": "blue"})
    result = assess(make_report(), Config(), parsed, blocks={})
    assert result.warnings == ("answers.colour: unknown key ignored",)
    assert result.answers_used


def test_given_invalid_answers_mapping_when_assessed_then_config_error(
    make_report: MakeReport,
) -> None:
    with pytest.raises(ConfigError):
        assess(make_report(), Config(), {"team_size": "many"}, blocks={})


def test_given_docs_on_disk_when_assessed_without_blocks_then_read(
    make_report: MakeReport, tmp_path: Path
) -> None:
    docs = tmp_path / "docs" / "architecture"
    docs.mkdir(parents=True)
    env = {"team_size": 15}
    (docs / "environment.md").write_text(render_block("environment", env), encoding="utf-8")
    result = assess(make_report(root=tmp_path.as_posix()), Config())
    assert result.stage == 2


def test_given_unreadable_docs_when_assessed_then_blocks_ignored(
    make_report: MakeReport, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(root: Path, docs_dir: str) -> object:
        raise OSError("boom")

    monkeypatch.setattr(stage, "find_blocks", broken)
    assert assess(make_report(), Config()).stage == 1


def test_given_own_stage1_record_when_journey_reads_it_then_no_loop(
    make_report: MakeReport,
) -> None:
    result = assess(make_report(CORE), parse_config({}), blocks={})
    plain = to_plain(result.record)
    assert isinstance(plain, dict)
    assert plain["decisions"][0]["area"] == "Deployment strategy"
    assert plain["what_changed"][0].startswith("baseline:")
    assert journey.loops_from_record(plain) == ()


def test_given_record_when_plain_then_valid_stage_block(make_report: MakeReport) -> None:
    result = assess(make_report(CORE), parse_config({}), {"team_size": 14}, blocks={})
    plain = to_plain(result.record)
    assert isinstance(plain, dict)
    assert journey.block_problems("stage", plain) == ()
    assert plain["snapshot"]["team_size"] == 14


def test_given_assessment_when_rendered_then_text_and_markdown(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (make_finding("MOD-INTERNAL-IMPORT", "src/billing/x.py"),)
    answers = stage.parse_answers({"team_size": 14, "x": 1})
    result = assess(make_report(CORE, findings), Config(), answers, blocks={})
    text = stage.assessment_text(result)
    assert text.startswith("Evolution stage 2 — Maintainability (confidence: high)")
    assert "Signals:" in text
    assert "(plugin default)" in text
    assert "billing: stage 2 (1 boundary violation(s))" in text
    assert "Warning: answers.x: unknown key ignored" in text
    assert "Unanswered:" in text
    md = stage.assessment_markdown(result)
    assert md.startswith("# Evolution stage 2 — Maintainability")
    assert "```pragmatic-arch stage" in md
    assert "| team of 14: 91 communication lines" in md
    empty = assess(make_report(), Config(), blocks={})
    assert "Signals:" not in stage.assessment_text(empty)
    assert "Modules:" not in stage.assessment_text(empty)
    assert "_No signals._" in stage.assessment_markdown(empty)
    all_answered = assess(
        make_report(),
        Config(),
        {
            "team_size": 2,
            "rps_trend": "flat",
            "infra_cost_pct_revenue": 1,
            "hottest_module_traffic_share": 0.1,
            "complaints": ["none"],
            "regulation_changes": ["x"],
        },
        blocks={},
    )
    assert all_answered.missing_answers == ()
    assert "Unanswered" not in stage.assessment_text(all_answered)


def test_given_non_dict_plain_when_record_flattened_then_empty(
    monkeypatch: pytest.MonkeyPatch, make_report: MakeReport
) -> None:
    monkeypatch.setattr(stage, "to_plain", lambda _obj: [])
    assert stage._plain_record(assess(make_report(), Config(), blocks={}).record) == {}


def test_given_churn_leader_when_stage2_then_named_as_worst_module(
    make_report: MakeReport,
) -> None:
    metrics = {"history": {"active_authors_90d": 4, "module_churn": {"pay": 9, "cat": 1}}}
    result = assess(make_report(metrics), Config(), {"complaints": ["merge conflicts"]}, blocks={})
    assert result.stage == 2
    assert result.next_actions[0].startswith("Extract the most problematic module (pay)")


def test_given_merge_conflicts_and_answer_complexity_when_assessed_then_used(
    make_report: MakeReport, make_finding: Finder
) -> None:
    findings = (make_finding("DOM-COMPLEX-METHOD", "src/rx/a.py"),)
    answers = {"merge_conflicts_per_week": 5, "complex_modules": ["rx"], "crud_modules": ["rep"]}
    result = assess(make_report({}, findings), Config(), answers, blocks={})
    assert result.stage == 2
    assert any(s.signal == "merge-conflicts" for s in result.signals)
    assert result.per_module == {"rep": 1, "rx": 4}
    assert result.module_reasons["rep"] == ("CRUD: Transaction Script is fine",)
    few = assess(make_report(), Config(), {"merge_conflicts_per_week": 1}, blocks={})
    assert not any(s.signal == "merge-conflicts" for s in few.signals)


def test_given_skill_spelled_previous_record_when_assessed_then_normalised(
    make_report: MakeReport,
) -> None:
    previous = {
        "stage": 2,
        "date": "2025-06-01",
        "numbers": {"rps_avg": 15, "infra_cost_share": 0.1, "team_size": 14},
        "drivers": {"Performance": {"level": "high"}, "MAINTAINABILITY": {"level": "medium"}},
        "problems": [{"problem": "x", "category": "team-structure"}],
    }
    blocks = {"stage": (Block("stage", previous, 1, "docs/architecture/evolution.md"),)}
    answers = {"rps_avg": 30, "infra_cost_pct_revenue": 18, "team_size": 14}
    result = assess(make_report(), Config(), answers, blocks=blocks)
    assert "average RPS: 15 → 30" in result.record.what_changed
    assert "infrastructure cost (% of revenue): 10 → 18" in result.record.what_changed
    assert result.record.drivers["performance"].trend == "down"
    assert result.record.drivers["maintainability"].trend == "down"
    assert result.record.numbers == {
        "rps_avg": 30.0,
        "rps_peak": None,
        "team_size": 14,
        "infra_cost_share": 0.18,
    }
    categories = {p.category for p in result.record.problems}
    assert categories <= {
        "performance",
        "deployment-strategy",
        "code-structure",
        "team-structure",
        "communication",
        "functional-requirements",
    }
    assert "performance" in categories
    md = stage.assessment_markdown(result)
    assert "| Performance | answers |" in md
    plain = to_plain(result.record)
    assert isinstance(plain, dict)
    assert plain["per_module"] == {}


def test_given_percent_infra_share_in_numbers_when_read_then_kept() -> None:
    assert stage._previous_numbers({"numbers": {"infra_cost_share": 16}}) == {
        "infra_cost_share": 16,
        "infra_cost_pct_revenue": 16,
    }
    assert stage._previous_numbers({"snapshot": {"infra_cost_pct_revenue": 5}}) == {
        "infra_cost_pct_revenue": 5
    }
    assert stage._previous_numbers(None) == {}

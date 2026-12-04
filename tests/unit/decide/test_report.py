"""Unit tests for pragmatic_arch.decide.report (Markdown rendering)."""

from __future__ import annotations

from pragmatic_arch.decide import deployment_matrix as dm
from pragmatic_arch.decide import release_rules as rr
from pragmatic_arch.decide.docs import Combined, Inferred, Missing
from pragmatic_arch.decide.report import deployment_markdown, release_markdown
from pragmatic_arch.decide.sla_budget import yearly_downtime


def _fallback(pct: float) -> tuple[float, str]:
    return yearly_downtime(pct, downtime=None)


def test_deployment_markdown_with_modules_and_provenance() -> None:
    verdict = dm.score(
        {
            "factors": {"MS4": {"score": 2, "evidence": "tax | 60% of RPS"}},
            "readiness": dict.fromkeys(dm.GATE_IDS, True),
            "heavy_operations": True,
            "modules": [
                {"name": "tax", "factors": {"MS4": 2, "MS3": 1}, "chatty_with": ["cart"]},
                {"name": "cart"},
            ],
        }
    )
    combined = Combined(
        {},
        ("factors.MS4",),
        (Inferred("counter_forces.MM6", 2, "environment.deadline_weeks = 8"),),
        {"environment": "docs/architecture/environment.md:3"},
        ("docs/architecture/x.md:1: drivers block: invalid JSON",),
    )
    text = deployment_markdown(verdict, combined)
    assert "tax \\| 60% of RPS" in text
    assert "(modules: tax)" in text
    assert "| 1 | tax | 3 | cart | 2 | yes |" in text
    assert "Heavy-operation exception (applies)" in text
    assert "- From the answers file: factors.MS4" in text
    assert "Inferred `counter_forces.MM6` = 2 from environment.deadline_weeks = 8" in text
    assert "- Blocks used: environment at docs/architecture/environment.md:3" in text
    assert "- Docs problem: docs/architecture/x.md:1" in text
    assert "## Missing answers" not in text
    assert "| RG1 | Observability | yes |" in text
    assert "| No distributed-systems experience | system | 0 (unanswered) |  | book; " in text
    assert "book; threshold plugin default |" in text
    assert "| MM6 | Short deadline | system | 0 (unanswered) |  | plugin default |" in text
    assert "| MM7 | Hard budget cap | system | 0 (unanswered) |  | book |" in text


def test_deployment_markdown_without_inputs() -> None:
    text = deployment_markdown(dm.score({"heavy_operations": False}), None, ())
    assert "## Inputs" not in text
    assert "_No modules given" in text
    assert "Heavy-operation exception (does not apply)" in text
    assert "0 (unanswered)" in text
    assert "no (unanswered)" in text


def test_deployment_markdown_lists_missing_answers() -> None:
    text = deployment_markdown(
        dm.score({}), Combined({}), (Missing("heavy_operations", "Heavy ops?"),)
    )
    assert "- `heavy_operations`: Heavy ops?" in text
    assert "Heavy-operation exception (not answered)" in text
    assert "- From the answers file: none" in text


def test_release_markdown_budget_variants() -> None:
    planned = rr.evaluate(
        {"sla": 99.5, "deploys_per_month": 30, "downtime_per_deploy_min": 60},
        downtime=_fallback,
    )
    text = release_markdown(planned)
    assert text.startswith("# Release strategy: blue-green with continuous-delivery")
    assert "does NOT fit" in text
    assert "downtime-budget (plugin default)" in text
    assert "| canary | eliminated | canary-no-gain (plugin default)" in text
    fits = release_markdown(
        rr.evaluate(
            {"sla": 99.5, "deploys_per_month": 1, "downtime_per_deploy_min": 10},
            downtime=_fallback,
        )
    )
    assert "(fits)" in fits
    none = release_markdown(rr.evaluate({}, downtime=_fallback))
    assert "_No SLA given: budget not checked._" in none
    assert "Caution:" not in none


def test_release_markdown_shows_the_operating_window() -> None:
    answers = {
        "sla": 99.9,
        "operating_window": {"hours_per_day": 14, "days_per_week": 6},
        "deploys_per_month": 20,
        "downtime_per_deploy_min": 5,
    }
    inside = release_markdown(rr.evaluate(answers, downtime=_fallback))
    assert "inside its operating window of 14 h a day, 6 days a week" in inside
    assert "Downtime outside the window does not count _(plugin default)_." in inside
    assert "does NOT fit" in inside
    outside = release_markdown(
        rr.evaluate({**answers, "deploy_outside_window": True}, downtime=_fallback)
    )
    assert "Basic deploys run outside the operating window" in outside
    assert "(fits)" in outside
    plain = release_markdown(rr.evaluate({"sla": 99.9}, downtime=_fallback))
    assert "operating window" not in plain


def test_release_markdown_shows_cautions() -> None:
    advice = rr.evaluate({"db_changes": True}, downtime=_fallback)
    text = release_markdown(advice, Combined({}, ("db_changes",)))
    assert "Caution: Rollback is smooth mainly without DB changes" in text
    assert "- From the answers file: db_changes" in text

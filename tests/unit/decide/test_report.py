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


def test_release_markdown_shows_cautions() -> None:
    advice = rr.evaluate({"db_changes": True}, downtime=_fallback)
    text = release_markdown(advice, Combined({}, ("db_changes",)))
    assert "Caution: Rollback is smooth mainly without DB changes" in text
    assert "- From the answers file: db_changes" in text

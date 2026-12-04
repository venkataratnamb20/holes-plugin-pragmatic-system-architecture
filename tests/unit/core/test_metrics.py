"""Unit tests for pragmatic_arch.core.metrics."""

from __future__ import annotations

from typing import get_type_hints

from pragmatic_arch.analyzers import ANALYZER_MODULES
from pragmatic_arch.core.metrics import (
    METRICS_TYPES,
    Deployable,
    Dora,
    HistoryMetrics,
    ModuleVerdict,
    ProcessCoverage,
    ReleaseMetrics,
    ShapeProfile,
    unknown_keys,
)


def test_every_analyzer_has_a_metrics_contract() -> None:
    assert set(ANALYZER_MODULES) | {"review"} == set(METRICS_TYPES)


def test_spec_keys_are_declared() -> None:
    expected = {
        "modules": {"module_count", "cycles", "module_loc"},
        "deployment": {"deployable_count", "infra_components"},
        "history": {
            "active_authors_90d",
            "commits_90d",
            "releases_per_month",
            "module_churn",
            "hotspots",
        },
        "tests_shape": {"shape", "counts"},
        "messaging": {"outbox_present", "brokers"},
        "domain_model": {"anemic_ratio", "complex_methods"},
        "security": {"findings_by_category"},
        "holism": {"areas"},
    }
    for analyzer, keys in expected.items():
        assert unknown_keys(analyzer, dict.fromkeys(keys)) == (), analyzer


def test_unknown_keys_reports_undeclared_metrics() -> None:
    metrics: HistoryMetrics = {"commits_90d": 3}
    assert unknown_keys("history", {**metrics, "zzz": 1, "aaa": 2}) == ("aaa", "zzz")
    assert unknown_keys("not-an-analyzer", {"x": 1}) == ()


def test_dora_reports_why_values_are_missing() -> None:
    dora = {
        "deploy_freq_per_week": None,
        "lead_time_days_p50": 1.5,
        "change_failure_rate": None,
        "mttr": None,
        "missing": {"mttr": "no incident records"},
    }
    assert unknown_keys("history", {"dora": dora}) == ()
    assert "missing" in Dora.__optional_keys__
    assert get_type_hints(Dora)["missing"] == dict[str, str]


def test_tests_shape_extras_are_declared() -> None:
    extras = {
        "recommended_shape": "pyramid",
        "recommended_reason": "complex domain",
        "critical_processes_covered": {"total": 2, "covered": ["pay"], "missing": ["ship"]},
        "separate": {"architecture": 1, "performance": 0, "contract": 2},
        "test_files": 12,
        "low_confidence_files": ["tests/test_x.py"],
        "module_verdicts": {
            "billing": {
                "complexity": "complex",
                "shape": "pyramid",
                "recommended": "pyramid",
                "verdict": "match",
            }
        },
        "profile": {"legacy": False, "greenfield": True, "api_centric": True, "distributed": False},
    }
    assert unknown_keys("tests_shape", extras) == ()
    assert set(ProcessCoverage.__optional_keys__) == {"total", "covered", "missing"}
    assert set(ModuleVerdict.__optional_keys__) == {
        "complexity",
        "shape",
        "recommended",
        "verdict",
    }
    assert set(ShapeProfile.__optional_keys__) == {
        "legacy",
        "greenfield",
        "api_centric",
        "distributed",
    }


def test_messaging_transport_keys_are_declared() -> None:
    metrics = {"in_process_buses": ["mediatr"], "transport": "in-process", "brokers": []}
    assert unknown_keys("messaging", metrics) == ()


def test_release_strategy_evidence_and_deployable_sources_are_declared() -> None:
    evidence = ["k8s/app.yaml: strategy RollingUpdate"]
    assert unknown_keys("release", {"deploy_strategy_evidence": evidence}) == ()
    assert get_type_hints(ReleaseMetrics)["deploy_strategy_evidence"] == list[str]
    assert "sources" in Deployable.__optional_keys__
    assert get_type_hints(Deployable)["sources"] == list[str]
    unit: Deployable = {"name": "app", "kind": "compose", "sources": ["compose.yml"]}
    assert unknown_keys("deployment", {"deployables": [unit]}) == ()

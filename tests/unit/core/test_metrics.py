"""Unit tests for pragmatic_arch.core.metrics."""

from __future__ import annotations

from pragmatic_arch.analyzers import ANALYZER_MODULES
from pragmatic_arch.core.metrics import METRICS_TYPES, HistoryMetrics, unknown_keys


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

"""Property tests: the stage assessment is total and deterministic for any report."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch import journey, stage
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Report, Severity
from pragmatic_arch.core.render import to_plain

_RULES = {
    "DEP-OVERENGINEERING": "over-engineering",
    "DEP-DISTRIBUTED-MONOLITH": "distributed-monolith",
    "MOD-INTERNAL-IMPORT": "boundary-violation",
    "MOD-GOD-MODULE": "god-module",
    "HIS-COCHANGE": "change-coupling",
    "HIS-SILO": "knowledge-silo",
    "MSG-DUAL-WRITE": "missing-outbox",
    "DOM-COMPLEX-METHOD": "tech-debt",
    "DOM-ANEMIC": "anemic-domain-model",
    "REL-NO-CI": "no-ci",
}
_ANALYZERS = ("modules", "history", "deployment", "messaging", "tests_shape", "domain_model")
_KEYS = (
    "module_loc",
    "modules",
    "cycles",
    "active_authors_90d",
    "commits_90d",
    "releases_per_month",
    "module_churn",
    "deployable_count",
    "infra_components",
    "brokers",
    "shape",
    "complex_methods",
)
_NAMES = st.sampled_from(["billing", "orders", "catalog", "Billing", "", "x/y"])
_JSON = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-5, 50)
    | st.floats(allow_nan=True, allow_infinity=True)
    | _NAMES,
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(_NAMES, inner, max_size=4),
    max_leaves=15,
)
_FINDINGS = st.lists(
    st.tuples(
        st.sampled_from(sorted(_RULES)),
        st.one_of(st.none(), st.sampled_from(["src/billing/a.py", "orders/x.py", "z.py"])),
        _NAMES,
    ),
    max_size=8,
)
_ANSWERS = st.fixed_dictionaries(
    {},
    optional={
        "team_size": st.integers(0, 40),
        "team_size_previous": st.integers(0, 40),
        "rps_avg": st.floats(0, 5000),
        "rps_trend": st.sampled_from(stage.TRENDS),
        "infra_cost_pct_revenue": st.floats(0, 100),
        "hottest_module": st.sampled_from(["billing", "orders"]),
        "hottest_module_traffic_share": st.floats(0, 1),
        "redeploys_per_day": st.floats(0, 20),
        "complaints": st.lists(st.sampled_from(["slow", "merge conflicts", "regressions", "ok"])),
        "regulation_changes": st.one_of(st.booleans(), st.lists(_NAMES.filter(bool))),
        "lost_events_per_day": st.floats(0, 100),
    },
)


def _report(
    metrics: dict[str, dict[str, object]], findings: list[tuple[str, str | None, str]]
) -> Report:
    built = tuple(
        Finding(rule, _RULES[rule], Severity.LOW, "m", "r", 7, Location(p) if p else None, key=k)
        for rule, p, k in findings
    )
    results = tuple(AnalyzerResult(name, (), m) for name, m in metrics.items())
    return Report(
        "/none", "2026-01-15T00:00:00+00:00", "0", (*results, AnalyzerResult("x", built, {}))
    )


@given(
    metrics=st.dictionaries(
        st.sampled_from(_ANALYZERS),
        st.dictionaries(st.sampled_from(_KEYS), _JSON, max_size=6),
        max_size=6,
    ),
    findings=_FINDINGS,
    answers=st.one_of(st.none(), _ANSWERS),
)
def test_assess_is_total_and_deterministic(
    metrics: dict[str, dict[str, object]],
    findings: list[tuple[str, str | None, str]],
    answers: dict[str, object] | None,
) -> None:
    report = _report(metrics, findings)
    first = stage.assess(report, Config(), answers, blocks={})
    second = stage.assess(report, Config(), answers, blocks={})
    assert first == second
    assert first.stage in {1, 2, 3, 4}
    assert first.label == stage.LABELS[first.stage]
    assert first.confidence in {"low", "medium", "high"}
    if not first.answers_used:
        assert first.confidence != "high"
    for score in (first.over_engineering, first.under_evolution):
        assert 0.0 <= score.score <= 1.0
    assert all(s in {1, 2, 3, 4} for s in first.per_module.values())
    assert len(first.next_actions) <= 5
    plain = to_plain(first.record)
    assert isinstance(plain, dict)
    assert journey.block_problems("stage", plain) == ()
    assert stage.assessment_text(first).endswith("\n")
    assert stage.assessment_markdown(first).endswith("\n")

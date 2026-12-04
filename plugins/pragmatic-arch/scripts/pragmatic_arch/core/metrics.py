"""Typed metric contracts per analyzer (SPEC section 4.5 keys plus documented extras).

Every analyzer returns its metrics as one of these ``TypedDict(total=False)`` shapes, so
consumers (``stage``, ``review``, hooks, evals) agree on key names and value types. All
values must be JSON-compatible (:data:`JSONValue`). An analyzer that stops at its
deadline sets ``partial=True`` and says why in its ``errors``.

Examples:
    >>> m: ModulesMetrics = {"module_count": 2, "cycles": [["a", "b"]]}
    >>> sorted(m)
    ['cycles', 'module_count']
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeAlias, TypedDict

JSONScalar: TypeAlias = bool | int | float | str | None
JSONValue: TypeAlias = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]
"""Any JSON-serialisable value."""


class ModuleStats(TypedDict, total=False):
    """Size of one module."""

    files: int
    loc: int


class ModulesMetrics(TypedDict, total=False):
    """``modules`` analyzer (Steps 2, 4, 7)."""

    module_count: int
    modules: dict[str, ModuleStats]
    module_loc: dict[str, int]
    module_graph: dict[str, list[str]]
    cycles: list[list[str]]
    partial: bool


class DatabaseMetrics(TypedDict, total=False):
    """``database`` analyzer (Steps 4, 7)."""

    tables_by_owner: dict[str, list[str]]
    schema_per_module: bool
    partial: bool


class MessagingMetrics(TypedDict, total=False):
    """``messaging`` analyzer (Steps 4, 7).

    ``transport`` is ``external`` (a broker), ``in-process`` (in-memory buses only) or
    ``none``; ``in_process_buses`` names the in-memory buses found.
    """

    brokers: list[str]
    in_process_buses: list[str]
    outbox_present: bool
    inbox_present: bool
    transport: str
    partial: bool


class Deployable(TypedDict, total=False):
    """One deployable unit.

    ``sources`` lists every file that declares the unit when more than one does (for
    example a compose service and a Kubernetes Deployment of the same application).
    """

    name: str
    kind: str
    path: str
    replicas: int | None
    sources: list[str]


class DeploymentMetrics(TypedDict, total=False):
    """``deployment`` analyzer (Steps 1, 4)."""

    deployables: list[Deployable]
    deployable_count: int
    infra_components: list[str]
    service_call_graph: dict[str, list[str]]
    partial: bool


class ReleaseMetrics(TypedDict, total=False):
    """``release`` analyzer (Step 5).

    ``deploy_strategy_evidence`` names where the detected strategy was read (file and
    setting), as ``automation_evidence`` does for the automation level.
    """

    ci_systems: list[str]
    deploy_strategy: str | None
    deploy_strategy_evidence: list[str]
    automation: str
    automation_evidence: list[str]
    partial: bool


class TierCounts(TypedDict, total=False):
    """Test cases per tier."""

    unit: int
    integration: int
    e2e: int
    other: int


class ProcessCoverage(TypedDict, total=False):
    """Business-critical processes with and without an E2E/smoke test."""

    total: int
    covered: list[str]
    missing: list[str]


class ModuleVerdict(TypedDict, total=False):
    """One module's test mix judged against its domain complexity.

    ``complexity`` and ``recommended`` are ``None`` when the complexity is unknown;
    ``verdict`` is ``match``, ``acceptable``, ``mismatch`` or ``unknown``.
    """

    complexity: str | None
    shape: str
    recommended: str | None
    verdict: str


class ShapeProfile(TypedDict, total=False):
    """Codebase traits that change the recommended test shape."""

    legacy: bool
    greenfield: bool
    api_centric: bool
    distributed: bool


class ShapeMetrics(TypedDict, total=False):
    """``tests_shape`` analyzer (Step 6); named without a ``Test`` prefix for pytest.

    Beyond the SPEC keys: the recommended shape and why, cases counted outside the shape
    (``separate``: architecture, performance, contract), file counts, the files whose
    tier was guessed with low confidence (at most 20), per-module verdicts, the codebase
    profile and, when the docs list critical processes, their E2E coverage.
    """

    shape: str
    counts: TierCounts
    per_module: dict[str, TierCounts]
    recommended_shape: str
    recommended_reason: str
    critical_processes_covered: ProcessCoverage
    separate: dict[str, int]
    test_files: int
    low_confidence_files: list[str]
    module_verdicts: dict[str, ModuleVerdict]
    profile: ShapeProfile
    partial: bool


class Hotspot(TypedDict, total=False):
    """A file that changes often and a lot."""

    path: str
    commits: int
    churn: int


class Dora(TypedDict, total=False):
    """DORA proxies derived from history (Extra 1).

    ``missing`` maps each metric reported as ``None`` to the reason it could not be
    computed (shallow clone, no release tags, no incident records...).
    """

    deploy_freq_per_week: float | None
    lead_time_days_p50: float | None
    change_failure_rate: float | None
    mttr: float | None
    missing: dict[str, str]


class HistoryMetrics(TypedDict, total=False):
    """``history`` analyzer (Steps 5, 7, Extra 1)."""

    active_authors_90d: int | None
    commits_90d: int | None
    releases_per_month: float | None
    module_churn: dict[str, int]
    hotspots: list[Hotspot]
    branch_lifetimes: dict[str, float]
    cochange_pairs: list[list[str]]
    dora: Dora
    partial: bool


class SecurityMetrics(TypedDict, total=False):
    """``security`` analyzer (Step 8)."""

    findings_by_category: dict[str, int]
    files_scanned: int
    partial: bool


class DomainModelMetrics(TypedDict, total=False):
    """``domain_model`` analyzer (Step 7)."""

    domain_classes: int
    anemic_ratio: float | None
    complex_methods: int
    partial: bool


class Area(TypedDict, total=False):
    """Evidence for one holistic area."""

    present: bool
    evidence: list[str]


class HolismMetrics(TypedDict, total=False):
    """``holism`` analyzer (Step 1)."""

    areas: dict[str, Area]
    partial: bool


class ReviewMetrics(TypedDict, total=False):
    """Pipeline metrics reported by the review itself (result named ``review``)."""

    files: int
    truncated: bool
    languages: dict[str, int]
    suppressed_by: dict[str, int]
    timings_s: dict[str, float]
    order: list[str]
    crashed: list[str]
    load_failures: list[str]
    incomplete: list[str]


METRICS_TYPES: Mapping[str, type] = {
    "modules": ModulesMetrics,
    "database": DatabaseMetrics,
    "messaging": MessagingMetrics,
    "deployment": DeploymentMetrics,
    "release": ReleaseMetrics,
    "tests_shape": ShapeMetrics,
    "history": HistoryMetrics,
    "security": SecurityMetrics,
    "domain_model": DomainModelMetrics,
    "holism": HolismMetrics,
    "review": ReviewMetrics,
}
"""Metric contract per analyzer name."""


def unknown_keys(analyzer: str, metrics: Mapping[str, object]) -> tuple[str, ...]:
    """List metric keys an analyzer emitted that its contract does not declare.

    Args:
        analyzer: Analyzer name.
        metrics: The analyzer's metrics.

    Returns:
        Sorted undeclared keys (empty for analyzers without a contract).
    """
    contract = METRICS_TYPES.get(analyzer)
    if contract is None:
        return ()
    declared = set(getattr(contract, "__required_keys__", ())) | set(
        getattr(contract, "__optional_keys__", ())
    )
    return tuple(sorted(set(metrics) - declared))

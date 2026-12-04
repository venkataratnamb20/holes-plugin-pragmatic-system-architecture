"""Evolution-stage assessment (book Step 7): which of the four stages fits, and what next.

The book maps evolution as four stages: Simplicity, Maintainability, Growth and
Complexity (Step 7). Its triggers are mostly business and operations numbers: a team
that grew to about fourteen people with merge conflicts, infrastructure costing more than
15% of revenue, one module carrying about 40% of the traffic and redeployed several times
a day, regulations piling rules onto one module. A repository can only *hint* at those,
so :func:`assess` combines

* repository proxies from a review :class:`~pragmatic_arch.core.model.Report`
  (authors, deployables, cycles, churn, domain-model findings ...),
* the machine-readable blocks of the architecture docs (``environment``, ``domain`` and
  previous ``stage`` records, SPEC v1.1 §D), and
* optional answers (``pa stage --answers FILE.json``) holding the business numbers.

Without answers the confidence is capped at ``medium`` (R3 §2: repository metrics are
proxies). Some repository facts show where the architecture already stands, so they are
read as position markers. An in-process event bus without outbox/inbox is the stage-1
design. Outbox plus inbox on that bus is the stage-2 move. Coupled deployables mean the
stage-3 extraction already happened, unless the over-engineering score says it came too
early. A high "too trivial for too long" score is maintainability pressure. Every signal
says which stage it points to, how much it weighs, where it came from and whether its
threshold is the book's or a plugin default.

The stage follows the driver under the most pressure. This tie-break is a plugin
addition, labelled as such in the output: performance → stage 3, maintainability caused
by team or code organisation → stage 2, maintainability caused by business-rule
complexity in one module → stage 4; equal pressure picks the lower stage (the smallest
next step). Coupled deployment units that already run apart also place the system at
stage 3, but as *coupling* pressure (deployment shape), never as performance pressure:
without performance evidence the stage-3 advice is "measure first, then decouple or fold
back", not latency tuning. Modules can be in different stages
(:attr:`StageAssessment.per_module`).

The assessment also carries the book's per-stage record (:class:`StageRecord`, R3 §1 P0):
what changed, the Performance/Complexity/Maintainability snapshot, the focus driver, the
problems table (Performance, Deployment strategy, Code structure, Team structure,
Communication, Functional requirements) and proposed decisions. It is the ``stage`` block
written to ``evolution.md``.

Design: signal rules are a Registry of pure functions (Strategy), the assessment is a
Pipeline over immutable inputs, and the only I/O (reading the docs blocks, running the
review for the CLI) sits at the edges.

Examples:
    >>> from pragmatic_arch.core.config import Config
    >>> from pragmatic_arch.core.model import Report
    >>> empty = Report(root="/x", generated_at="2026-01-15T12:00:00+00:00", version="0", results=())
    >>> result = assess(empty, Config(), blocks={})
    >>> result.stage, result.label, result.confidence
    (1, 'Simplicity', 'low')
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TextIO

from pragmatic_arch import review
from pragmatic_arch.core.artifacts import Block, find_blocks, render_block
from pragmatic_arch.core.clikit import EXIT_OK, common_parent, emit, output_format
from pragmatic_arch.core.config import Config, ModuleSpec, load_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.globs import match_any
from pragmatic_arch.core.model import Finding, Report
from pragmatic_arch.core.render import METHOD_CREDIT, PLUGIN_DEFAULT, to_plain
from pragmatic_arch.core.textutil import sanitize_line
from pragmatic_arch.journey import area_key, latest_stage_record

__all__ = [
    "ALIAS_KEYS",
    "ANSWER_KEYS",
    "INFO_KEYS",
    "LABELS",
    "PROBLEM_CATEGORIES",
    "TIE_BREAK",
    "Answers",
    "DecisionRow",
    "DriverLevel",
    "Observations",
    "ProblemRow",
    "Score",
    "Signal",
    "StageAssessment",
    "StageRecord",
    "assess",
    "assessment_markdown",
    "assessment_text",
    "observe",
    "parse_answers",
    "register_cli",
]

LABELS: Mapping[int, str] = MappingProxyType(
    {1: "Simplicity", 2: "Maintainability", 3: "Growth", 4: "Complexity"}
)
"""Book names of the four evolution stages."""

FOCUS: Mapping[int, str | None] = MappingProxyType(
    {1: None, 2: "maintainability", 3: "performance", 4: "complexity"}
)
"""Driver each stage restores (none at stage 1: nothing hurts yet)."""

PROBLEM_CATEGORIES: tuple[str, ...] = (
    "Performance",
    "Deployment strategy",
    "Code structure",
    "Team structure",
    "Communication",
    "Functional requirements",
)
"""Categories of the book's per-stage problems table."""

_TITLES: Mapping[str, str] = {area_key(c): c for c in PROBLEM_CATEGORIES}
"""Kebab category → book spelling for display."""

TIE_BREAK = (
    "The stage follows the driver under the most pressure: performance, or coupling of "
    "deployment units that already run apart, → stage 3; maintainability from team or code "
    "organisation → stage 2; maintainability from business-rule complexity in one module → "
    "stage 4; equal pressure picks the lower stage (smallest next step). "
    f"{PLUGIN_DEFAULT}"
)
"""The tie-break rule; a plugin addition, not the book's."""

MIN_PRESSURE = 1.0
"""Pressure a driver needs before the system leaves stage 1 (plugin default)."""

COUPLING_SIGNALS: frozenset[str] = frozenset({"distributed"})
"""Stage-3 position markers that measure deployment shape (coupling), not performance."""

RELATIONAL_DATABASES: frozenset[str] = frozenset(
    {"postgres", "mysql", "sqlserver", "oracle", "sqlite", "cockroachdb", "rds", "cloudsql"}
)
"""Canonical names of relational databases; the primary one is never over-engineering."""

ANSWER_KEYS: tuple[str, ...] = (
    "team_size",
    "team_size_previous",
    "rps_avg",
    "rps_peak",
    "rps_trend",
    "infra_cost_pct_revenue",
    "hottest_module",
    "hottest_module_traffic_share",
    "redeploys_per_day",
    "complaints",
    "regulation_changes",
    "lost_events_per_day",
    "merge_conflicts_per_week",
)
"""Canonical keys accepted in ``--answers FILE.json`` (all optional)."""

ALIAS_KEYS: tuple[str, ...] = (
    "hot_module",
    "infra_cost_monthly",
    "revenue_monthly",
    "lost_events_per_week",
    "performance_complaints",
    "maintainability_concerns",
    "regulation_module",
    "complex_modules",
    "crud_modules",
)
"""Keys of the evolutionary-architecture skill's answers file, mapped onto the canonical ones."""

INFO_KEYS: tuple[str, ...] = (
    "live_in_production",
    "months_in_production",
    "latency_ms_p95",
    "instances",
)
"""Accepted for the record but not used by the signal rules."""

TRENDS: tuple[str, ...] = ("rising", "flat", "falling")
_LEVELS = ("low", "medium", "high")
_DOMAIN_RULES = frozenset({"DOM-COMPLEX-METHOD", "DOM-ANEMIC", "DOM-MULTI-AGGREGATE-TX"})
_BOUNDARY_RULES = frozenset({"MOD-INTERNAL-IMPORT", "MOD-UNDECLARED-DEP"})
_ADDED = True
_BOOK = False


# --------------------------------------------------------------------------- answers


@dataclass(frozen=True)
class Answers:
    """Business and operations numbers the repository cannot show (all optional).

    Attributes:
        team_size: People working on the system now.
        team_size_previous: Team size at the previous stage.
        rps_avg: Average requests per second.
        rps_peak: Peak requests per second.
        rps_trend: ``rising``, ``flat`` or ``falling``.
        infra_cost_pct_revenue: Infrastructure cost as a percentage of revenue (0-100).
        hottest_module: Module carrying the most traffic.
        hottest_module_traffic_share: Its traffic share as a fraction (0-1).
        redeploys_per_day: How often that module forces a redeploy per day.
        complaints: Free-text complaints (speed, merge conflicts, regressions...).
        regulation_changes: Modules (or ``*``) absorbing new external rules.
        lost_events_per_day: Messages lost per day.
        merge_conflicts_per_week: Merge conflicts per week in the shared project.
        module_complexity: Module → ``complex``/``crud`` named by the user.
        warnings: Unknown keys that were ignored.
    """

    team_size: int | None = None
    team_size_previous: int | None = None
    rps_avg: float | None = None
    rps_peak: float | None = None
    rps_trend: str | None = None
    infra_cost_pct_revenue: float | None = None
    hottest_module: str | None = None
    hottest_module_traffic_share: float | None = None
    redeploys_per_day: float | None = None
    complaints: tuple[str, ...] = ()
    regulation_changes: tuple[str, ...] = ()
    lost_events_per_day: float | None = None
    merge_conflicts_per_week: float | None = None
    module_complexity: Mapping[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @property
    def given(self) -> bool:
        """Tell whether any answer was provided.

        Returns:
            ``True`` when at least one field is set.
        """
        return bool(self.module_complexity) or any(
            getattr(self, key) not in (None, ()) for key in ANSWER_KEYS
        )


def _number(value: object, key: str, *, integer: bool = False) -> float:
    """Validate a non-negative JSON number.

    Args:
        value: Raw value.
        key: Key for error messages.
        integer: Require an integer.

    Returns:
        The number.

    Raises:
        ConfigError: When the value is not a non-negative (integer) number.
    """
    wrong_type = not isinstance(value, int) if integer else not isinstance(value, (int, float))
    if isinstance(value, bool) or wrong_type or not isinstance(value, (int, float)) or value < 0:
        kind = "integer" if integer else "number"
        raise ConfigError(f"answers.{key}: expected a non-negative {kind}")
    return float(value)


def _text_list(value: object, key: str) -> tuple[str, ...]:
    """Validate a string or a list of strings (``true`` means "yes, unspecified").

    Args:
        value: Raw value.
        key: Key for error messages.

    Returns:
        The strings; ``("*",)`` for ``true`` and ``()`` for ``false``.

    Raises:
        ConfigError: When the value has another type.
    """
    if isinstance(value, bool):
        return ("*",) if value else ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(v for v in value if v.strip())
    raise ConfigError(f"answers.{key}: expected a string, a list of strings or a boolean")


def _share(value: object) -> float:
    """Validate a traffic share given as a fraction (0-1) or a percentage (1-100].

    Args:
        value: Raw value.

    Returns:
        The share as a fraction.

    Raises:
        ConfigError: When the value is negative or above 100.
    """
    share = _number(value, "hottest_module_traffic_share")
    if share > 100:
        raise ConfigError("answers.hottest_module_traffic_share: expected 0-1 or 0-100")
    return share / 100 if share > 1 else share


def _choice(value: object, key: str, choices: Sequence[str]) -> str:
    """Validate one of a few strings.

    Args:
        value: Raw value.
        key: Key for error messages.
        choices: Allowed values.

    Returns:
        The value.

    Raises:
        ConfigError: When the value is not allowed.
    """
    if not isinstance(value, str) or value not in choices:
        raise ConfigError(f"answers.{key}: expected one of {', '.join(choices)}")
    return value


def _name(value: object, key: str) -> str:
    """Validate a non-empty name.

    Args:
        value: Raw value.
        key: Key for error messages.

    Returns:
        The stripped name.

    Raises:
        ConfigError: When the value is not a non-empty string.
    """
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"answers.{key}: expected a non-empty string")
    return value.strip()


def _hot_module(value: object) -> dict[str, object]:
    """Map the skill's ``hot_module`` object onto the canonical keys.

    Args:
        value: ``{"name", "traffic_share", "deploys_per_day"}`` (all optional).

    Returns:
        Canonical key → raw value.

    Raises:
        ConfigError: When the value is not an object.
    """
    if not isinstance(value, dict):
        raise ConfigError("answers.hot_module: expected {name, traffic_share, deploys_per_day}")
    pairs = (
        ("hottest_module", "name"),
        ("hottest_module_traffic_share", "traffic_share"),
        ("redeploys_per_day", "deploys_per_day"),
    )
    return {key: value[src] for key, src in pairs if value.get(src) is not None}


def _canonical(raw: Mapping[str, object]) -> dict[str, object]:
    """Fold the alias keys of the skill's answers file into the canonical keys.

    Canonical keys win over aliases; derived values (cost share, events per day) are
    computed only when the canonical key is absent.

    Args:
        raw: Answers without ``null`` values.

    Returns:
        Canonical answers (aliases removed).

    Raises:
        ConfigError: When an alias value is invalid.
    """
    out = {k: v for k, v in raw.items() if k not in ALIAS_KEYS}
    derived: dict[str, object] = _hot_module(raw["hot_module"]) if "hot_module" in raw else {}
    if "infra_cost_monthly" in raw and "revenue_monthly" in raw:
        cost = _number(raw["infra_cost_monthly"], "infra_cost_monthly")
        revenue = _number(raw["revenue_monthly"], "revenue_monthly")
        if revenue > 0:
            derived["infra_cost_pct_revenue"] = min(100.0, round(100 * cost / revenue, 2))
    if "lost_events_per_week" in raw:
        weekly = _number(raw["lost_events_per_week"], "lost_events_per_week")
        derived["lost_events_per_day"] = round(weekly / 7, 2)
    complaints = list(_text_list(raw.get("complaints", []), "complaints"))
    if raw.get("performance_complaints") is True:
        complaints.append("performance complaints: the system is slow")
    concerns = _text_list(raw.get("maintainability_concerns", []), "maintainability_concerns")
    complaints += [f"maintainability: {c}" for c in concerns]
    if complaints:
        out["complaints"] = complaints
    if "regulation_module" in raw and "regulation_changes" not in raw:
        derived["regulation_changes"] = _text_list(raw["regulation_module"], "regulation_module")
    for key, value in derived.items():
        out.setdefault(key, list(value) if isinstance(value, tuple) else value)
    return out


def _module_complexity(raw: Mapping[str, object]) -> dict[str, str]:
    """Read ``complex_modules`` / ``crud_modules`` lists.

    Args:
        raw: Answers without ``null`` values.

    Returns:
        Module → complexity (``complex`` wins over ``crud`` for a module in both).
    """
    result: dict[str, str] = {}
    for key, level in (("crud_modules", "crud"), ("complex_modules", "complex")):
        for name in _text_list(raw.get(key, []), key):
            result[name.strip()] = level
    return result


def parse_answers(data: object) -> Answers:
    """Validate decoded ``--answers`` JSON (every key optional; ``null`` means unknown).

    Args:
        data: Decoded JSON.

    Returns:
        The answers; unknown keys are listed in ``warnings`` (keys starting with ``$``
        or ``_`` are ignored silently).

    Raises:
        ConfigError: When the top level is not an object or a value is invalid.

    Examples:
        >>> parse_answers({"team_size": 14, "hottest_module_traffic_share": 40}).team_size
        14
    """
    if not isinstance(data, dict):
        raise ConfigError("answers: expected a JSON object")
    given = {k: v for k, v in data.items() if v is not None}
    raw = _canonical(given)
    get = raw.get
    numbers = {
        key: _number(raw[key], key)
        for key in ("rps_avg", "rps_peak", "infra_cost_pct_revenue", "redeploys_per_day")
        if key in raw
    }
    if numbers.get("infra_cost_pct_revenue", 0) > 100:
        raise ConfigError("answers.infra_cost_pct_revenue: expected a percentage 0-100")
    lost_key = "lost_events_per_day"
    lost = _number(raw[lost_key], lost_key) if lost_key in raw else None
    merges_key = "merge_conflicts_per_week"
    merges = _number(raw[merges_key], merges_key) if merges_key in raw else None
    known = frozenset((*ANSWER_KEYS, *ALIAS_KEYS, *INFO_KEYS))
    unknown = sorted(k for k in data if k not in known and not k.startswith(("$", "_")))
    return Answers(
        team_size=int(_number(raw["team_size"], "team_size", integer=True))
        if "team_size" in raw
        else None,
        team_size_previous=int(
            _number(raw["team_size_previous"], "team_size_previous", integer=True)
        )
        if "team_size_previous" in raw
        else None,
        rps_avg=numbers.get("rps_avg"),
        rps_peak=numbers.get("rps_peak"),
        rps_trend=_choice(get("rps_trend"), "rps_trend", TRENDS) if "rps_trend" in raw else None,
        infra_cost_pct_revenue=numbers.get("infra_cost_pct_revenue"),
        hottest_module=_name(get("hottest_module"), "hottest_module")
        if "hottest_module" in raw
        else None,
        hottest_module_traffic_share=_share(raw["hottest_module_traffic_share"])
        if "hottest_module_traffic_share" in raw
        else None,
        redeploys_per_day=numbers.get("redeploys_per_day"),
        complaints=_text_list(get("complaints", []), "complaints"),
        regulation_changes=_text_list(get("regulation_changes", []), "regulation_changes"),
        lost_events_per_day=lost,
        merge_conflicts_per_week=merges,
        module_complexity=_module_complexity(given),
        warnings=tuple(f"answers.{k}: unknown key ignored" for k in unknown),
    )


# --------------------------------------------------------------------------- observations


def _metric_int(metrics: Mapping[str, object], key: str) -> int | None:
    """Read an integer metric defensively.

    Args:
        metrics: Analyzer metrics.
        key: Metric key.

    Returns:
        The value, or ``None`` when absent or not an integer.
    """
    value = metrics.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _metric_float(metrics: Mapping[str, object], key: str) -> float | None:
    """Read a numeric metric defensively.

    Args:
        metrics: Analyzer metrics.
        key: Metric key.

    Returns:
        The value as a float, or ``None``.
    """
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None  # NaN/inf are unknown


def _metric_names(value: object) -> tuple[str, ...]:
    """Read a list of names (or the keys of a mapping) defensively.

    Args:
        value: Metric value.

    Returns:
        Sorted unique strings.
    """
    items: Iterable[object] = (
        value.keys()
        if isinstance(value, Mapping)
        else (value if isinstance(value, (list, tuple)) else ())
    )
    return tuple(sorted({str(v) for v in items if isinstance(v, str) and v}))


def _metric_counts(value: object) -> Mapping[str, int]:
    """Read a ``{name: int}`` metric defensively.

    Args:
        value: Metric value.

    Returns:
        Only the integer entries.
    """
    if not isinstance(value, Mapping):
        return {}
    return {
        str(k): int(v)
        for k, v in value.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0
    }


def _metric_cycles(value: object) -> tuple[tuple[str, ...], ...]:
    """Read the module cycles metric defensively.

    Args:
        value: Metric value (list of lists of module names).

    Returns:
        Cycles with at least one name.
    """
    if not isinstance(value, list):
        return ()
    cycles = (tuple(str(n) for n in c if isinstance(n, str)) for c in value if isinstance(c, list))
    return tuple(c for c in cycles if c)


@dataclass(frozen=True)
class Observations:
    """Repository facts read from a review report (all optional; never raises).

    Attributes:
        analyzers: Analyzers that produced metrics.
        authors: Active authors over 90 days.
        commits: Commits over 90 days.
        releases_per_month: Release tags per month.
        module_names: Modules seen by the modules analyzer.
        module_churn: Changes per module.
        cycles: Module dependency cycles.
        deployables: Deployable units.
        infra: Infrastructure components and brokers.
        transport: Async transport (``in-process``, ``external`` or ``none``), when known.
        outbox: An outbox table or pattern exists.
        inbox: An inbox table or pattern exists.
        shape: Test shape label.
        complex_methods: Methods over the conditional threshold.
        rule_counts: Findings per rule id.
        category_counts: Findings per category.
        findings: Every finding (for per-module mapping and evidence).
    """

    analyzers: frozenset[str] = frozenset()
    authors: int | None = None
    commits: int | None = None
    releases_per_month: float | None = None
    module_names: tuple[str, ...] = ()
    module_churn: Mapping[str, int] = field(default_factory=dict)
    cycles: tuple[tuple[str, ...], ...] = ()
    deployables: int | None = None
    infra: tuple[str, ...] = ()
    transport: str | None = None
    outbox: bool = False
    inbox: bool = False
    shape: str | None = None
    complex_methods: int | None = None
    rule_counts: Mapping[str, int] = field(default_factory=dict)
    category_counts: Mapping[str, int] = field(default_factory=dict)
    findings: tuple[Finding, ...] = ()

    def count(self, *rule_ids: str) -> int:
        """Count findings of some rules.

        Args:
            *rule_ids: Rule ids.

        Returns:
            The total.
        """
        return sum(self.rule_counts.get(r, 0) for r in rule_ids)


def observe(report: Report) -> Observations:
    """Extract the facts the stage rules need from a report (pure, total).

    Args:
        report: Review report (metrics may be partial or wrongly typed).

    Returns:
        The observations.
    """
    modules = report.metrics("modules")
    history = report.metrics("history")
    deployment = report.metrics("deployment")
    messaging = report.metrics("messaging")
    shape = report.metrics("tests_shape").get("shape")
    transport = messaging.get("transport")
    findings = report.findings
    names = _metric_names(modules.get("module_loc")) or _metric_names(modules.get("modules"))
    infra = (*_metric_names(deployment.get("infra_components")),)
    infra += _metric_names(messaging.get("brokers"))
    return Observations(
        analyzers=frozenset(r.analyzer for r in report.results if r.metrics),
        authors=_metric_int(history, "active_authors_90d"),
        commits=_metric_int(history, "commits_90d"),
        releases_per_month=_metric_float(history, "releases_per_month"),
        module_names=names,
        module_churn=_metric_counts(history.get("module_churn")),
        cycles=_metric_cycles(modules.get("cycles")),
        deployables=_metric_int(deployment, "deployable_count"),
        infra=tuple(sorted(set(infra))),
        transport=transport if isinstance(transport, str) else None,
        outbox=messaging.get("outbox_present") is True,
        inbox=messaging.get("inbox_present") is True,
        shape=shape if isinstance(shape, str) else None,
        complex_methods=_metric_int(report.metrics("domain_model"), "complex_methods"),
        rule_counts=Counter(f.rule_id for f in findings),
        category_counts=Counter(f.category for f in findings),
        findings=findings,
    )


# --------------------------------------------------------------------------- signals


@dataclass(frozen=True)
class Signal:
    """One observation and the stage it points to.

    Attributes:
        signal: Short id (``team-size``, ``infra-cost`` ...).
        value: The observed value.
        points_to_stage: Stage 1..4 the observation suggests.
        weight: Pressure it adds to that stage's driver (0 = informational).
        source: ``repo``, ``answers`` or ``docs``.
        evidence: One sentence with the number.
        category: Problems-table category, ``None`` for reassuring signals.
        added: ``True`` when the threshold is a plugin default, not the book's.
    """

    signal: str
    value: object
    points_to_stage: int
    weight: float
    source: str
    evidence: str
    category: str | None = None
    added: bool = False


@dataclass(frozen=True)
class Inputs:
    """Everything the signal rules read (Parameter Object).

    Attributes:
        obs: Repository observations.
        answers: Answers.
        environment: First valid ``environment`` block (or empty).
    """

    obs: Observations
    answers: Answers
    environment: Mapping[str, object]

    def known(self, key: str) -> tuple[float | None, str]:
        """Return a business number from the answers, else the environment block.

        Args:
            key: ``team_size``, ``rps_avg`` or ``rps_peak``.

        Returns:
            ``(value or None, source)``.
        """
        value = getattr(self.answers, key)
        if value is not None:
            return float(value), "answers"
        return _metric_float(self.environment, key), "docs"


SignalRule = Callable[[Inputs], Iterable[Signal]]


def _team_signals(inp: Inputs) -> Iterable[Signal]:
    """Team size and growth (book stage-2 trigger: a team of 14 with merge conflicts).

    Args:
        inp: Rule inputs.

    Yields:
        Team signals.
    """
    team, source = inp.known("team_size")
    authors = inp.obs.authors
    if team is not None:
        size = int(team)
        lines = size * (size - 1) // 2
        if size >= 10:
            text = f"team of {size}: {lines} communication lines (book case: 14 people, 91 lines)"
            yield Signal("team-size", size, 2, 2.0, source, text, "Team structure", _ADDED)
        elif size <= 5:
            yield Signal("team-size", size, 1, 1.0, source, f"small team of {size}")
    if authors is not None:
        weight = 1.0 if team is None else 0.0
        if authors >= 8:
            text = f"{authors} active authors in 90 days in one codebase"
            yield Signal(
                "active-authors", authors, 2, weight, "repo", text, "Team structure", _ADDED
            )
        elif authors == 0 and team is None:
            # No commits in the window (dormant or legacy repo): absence of data, not a team.
            text = "no commits in 90 days (dormant or legacy repository): team size unknown"
            yield Signal("active-authors", 0, 1, 0.0, "repo", text, None, _ADDED)
        elif authors <= 5 and team is None:
            yield Signal("active-authors", authors, 1, 1.0, "repo", f"{authors} active authors")
    merges = inp.answers.merge_conflicts_per_week
    if merges is not None and merges >= 3:
        text = f"{merges:g} merge conflicts a week in the shared project"
        yield Signal("merge-conflicts", merges, 2, 1.5, "answers", text, "Code structure", _ADDED)
    previous = inp.answers.team_size_previous
    if team is not None and previous and team >= 2 * previous and team >= 6:
        text = f"team grew from {previous} to {int(team)}"
        yield Signal("team-growth", int(team), 2, 1.0, "answers", text, "Team structure", _ADDED)


def _complaint_kinds(complaints: Sequence[str]) -> frozenset[str]:
    """Classify free-text complaints (performance / maintainability / rules).

    Args:
        complaints: Complaint texts.

    Returns:
        The kinds mentioned.
    """
    keywords = {
        "performance": ("slow", "speed", "performance", "latency", "timeout", "cost"),
        "maintainability": ("merge", "conflict", "maintain", "coordinat", "onboard", "upgrade"),
        "rules": ("regression", "rule", "regulation", "conditional", "breaks", "bug"),
    }
    text = " ".join(complaints).lower()
    return frozenset(kind for kind, words in keywords.items() if any(w in text for w in words))


def _answer_signals(inp: Inputs) -> Iterable[Signal]:
    """Book triggers that only the business can report (answers).

    Args:
        inp: Rule inputs.

    Yields:
        Signals for stages 2-4.
    """
    a = inp.answers
    kinds = _complaint_kinds(a.complaints)
    joined = "; ".join(a.complaints)
    if "maintainability" in kinds:
        yield Signal(
            "complaints",
            joined,
            2,
            2.0,
            "answers",
            "team reports maintainability pain",
            "Code structure",
        )
    if "performance" in kinds:
        yield Signal(
            "complaints", joined, 3, 2.0, "answers", "users complain about speed", "Performance"
        )
    if "rules" in kinds:
        yield Signal(
            "complaints",
            joined,
            4,
            1.5,
            "answers",
            "changes to business rules cause regressions",
            "Functional requirements",
        )
    if a.lost_events_per_day is not None and a.lost_events_per_day >= 12:
        text = f"{a.lost_events_per_day:g} lost events a day (book: dozens a day → outbox/inbox)"
        yield Signal("lost-events", a.lost_events_per_day, 2, 1.5, "answers", text, "Communication")
    if a.infra_cost_pct_revenue is not None and a.infra_cost_pct_revenue > 15:
        text = f"infrastructure costs {a.infra_cost_pct_revenue:g}% of revenue (book: >15%)"
        yield Signal("infra-cost", a.infra_cost_pct_revenue, 3, 2.0, "answers", text, "Performance")
    if a.rps_trend == "rising":
        yield Signal("rps-trend", "rising", 3, 0.5, "answers", "traffic is rising", "Performance")
    yield from _hot_module_signals(a)
    if a.regulation_changes:
        where = ", ".join(a.regulation_changes)
        text = f"new external rules land in: {where}"
        yield Signal(
            "regulation",
            list(a.regulation_changes),
            4,
            2.0,
            "answers",
            text,
            "Functional requirements",
        )


def _hot_module_signals(a: Answers) -> Iterable[Signal]:
    """Traffic share and redeploys of the hottest module (book stage-3 triggers).

    Args:
        a: Answers.

    Yields:
        Stage-3 signals.
    """
    name = a.hottest_module or "the hottest module"
    share = a.hottest_module_traffic_share
    if share is not None and share >= 0.4:
        text = f"{name} carries {share:.0%} of traffic (book: 40%)"
        yield Signal("traffic-share", share, 3, 2.0, "answers", text, "Deployment strategy")
    if a.redeploys_per_day is not None and a.redeploys_per_day >= 3:
        text = f"{name} forces {a.redeploys_per_day:g} redeploys a day of the whole app"
        yield Signal(
            "redeploys", a.redeploys_per_day, 3, 1.0, "answers", text, "Deployment strategy", _ADDED
        )


def _load_signals(inp: Inputs) -> Iterable[Signal]:
    """Average load and deployment units (stage-1 reassurance).

    Args:
        inp: Rule inputs.

    Yields:
        Stage-1 signals.
    """
    rps, source = inp.known("rps_avg")
    if rps is not None and rps < 50:
        text = f"average load {rps:g} RPS (book stage-1 case: about 2.5 RPS)"
        yield Signal("rps", rps, 1, 1.0, source, text, None, _ADDED)
    deployables = inp.obs.deployables
    if deployables is not None and deployables <= 1:
        yield Signal("deployables", deployables, 1, 1.0, "repo", "single deployment unit")


def _structure_signals(inp: Inputs) -> Iterable[Signal]:
    """Code-structure proxies from the modules and history analyzers.

    Args:
        inp: Rule inputs.

    Yields:
        Stage-2 signals (plugin proxies).
    """
    obs = inp.obs
    if obs.cycles:
        text = f"{len(obs.cycles)} module dependency cycle(s): " + "; ".join(
            " → ".join(c) for c in obs.cycles[:3]
        )
        weight = min(1.0, 0.5 * len(obs.cycles))
        yield Signal("cycles", len(obs.cycles), 2, weight, "repo", text, "Code structure", _ADDED)
    boundaries = obs.count(*_BOUNDARY_RULES)
    if boundaries >= 3:
        text = f"{boundaries} imports bypass module public APIs or declared dependencies"
        yield Signal("boundaries", boundaries, 2, 0.5, "repo", text, "Code structure", _ADDED)
    for rule, sid, weight, text, category in (
        (
            "MOD-GOD-MODULE",
            "god-module",
            0.5,
            "one module dominates the code base",
            "Code structure",
        ),
        ("HIS-COCHANGE", "change-coupling", 0.5, "modules change together", "Code structure"),
        ("HIS-SILO", "knowledge-silo", 0.25, "areas known by one person", "Team structure"),
    ):
        count = obs.count(rule)
        if count:
            yield Signal(sid, count, 2, weight, "repo", f"{count} x {text}", category, _ADDED)


def _messaging_signals(inp: Inputs) -> Iterable[Signal]:
    """Async messaging compared with the book's per-stage designs.

    Book Step 7 stage 1 sends async events over an in-memory queue. Stage 2 adds outbox and
    inbox once lost events reach dozens a day, which only the business can report. So an
    in-process bus without them is the stage-1 design, not unreliable messaging. Once
    messages cross processes (an external broker), a missing outbox/inbox does count.

    Args:
        inp: Rule inputs.

    Yields:
        A stage-1 note, a stage-2 marker or a stage-2 communication problem.
    """
    obs = inp.obs
    unreliable = obs.count("MSG-DUAL-WRITE", "MSG-NO-IDEMPOTENCY")
    if obs.transport == "in-process":
        if obs.outbox and obs.inbox:
            text = "in-process bus protected by outbox and inbox (book stage-2 communication)"
            yield Signal("outbox-inbox", True, 2, 0.5, "repo", text, None, _ADDED)
        else:
            text = (
                "async events on an in-process bus (book stage-1 design: add outbox/inbox "
                "once lost events reach dozens a day)"
            )
            yield Signal("in-process-bus", unreliable, 1, 1.0, "repo", text)
    elif unreliable:
        text = f"{unreliable} message flow(s) without outbox/inbox or idempotency"
        yield Signal(
            "unreliable-messaging", unreliable, 2, 0.5, "repo", text, "Communication", _ADDED
        )


def _churn_signals(inp: Inputs) -> Iterable[Signal]:
    """One module dominating changes (proxy for the book's redeploy-everything trigger).

    Args:
        inp: Rule inputs.

    Yields:
        A stage-3 signal when one module has at least 40% of the churn.
    """
    churn = inp.obs.module_churn
    total = sum(churn.values())
    if len(churn) < 3 or total <= 0:
        return
    name, top = max(sorted(churn.items()), key=lambda item: item[1])
    share = top / total
    if share >= 0.4:
        text = f"{name} has {share:.0%} of module changes (proxy for whole-app redeploys)"
        yield Signal(
            "churn-share", round(share, 3), 3, 0.75, "repo", text, "Deployment strategy", _ADDED
        )


def _domain_signals(inp: Inputs) -> Iterable[Signal]:
    """Business-rule complexity proxies from the domain-model analyzer.

    Args:
        inp: Rule inputs.

    Yields:
        Stage-4 signals.
    """
    obs = inp.obs
    methods = max(obs.count("DOM-COMPLEX-METHOD"), obs.complex_methods or 0)
    if methods:
        weight = 1.0 if methods >= 3 else 0.5
        text = f"{methods} method(s) full of conditionals (ifology)"
        yield Signal("complex-methods", methods, 4, weight, "repo", text, "Code structure", _ADDED)
    anemic = obs.count("DOM-ANEMIC")
    if anemic:
        text = f"{anemic} domain class(es) mutated by several services in a complex module"
        yield Signal("anemic-complex", anemic, 4, 1.0, "repo", text, "Code structure", _ADDED)
    multi = obs.count("DOM-MULTI-AGGREGATE-TX")
    if multi:
        text = f"{multi} handler(s) change several aggregates in one transaction"
        yield Signal("multi-aggregate", multi, 4, 0.5, "repo", text, "Code structure", _ADDED)


# --------------------------------------------------------------------------- scores


@dataclass(frozen=True)
class Score:
    """Pitfall score (book: too complex from the start / too trivial for too long).

    Attributes:
        score: 0.0 (no sign) to 1.0.
        level: ``none``, ``low``, ``medium`` or ``high``.
        evidence: One line per contributing observation.
    """

    score: float
    level: str
    evidence: tuple[str, ...] = ()


def _score(parts: Iterable[tuple[float, str]]) -> Score:
    """Sum weighted evidence into a capped score.

    Args:
        parts: ``(weight, evidence)`` pairs.

    Returns:
        The score.
    """
    items = [(w, e) for w, e in parts if w > 0]
    value = round(min(1.0, sum(w for w, _ in items)), 2)
    level = "none" if not items else "low" if value < 0.34 else "medium" if value < 0.67 else "high"
    return Score(value, level, tuple(e for _, e in items))


def _people(inp: Inputs) -> float | None:
    """Return the team size: the known one, else recent authors when anyone committed.

    Zero recent authors means "no commits in the window" (a dormant or legacy
    repository), which says nothing about the team, so it is unknown rather than small.

    Args:
        inp: Rule inputs.

    Returns:
        People, or ``None`` when unknown.
    """
    team, _ = inp.known("team_size")
    if team is not None:
        return team
    return float(inp.obs.authors) if inp.obs.authors else None


def _optional_infra(infra: Sequence[str]) -> tuple[str, ...]:
    """Drop the primary datastore: one relational database is never over-engineering.

    Args:
        infra: Infrastructure components (sorted canonical names).

    Returns:
        The components that are optional at stage 1.
    """
    primary = next((name for name in infra if name in RELATIONAL_DATABASES), None)
    return tuple(name for name in infra if name != primary)


def _over_engineering(inp: Inputs) -> Score:
    """Score "too complex from the start" (book Step 7 pitfall, about half of projects).

    Args:
        inp: Rule inputs.

    Returns:
        The score.
    """
    obs = inp.obs
    people = _people(inp)
    rps, _ = inp.known("rps_avg")
    deployables = obs.deployables or 0
    quiet = (rps is not None and rps < 50) or (rps is None and people is not None and people <= 5)
    optional = _optional_infra(obs.infra)
    parts = [
        (
            0.35 * bool(obs.count("DEP-OVERENGINEERING")),
            "deployment analyzer flags over-engineering",
        ),
        (
            0.3 * (people is not None and deployables >= 2 and deployables > people),
            f"{deployables} deployables for {people or 0:g} people",
        ),
        (
            min(0.3, 0.1 * len(optional)) * quiet,
            f"infrastructure ({', '.join(optional)}) at low load or with a small team",
        ),
        (0.2 * bool(obs.count("DEP-DISTRIBUTED-MONOLITH")), "distributed monolith"),
        (0.1 * bool(obs.count("DEP-SYNC-CHAIN", "MOD-SELF-HTTP")), "synchronous call chains"),
    ]
    return _score(parts)


def _test_gap(obs: Observations) -> str | None:
    """Name the test-suite gap that counts toward "too trivial for too long".

    The shape label needs a minimum sample (smaller suites are ``insufficient-data``), but
    the tests analyzer still reports an inverted or missing suite as a finding.

    Args:
        obs: Observations.

    Returns:
        ``none`` or ``inverted``; ``None`` when the suite shows neither.
    """
    if obs.shape in {"none", "inverted"}:
        return obs.shape
    if obs.count("TST-INVERTED"):
        return "inverted"
    return "none" if obs.count("TST-NONE") else None


def _under_evolution(inp: Inputs) -> Score:
    """Score "too trivial for too long" (book Step 7 pitfall, about a third of projects).

    Args:
        inp: Rule inputs.

    Returns:
        The score.
    """
    obs = inp.obs
    people = _people(inp) or 0
    rpm = obs.releases_per_month
    no_modules = obs.analyzers >= {"modules"} and len(obs.module_names) <= 1
    # The history analyzer flags rare releases even when no tag exists to compute a rate.
    rare = (rpm is not None and rpm < 1) or bool(obs.count("HIS-CADENCE"))
    cadence = f"{rpm:g} releases a month" if rpm is not None else "rare or no release tags"
    tests = _test_gap(obs)
    parts = [
        (0.25 * (no_modules and people >= 8), f"no module boundaries for {people:g} people"),
        (0.2 * bool(obs.cycles), "module dependency cycles"),
        (0.15 * (obs.count(*_BOUNDARY_RULES) >= 3), "imports bypass module boundaries"),
        (0.15 * bool(obs.count("MOD-GOD-MODULE")), "a god module"),
        (0.1 * (obs.count("HIS-HOTSPOT") >= 3), "several churn hotspots"),
        (0.15 * rare, cadence),
        (0.15 * (tests is not None), f"test shape: {tests}"),
        (0.1 * bool(obs.count("REL-NO-CI")), "no CI pipeline"),
        (0.1 * bool(obs.category_counts.get("no-adr", 0)), "no decision log"),
        (0.1 * bool(obs.count("HIS-COCHANGE")), "change coupling between modules"),
        (
            0.1 * (max(obs.count("DOM-COMPLEX-METHOD"), obs.complex_methods or 0) >= 3),
            "methods full of conditionals",
        ),
    ]
    return _score(parts)


def _position_signals(inp: Inputs) -> Iterable[Signal]:
    """Where the architecture already stands on the book's map (plugin proxies).

    * Two or more deployables coupled by a shared database or synchronous calls have
      already taken the stage-3 step (extracting deployment units). That holds unless the
      over-engineering score says the split came too early ("too complex from the start":
      a small team or low load). Then the pitfall advice applies and the stage stays with
      the pressure.
    * A high "too trivial for too long" score puts the maintainability driver at its worst
      level, the same level the drivers snapshot shows. Under the tie-break that is
      maintainability from code organisation, so stage 2. The book's remedy for that
      pitfall is the move to stage 2.

    Args:
        inp: Rule inputs.

    Yields:
        A stage-3 and/or a stage-2 signal.
    """
    obs = inp.obs
    units = obs.deployables or 0
    coupled = obs.count("DEP-DISTRIBUTED-MONOLITH", "DEP-SYNC-CHAIN")
    if units >= 2 and coupled and _over_engineering(inp).level in {"none", "low"}:
        text = (
            f"{units} coupled deployment units already run apart (book stage-3 step: "
            "extraction); stage 1 assumes one unit"
        )
        yield Signal("distributed", units, 3, 1.0, "repo", text, "Deployment strategy", _ADDED)
    under = _under_evolution(inp)
    if under.level == "high":
        text = "too trivial for too long (book Step 7 pitfall): " + "; ".join(under.evidence)
        yield Signal(
            "too-trivial-for-too-long", under.score, 2, 1.0, "repo", text, "Code structure", _ADDED
        )


SIGNAL_RULES: tuple[SignalRule, ...] = (
    _team_signals,
    _answer_signals,
    _load_signals,
    _structure_signals,
    _messaging_signals,
    _churn_signals,
    _domain_signals,
    _position_signals,
)
"""Signal rules (Registry, Strategy); each is a pure function of :class:`Inputs`."""


# --------------------------------------------------------------------------- modules


def _key(name: str) -> str:
    """Normalise a module name for matching (``Patient_Treatment`` → ``patienttreatment``).

    Args:
        name: Module or context name.

    Returns:
        Lower-case alphanumerics.
    """
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _domain_complexity(blocks: Mapping[str, Sequence[Block]]) -> dict[str, str]:
    """Read context complexity from the first valid ``domain`` block.

    Args:
        blocks: Docs blocks by kind.

    Returns:
        Context name → ``crud``/``complicated``/``complex``.
    """
    for block in blocks.get("domain", ()):
        contexts = block.data.get("contexts") if block.data else None
        if isinstance(contexts, list):
            return {
                str(c["name"]): str(c["complexity"])
                for c in contexts
                if isinstance(c, dict) and isinstance(c.get("name"), str) and c.get("complexity")
            }
    return {}


@dataclass(frozen=True)
class _Module:
    """A module known from metrics, config or the domain block.

    Attributes:
        name: Display name.
        spec: Declared module (paths), when configured.
        complexity: Domain complexity, when known.
    """

    name: str
    spec: ModuleSpec | None
    complexity: str | None


def _modules(
    obs: Observations,
    cfg: Config,
    blocks: Mapping[str, Sequence[Block]],
    answered: Mapping[str, str] | None = None,
) -> list[_Module]:
    """Collect every module name with its spec and complexity.

    Complexity precedence: configuration, then the answers, then the ``domain`` block.

    Args:
        obs: Observations.
        cfg: Configuration.
        blocks: Docs blocks.
        answered: Module → complexity from the answers.

    Returns:
        Modules in name order (first spelling wins).
    """
    answered = answered or {}
    contexts = _domain_complexity(blocks)
    complexity = {_key(n): c for n, c in contexts.items()}
    complexity.update({_key(n): c for n, c in answered.items()})
    specs = {_key(m.name): m for m in cfg.modules}
    names: dict[str, str] = {}
    for name in (*obs.module_names, *(m.name for m in cfg.modules), *contexts, *answered):
        names.setdefault(_key(name), name)
    return [
        _Module(
            name,
            specs.get(key),
            (specs[key].complexity if key in specs and specs[key].complexity else None)
            or complexity.get(key),
        )
        for key, name in sorted(names.items(), key=lambda kv: kv[1])
        if key
    ]


def _in_module(finding: Finding, module: _Module) -> bool:
    """Tell whether a finding belongs to a module (config globs, else path segments).

    Args:
        finding: Finding.
        module: Module.

    Returns:
        ``True`` when the finding's path or key names the module.
    """
    key = _key(module.name)
    if _key(finding.key) == key:
        return True
    if finding.location is None:
        return False
    path = finding.location.path
    if module.spec is not None and match_any(path, module.spec.paths, anchored=True):
        return True
    return any(_key(part) == key for part in path.split("/")[:-1])


def _module_stage(module: _Module, inp: Inputs) -> tuple[int, tuple[str, ...]]:
    """Assess one module (modules may be in different stages).

    Args:
        module: Module.
        inp: Rule inputs.

    Returns:
        ``(stage, reasons)``.
    """
    key, obs, a = _key(module.name), inp.obs, inp.answers
    own = [f for f in obs.findings if _in_module(f, module)]
    domain = sum(1 for f in own if f.rule_id in _DOMAIN_RULES)
    reasons: list[tuple[int, str]] = []
    if any(_key(r) == key for r in a.regulation_changes):
        reasons.append((4, "new external rules land here (answers)"))
    if domain and (module.complexity == "complex" or domain >= 3):
        reasons.append((4, f"{domain} domain-complexity finding(s)"))
    if a.hottest_module and _key(a.hottest_module) == key:
        share = a.hottest_module_traffic_share
        busy = (share or 0) >= 0.4 or (a.redeploys_per_day or 0) >= 3
        if busy:
            reasons.append((3, f"hottest module: {share or 0:.0%} of traffic (answers)"))
    churn = obs.module_churn
    total = sum(churn.values())
    mine = next((v for n, v in churn.items() if _key(n) == key), 0)
    if len(churn) >= 3 and total and mine / total >= 0.4:
        reasons.append((3, f"{mine / total:.0%} of module changes (repo proxy)"))
    if any(key in {_key(n) for n in cycle} for cycle in obs.cycles):
        reasons.append((2, "part of a dependency cycle"))
    violations = sum(1 for f in own if f.rule_id in _BOUNDARY_RULES)
    if violations:
        reasons.append((2, f"{violations} boundary violation(s)"))
    if not reasons:
        note = "CRUD: Transaction Script is fine" if module.complexity == "crud" else "no signal"
        return 1, (note,)
    return max(s for s, _ in reasons), tuple(r for _, r in sorted(reasons, reverse=True))


# --------------------------------------------------------------------------- record


@dataclass(frozen=True)
class DriverLevel:
    """One bar of the book's Performance / Complexity / Maintainability snapshot.

    Attributes:
        level: ``low``, ``medium`` or ``high``.
        trend: ``up``, ``down``, ``flat`` or ``unknown`` versus the previous record.
    """

    level: str
    trend: str = "unknown"


@dataclass(frozen=True)
class ProblemRow:
    """One row of the book's problems table.

    Attributes:
        problem: What hurts.
        category: One of :data:`PROBLEM_CATEGORIES` in kebab form (``team-structure``), the
            spelling the evolutionary-architecture skill writes.
        evidence: Where the number comes from.
    """

    problem: str
    category: str
    evidence: str


@dataclass(frozen=True)
class DecisionRow:
    """One proposed Area → Decision row (the team decides; then record an ADR).

    Attributes:
        area: Area of the book's result table.
        decision: Proposed decision.
        status: Always ``proposed`` when generated.
    """

    area: str
    decision: str
    status: str = "proposed"


@dataclass(frozen=True)
class StageRecord:
    """The book's per-stage record (the ``stage`` block of ``evolution.md``).

    Attributes:
        stage: Stage 1..4.
        label: Stage name.
        date: ISO date of the assessment.
        confidence: Assessment confidence.
        what_changed: Changes since the previous record, with numbers.
        rps: Average/peak load and its source, when known.
        module_shares: Per-module change share (repo) and traffic share (answers).
        drivers: Performance / complexity / maintainability levels and trends.
        focus_driver: The driver to restore (``None`` at stage 1).
        problems: Problems table.
        decisions: Proposed decisions.
        snapshot: Numbers to compare against at the next stage.
        numbers: The skill template's ``numbers`` (``infra_cost_share`` as a fraction).
        per_module: Module → stage.
        tie_break: The (plugin-default) tie-break rule used.
    """

    stage: int
    label: str
    date: str
    confidence: str
    what_changed: tuple[str, ...]
    rps: Mapping[str, object] | None
    module_shares: Mapping[str, Mapping[str, float]]
    drivers: Mapping[str, DriverLevel]
    focus_driver: str | None
    problems: tuple[ProblemRow, ...]
    decisions: tuple[DecisionRow, ...]
    snapshot: Mapping[str, float | None]
    numbers: Mapping[str, float | None] = field(default_factory=dict)
    per_module: Mapping[str, int] = field(default_factory=dict)
    tie_break: str = TIE_BREAK


_SNAPSHOT_LABELS: Mapping[str, str] = {
    "team_size": "team size",
    "active_authors_90d": "active authors (90 days)",
    "deployables": "deployment units",
    "modules": "modules",
    "rps_avg": "average RPS",
    "rps_peak": "peak RPS",
    "infra_cost_pct_revenue": "infrastructure cost (% of revenue)",
    "hottest_module_traffic_share": "hottest-module traffic share",
    "releases_per_month": "releases per month",
}


def _snapshot(inp: Inputs) -> dict[str, float | None]:
    """Collect the numbers to compare against at the next stage.

    Args:
        inp: Rule inputs.

    Returns:
        Key → value (``None`` when unknown).
    """
    obs, a = inp.obs, inp.answers
    team, _ = inp.known("team_size")
    avg, _ = inp.known("rps_avg")
    peak, _ = inp.known("rps_peak")
    return {
        "team_size": None if team is None else int(team),
        "active_authors_90d": obs.authors,
        "deployables": obs.deployables,
        "modules": len(obs.module_names) if obs.module_names else None,
        "rps_avg": avg,
        "rps_peak": peak,
        "infra_cost_pct_revenue": a.infra_cost_pct_revenue,
        "hottest_module_traffic_share": a.hottest_module_traffic_share,
        "releases_per_month": obs.releases_per_month,
    }


def _previous_numbers(previous: Mapping[str, object] | None) -> dict[str, object]:
    """Read the numbers of the previous record (``snapshot``, or the skill's ``numbers``).

    The skill template stores ``infra_cost_share`` as a fraction; it is converted to the
    percentage used here.

    Args:
        previous: Previous stage record.

    Returns:
        Snapshot key → raw value (empty when absent).
    """
    found: dict[str, object] = {}
    for key in ("numbers", "snapshot"):
        block = previous.get(key) if previous else None
        if isinstance(block, Mapping):
            found.update({str(k): v for k, v in block.items()})
    share = _metric_float(found, "infra_cost_share")
    if share is not None and "infra_cost_pct_revenue" not in found:
        found["infra_cost_pct_revenue"] = share * 100 if share <= 1 else share
    return found


def _numbers(snapshot: Mapping[str, float | None]) -> dict[str, float | None]:
    """Express the snapshot in the skill template's ``numbers`` shape.

    Args:
        snapshot: Current numbers.

    Returns:
        ``rps_avg``, ``rps_peak``, ``team_size`` and ``infra_cost_share`` (0-1).
    """
    pct = snapshot.get("infra_cost_pct_revenue")
    return {
        "rps_avg": snapshot.get("rps_avg"),
        "rps_peak": snapshot.get("rps_peak"),
        "team_size": snapshot.get("team_size"),
        "infra_cost_share": None if pct is None else round(pct / 100, 4),
    }


def _what_changed(
    snapshot: Mapping[str, float | None], previous: Mapping[str, object] | None, a: Answers
) -> tuple[str, ...]:
    """Describe what changed since the previous record (book: "what changed", with numbers).

    Args:
        snapshot: Current numbers.
        previous: Previous stage record, if any.
        a: Answers.

    Returns:
        Change lines; a baseline line when there is nothing to compare with.
    """
    lines: list[str] = []
    if a.team_size_previous is not None and a.team_size is not None:
        lines.append(f"team size: {a.team_size_previous} → {a.team_size} (answers)")
    old = _previous_numbers(previous)
    if old:
        for key, label in _SNAPSHOT_LABELS.items():
            before, now = _metric_float(old, key), snapshot.get(key)
            if before is not None and now is not None and before != now:
                lines.append(f"{label}: {before:g} → {now:g}")
    if lines:
        return tuple(lines)
    known = [
        f"{label} {snapshot[k]:g}"
        for k, label in _SNAPSHOT_LABELS.items()
        if snapshot.get(k) is not None
    ]
    return (f"baseline: {', '.join(known)}",) if known else ()


def _level(bad: float, worse_is_high: bool) -> str:
    """Turn pressure into a driver level.

    Args:
        bad: Pressure on the driver.
        worse_is_high: ``True`` for complexity (more pressure = higher complexity).

    Returns:
        ``low``, ``medium`` or ``high``.
    """
    index = 0 if bad >= MIN_PRESSURE else 1 if bad > 0 else 2
    return _LEVELS[2 - index] if worse_is_high else _LEVELS[index]


def _driver_pressure(signals: Sequence[Signal]) -> dict[str, float]:
    """Sum signal weights per driver; deployment shape counts as coupling, not performance.

    Args:
        signals: All signals.

    Returns:
        ``maintainability``, ``performance``, ``complexity`` and ``coupling`` pressure.
    """
    totals = dict.fromkeys(("maintainability", "performance", "complexity", "coupling"), 0.0)
    for s in signals:
        if s.signal in COUPLING_SIGNALS:
            totals["coupling"] += s.weight
        elif s.points_to_stage in (2, 3, 4):
            totals[str(FOCUS[s.points_to_stage])] += s.weight
    return totals


def _focus(stage: int, drivers: Mapping[str, float]) -> str | None:
    """Name the driver the stage restores.

    At stage 3, coupled deployment units with more pressure than any performance evidence
    make coupling the focus: the units need decoupling decisions, not latency tuning.

    Args:
        stage: Assessed stage.
        drivers: Pressure per driver.

    Returns:
        The focus driver (``None`` at stage 1).
    """
    if stage == 3 and drivers["coupling"] > drivers["performance"]:
        return "coupling"
    return FOCUS[stage]


def _drivers(
    pressure: Mapping[str, float],
    over: Score,
    under: Score,
    previous: Mapping[str, object] | None,
) -> dict[str, DriverLevel]:
    """Build the P/C/M snapshot with trends against the previous record.

    Args:
        pressure: Pressure per driver (coupling does not lower the performance level).
        over: Over-engineering score.
        under: Under-evolution score.
        previous: Previous stage record.

    Returns:
        Driver name → level and trend.
    """
    levels = {
        "performance": _level(pressure["performance"], worse_is_high=False),
        "complexity": _level(max(pressure["complexity"], over.score * 1.5), worse_is_high=True),
        "maintainability": _level(
            max(pressure["maintainability"], under.score * 1.5), worse_is_high=False
        ),
    }
    raw = previous.get("drivers") if previous else None
    old = {area_key(str(k)): v for k, v in raw.items()} if isinstance(raw, Mapping) else {}
    result: dict[str, DriverLevel] = {}
    for name, level in levels.items():
        before = old.get(name)
        before_level = before.get("level") if isinstance(before, Mapping) else None
        if before_level in _LEVELS:
            delta = _LEVELS.index(level) - _LEVELS.index(str(before_level))
            trend = "up" if delta > 0 else "down" if delta < 0 else "flat"
        else:
            trend = "unknown"
        result[name] = DriverLevel(level, trend)
    return result


def _problems(signals: Sequence[Signal], over: Score) -> tuple[ProblemRow, ...]:
    """Fill the book's problems table from the signals and the over-engineering score.

    Args:
        signals: All signals.
        over: Over-engineering score.

    Returns:
        Rows ordered by category, then weight (each signal is one distinct problem).
    """
    rows = [
        (
            PROBLEM_CATEGORIES.index(s.category),
            -s.weight,
            ProblemRow(s.evidence, area_key(s.category), s.source),
        )
        for s in signals
        if s.category and s.weight > 0
    ]
    if over.level in {"medium", "high"}:
        rows += [(1, -0.1, ProblemRow(e, "deployment-strategy", "repo")) for e in over.evidence]
    return tuple(row for _, _, row in sorted(rows, key=lambda r: (r[0], r[1], r[2].problem)))


# --------------------------------------------------------------------------- next actions


def _hot(a: Answers, obs: Observations) -> str:
    """Name the hottest module (answers first, else the churn leader).

    Args:
        a: Answers.
        obs: Observations.

    Returns:
        A module name or a generic phrase.
    """
    if a.hottest_module:
        return a.hottest_module
    if obs.module_churn:
        return max(sorted(obs.module_churn.items()), key=lambda item: item[1])[0]
    return "the hottest module"


def _complex_module(a: Answers, per_module: Mapping[str, int]) -> str:
    """Name the module whose rules exploded (answers first, else a stage-4 module).

    Args:
        a: Answers.
        per_module: Module stages.

    Returns:
        A module name or a generic phrase.
    """
    named = [r for r in a.regulation_changes if r != "*"]
    if named:
        return named[0]
    return next((m for m, s in per_module.items() if s == 4), "the module whose rules grew")


def _plan(
    stage: int, inp: Inputs, signals: Sequence[Signal], per_module: Mapping[str, int]
) -> tuple[list[str], list[DecisionRow]]:
    """Book-grounded next actions and proposed decisions for a stage (smallest first).

    Args:
        stage: Assessed stage.
        inp: Rule inputs.
        signals: All signals.
        per_module: Module stages.

    Returns:
        ``(actions, decisions)``.
    """
    categories = {s.category for s in signals if s.category and s.weight > 0}
    a = inp.answers
    if stage == 3:
        return _growth_plan(inp, signals)
    if stage == 4:
        target = _complex_module(a, per_module)
        return [
            f"Run a Design Level Event Storming session on {target} (actors, commands, rules, "
            "events) to find its aggregates.",
            "Implement the Domain Model there: value objects, entities, aggregate roots with "
            "guarded methods and past-tense domain events.",
            "Keep one aggregate per use case; move steps that change no state to the frontend.",
        ], [DecisionRow("Code structure", f"Redesign {target} with the Domain Model")]
    if stage == 2:
        return _maintainability_plan(categories, inp)
    return [
        "Stay minimal: build for today's measured load and add no component without a "
        "present, evidenced problem.",
        "Keep modules as folders with a schema per module; guard boundaries with "
        "architecture tests.",
        "Record each decision in the decision log (`pa adr init` once, then `pa adr new`).",
        "Watch behavioural entities for God-class growth.",
    ], [DecisionRow("Deployment strategy", "Keep a single deployment unit (modular monolith)")]


_DECOUPLE = (
    "The units already run apart: make each one independent (a versioned building-blocks "
    "package with plumbing only, an external broker with outbox/inbox, no direct HTTP "
    "between units), or fold back the units the migration P&L (`pa economics payback`) "
    "does not justify."
)
_PERFORMANCE_ACTIONS = (
    "Measure latency percentiles per component (API, database, broker) to find the real "
    "bottleneck before changing anything.",
    "Size the API (threads = RPS x latency; `pa capacity instances`) and use async for "
    "I/O-bound work.",
    "Walk the database ladder: indexes, query review, read replicas, partitioning, sharding; "
    "add a cache last.",
)


def _coupling_plan() -> tuple[list[str], list[DecisionRow]]:
    """Stage-3 advice when only the deployment shape (coupled units) points there.

    Book Step 7 extracts or folds back units on measured numbers (migration P&L, traffic,
    change rate), so the first step is to measure, not to tune latency.

    Returns:
        ``(actions, decisions)``.
    """
    return [
        "Measure before deciding: per-unit load (RPS), latency percentiles, change rate and "
        "running cost; extraction and de-coupling decisions need numbers, and there is no "
        "performance evidence yet.",
        "Score each unit against the six factors (`pa decide deployment`): keep a unit apart "
        "only with at least two factors present.",
        _DECOUPLE,
    ], [
        DecisionRow(
            "Deployment strategy",
            "Measure first, then decouple the deployed units (own data, broker, versioned "
            "package) or fold back those the numbers do not justify",
        )
    ]


def _growth_plan(inp: Inputs, signals: Sequence[Signal]) -> tuple[list[str], list[DecisionRow]]:
    """Stage-3 actions, following the focus driver (book Step 7).

    Performance work (latency, sizing, the database ladder) is proposed only when
    performance pressure leads; coupled units alone get the measure-then-decouple plan.

    Args:
        inp: Rule inputs.
        signals: All signals.

    Returns:
        ``(actions, decisions)``.
    """
    pressure = _driver_pressure(signals)
    if _focus(3, pressure) == "coupling":
        return _coupling_plan()
    hot = _hot(inp.answers, inp.obs)
    if pressure["coupling"] > 0:
        extract = _DECOUPLE
        deploy = (
            "Decouple the deployed units (own data, broker, versioned package) or fold "
            "back those the P&L does not justify"
        )
    else:
        extract = (
            f"Run the migration P&L (`pa economics payback`) before extracting {hot}; "
            "extract it only if the savings repay the migration (versioned "
            "building-blocks package, external broker with outbox/inbox, no direct HTTP "
            "between units)."
        )
        deploy = f"Extract {hot} into its own deployment unit only if the migration P&L pays back"
    return [*_PERFORMANCE_ACTIONS, extract], [
        DecisionRow(
            "Performance",
            "Measure the bottleneck, size the API, walk the DB ladder; cache last",
        ),
        DecisionRow("Deployment strategy", deploy),
    ]


def _maintainability_plan(categories: set[str], inp: Inputs) -> tuple[list[str], list[DecisionRow]]:
    """Stage-2 actions chosen by the categories that hurt (book Step 7, stage 2).

    Args:
        categories: Problem categories with pressure.
        inp: Rule inputs.

    Returns:
        ``(actions, decisions)``.
    """
    actions: list[str] = []
    decisions: list[DecisionRow] = []
    if "Code structure" in categories or not categories & {"Team structure", "Communication"}:
        worst = _hot(inp.answers, inp.obs)
        actions += [
            f"Extract the most problematic module ({worst}) into its own project first; move "
            "Building Blocks into a separate project to avoid a cycle.",
            "Choose patterns per module: Transaction Script for CRUD modules, CQRS on one "
            "database for logic-heavy ones.",
        ]
        decisions.append(
            DecisionRow(
                "Code structure",
                "Split production code into projects, worst module first; patterns per module",
            )
        )
    if "Team structure" in categories:
        team, _ = inp.known("team_size")
        people = int(team if team is not None else inp.obs.authors or 0)
        lines = people * (people - 1) // 2
        actions.append(
            f"Split the team by bounded context ({people} people = {lines} communication "
            "lines), balanced with the competency matrix."
        )
        decisions.append(DecisionRow("Team structure", "Teams own bounded contexts"))
    if "Communication" in categories:
        actions.append(
            "Add outbox and inbox to asynchronous messaging now that lost events "
            "are too frequent to fix by hand."
        )
        decisions.append(DecisionRow("Communication", "Outbox + inbox for async messages"))
    return actions, decisions


# --------------------------------------------------------------------------- assessment


@dataclass(frozen=True)
class StageAssessment:
    """Result of :func:`assess`.

    Attributes:
        stage: Stage 1..4.
        label: Stage name.
        confidence: ``low``, ``medium`` or ``high`` (``medium`` at most without answers).
        signals: Every observation with the stage it points to.
        over_engineering: "Too complex from the start" score.
        under_evolution: "Too trivial for too long" score.
        next_actions: Smallest next steps first (book-grounded).
        per_module: Module → stage.
        module_reasons: Module → why.
        focus_driver: Driver to restore (``None`` at stage 1; ``coupling`` when coupled
            deployment units, not performance, put the system at stage 3).
        pressure: Driver → summed signal weight (``maintainability``, ``performance``,
            ``complexity`` and ``coupling``, the deployment-shape pressure).
        tie_break: The plugin-default tie-break rule.
        answers_used: Whether answers were given.
        missing_answers: Answer keys still unknown.
        record: The book's stage record (the ``stage`` block).
        warnings: Ignored answer keys and similar notes.
    """

    stage: int
    label: str
    confidence: str
    signals: tuple[Signal, ...]
    over_engineering: Score
    under_evolution: Score
    next_actions: tuple[str, ...]
    per_module: Mapping[str, int]
    module_reasons: Mapping[str, tuple[str, ...]]
    focus_driver: str | None
    pressure: Mapping[str, float]
    tie_break: str
    answers_used: bool
    missing_answers: tuple[str, ...]
    record: StageRecord
    warnings: tuple[str, ...] = ()


def _pick_stage(pressure: Mapping[int, float]) -> int:
    """Apply the tie-break: the most pressured driver wins; ties pick the lower stage.

    Args:
        pressure: Stage → pressure for stages 2..4.

    Returns:
        The stage (1 when no driver reaches :data:`MIN_PRESSURE`).
    """
    top = max(pressure.values())
    if top < MIN_PRESSURE:
        return 1
    return min(stage for stage, value in pressure.items() if value == top)


def _confidence(
    stage: int, pressure: Mapping[int, float], signals: Sequence[Signal], inp: Inputs
) -> str:
    """Rate confidence; capped at ``medium`` without answers (R3 §2).

    Args:
        stage: Assessed stage.
        pressure: Pressure per stage.
        signals: All signals.
        inp: Rule inputs.

    Returns:
        ``low``, ``medium`` or ``high``.
    """
    core = {"modules", "deployment", "history"}
    if not inp.answers.given:
        return "medium" if len(inp.obs.analyzers & core) >= 2 else "low"
    ranked = sorted(pressure.values(), reverse=True)
    if stage == 1:
        return "high" if ranked[0] == 0 else "medium"
    strong = any(
        s.source == "answers" and s.points_to_stage == stage and s.weight >= 2 for s in signals
    )
    return "high" if strong and ranked[0] - ranked[1] >= 1 else "medium"


def _missing_answers(inp: Inputs) -> tuple[str, ...]:
    """List the answer keys that would sharpen the assessment.

    Args:
        inp: Rule inputs.

    Returns:
        Keys neither answered nor present in the environment block.
    """
    core = (
        "team_size",
        "rps_trend",
        "infra_cost_pct_revenue",
        "hottest_module_traffic_share",
        "complaints",
        "regulation_changes",
    )
    missing = []
    for key in core:
        answered = getattr(inp.answers, key) not in (None, ())
        documented = key == "team_size" and inp.known(key)[0] is not None
        if not (answered or documented):
            missing.append(key)
    return tuple(missing)


def _first_valid(blocks: Mapping[str, Sequence[Block]], kind: str) -> Mapping[str, object]:
    """Return the first decodable block of a kind.

    Args:
        blocks: Docs blocks.
        kind: Block kind.

    Returns:
        Its data, or an empty mapping.
    """
    return next((b.data for b in blocks.get(kind, ()) if b.data is not None), {})


def _read_blocks(report: Report, cfg: Config) -> Mapping[str, Sequence[Block]]:
    """Read the docs blocks of the reviewed repository (the I/O edge of :func:`assess`).

    Args:
        report: Report (its ``root`` locates the repository).
        cfg: Configuration (``docs_dir``).

    Returns:
        Blocks by kind; empty when the docs cannot be read.
    """
    try:
        return find_blocks(Path(report.root), cfg.docs_dir)
    except (OSError, ValueError):
        return {}


def assess(
    report: Report,
    cfg: Config,
    answers: Answers | Mapping[str, object] | None = None,
    *,
    blocks: Mapping[str, Sequence[Block]] | None = None,
) -> StageAssessment:
    """Assess the evolution stage of a reviewed repository (Pipeline).

    Args:
        report: Review report (analyzer metrics and findings).
        cfg: Configuration (declared modules and their complexity, ``docs_dir``).
        answers: Business numbers (:class:`Answers` or decoded ``--answers`` JSON).
        blocks: Docs blocks; read from ``<report.root>/<docs_dir>`` when ``None``.

    Returns:
        The assessment; total for any report.

    Raises:
        ConfigError: When ``answers`` is a mapping with invalid values.
    """
    parsed = answers if isinstance(answers, Answers) else parse_answers(answers or {})
    docs = _read_blocks(report, cfg) if blocks is None else blocks
    inp = Inputs(observe(report), parsed, _first_valid(docs, "environment"))
    signals = tuple(s for rule in SIGNAL_RULES for s in rule(inp))
    pressure = {
        stage: sum(s.weight for s in signals if s.points_to_stage == stage) for stage in (2, 3, 4)
    }
    stage = _pick_stage(pressure)
    by_driver = _driver_pressure(signals)
    focus = _focus(stage, by_driver)
    over, under = _over_engineering(inp), _under_evolution(inp)
    modules = _modules(inp.obs, cfg, docs, parsed.module_complexity)
    graded = {m.name: _module_stage(m, inp) for m in modules}
    per_module = {name: grade[0] for name, grade in graded.items()}
    actions, decisions = _plan(stage, inp, signals, per_module)
    if over.level in {"medium", "high"}:
        actions.insert(
            0,
            "Pause new components: tie each deployable and infrastructure "
            "component to a driver and an ADR; fold the rest back into a modular "
            "monolith (book pitfall: too complex from the start).",
        )
        decisions.append(
            DecisionRow("Deployment strategy", "Remove or defer components without a driver")
        )
    if under.level in {"medium", "high"} and stage == 1:
        actions.insert(
            0,
            "React at the first rise in problems: schedule MVP-debt repayment "
            "and prepare the move to stage 2 (no big-bang rewrite).",
        )
    elif under.level == "high" and stage == 2:
        actions.insert(
            0,
            "Repay the MVP debt step by step, no big-bang rewrite (book pitfall: too "
            "trivial for too long): CI and tests first, then break the cycles and draw "
            "module boundaries before splitting projects.",
        )
    missing = _missing_answers(inp)
    if not parsed.given:
        actions.append(
            "Repository metrics are only proxies: answer "
            + ", ".join(missing)
            + " in a JSON file and re-run `pa stage --answers FILE.json`."
        )
    confidence = _confidence(stage, pressure, signals, inp)
    previous = latest_stage_record(docs)
    snapshot = _snapshot(inp)
    avg, source = inp.known("rps_avg")
    peak, _ = inp.known("rps_peak")
    record = StageRecord(
        stage=stage,
        label=LABELS[stage],
        date=report.generated_at[:10],
        confidence=confidence,
        what_changed=_what_changed(snapshot, previous, parsed),
        rps={"avg": avg, "peak": peak, "source": source} if avg is not None else None,
        module_shares=_module_shares(inp),
        drivers=_drivers(by_driver, over, under, previous),
        focus_driver=focus,
        problems=_problems(signals, over),
        decisions=tuple(decisions),
        snapshot=snapshot,
        numbers=_numbers(snapshot),
        per_module=per_module,
    )
    return StageAssessment(
        stage=stage,
        label=LABELS[stage],
        confidence=confidence,
        signals=signals,
        over_engineering=over,
        under_evolution=under,
        next_actions=tuple(actions[:5]),
        per_module=per_module,
        module_reasons={name: grade[1] for name, grade in graded.items()},
        focus_driver=focus,
        pressure={name: round(v, 2) for name, v in by_driver.items()},
        tie_break=TIE_BREAK,
        answers_used=parsed.given,
        missing_answers=missing,
        record=record,
        warnings=parsed.warnings,
    )


def _module_shares(inp: Inputs) -> dict[str, dict[str, float]]:
    """Per-module change share (repo) and traffic share (answers).

    Args:
        inp: Rule inputs.

    Returns:
        Module → shares.
    """
    churn = inp.obs.module_churn
    total = sum(churn.values())
    shares = {name: {"churn_share": round(v / total, 3)} for name, v in churn.items() if total}
    a = inp.answers
    if a.hottest_module and a.hottest_module_traffic_share is not None:
        shares.setdefault(a.hottest_module, {})["traffic_share"] = a.hottest_module_traffic_share
    return dict(sorted(shares.items()))


# --------------------------------------------------------------------------- rendering


def _signal_line(s: Signal) -> str:
    """Render one signal.

    Args:
        s: Signal.

    Returns:
        A line.
    """
    added = f" {PLUGIN_DEFAULT}" if s.added else ""
    head = f"→ {s.points_to_stage} [{s.source}, weight {s.weight:g}]"
    return f"{head} {sanitize_line(s.evidence)}{added}"


def _score_line(name: str, score: Score) -> str:
    """Render a pitfall score.

    Args:
        name: Score name.
        score: Score.

    Returns:
        A line.
    """
    evidence = "; ".join(sanitize_line(e) for e in score.evidence) or "no evidence"
    return f"{name}: {score.level} ({score.score:.2f}) — {evidence}"


def _body_lines(a: StageAssessment) -> list[str]:
    """Lines shared by the text and Markdown views.

    Args:
        a: Assessment.

    Returns:
        Lines.
    """
    pressure = ", ".join(f"{k} {v:g}" for k, v in a.pressure.items())
    lines = [
        f"Focus driver: {a.focus_driver or 'none (stay simple)'}; pressure: {pressure}.",
        f"Tie-break: {a.tie_break}",
        _score_line("Over-engineering", a.over_engineering),
        _score_line("Under-evolution", a.under_evolution),
    ]
    if a.missing_answers:
        lines.append("Unanswered: " + ", ".join(a.missing_answers))
    lines += [f"Warning: {w}" for w in a.warnings]
    return lines


def assessment_text(a: StageAssessment) -> str:
    """Render an assessment as plain text.

    Args:
        a: Assessment.

    Returns:
        Text ending in a newline.
    """
    lines = [f"Evolution stage {a.stage} — {a.label} (confidence: {a.confidence})"]
    lines += _body_lines(a)
    lines += ["Signals:", *(f"  {_signal_line(s)}" for s in a.signals)] if a.signals else []
    lines += ["Next actions:", *(f"  {i}. {t}" for i, t in enumerate(a.next_actions, 1))]
    lines += ["Modules:"] if a.per_module else []
    lines += [
        f"  {sanitize_line(name)}: stage {s} ({'; '.join(a.module_reasons[name])})"
        for name, s in a.per_module.items()
    ]
    return "\n".join(lines) + "\n"


def assessment_markdown(a: StageAssessment) -> str:
    """Render an assessment as Markdown, ending with the ``stage`` block for evolution.md.

    Args:
        a: Assessment.

    Returns:
        Markdown ending in a newline.
    """
    rec = a.record
    lines = [
        f"# Evolution stage {a.stage} — {a.label}",
        "",
        f"Confidence: {a.confidence}.",
        "",
        *(f"- {line}" for line in _body_lines(a)),
        "",
        "## Signals",
        "",
        *([f"- {_signal_line(s)}" for s in a.signals] or ["_No signals._"]),
        "",
        "## Problems",
        "",
        "| Problem | Category | Source |",
        "|---|---|---|",
        *(
            f"| {sanitize_line(p.problem)} | {_TITLES.get(p.category, p.category)} | {p.evidence} |"
            for p in rec.problems
        ),
        "",
        "## Next actions",
        "",
        *(f"{i}. {t}" for i, t in enumerate(a.next_actions, 1)),
        "",
        "## Stage record",
        "",
        render_block("stage", _plain_record(rec)).rstrip("\n"),
        "",
        METHOD_CREDIT,
    ]
    return "\n".join(lines) + "\n"


def _plain_record(record: StageRecord) -> dict[str, object]:
    """Convert a record to plain JSON data.

    Args:
        record: Stage record.

    Returns:
        JSON-compatible mapping.
    """
    plain = to_plain(record)
    return plain if isinstance(plain, dict) else {}


def _load_answers(path: str | None) -> Answers:
    """Read ``--answers FILE.json``.

    Args:
        path: File path, or ``None``.

    Returns:
        Parsed answers (empty without a file).

    Raises:
        ConfigError: When the file cannot be read or is invalid.
    """
    if path is None:
        return Answers()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"--answers: cannot read JSON ({exc})", path) from exc
    try:
        return parse_answers(data)
    except ConfigError as exc:
        raise ConfigError(exc.reason, path) from exc


def _run(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa stage``: review the repository, then assess its evolution stage.

    Args:
        args: Parsed arguments (``path``, ``answers``).
        out: Output stream.

    Returns:
        Exit status 0.

    Raises:
        ConfigError: For a missing directory, invalid config or invalid answers (exit 2).
    """
    root = Path(args.path)
    if not root.is_dir():
        raise ConfigError(f"--path {args.path!r} is not a directory")
    cfg = load_config(root, os.environ)
    answers = _load_answers(args.answers)
    ctx = review.make_context(root, os.environ, args)
    options = review.ReviewOptions(write_cache=False, with_stage=False, with_journey=False)
    report = review.run_review(root, cfg, ctx, None, options=options)
    result = assess(report, cfg, answers)
    fmt = output_format(args, "text")
    text = assessment_markdown(result) if fmt == "md" else assessment_text(result)
    emit(out, command="stage", fmt=fmt, result=to_plain(result), text=text)
    return EXIT_OK


def register_cli(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``pa stage``.

    Args:
        sub: Root sub-parser action.
    """
    parser = sub.add_parser(
        "stage",
        parents=[common_parent()],
        help="evolution stage (simplicity/maintainability/growth/complexity) and next step",
        description="Run the analyzers, then assess the evolution stage (book Step 7) with "
        "signals, over/under-engineering scores, per-module stages, the stage record and "
        "the smallest next actions. Confidence is capped at medium without --answers. "
        "Answers JSON keys (all optional): "
        + ", ".join((*ANSWER_KEYS, *ALIAS_KEYS, *INFO_KEYS))
        + ".",
    )
    parser.add_argument("--path", default=".", help="repository root (default: .)")
    parser.add_argument(
        "--answers",
        metavar="FILE.json",
        help="business numbers: team size, RPS trend, infra cost %% of revenue, traffic share "
        "of the hottest module, complaints, regulation changes",
    )
    parser.set_defaults(func=_run)

"""Step 5 release strategy: eliminate what the facts rule out, rank the rest simplest first.

Only two eliminations are the book's own (Step 5 "Our case"): a single instance rules out
rolling, and low skill or no infrastructure rules out canary and continuous deployment.
The others make the book's prerequisites and warnings computable and are tagged
``plugin-default``: compliance or risk appetite keep continuous delivery, a strict SLA
(>= 99.9%), many time zones, no off-hours window or a blown downtime budget rule out
basic, and canary needs a clear business gain and observability. Blue-green and
continuous delivery are never eliminated, so there is always a recommendation.

Rules are data (:data:`RULES`) with one check function each (Registry + Strategy);
:func:`evaluate` is the Facade. The downtime budget comes from
:mod:`pragmatic_arch.decide.sla_budget`, the only place that talks to ``calc.sla``.

Examples:
    >>> evaluate({"instances": 1, "sla": 99.5, "off_hours_window": True}).recommended
    'basic'
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import cast

from pragmatic_arch.decide.common import Reason, Source, format_duration, majority
from pragmatic_arch.decide.schemas import (
    AUTOMATIONS,
    RELEASE_ANSWERS_SCHEMA,
    STRATEGIES,
    AnswersError,
    require_valid,
)
from pragmatic_arch.decide.sla_budget import yearly_downtime

__all__ = [
    "RULES",
    "DowntimeBudget",
    "Elimination",
    "Option",
    "ReleaseAdvice",
    "ReleaseAnswers",
    "RuleInfo",
    "evaluate",
    "evolution_path",
    "first_allowed",
    "parse_answers",
    "rank_options",
]

STRICT_SLA = 99.9
MANY_TIME_ZONES = 3
FEW_THOUSAND_USERS = 5_000
BUDGET_CAUTION_PCT = 50.0
_DAYS_IN_MONTHS = 12

DowntimeProvider = Callable[[float], tuple[float, str]]
"""``availability % -> (yearly seconds, source)``; :func:`sla_budget.yearly_downtime`."""

_COMPLEXITY: Mapping[str, int] = MappingProxyType(
    {name: i for i, name in enumerate(STRATEGIES, 1)}
    | {name: i for i, name in enumerate(AUTOMATIONS, 1)}
)
_SUMMARIES: Mapping[str, str] = MappingProxyType(
    {
        "basic": "Stop, update and restart one version; downtime on every release.",
        "blue-green": "Deploy to the idle environment, verify, then switch all traffic.",
        "rolling": "Replace instances behind the load balancer one at a time.",
        "canary": "Route a small slice (5-15%) to the new version and grow it.",
        "continuous-delivery": "Always deployable; a person or schedule promotes to production.",
        "continuous-deployment": "Every commit that passes the checks goes to production.",
    }
)


@dataclass(frozen=True)
class ReleaseAnswers:
    """Validated Step 5 facts; ``None`` means unanswered.

    Attributes:
        instances: Production instances.
        sla: Availability target in percent.
        users: Number of users.
        time_zones: Time zones the users work in.
        off_hours_window: Whether a real off-hours window exists.
        existing_infra: Whether infrastructure exists (``False`` = none yet).
        team_size: People in the team.
        skills: People rated OK or expert per strategy or automation level.
        compliance: Whether each version needs manual checks or an audit.
        risk_averse: Whether the business prefers scheduled go-lives.
        db_changes: Whether releases often change the database schema.
        canary_business_gain: Whether incremental exposure brings clear business value.
        observability: Whether versions can be compared on errors, latency and usage.
        deploys_per_month: Planned production deploys per month.
        downtime_per_deploy_min: Downtime of one basic deploy, in minutes.
    """

    instances: int | None = None
    sla: float | None = None
    users: int | None = None
    time_zones: int | None = None
    off_hours_window: bool | None = None
    existing_infra: bool | None = None
    team_size: int | None = None
    skills: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    compliance: bool | None = None
    risk_averse: bool | None = None
    db_changes: bool | None = None
    canary_business_gain: bool | None = None
    observability: bool | None = None
    deploys_per_month: float | None = None
    downtime_per_deploy_min: float | None = None


@dataclass(frozen=True)
class DowntimeBudget:
    """Yearly downtime allowed by the SLA versus downtime planned for basic deploys.

    Attributes:
        sla: Availability target in percent.
        year_seconds: Allowed downtime per year.
        year_text: The same, human readable.
        month_seconds: Allowed downtime per average month (year / 12).
        source: ``calc.sla`` or ``fallback`` (book formula, 365-day year).
        convention: Year length convention.
        deploy_seconds: Planned basic-deploy downtime per year, when known.
        used_pct: Share of the budget the deploys use, when known.
        fits: Whether the deploys fit the budget, when known.
    """

    sla: float
    year_seconds: float
    year_text: str
    month_seconds: float
    source: str
    convention: str = "365"
    deploy_seconds: float | None = None
    used_pct: float | None = None
    fits: bool | None = None


@dataclass(frozen=True)
class RuleInfo:
    """An elimination rule as data.

    Attributes:
        id: Stable rule id.
        eliminates: Strategies or automation levels it rules out.
        source: ``book`` or ``plugin-default``.
        basis: Where in the book the rule comes from.
        statement: The rule in one sentence.
    """

    id: str
    eliminates: tuple[str, ...]
    source: Source
    basis: str
    statement: str


@dataclass(frozen=True)
class Elimination:
    """Why an option was ruled out for this project.

    Attributes:
        rule: Rule id.
        reason: Project-specific reason.
        source: Rule provenance.
        basis: Book basis of the rule.
    """

    rule: str
    reason: str
    source: Source
    basis: str


@dataclass(frozen=True)
class Option:
    """One strategy or automation level after the rules ran.

    Attributes:
        name: Option name.
        kind: ``strategy`` or ``automation``.
        complexity: 1 = simplest.
        allowed: Whether no rule eliminated it.
        rank: 1-based rank among allowed options (``None`` when eliminated).
        summary: What the option is.
        fits: Why it can fit.
        eliminated_by: Why it was ruled out.
        cautions: What to watch if chosen.
    """

    name: str
    kind: str
    complexity: int
    allowed: bool
    rank: int | None
    summary: str
    fits: tuple[Reason, ...]
    eliminated_by: tuple[Elimination, ...]
    cautions: tuple[Reason, ...]


@dataclass(frozen=True)
class ReleaseAdvice:
    """The Step 5 recommendation with its full reasoning.

    Attributes:
        recommended: Simplest allowed deployment strategy.
        recommended_automation: Simplest allowed automation level.
        strategies: Allowed strategies ranked, then eliminated ones.
        automation: Allowed automation levels ranked, then eliminated ones.
        downtime_budget: SLA budget check (``None`` without an SLA).
        evolution_path: Next steps for the strategy and the automation level.
        practices: Book practices that apply whatever the strategy.
        rules: Every elimination rule, with provenance.
        warnings: Missing facts that weaken the advice.
        unanswered: Answer keys nobody provided.
    """

    recommended: str
    recommended_automation: str
    strategies: tuple[Option, ...]
    automation: tuple[Option, ...]
    downtime_budget: DowntimeBudget | None
    evolution_path: tuple[str, ...]
    practices: tuple[Reason, ...]
    rules: tuple[RuleInfo, ...]
    warnings: tuple[str, ...]
    unanswered: tuple[str, ...]


RULES: tuple[RuleInfo, ...] = (
    RuleInfo("single-instance", ("rolling",), "book", "Step 5, Our case",
             "A single production instance rules out rolling deployment."),
    RuleInfo("low-skill-canary", ("canary",), "book", "Step 5, Our case (Step 3 majority rule)",
             "Low team skill rules out canary."),
    RuleInfo("low-skill-cd", ("continuous-deployment",), "book",
             "Step 5, Our case (Step 3 majority rule)",
             "Low team skill rules out continuous deployment."),
    RuleInfo("no-infra", ("canary", "continuous-deployment"), "book", "Step 5, Our case",
             "No existing infrastructure rules out canary and continuous deployment."),
    RuleInfo("compliance", ("continuous-deployment",), "plugin-default",
             "derived from Step 5 D4 (compliance)",
             "Per-version manual checks or audits keep continuous delivery."),
    RuleInfo("risk-appetite", ("continuous-deployment",), "plugin-default",
             "derived from Step 5 D4 (risk appetite)",
             "A business that prefers scheduled go-lives keeps continuous delivery."),
    RuleInfo("strict-sla", ("basic",), "plugin-default",
             "derived from Step 5 pitfall: big-bang deploys under a strict SLA",
             f"An SLA of {STRICT_SLA:g}% or more rules out basic deployment."),
    RuleInfo("many-time-zones", ("basic",), "plugin-default",
             "derived from Step 5 D3: basic suits one or adjacent time zones",
             f"Users in {MANY_TIME_ZONES} or more time zones rule out basic deployment."),
    RuleInfo("no-off-hours-window", ("basic",), "plugin-default",
             "derived from Step 5 D3 prerequisites",
             "Without an off-hours window, basic deployment has no safe slot."),
    RuleInfo("canary-no-gain", ("canary",), "plugin-default",
             "derived from Step 5 D3: canary only when the business clearly gains",
             "Canary needs a clear business gain from incremental exposure."),
    RuleInfo("canary-no-observability", ("canary",), "plugin-default",
             "derived from Step 5 D3 prerequisites",
             "Canary needs versions compared on errors, latency, usage and feedback."),
    RuleInfo("downtime-budget", ("basic",), "plugin-default",
             "derived from Step 5: never promise an SLA the release strategy cannot meet",
             "Basic deploys whose yearly downtime exceeds the SLA budget are ruled out."),
)  # fmt: skip
"""Every elimination rule, book rules first."""

Check = Callable[[ReleaseAnswers, DowntimeBudget | None], str | None]


def _low_skill(name: str) -> Check:
    """Build the majority-rule check for one skill row.

    Args:
        name: Skill row (strategy or automation level).

    Returns:
        A check returning the reason when most of the team lacks the skill.
    """

    def check(a: ReleaseAnswers, _b: DowntimeBudget | None) -> str | None:
        count = a.skills.get(name)
        if count is None or a.team_size is None or majority(count, a.team_size):
            return None
        return f"only {count} of {a.team_size} people are OK or expert in {name}"

    return check


def _over_budget(_a: ReleaseAnswers, budget: DowntimeBudget | None) -> str | None:
    """Rule out basic when planned deploy downtime exceeds the yearly budget.

    Args:
        _a: Answers (unused).
        budget: Budget check, if any.

    Returns:
        The reason, or ``None``.
    """
    if budget is None or budget.fits is not False or budget.deploy_seconds is None:
        return None
    return (
        f"basic deploys need {format_duration(budget.deploy_seconds)} of downtime a year, "
        f"over the {budget.year_text} budget"
    )


_CHECKS: Mapping[str, Check] = MappingProxyType(
    {
        "single-instance": lambda a, _b: (
            f"{a.instances} production instance: there is nothing to roll"
            if a.instances == 1
            else None
        ),
        "low-skill-canary": _low_skill("canary"),
        "low-skill-cd": _low_skill("continuous-deployment"),
        "no-infra": lambda a, _b: (
            "no existing infrastructure" if a.existing_infra is False else None
        ),
        "compliance": lambda a, _b: (
            "compliance needs manual checks or an audit per version" if a.compliance else None
        ),
        "risk-appetite": lambda a, _b: (
            "the business prefers scheduled go-lives" if a.risk_averse else None
        ),
        "strict-sla": lambda a, _b: (
            f"a {a.sla:g}% SLA leaves too little downtime for stop-and-restart deploys"
            if a.sla is not None and a.sla >= STRICT_SLA
            else None
        ),
        "many-time-zones": lambda a, _b: (
            f"users in {a.time_zones} time zones share no off-hours window"
            if a.time_zones is not None and a.time_zones >= MANY_TIME_ZONES
            else None
        ),
        "no-off-hours-window": lambda a, _b: (
            "no off-hours window for downtime" if a.off_hours_window is False else None
        ),
        "canary-no-gain": lambda a, _b: (
            None
            if a.canary_business_gain
            else "no clear business gain from incremental exposure is recorded"
        ),
        "canary-no-observability": lambda a, _b: (
            "versions cannot be compared on errors, latency and usage"
            if a.observability is False
            else None
        ),
        "downtime-budget": _over_budget,
    }
)
"""Registry: rule id to its check (``None`` = the rule does not fire)."""


# --------------------------------------------------------------------------- parsing


def _int(data: Mapping[str, object], key: str) -> int | None:
    """Read a validated optional integer.

    Args:
        data: Validated answers.
        key: Key.

    Returns:
        The integer or ``None``.
    """
    value = data.get(key)
    return value if isinstance(value, int) else None


def _float(data: Mapping[str, object], key: str) -> float | None:
    """Read a validated optional number.

    Args:
        data: Validated answers.
        key: Key.

    Returns:
        The number as ``float`` or ``None``.
    """
    value = data.get(key)
    return float(value) if isinstance(value, int | float) else None


def _flag(data: Mapping[str, object], key: str) -> bool | None:
    """Read a validated optional boolean.

    Args:
        data: Validated answers.
        key: Key.

    Returns:
        The flag or ``None``.
    """
    value = data.get(key)
    return value if isinstance(value, bool) else None


def parse_answers(raw: object) -> ReleaseAnswers:
    """Validate decoded answers JSON and convert it into :class:`ReleaseAnswers`.

    Args:
        raw: Decoded JSON (see ``schemas.RELEASE_ANSWERS_SCHEMA``).

    Returns:
        The parsed answers.

    Raises:
        AnswersError: When the answers break the schema or the skill matrix is inconsistent.
    """
    data = require_valid(raw, RELEASE_ANSWERS_SCHEMA, what="release")
    skills = cast(Mapping[str, int], data.get("skills", {}))
    team = _int(data, "team_size")
    problems = []
    if skills and team is None:
        problems.append("team_size is required when skills are given")
    problems += [
        f"skills.{name} ({count}) exceeds team_size ({team})"
        for name, count in skills.items()
        if team is not None and count > team
    ]
    if problems:
        raise AnswersError("release", problems)
    return ReleaseAnswers(
        instances=_int(data, "instances"),
        sla=_float(data, "sla"),
        users=_int(data, "users"),
        time_zones=_int(data, "time_zones"),
        off_hours_window=_flag(data, "off_hours_window"),
        existing_infra=_flag(data, "existing_infra"),
        team_size=team,
        skills=MappingProxyType(dict(skills)),
        compliance=_flag(data, "compliance"),
        risk_averse=_flag(data, "risk_averse"),
        db_changes=_flag(data, "db_changes"),
        canary_business_gain=_flag(data, "canary_business_gain"),
        observability=_flag(data, "observability"),
        deploys_per_month=_float(data, "deploys_per_month"),
        downtime_per_deploy_min=_float(data, "downtime_per_deploy_min"),
    )


# --------------------------------------------------------------------------- reasoning


def _budget(answers: ReleaseAnswers, provider: DowntimeProvider) -> DowntimeBudget | None:
    """Compute the downtime budget and, when planned, the deploy downtime against it.

    Args:
        answers: Parsed answers.
        provider: Yearly downtime provider.

    Returns:
        The budget, or ``None`` without an SLA.
    """
    if answers.sla is None:
        return None
    year, source = provider(answers.sla)
    budget = DowntimeBudget(
        sla=answers.sla,
        year_seconds=year,
        year_text=format_duration(year),
        month_seconds=year / _DAYS_IN_MONTHS,
        source=source,
    )
    if answers.deploys_per_month is None or answers.downtime_per_deploy_min is None:
        return budget
    planned = answers.deploys_per_month * 12 * answers.downtime_per_deploy_min * 60
    return replace(
        budget,
        deploy_seconds=planned,
        used_pct=round(100.0 * planned / year, 1),
        fits=planned <= year,
    )


def _fits(name: str, answers: ReleaseAnswers) -> tuple[Reason, ...]:
    """Explain why an option can fit (book descriptions plus the derived basic rule).

    Args:
        name: Option name.
        answers: Parsed answers.

    Returns:
        Reasons.
    """
    if name == "basic":
        reasons = [Reason("Lowest cost and a simple process; only one version to support.")]
        small = answers.users is None or answers.users <= FEW_THOUSAND_USERS
        modest = answers.sla is None or answers.sla < STRICT_SLA
        if answers.off_hours_window and small and modest:
            reasons.append(
                Reason(
                    "Off-hours window, a small user base and a modest SLA: basic deployment "
                    "is acceptable.",
                    "plugin-default",
                )
            )
        return tuple(reasons)
    if name == "rolling" and answers.instances and answers.instances >= 2:
        return (
            Reason(
                f"Reuses your {answers.instances} instances behind the load balancer: gradual "
                f"exposure in steps of 1/{answers.instances} without routing infrastructure."
            ),
        )
    texts = {
        "blue-green": "Near-zero downtime at moderate cost (PaaS slots); the benefits usually "
        "outweigh the complexity.",
        "rolling": "Gradual exposure in steps of 1/N, reusing the instance pool.",
        "canary": "Incremental exposure and early real-user feedback; the most complex option, "
        "worth it only when the business clearly gains.",
        "continuous-delivery": "Always deployable; production promotion by a person or a "
        "schedule; keep deploying to staging continuously.",
        "continuous-deployment": "Every green commit reaches production; adopt it in stages: "
        "team practices, then the organisation, then customers.",
    }
    return (Reason(texts[name]),)


def _cautions(
    name: str, answers: ReleaseAnswers, budget: DowntimeBudget | None
) -> tuple[Reason, ...]:
    """Collect what to watch if an option is chosen (never eliminations).

    Args:
        name: Option name.
        answers: Parsed answers.
        budget: Downtime budget, if any.

    Returns:
        Cautions, all ``plugin-default``.
    """
    cautions: list[Reason] = []
    if name in ("blue-green", "rolling", "canary") and answers.db_changes:
        cautions.append(
            Reason(
                "Rollback is smooth mainly without DB changes: split breaking schema changes "
                "into parallel-change (expand/contract) steps.",
                "plugin-default",
            )
        )
    if name == "basic":
        if answers.users is not None and answers.users > FEW_THOUSAND_USERS:
            cautions.append(
                Reason(
                    f"Basic fits up to a few thousand users; you have {answers.users} users.",
                    "plugin-default",
                )
            )
        used = budget.used_pct if budget and budget.fits else None
        if used is not None and used >= BUDGET_CAUTION_PCT:
            cautions.append(
                Reason(
                    f"Planned deploy downtime uses {used:.1f}% of the yearly budget; leave "
                    "room for incidents and migrations.",
                    "plugin-default",
                )
            )
    count = answers.skills.get(name)
    if count is not None and answers.team_size and not majority(count, answers.team_size):
        cautions.append(
            Reason(
                f"Only {count} of {answers.team_size} people are OK or expert in {name}: "
                "train or pair before relying on it.",
                "plugin-default",
            )
        )
    return tuple(cautions)


def _option(name: str, kind: str, answers: ReleaseAnswers, budget: DowntimeBudget | None) -> Option:
    """Run every rule against one option.

    Args:
        name: Option name.
        kind: ``strategy`` or ``automation``.
        answers: Parsed answers.
        budget: Downtime budget, if any.

    Returns:
        The unranked option.
    """
    eliminations = []
    for rule in RULES:
        if name not in rule.eliminates:
            continue
        reason = _CHECKS[rule.id](answers, budget)
        if reason is not None:
            eliminations.append(Elimination(rule.id, reason, rule.source, rule.basis))
    return Option(
        name=name,
        kind=kind,
        complexity=_COMPLEXITY[name],
        allowed=not eliminations,
        rank=None,
        summary=_SUMMARIES[name],
        fits=_fits(name, answers),
        eliminated_by=tuple(eliminations),
        cautions=_cautions(name, answers, budget),
    )


def rank_options(options: Iterable[Option]) -> tuple[Option, ...]:
    """Rank allowed options simplest first, then list eliminated ones (rank ``None``).

    Args:
        options: Unranked options.

    Returns:
        Ranked options.
    """
    ordered = sorted(options, key=lambda o: (not o.allowed, o.complexity, o.name))
    allowed = [o for o in ordered if o.allowed]
    return tuple(replace(o, rank=i) for i, o in enumerate(allowed, 1)) + tuple(
        o for o in ordered if not o.allowed
    )


def first_allowed(options: Sequence[Option], fallback: str) -> str:
    """Return the top-ranked allowed option.

    Args:
        options: Ranked options.
        fallback: Name to use when everything was eliminated.

    Returns:
        Option name.
    """
    return next((o.name for o in options if o.allowed), fallback)


def evolution_path(
    strategy: str, automation: str, deployment_blockers: Sequence[str]
) -> tuple[str, str]:
    """Describe the next step for the strategy and the automation level.

    Args:
        strategy: Recommended strategy.
        automation: Recommended automation level.
        deployment_blockers: Rule ids that eliminated continuous deployment.

    Returns:
        ``(strategy path, automation path)``.
    """
    paths = {
        "basic": "Basic deploys in the off-hours window now; move to blue-green after the "
        "MVP or when the SLA, users or time zones outgrow the window (book case).",
        "blue-green": "Blue-green now; consider canary only when incremental exposure brings "
        "clear business value and skills and observability can support it.",
        "rolling": "Rolling now; move to blue-green or canary when steps of 1/N are too coarse.",
        "canary": "Canary now; automate promotion and keep the abort criteria (errors, usage, "
        "latency, feedback) current.",
    }
    if automation == "continuous-deployment":
        auto = (
            "Continuous deployment already: keep acceptance tests on the production candidate "
            "and observability that spots bugs before customers do."
        )
    elif deployment_blockers:
        auto = (
            "Continuous delivery now; continuous deployment is out for now "
            f"({', '.join(deployment_blockers)}); shorten lead time step by step."
        )
    else:
        auto = (
            "Continuous delivery now; shorten lead time step by step and adopt continuous "
            "deployment in stages (team practices, organisation, customers)."
        )
    return paths[strategy], auto


PRACTICES: tuple[Reason, ...] = (
    Reason("Separate deployment from release: hide unfinished features behind flags and never "
           "deploy less often because of visibility needs."),
    Reason("Stay always deployable: keep the build green and agree a default production slot."),
    Reason("When a deploy fails in its window, roll back by default instead of fixing forward "
           "under pressure."),
    Reason("Whenever two versions run at once (blue-green, rolling, canary, rollback), keep "
           "adjacent versions compatible with parallel-change migrations."),
    Reason("Use short-living branches (hours, at most 1-2 days) and blameless post-mortems "
           "with owned actions."),
)  # fmt: skip
"""Book practices that apply to every strategy (Step 5)."""

_ANSWER_KEYS: tuple[str, ...] = (
    "instances", "sla", "users", "time_zones", "off_hours_window", "existing_infra",
    "team_size", "skills", "compliance", "risk_averse", "db_changes", "canary_business_gain",
    "observability", "deploys_per_month", "downtime_per_deploy_min",
)  # fmt: skip


def _unanswered(answers: ReleaseAnswers, key: str) -> bool:
    """Tell whether an answer key was left out.

    Args:
        answers: Parsed answers.
        key: Field name.

    Returns:
        ``True`` for ``None`` values and an empty skill matrix.
    """
    value = getattr(answers, key)
    return value is None or (key == "skills" and not value)


def _warnings(answers: ReleaseAnswers) -> tuple[str, ...]:
    """Point out missing facts that weaken the advice.

    Args:
        answers: Parsed answers.

    Returns:
        Warning sentences.
    """
    warnings = []
    if answers.sla is None:
        warnings.append("No SLA given: the downtime budget is not checked.")
    if answers.instances is None:
        warnings.append(
            "Production instance count unknown: rolling stays listed but needs at least 2 "
            "instances."
        )
    if not answers.skills:
        warnings.append(
            "No skill matrix: canary and continuous deployment are not checked against team skills."
        )
    return tuple(warnings)


def evaluate(
    answers: Mapping[str, object] | ReleaseAnswers,
    *,
    downtime: DowntimeProvider = yearly_downtime,
) -> ReleaseAdvice:
    """Apply the elimination rules and rank what remains, simplest-sufficient first.

    Args:
        answers: Decoded answers JSON or parsed :class:`ReleaseAnswers`.
        downtime: Yearly downtime provider (defaults to the ``calc.sla`` adapter).

    Returns:
        The advice.

    Raises:
        AnswersError: When raw answers are invalid.
    """
    parsed = answers if isinstance(answers, ReleaseAnswers) else parse_answers(answers)
    budget = _budget(parsed, downtime)
    strategies = rank_options(_option(n, "strategy", parsed, budget) for n in STRATEGIES)
    automation = rank_options(_option(n, "automation", parsed, budget) for n in AUTOMATIONS)
    recommended = first_allowed(strategies, "blue-green")
    recommended_automation = first_allowed(automation, "continuous-delivery")
    blockers = next(
        tuple(e.rule for e in o.eliminated_by)
        for o in automation
        if o.name == "continuous-deployment"
    )
    return ReleaseAdvice(
        recommended=recommended,
        recommended_automation=recommended_automation,
        strategies=strategies,
        automation=automation,
        downtime_budget=budget,
        evolution_path=evolution_path(recommended, recommended_automation, blockers),
        practices=PRACTICES,
        rules=RULES,
        warnings=_warnings(parsed),
        unanswered=tuple(k for k in _ANSWER_KEYS if _unanswered(parsed, k)),
    )

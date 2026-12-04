"""``--from-docs``: turn the artifacts' ``pragmatic-arch`` blocks into decision answers.

The skills write one machine-readable block per artifact (SPEC v1.1 section D):
``drivers``, ``environment``, ``domain`` and ``deployment``. This module maps what those
blocks already know onto the answers of ``decide deployment`` and ``decide release``,
records every inference with its origin, and lists the answers still missing together
with the question to ask the user. Explicit ``--answers`` always win over inferences.

Every mapping threshold here (team of 10 or more = several teams, RPS bands, deadline
bands) is a plugin default; the book rules they feed are labelled in the verdicts.
Block data is untrusted JSON: every reader is defensive and never raises.

Examples:
    >>> from pragmatic_arch.core.artifacts import Block
    >>> found = {"environment": (Block("environment", {"deadline_weeks": 8}, 1, "e.md"),)}
    >>> infer_deployment(found).inferred[0].key
    'counter_forces.MM6'
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.decide.common import Source, majority
from pragmatic_arch.decide.schemas import SKILL_KEYS

__all__ = [
    "QUESTIONS",
    "Combined",
    "Inference",
    "Inferred",
    "Missing",
    "combine",
    "infer_deployment",
    "infer_release",
    "missing",
]

SEVERAL_TEAMS = 10  # two ~5-person teams (book: one team of about 5 copes with one codebase)
RPS_AVERAGE = 100.0
RPS_HIGH = 1_000.0
SHORT_DEADLINE_WEEKS = 13  # 3 months (MM6, plugin default)
MEDIUM_DEADLINE_WEEKS = 26
CHATTY_PATTERNS = frozenset({"partnership", "shared-kernel", "shared kernel"})
_DISTRIBUTED = ("microservice", "broker", "kafka", "rabbit", "distributed", "messag", "event")
_SKILL_ALIASES: Mapping[str, str] = MappingProxyType(
    {"big-bang": "basic", "bluegreen": "blue-green"} | {k: k for k in SKILL_KEYS}
)
_PERCENT = re.compile(r"(\d{2}(?:\.\d+)?)\s*%")

QUESTIONS: Mapping[str, str] = MappingProxyType(
    {
        "factors.MS1": "Do measured production or legacy numbers (users, RPS) show heavy load?",
        "factors.MS2": "Does scaling the whole app cost more than extracting its busiest modules?",
        "factors.MS3": "Do a few modules change far more often while every release also ships "
        "the unchanged ones?",
        "factors.MS4": "Does one module take most of the traffic (50% or more, or 3x its fair "
        "share)?",
        "factors.MS5": "Does one area need stricter security (e.g. PCI, PHI) than the rest?",
        "factors.MS6": "How many teams work on the system, and is coordinating on one codebase "
        "painful?",
        "counter_forces.MM1": "Are the requirements still ambiguous or changing a lot?",
        "counter_forces.MM2": "Are the numbers average (up to about a dozen thousand users, short "
        "operations)?",
        "counter_forces.MM3": "Is there a single team of about 5 people?",
        "counter_forces.MM4": "Does most of the team lack microservices and broker experience?",
        "counter_forces.MM5": "Does the team own all infrastructure itself (no platform team, or "
        "no infrastructure yet)?",
        "counter_forces.MM6": "Is the deadline 3 months or less?",
        "counter_forces.MM7": "Is there a hard budget cap?",
        "readiness.RG1": "Are there central logs, metrics and traces?",
        "readiness.RG2": "Do sync calls have retries, timeouts and a partition-recovery plan?",
        "readiness.RG3": "Is there a message broker running 3 instances?",
        "readiness.RG4": "Are outbox, inbox and a dead-letter queue in place?",
        "readiness.RG5": "Is there an API gateway with at least 2 instances?",
        "readiness.RG6": "Does the database have a replica, with no single-point-of-failure "
        "instance?",
        "readiness.RG7": "Is at least half the team OK or expert on microservices and brokers?",
        "readiness.RG8": "Does someone own and run brokers, gateways and orchestration?",
        "heavy_operations": "Are there few users but long, heavy operations (e.g. devices syncing "
        "GBs for many minutes)?",
        "modules": "Which modules (bounded contexts) exist, which factors does each trigger, and "
        "which pairs talk constantly?",
        "instances": "How many production instances run (one rules out rolling)?",
        "sla": "What availability does the SLA promise, in percent (e.g. 99.5)?",
        "users": "How many users does the system serve?",
        "time_zones": "In how many time zones do the users work?",
        "off_hours_window": "Is there a real off-hours window when downtime is acceptable?",
        "existing_infra": "Does infrastructure (or an infra team) already exist for deployments?",
        "team_size": "How many people are in the team?",
        "skills": "How many people are OK or expert in basic, blue-green, rolling, canary, "
        "continuous delivery and continuous deployment?",
        "compliance": "Does each version need manual checks or an external audit?",
        "risk_averse": "Does the business prefer scheduled go-lives over automatic releases?",
        "db_changes": "Do releases often include database schema changes?",
        "canary_business_gain": "Would exposing a new version to a slice of users first bring "
        "clear business value?",
        "observability": "Can you compare versions on errors, latency, usage and feedback?",
        "deploys_per_month": "How many production deploys per month are planned?",
        "downtime_per_deploy_min": "How many minutes of downtime does one basic deploy take?",
        "platform": "Where does production run (kubernetes, ecs and app-service roll "
        "instances out natively; otherwise vm or paas-single)?",
        "operating_window": "Does the SLA cover only business hours, and if so how many "
        "hours a day and days a week (hours_per_day, days_per_week)?",
        "deploy_outside_window": "Do basic deploys run outside the SLA's operating window "
        "(e.g. at night)?",
    }
)
"""What to ask the user for each answer key."""


@dataclass(frozen=True)
class Inferred:
    """One answer derived from an artifact block.

    Attributes:
        key: Dotted answer key (``counter_forces.MM6``).
        value: Value written into the answers.
        origin: Which block field it came from.
        source: Provenance of the mapping (always a plugin default today).
    """

    key: str
    value: object
    origin: str
    source: Source = "plugin-default"


@dataclass(frozen=True)
class Inference:
    """Answers derived from the docs.

    Attributes:
        answers: Answers JSON (schema-valid by construction).
        inferred: Every inference, in order.
        blocks: Block kind to ``path:line`` of the block used.
        problems: Invalid, ignored or duplicate blocks and values.
    """

    answers: Mapping[str, object]
    inferred: tuple[Inferred, ...]
    blocks: Mapping[str, str]
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Missing:
    """An answer nobody provided, with the question to ask.

    Attributes:
        key: Dotted answer key.
        question: Question for the user.
    """

    key: str
    question: str


@dataclass(frozen=True)
class Combined:
    """Explicit answers merged over inferred ones.

    Attributes:
        answers: Merged answers JSON.
        given: Keys provided explicitly.
        inferred: Inferences that survived (not overridden).
        blocks: Blocks used.
        problems: Block problems.
    """

    answers: Mapping[str, object]
    given: tuple[str, ...] = ()
    inferred: tuple[Inferred, ...] = ()
    blocks: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    problems: tuple[str, ...] = ()


# --------------------------------------------------------------------------- readers


def _number(value: object) -> float | None:
    """Return a finite number (not bool), else ``None``.

    Args:
        value: JSON value.

    Returns:
        The number or ``None``.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _count(value: object) -> int:
    """Return a non-negative whole count, else 0.

    Args:
        value: JSON value.

    Returns:
        The count.
    """
    number = _number(value)
    return int(number) if number is not None and number >= 0 else 0


def _items(value: object) -> list[Mapping[str, object]]:
    """Return the mapping members of a JSON list.

    Args:
        value: JSON value.

    Returns:
        Objects only.
    """
    return [v for v in value if isinstance(v, Mapping)] if isinstance(value, list) else []


def _select(
    found: Mapping[str, Sequence[Block]],
) -> tuple[dict[str, Block], list[str]]:
    """Pick the first valid block of each kind; report invalid and extra ones.

    Args:
        found: Kind to blocks (``core.artifacts.find_blocks``).

    Returns:
        ``(kind -> chosen block, problems)``.
    """
    chosen: dict[str, Block] = {}
    problems: list[str] = []
    for kind, blocks in found.items():
        for block in blocks:
            where = f"{block.path}:{block.line}"
            if block.data is None:
                problems.append(f"{where}: {kind} block: {block.error}")
            elif kind in chosen:
                problems.append(f"{where}: second {kind} block ignored")
            else:
                chosen[kind] = block
    return chosen, problems


class _Builder:
    """Accumulates answers and their provenance (Builder)."""

    def __init__(self) -> None:
        """Start empty."""
        self.answers: dict[str, object] = {}
        self.inferred: list[Inferred] = []
        self.problems: list[str] = []

    def has(self, key: str) -> bool:
        """Tell whether a dotted key is already set.

        Args:
            key: Dotted key.

        Returns:
            ``True`` when set.
        """
        return any(i.key == key for i in self.inferred)

    def put(self, key: str, value: object, origin: str, stored: object = None) -> None:
        """Record one inference.

        Args:
            key: Dotted answer key (one or two levels).
            value: Reported value.
            origin: Where it came from.
            stored: What to store in the answers (defaults to ``value``).
        """
        payload = value if stored is None else stored
        top, _, sub = key.partition(".")
        if sub:
            group = cast(dict[str, object], self.answers.setdefault(top, {}))
            group[sub] = payload
        else:
            self.answers[top] = payload
        self.inferred.append(Inferred(key, value, origin))

    def score(self, key: str, value: int, origin: str) -> None:
        """Record a matrix A/B score with its evidence.

        Args:
            key: Dotted key.
            value: Score 0..2.
            origin: Where it came from.
        """
        self.put(key, value, origin, {"score": value, "evidence": f"inferred: {origin}"})

    def gate(self, key: str, passed: bool, origin: str) -> None:
        """Record a matrix C gate with its evidence.

        Args:
            key: Dotted key.
            passed: Whether the gate passes.
            origin: Where it came from.
        """
        self.put(key, passed, origin, {"pass": passed, "evidence": f"inferred: {origin}"})

    def result(self, blocks: Mapping[str, Block], problems: Sequence[str]) -> Inference:
        """Freeze the inference.

        Args:
            blocks: Blocks used.
            problems: Block-selection problems.

        Returns:
            The inference.
        """
        used = {k: f"{b.path}:{b.line}" for k, b in sorted(blocks.items())}
        return Inference(self.answers, tuple(self.inferred), used, (*problems, *self.problems))


# --------------------------------------------------------------------------- competency


def _rows(env: Mapping[str, object]) -> list[tuple[str, int, int]]:
    """Read competency rows as ``(name, competent, members)``.

    Members are ``team_size`` when given, else the row's own total (Step 3 matrix).

    Args:
        env: Environment block.

    Returns:
        Rows with valid ratings.
    """
    matrix = env.get("competency")
    if not isinstance(matrix, Mapping):
        return []
    team = _number(env.get("team_size"))
    rows = []
    for name, ratings in matrix.items():
        if not isinstance(ratings, Mapping):
            continue
        competent = _count(ratings.get("expert")) + _count(ratings.get("ok"))
        total = competent + _count(ratings.get("no_idea"))
        rows.append((str(name), competent, int(team) if team else total))
    return rows


def _skill_name(raw: str) -> str | None:
    """Map a competency row name to a Step 5 skill key.

    Args:
        raw: Row name.

    Returns:
        The skill key, or ``None``.
    """
    name = re.sub(r"[\s_]+", "-", raw.strip().lower())
    return _SKILL_ALIASES.get(name)


# --------------------------------------------------------------------------- deployment


def _team(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer MM3 and MS6 from the team size.

    Args:
        build: Builder.
        env: Environment block.
    """
    team = _number(env.get("team_size"))
    if team is None:
        return
    origin = f"environment.team_size = {team:g}"
    several = team >= SEVERAL_TEAMS
    build.score("counter_forces.MM3", 0 if several else 2, origin)
    build.score("factors.MS6", 1 if several else 0, origin)


def _distributed_skills(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer MM4 and RG7 from distributed-systems rows (Step 3 majority rule).

    Args:
        build: Builder.
        env: Environment block.
    """
    rows = [r for r in _rows(env) if any(word in r[0].lower() for word in _DISTRIBUTED)]
    if not rows:
        return
    viable = [majority(competent, members) for _, competent, members in rows]
    origin = "environment.competency (" + ", ".join(r[0] for r in rows) + ")"
    build.score("counter_forces.MM4", 0 if all(viable) else 1 if any(viable) else 2, origin)
    build.gate("readiness.RG7", all(viable), origin)


def _infra(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer MM5 and RG8 from the infra-team type (Step 3).

    Args:
        build: Builder.
        env: Environment block.
    """
    kind = env.get("infra_team")
    levels = {"deep": (0, True), "limited": (1, False), "none": (2, False)}
    if kind not in levels:
        return
    score, owned = levels[str(kind)]
    origin = f"environment.infra_team = {kind}"
    build.score("counter_forces.MM5", score, origin)
    build.gate("readiness.RG8", owned, origin)


def _load(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer MM2 (and MS1 for high load) from peak or average RPS.

    Args:
        build: Builder.
        env: Environment block.
    """
    field_name = "rps_peak" if _number(env.get("rps_peak")) is not None else "rps_avg"
    rps = _number(env.get(field_name))
    if rps is None:
        return
    origin = f"environment.{field_name} = {rps:g}"
    if rps <= RPS_AVERAGE:
        build.score("counter_forces.MM2", 2, origin)
    elif rps < RPS_HIGH:
        build.score("counter_forces.MM2", 1, origin)
    else:
        build.score("counter_forces.MM2", 0, origin)
        build.score("factors.MS1", 1, origin)


def _deadline_and_budget(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer MM6 from the deadline and MM7 from a budget figure.

    Args:
        build: Builder.
        env: Environment block.
    """
    weeks = _number(env.get("deadline_weeks"))
    if weeks is not None:
        score = 2 if weeks <= SHORT_DEADLINE_WEEKS else 1 if weeks <= MEDIUM_DEADLINE_WEEKS else 0
        build.score("counter_forces.MM6", score, f"environment.deadline_weeks = {weeks:g}")
    budget = _number(env.get("budget_monthly"))
    if budget is not None and budget > 0:
        build.score("counter_forces.MM7", 1, f"environment.budget_monthly = {budget:g}")


def _constraint_subtypes(drivers: Mapping[str, object]) -> set[str]:
    """Collect the sub-types of business constraints in a drivers block.

    Args:
        drivers: Drivers block.

    Returns:
        Lowercase sub-types.
    """
    return {
        str(d.get("subtype", "")).lower()
        for d in _items(drivers.get("drivers"))
        if d.get("type") == "BC" or str(d.get("id", "")).startswith("BC-")
    }


def _modules(build: _Builder, domain: Mapping[str, object]) -> None:
    """Infer modules (one per bounded context) and chatty pairs from the context map.

    Args:
        build: Builder.
        domain: Domain block.
    """
    names: list[str] = []
    for context in _items(domain.get("contexts")):
        name = context.get("name")
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    if not names:
        return
    chatty: dict[str, list[str]] = {n: [] for n in names}
    for relation in _items(domain.get("relations")):
        up, down = relation.get("upstream"), relation.get("downstream")
        tight = str(relation.get("pattern", "")).lower() in CHATTY_PATTERNS
        if tight and up in chatty and down in chatty and up != down:
            chatty[str(up)].append(str(down))
    modules = [{"name": n, **({"chatty_with": chatty[n]} if chatty[n] else {})} for n in names]
    build.put("modules", modules, "domain.contexts (+ partnership/shared-kernel relations)")


def infer_deployment(found: Mapping[str, Sequence[Block]]) -> Inference:
    """Derive ``decide deployment`` answers from the artifact blocks.

    Args:
        found: Kind to blocks (``core.artifacts.find_blocks``).

    Returns:
        The inference.
    """
    blocks, problems = _select(found)
    build = _Builder()
    env = blocks["environment"].data if "environment" in blocks else None
    if env is not None:
        for step in (_team, _distributed_skills, _infra, _load, _deadline_and_budget):
            step(build, env)
    drivers = blocks["drivers"].data if "drivers" in blocks else None
    if drivers is not None:
        subtypes = _constraint_subtypes(drivers)
        if "time" in subtypes and not build.has("counter_forces.MM6"):
            build.score("counter_forces.MM6", 1, "drivers: business constraint of type time")
        if "budget" in subtypes and not build.has("counter_forces.MM7"):
            build.score("counter_forces.MM7", 1, "drivers: business constraint of type budget")
    if "domain" in blocks:
        _modules(build, blocks["domain"].data or {})
    return build.result(blocks, problems)


# --------------------------------------------------------------------------- release


def _release_environment(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer release answers from the environment block.

    Args:
        build: Builder.
        env: Environment block.
    """
    sla = _number(env.get("sla"))
    if sla is not None and 50 <= sla < 100:
        build.put("sla", sla, f"environment.sla = {sla:g}")
    elif "sla" in env:
        build.problems.append(
            f"environment.sla = {env.get('sla')!r} ignored (expected a percentage like 99.5)"
        )
    zones = _number(env.get("time_zones"))
    if zones is not None and zones >= 1:
        build.put("time_zones", int(zones), f"environment.time_zones = {zones:g}")
    kind = env.get("infra_team")
    if kind in ("deep", "limited", "none"):
        build.put("existing_infra", kind != "none", f"environment.infra_team = {kind}")
    regulation = env.get("regulation")
    if isinstance(regulation, list) and regulation:
        build.put("compliance", True, f"environment.regulation = {regulation}")
    _release_skills(build, env)


def _release_skills(build: _Builder, env: Mapping[str, object]) -> None:
    """Infer team size and the Step 5 skill matrix from competency rows.

    Args:
        build: Builder.
        env: Environment block.
    """
    rows = [(_skill_name(name), c, m) for name, c, m in _rows(env)]
    skills = [(name, c, m) for name, c, m in rows if name is not None]
    team = _number(env.get("team_size"))
    size = int(team) if team is not None and team >= 1 else max((m for *_, m in rows), default=0)
    if size >= 1:
        build.put("team_size", size, "environment.team_size (or competency rows)")
    if skills and size >= 1:
        matrix = {name: min(c, size) for name, c, _ in skills}
        build.put("skills", matrix, "environment.competency")


def infer_release(found: Mapping[str, Sequence[Block]]) -> Inference:
    """Derive ``decide release`` answers from the artifact blocks.

    Args:
        found: Kind to blocks (``core.artifacts.find_blocks``).

    Returns:
        The inference.
    """
    blocks, problems = _select(found)
    build = _Builder()
    deployment = blocks["deployment"].data if "deployment" in blocks else None
    instances = _number((deployment or {}).get("instances"))
    if instances is not None and instances >= 1:
        build.put("instances", int(instances), f"deployment.instances = {instances:g}")
    if "environment" in blocks:
        _release_environment(build, blocks["environment"].data or {})
    drivers = blocks["drivers"].data if "drivers" in blocks else None
    if drivers is not None:
        _release_drivers(build, drivers)
    return build.result(blocks, problems)


def _release_drivers(build: _Builder, drivers: Mapping[str, object]) -> None:
    """Fill the SLA and compliance from the drivers when the environment did not.

    Args:
        build: Builder.
        drivers: Drivers block.
    """
    for driver in _items(drivers.get("drivers")):
        if build.has("sla") or driver.get("subtype") != "availability":
            continue
        text = f"{driver.get('statement', '')} {driver.get('measure', '')}"
        found = [float(m) for m in _PERCENT.findall(text) if 50 <= float(m) < 100]
        if found:
            build.put("sla", found[0], f"drivers.{driver.get('id', '?')} = {found[0]:g}%")
    if "regulation" in _constraint_subtypes(drivers) and not build.has("compliance"):
        build.put("compliance", True, "drivers: business constraint of type regulation")


# --------------------------------------------------------------------------- merging


def _given(explicit: Mapping[str, object]) -> tuple[str, ...]:
    """List the dotted keys an answers file provides.

    Args:
        explicit: Answers JSON.

    Returns:
        Keys in file order (``$schema`` and ``notes`` excluded).
    """
    keys: list[str] = []
    for key, value in explicit.items():
        if key in ("$schema", "notes"):
            continue
        if isinstance(value, Mapping) and key != "skills":
            keys += [f"{key}.{sub}" for sub in value]
        else:
            keys.append(key)
    return tuple(keys)


def _overridden(key: str, explicit: Mapping[str, object]) -> bool:
    """Tell whether an explicit answer replaces an inferred key.

    Args:
        key: Inferred dotted key.
        explicit: Answers JSON.

    Returns:
        ``True`` when the explicit answers cover the key.
    """
    top, _, sub = key.partition(".")
    if top not in explicit:
        return False
    value = explicit[top]
    return not (sub and isinstance(value, Mapping)) or sub in value


def combine(explicit: Mapping[str, object] | None, inference: Inference | None) -> Combined:
    """Merge explicit answers over inferred ones (explicit wins, key by key).

    Args:
        explicit: Answers file content, if any.
        inference: Docs inference, if any.

    Returns:
        The merged answers with their provenance.
    """
    given = dict(explicit or {})
    if inference is None:
        return Combined(given, _given(given))
    merged: dict[str, object] = {
        k: dict(v) if isinstance(v, Mapping) else v for k, v in inference.answers.items()
    }
    for key, value in given.items():
        current = merged.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict) and key != "skills":
            current.update(value)
        else:
            merged[key] = value
    return Combined(
        merged,
        _given(given),
        tuple(i for i in inference.inferred if not _overridden(i.key, given)),
        inference.blocks,
        inference.problems,
    )


def missing(keys: Sequence[str]) -> tuple[Missing, ...]:
    """Attach the question to ask for each unanswered key.

    Args:
        keys: Unanswered dotted keys (``Verdict.unanswered`` / ``ReleaseAdvice.unanswered``).

    Returns:
        Missing answers in the given order.
    """
    return tuple(Missing(k, QUESTIONS.get(k, f"Provide a value for {k}.")) for k in keys)

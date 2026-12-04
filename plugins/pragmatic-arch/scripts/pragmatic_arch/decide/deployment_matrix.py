"""Step 4 deployment decision: score matrices A, B and C into a verdict.

The book's rule (Step 4): when at least two of six factors are present, moving to
microservices often pays off; start with one deployment unit, extract part by part as
needs appear and decide with numbers and profit and loss. Everything else here (the
0/1/2 scale, readiness percentages, "3 strong counter-forces", "4 factors") is a plugin
addition that makes the rule computable, and every such threshold is tagged
``plugin-default`` in :data:`THRESHOLDS` and in the reasons.

* Matrix A (:data:`FACTORS`): the six microservice factors, scored 0/1/2.
* Matrix B (:data:`COUNTER_FORCES`): forces toward one unit, scored 0/1/2, always listed.
* Matrix C (:data:`GATES`): readiness gates for distribution, pass/fail.

The catalogues are data (Registry); :func:`classify` is the pure verdict rule and
:func:`score` the Facade that parses answers and explains the result.

Examples:
    >>> score({}).verdict
    'single-unit'
    >>> classify(Tally(factors_present=2, gates_passed=6))[0]
    'extract-triggering-modules'
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

from pragmatic_arch.decide.common import Reason, Source, Threshold, score_and_evidence
from pragmatic_arch.decide.schemas import (
    COUNTER_FORCE_IDS,
    DEPLOYMENT_ANSWERS_SCHEMA,
    FACTOR_IDS,
    GATE_IDS,
    MODULE_FACTOR_IDS,
    AnswersError,
    require_valid,
)

__all__ = [
    "BOOK_RULE",
    "COUNTER_FORCES",
    "COUNTER_FORCE_IDS",
    "FACTORS",
    "FACTOR_IDS",
    "GATES",
    "GATE_IDS",
    "HEAVY_OPERATION_NOTE",
    "THRESHOLDS",
    "VERDICTS",
    "VERDICT_LABELS",
    "VERDICT_RANK",
    "CatalogueItem",
    "DeploymentAnswers",
    "GateResult",
    "HeavyOperation",
    "ModuleAnswer",
    "ModuleRank",
    "Score",
    "ScoredItem",
    "Tally",
    "Verdict",
    "classify",
    "parse_answers",
    "rank_modules",
    "score",
]

VERDICTS: tuple[str, ...] = (
    "single-unit",
    "monolith-prepare-to-extract",
    "extract-triggering-modules",
    "microservices",
)
"""Possible verdicts, from the simplest deployment to the most distributed."""
VERDICT_RANK: Mapping[str, int] = MappingProxyType({v: i for i, v in enumerate(VERDICTS)})
"""Order of :data:`VERDICTS` (0 = single unit)."""
VERDICT_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "single-unit": "Single deployment unit (modular monolith)",
        "monolith-prepare-to-extract": "Monolith now, prepare to extract",
        "extract-triggering-modules": "Extract only the modules that triggered the factors",
        "microservices": "Microservices",
    }
)
"""Human-readable verdict names."""

BOOK_RULE = (
    "Book rule (Step 4): when at least 2 of the six factors are present, moving to "
    "microservices often pays off. Start with one deployment unit, extract part by part "
    "as needs appear, and decide with numbers (users, requests, teams, data volume) and "
    "profit and loss (P&L)."
)
"""The book's rule, paraphrased; printed with every verdict."""

HEAVY_OPERATION_NOTE = (
    "Exception (book, Step 4): few users but long, heavy operations (e.g. 1,000 devices "
    "each syncing 5-50 GB for up to 15 minutes, several times a day) may not fit a single "
    "unit even when the user numbers look average."
)
"""The heavy-operation exception, paraphrased; printed with every verdict."""

MIN_FACTORS = 2  # Book Step 4: at least 2 of the 6 factors.
STRONG_COUNTER_FORCES = 3
READINESS_LOW = 50.0
READINESS_EXTRACT = 75.0
MICROSERVICES_MIN_FACTORS = 4

THRESHOLDS: tuple[Threshold, ...] = (
    Threshold("factors-min", "factors present before extraction may pay off", "2", "book"),
    Threshold(
        "score-scale", "0 absent, 1 indirect evidence, 2 measured evidence", "0/1/2",
        "plugin-default",
    ),
    Threshold(
        "strong-counter-forces", "counter-forces scored 2 that keep the monolith for now", ">= 3",
        "plugin-default",
    ),
    Threshold("readiness-low", "readiness below which we prepare first", "< 50%", "plugin-default"),
    Threshold(
        "readiness-extract", "readiness needed to extract the triggering modules", ">= 75%",
        "plugin-default",
    ),
    Threshold(
        "readiness-gap", "readiness from 50% to under 75% prepares first", "50-75%",
        "plugin-default",
    ),
    Threshold(
        "microservices-from-start", "MS1 = 2, MS6 = 2, at least 4 factors and every gate passing",
        "all", "plugin-default",
    ),
    Threshold(
        "extraction-rank", "module rank = sum of module-scope factor scores - chatty partners",
        "formula", "plugin-default",
    ),
    Threshold("chatty-merge", "chatty modules are merged, not split", "rule", "book"),
)  # fmt: skip
"""Every threshold the verdict applies, with its provenance."""


@dataclass(frozen=True)
class CatalogueItem:
    """One row of matrix A, B or C.

    Attributes:
        id: ``MS1``..``MS6``, ``MM1``..``MM7`` or ``RG1``..``RG8``.
        title: Short paraphrased name.
        scope: ``system``, ``module`` or ``system/module``.
        strong_when: When the item scores 2 (or passes), paraphrased.
        source: Provenance of the item itself (``book`` or ``plugin-default``).
        threshold_source: Provenance of an item-specific cut-off when it differs from the
            item's (``None`` otherwise; the generic 0/1/2 rubric is always a plugin
            default).
    """

    id: str
    title: str
    scope: str
    strong_when: str
    source: Source = "book"
    threshold_source: Source | None = None


FACTORS: tuple[CatalogueItem, ...] = (
    CatalogueItem("MS1", "Known numbers", "system",
                  "measured production or legacy load (e.g. about 1M heavy users)"),
    CatalogueItem("MS2", "Going off the scale", "system/module",
                  "scaling the whole unit costs more than extracting the busiest modules"),
    CatalogueItem("MS3", "Change frequency", "module",
                  "a module changes at least 2x the median and releases keep shipping "
                  "unchanged modules"),
    CatalogueItem("MS4", "High usage of one module", "module",
                  "one module takes at least 50% of the traffic or 3x its fair share"),
    CatalogueItem("MS5", "Different security requirements", "module",
                  "one area sits in a stricter tier (e.g. PCI, PHI) than the rest"),
    CatalogueItem("MS6", "Number of teams", "system",
                  "2 or more teams, or coordination pain on one codebase"),
)  # fmt: skip
"""Matrix A: the book's six factors (the score-2 conditions are plugin defaults)."""

COUNTER_FORCES: tuple[CatalogueItem, ...] = (
    CatalogueItem("MM1", "Many unknowns or volatile requirements", "system",
                  "requirements are ambiguous or keep changing"),
    CatalogueItem("MM2", "Average numbers", "system",
                  "several thousand to a dozen thousand users with short operations"),
    CatalogueItem("MM3", "A single team", "system", "one team of about 5 people"),
    CatalogueItem("MM4", "No distributed-systems experience", "system",
                  "fewer than half the team is OK on microservices and brokers",
                  threshold_source="plugin-default"),
    CatalogueItem("MM5", "Full infrastructure responsibility", "system",
                  "no platform team, or no infrastructure yet"),
    CatalogueItem("MM6", "Short deadline", "system", "3 months or less", "plugin-default"),
    CatalogueItem("MM7", "Hard budget cap", "system", "a fixed spending limit"),
)  # fmt: skip
"""Matrix B: counter-forces toward a single unit (always listed in the output).

Provenance (book Step 4; digest 04b §10.1): MM1-MM5 and MM7 are the book's; MM4's
"fewer than half the team" cut-off and the whole MM6 short-deadline force are plugin
additions.
"""

GATES: tuple[CatalogueItem, ...] = (
    CatalogueItem("RG1", "Observability", "system", "central logs, metrics and traces"),
    CatalogueItem("RG2", "Sync-call resilience", "system",
                  "retries, timeouts and a partition-recovery plan for sync calls"),
    CatalogueItem("RG3", "Replicated broker", "system", "a message broker with 3 instances"),
    CatalogueItem("RG4", "Reliable messaging", "system", "outbox, inbox and dead-letter queue"),
    CatalogueItem("RG5", "API gateway", "system", "a gateway with at least 2 instances"),
    CatalogueItem("RG6", "Database redundancy", "system",
                  "a replica and no single-point-of-failure instance"),
    CatalogueItem("RG7", "Team skills", "system",
                  "at least 50% of the team OK on microservices and brokers", "plugin-default"),
    CatalogueItem("RG8", "Infrastructure ownership", "system",
                  "someone runs brokers, gateways and orchestration"),
)  # fmt: skip
"""Matrix C: readiness gates (book prerequisites; RG7's threshold is a plugin default)."""

_FACTOR_BY_ID = MappingProxyType({i.id: i for i in FACTORS})


@dataclass(frozen=True)
class Score:
    """One matrix answer.

    Attributes:
        value: 0..2 for factors and counter-forces, 1 (pass) or 0 (fail) for gates.
        evidence: Numbers or observations behind the score.
    """

    value: int
    evidence: str = ""


@dataclass(frozen=True)
class ModuleAnswer:
    """Module-scope answers used for the extraction ranking.

    Attributes:
        name: Module (bounded context) name.
        factors: Scores for ``MS2``..``MS5``.
        chatty_with: Modules this one talks to constantly.
    """

    name: str
    factors: Mapping[str, Score] = field(default_factory=lambda: MappingProxyType({}))
    chatty_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeploymentAnswers:
    """Validated answers (missing ids are simply absent from the mappings).

    Attributes:
        factors: System-level factor scores.
        counter_forces: Counter-force scores.
        readiness: Gate results (1 pass, 0 fail).
        heavy_operations: The heavy-operation exception, or ``None`` when unanswered.
        modules: Module-scope answers.
    """

    factors: Mapping[str, Score]
    counter_forces: Mapping[str, Score]
    readiness: Mapping[str, Score]
    heavy_operations: bool | None
    modules: tuple[ModuleAnswer, ...]


@dataclass(frozen=True)
class ScoredItem:
    """A matrix A or B row with its effective score.

    Attributes:
        id: Item id.
        title: Item title.
        scope: Item scope.
        score: Effective score 0..2.
        evidence: Evidence text (prefixed with the module when it came from one).
        answered: Whether any answer covered the item.
        source: Provenance of the item itself.
        modules: Modules scoring the item at 1 or more (module-scope factors only).
        threshold_source: Provenance of an item-specific cut-off that differs from the
            item's, else ``None``.
    """

    id: str
    title: str
    scope: str
    score: int
    evidence: str
    answered: bool
    source: Source
    modules: tuple[str, ...] = ()
    threshold_source: Source | None = None


@dataclass(frozen=True)
class GateResult:
    """A matrix C row.

    Attributes:
        id: Gate id.
        title: Gate title.
        passed: Whether the gate passes (unanswered gates fail).
        evidence: Evidence text.
        answered: Whether the gate was answered.
        source: Provenance of the gate itself.
        threshold_source: Provenance of a gate-specific cut-off that differs from the
            gate's, else ``None``.
    """

    id: str
    title: str
    passed: bool
    evidence: str
    answered: bool
    source: Source
    threshold_source: Source | None = None


@dataclass(frozen=True)
class HeavyOperation:
    """The book's heavy-operation exception and whether it applies.

    Attributes:
        applies: ``True``/``False`` as answered, ``None`` when unanswered.
        note: The exception, paraphrased.
        source: Always ``book``.
    """

    applies: bool | None
    note: str = HEAVY_OPERATION_NOTE
    source: Source = "book"


@dataclass(frozen=True)
class ModuleRank:
    """One row of the extraction ranking.

    Attributes:
        rank: 1-based position.
        name: Module name.
        factor_sum: Sum of the module's ``MS2``..``MS5`` scores.
        chatty_with: Chatty partners (symmetric).
        score: ``factor_sum - len(chatty_with)``.
        candidate: Whether the module is worth extracting (a factor and a positive score).
        triggered: Factors scoring 1 or more for this module.
        note: Why it ranks where it does.
    """

    rank: int
    name: str
    factor_sum: int
    chatty_with: tuple[str, ...]
    score: int
    candidate: bool
    triggered: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class Verdict:
    """The deployment decision with everything needed to explain and revisit it.

    Attributes:
        verdict: One of :data:`VERDICTS`.
        label: Human-readable verdict.
        book_rule: The book's rule, always stated.
        reasons: Why, each tagged ``book`` or ``plugin-default``.
        factors: Matrix A with effective scores.
        factors_present: Factors scoring 1 or more.
        counter_forces: Matrix B (always listed).
        strong_counter_forces: Counter-forces scoring 2 (MM2 excluded under the exception).
        readiness: Matrix C.
        readiness_pct: Share of gates passing, in percent.
        heavy_operation: The heavy-operation exception (always stated).
        revisit_triggers: When to run the decision again.
        extraction_candidates: Per-module ranking.
        warnings: Things to double-check.
        thresholds: Thresholds applied, with provenance.
        unanswered: Answer keys nobody provided.
    """

    verdict: str
    label: str
    book_rule: str
    reasons: tuple[Reason, ...]
    factors: tuple[ScoredItem, ...]
    factors_present: int
    counter_forces: tuple[ScoredItem, ...]
    strong_counter_forces: int
    readiness: tuple[GateResult, ...]
    readiness_pct: float
    heavy_operation: HeavyOperation
    revisit_triggers: tuple[str, ...]
    extraction_candidates: tuple[ModuleRank, ...]
    warnings: tuple[str, ...]
    thresholds: tuple[Threshold, ...]
    unanswered: tuple[str, ...]


# --------------------------------------------------------------------------- parsing


def _scores(raw: object) -> Mapping[str, Score]:
    """Convert a validated ``{id: answer}`` object into scores.

    Args:
        raw: Mapping of ids to answers, or ``None``.

    Returns:
        Read-only mapping of id to :class:`Score`.
    """
    entries = cast(Mapping[str, object], raw or {})
    return MappingProxyType({k: Score(*score_and_evidence(v)) for k, v in entries.items()})


def _modules(raw: object) -> tuple[ModuleAnswer, ...]:
    """Convert validated module answers and check their cross-references.

    Args:
        raw: List of module objects, or ``None``.

    Returns:
        Module answers in input order.

    Raises:
        AnswersError: For duplicate names, self references or unknown chatty partners.
    """
    items = cast(Sequence[Mapping[str, object]], raw or ())
    names = [str(m["name"]).strip() for m in items]
    problems = [f"duplicate module name {n!r}" for i, n in enumerate(names) if n in names[:i]]
    known = frozenset(names)
    modules: list[ModuleAnswer] = []
    for name, item in zip(names, items, strict=True):
        partners = tuple(str(p).strip() for p in cast(Sequence[str], item.get("chatty_with", ())))
        problems += [f"module {name!r} lists itself in chatty_with" for p in partners if p == name]
        problems += [
            f"module {name!r}: chatty_with names unknown module {p!r}"
            for p in partners
            if p not in known
        ]
        modules.append(ModuleAnswer(name, _scores(item.get("factors")), partners))
    if problems:
        raise AnswersError("deployment", problems)
    return tuple(modules)


def parse_answers(raw: object) -> DeploymentAnswers:
    """Validate decoded answers JSON and convert it into :class:`DeploymentAnswers`.

    Args:
        raw: Decoded JSON (see ``schemas.DEPLOYMENT_ANSWERS_SCHEMA``).

    Returns:
        The parsed answers.

    Raises:
        AnswersError: When the answers break the schema or reference unknown modules.
    """
    data = require_valid(raw, DEPLOYMENT_ANSWERS_SCHEMA, what="deployment")
    heavy = data.get("heavy_operations")
    return DeploymentAnswers(
        factors=_scores(data.get("factors")),
        counter_forces=_scores(data.get("counter_forces")),
        readiness=_scores(data.get("readiness")),
        heavy_operations=heavy if isinstance(heavy, bool) else None,
        modules=_modules(data.get("modules")),
    )


# --------------------------------------------------------------------------- matrices


def _effective_factor(item: CatalogueItem, answers: DeploymentAnswers) -> ScoredItem:
    """Combine the system answer with module answers (a module lifts the system score).

    Args:
        item: Matrix A row.
        answers: Parsed answers.

    Returns:
        The row with its effective score and the best available evidence.
    """
    contributions: list[tuple[int, str]] = []
    system = answers.factors.get(item.id)
    if system is not None:
        contributions.append((system.value, system.evidence))
    scoring: list[str] = []
    for module in answers.modules:
        own = module.factors.get(item.id)
        if own is None:
            continue
        evidence = f"module {module.name}: {own.evidence}" if own.evidence else ""
        contributions.append((own.value, evidence))
        if own.value:
            scoring.append(module.name)
    best = max((value for value, _ in contributions), default=0)
    evidence = next((e for v, e in contributions if v == best and e), "")
    return ScoredItem(
        item.id,
        item.title,
        item.scope,
        best,
        evidence,
        bool(contributions),
        item.source,
        tuple(scoring),
        item.threshold_source,
    )


def _counter_force(item: CatalogueItem, answers: DeploymentAnswers) -> ScoredItem:
    """Score one counter-force, applying the heavy-operation exception to MM2.

    Args:
        item: Matrix B row.
        answers: Parsed answers.

    Returns:
        The scored row.
    """
    given = answers.counter_forces.get(item.id)
    value, evidence = (given.value, given.evidence) if given else (0, "")
    if item.id == "MM2" and answers.heavy_operations:
        # Book Step 4: average numbers do not hold when operations are long and heavy.
        value, evidence = 0, "ignored: heavy-operation exception applies"
    return ScoredItem(
        item.id,
        item.title,
        item.scope,
        value,
        evidence,
        given is not None,
        item.source,
        threshold_source=item.threshold_source,
    )


def _gate(item: CatalogueItem, answers: DeploymentAnswers) -> GateResult:
    """Read one readiness gate (unanswered gates fail).

    Args:
        item: Matrix C row.
        answers: Parsed answers.

    Returns:
        The gate result.
    """
    given = answers.readiness.get(item.id)
    passed, evidence = (bool(given.value), given.evidence) if given else (False, "")
    return GateResult(
        item.id, item.title, passed, evidence, given is not None, item.source, item.threshold_source
    )


def _partners(modules: Sequence[ModuleAnswer]) -> Mapping[str, tuple[str, ...]]:
    """Make chattiness symmetric: if A is chatty with B, B is chatty with A.

    Args:
        modules: Module answers.

    Returns:
        Module name to sorted chatty partners.
    """
    pairs: dict[str, set[str]] = {m.name: set() for m in modules}
    for module in modules:
        for partner in module.chatty_with:
            pairs[module.name].add(partner)
            pairs.setdefault(partner, set()).add(module.name)
    return {name: tuple(sorted(found)) for name, found in pairs.items()}


def _module_note(triggered: Sequence[str], partners: Sequence[str]) -> str:
    """Explain a module's place in the ranking.

    Args:
        triggered: Factors the module triggers.
        partners: Its chatty partners.

    Returns:
        One short sentence.
    """
    parts = [f"triggers {', '.join(triggered)}" if triggered else "no module-scope factor present"]
    if partners:
        parts.append(
            f"chatty with {', '.join(partners)}: merge close, chatty modules rather than "
            "split them (book)"
        )
    return "; ".join(parts)


def rank_modules(modules: Iterable[ModuleAnswer]) -> tuple[ModuleRank, ...]:
    """Rank extraction candidates: module-scope factor sum minus chatty partners.

    Ordering is deterministic and independent of input order: score (desc), factor sum
    (desc), then name.

    Args:
        modules: Module answers.

    Returns:
        Ranked modules (all of them; ``candidate`` marks the ones worth extracting).
    """
    items = tuple(modules)
    partners = _partners(items)
    rows = []
    for module in items:
        triggered = tuple(f for f in MODULE_FACTOR_IDS if module.factors.get(f, Score(0)).value)
        total = sum(s.value for k, s in module.factors.items() if k in MODULE_FACTOR_IDS)
        chatty = partners[module.name]
        rows.append((module.name, total, chatty, total - len(chatty), triggered))
    rows.sort(key=lambda r: (-r[3], -r[1], r[0]))
    return tuple(
        ModuleRank(
            rank=i,
            name=name,
            factor_sum=total,
            chatty_with=chatty,
            score=value,
            candidate=total >= 1 and value > 0,
            triggered=triggered,
            note=_module_note(triggered, chatty),
        )
        for i, (name, total, chatty, value, triggered) in enumerate(rows, 1)
    )


# --------------------------------------------------------------------------- verdict

_PREPARE = Reason(
    "Prepare inside the monolith: route module events through an external broker, add "
    "outbox, inbox and a dead-letter queue, put an API gateway in front, then re-review "
    "(book, Step 4 modular monolith).",
)


@dataclass(frozen=True)
class Tally:
    """The counts the verdict rule needs (input of :func:`classify`).

    Attributes:
        factors_present: Matrix A factors scoring 1 or more.
        ms1: Effective score of MS1 (known numbers).
        ms6: Effective score of MS6 (number of teams).
        strong_counter_forces: Matrix B counter-forces scoring 2.
        gates_passed: Matrix C gates passing.
        gates_total: Number of gates.
    """

    factors_present: int = 0
    ms1: int = 0
    ms6: int = 0
    strong_counter_forces: int = 0
    gates_passed: int = 0
    gates_total: int = len(GATE_IDS)


def classify(tally: Tally) -> tuple[str, tuple[Reason, ...]]:
    """Apply the verdict rule (book rule plus plugin thresholds), most cautious first.

    Args:
        tally: Counts from the three matrices.

    Returns:
        ``(verdict, reasons)``.
    """
    factors_present = tally.factors_present
    strong_counter_forces = tally.strong_counter_forces
    gates_passed, gates_total = tally.gates_passed, tally.gates_total
    pct = 100.0 * gates_passed / gates_total
    count = Reason(
        f"{factors_present} of 6 factors present; the book's rule needs at least "
        f"{MIN_FACTORS} before extraction may pay off."
    )
    if factors_present < MIN_FACTORS:
        return "single-unit", (
            count,
            Reason(
                "Stay with one deployment unit: keep modules separated (public APIs, a "
                "schema per module) so a later extraction stays cheap (book, Step 4)."
            ),
        )
    if strong_counter_forces >= STRONG_COUNTER_FORCES or pct < READINESS_LOW:
        why = []
        if strong_counter_forces >= STRONG_COUNTER_FORCES:
            why.append(
                Reason(
                    f"{strong_counter_forces} counter-force(s) scored 2 (threshold "
                    f"{STRONG_COUNTER_FORCES}): the monolith stays for now.",
                    "plugin-default",
                )
            )
        if pct < READINESS_LOW:
            why.append(
                Reason(
                    f"readiness {pct:g}% is below {READINESS_LOW:g}%: distribution "
                    "prerequisites are missing.",
                    "plugin-default",
                )
            )
        return "monolith-prepare-to-extract", (count, *why, _PREPARE)
    if (
        tally.ms1 == 2
        and tally.ms6 == 2
        and factors_present >= MICROSERVICES_MIN_FACTORS
        and gates_passed == gates_total
    ):
        return "microservices", (
            count,
            Reason(
                "Measured numbers (MS1 = 2), several teams (MS6 = 2), at least "
                f"{MICROSERVICES_MIN_FACTORS} factors and every readiness gate passing.",
                "plugin-default",
            ),
        )
    if pct >= READINESS_EXTRACT:
        return "extract-triggering-modules", (
            count,
            Reason(
                f"readiness {pct:g}% reaches {READINESS_EXTRACT:g}%: extract only the "
                "modules that triggered the factors.",
                "plugin-default",
            ),
            Reason("Extract one module at a time, part by part (book, Steps 4 and 7)."),
        )
    return "monolith-prepare-to-extract", (
        count,
        Reason(
            f"readiness {pct:g}% is between {READINESS_LOW:g}% and {READINESS_EXTRACT:g}%: "
            "close the failing gates before extracting.",
            "plugin-default",
        ),
        _PREPARE,
    )


def _revisit_triggers(
    verdict: str,
    factors: Sequence[ScoredItem],
    counter_forces: Sequence[ScoredItem],
    gates: Sequence[GateResult],
) -> tuple[str, ...]:
    """List the conditions that should reopen the decision.

    Args:
        verdict: The verdict.
        factors: Matrix A rows.
        counter_forces: Matrix B rows.
        gates: Matrix C rows.

    Returns:
        Trigger sentences: absent factors, then (when preparing) failing gates and strong
        counter-forces, then the book's general triggers.
    """
    triggers = [
        f"{f.id} {f.title}: {_FACTOR_BY_ID[f.id].strong_when}" for f in factors if not f.score
    ]
    if verdict == "monolith-prepare-to-extract":
        triggers += [f"{g.id} {g.title} passes" for g in gates if not g.passed]
        triggers += [f"{c.id} {c.title} no longer holds" for c in counter_forces if c.score == 2]
    triggers.append("Numbers, team count or change cadence shift: re-score the factors (book).")
    triggers.append(
        "Deploys keep getting slower, several teams contend over one codebase, or one "
        "module's failures take down unrelated areas (book, Step 4)."
    )
    return tuple(triggers)


def _unanswered(answers: DeploymentAnswers, factors: Sequence[ScoredItem]) -> tuple[str, ...]:
    """List answer keys nobody provided.

    Args:
        answers: Parsed answers.
        factors: Effective matrix A rows (module answers count).

    Returns:
        Dotted keys.
    """
    missing = [f"factors.{f.id}" for f in factors if not f.answered]
    missing += [f"counter_forces.{i}" for i in COUNTER_FORCE_IDS if i not in answers.counter_forces]
    missing += [f"readiness.{i}" for i in GATE_IDS if i not in answers.readiness]
    if answers.heavy_operations is None:
        missing.append("heavy_operations")
    if not answers.modules:
        missing.append("modules")
    return tuple(missing)


def _warnings(
    verdict: str,
    answers: DeploymentAnswers,
    factors: Sequence[ScoredItem],
    gates: Sequence[GateResult],
    ranking: Sequence[ModuleRank],
) -> tuple[str, ...]:
    """Collect cautions about the inputs and the verdict.

    Args:
        verdict: The verdict.
        answers: Parsed answers.
        factors: Matrix A rows.
        gates: Matrix C rows.
        ranking: Extraction ranking.

    Returns:
        Warning sentences.
    """
    warnings: list[str] = []
    bare = [f.id for f in factors if f.score and not f.evidence]
    if bare:
        warnings.append(
            f"{', '.join(bare)} scored without evidence: add the numbers behind them before "
            "acting (book: decide with numbers)."
        )
    unanswered = sum(1 for g in gates if not g.answered)
    if unanswered:
        warnings.append(f"{unanswered} readiness gate(s) unanswered and counted as failing.")
    if answers.heavy_operations:
        warnings.append(
            "Heavy operations reported: a single unit may not fit them; score MS2/MS4 for the "
            "module that runs them and consider moving just that work out."
        )
    if verdict == "microservices":
        warnings.append(
            "Early boundaries churn in the first weeks and months: expect to merge and split "
            "services (book, Step 7)."
        )
    if verdict == "extract-triggering-modules" and not any(m.candidate for m in ranking):
        warnings.append("No module scores as a candidate: list modules with their factors.")
    return tuple(warnings)


def score(answers: Mapping[str, object] | DeploymentAnswers) -> Verdict:
    """Score matrices A, B and C and explain the deployment verdict.

    Args:
        answers: Decoded answers JSON or already parsed :class:`DeploymentAnswers`.

    Returns:
        The verdict with reasons, the three matrices, triggers and the module ranking.

    Raises:
        AnswersError: When raw answers are invalid.
    """
    parsed = answers if isinstance(answers, DeploymentAnswers) else parse_answers(answers)
    factors = tuple(_effective_factor(i, parsed) for i in FACTORS)
    counter_forces = tuple(_counter_force(i, parsed) for i in COUNTER_FORCES)
    gates = tuple(_gate(i, parsed) for i in GATES)
    present = sum(1 for f in factors if f.score >= 1)
    strong = sum(1 for c in counter_forces if c.score == 2)
    passed = sum(1 for g in gates if g.passed)
    by_id = {f.id: f.score for f in factors}
    verdict, reasons = classify(
        Tally(present, by_id["MS1"], by_id["MS6"], strong, passed, len(gates))
    )
    ranking = rank_modules(parsed.modules)
    candidates = [m.name for m in ranking if m.candidate]
    if verdict == "extract-triggering-modules" and candidates:
        reasons = (*reasons, Reason(f"Candidates, best first: {', '.join(candidates)}."))
    return Verdict(
        verdict=verdict,
        label=VERDICT_LABELS[verdict],
        book_rule=BOOK_RULE,
        reasons=reasons,
        factors=factors,
        factors_present=present,
        counter_forces=counter_forces,
        strong_counter_forces=strong,
        readiness=gates,
        readiness_pct=round(100.0 * passed / len(gates), 1),
        heavy_operation=HeavyOperation(parsed.heavy_operations),
        revisit_triggers=_revisit_triggers(verdict, factors, counter_forces, gates),
        extraction_candidates=ranking,
        warnings=_warnings(verdict, parsed, factors, gates, ranking),
        thresholds=THRESHOLDS,
        unanswered=_unanswered(parsed, factors),
    )

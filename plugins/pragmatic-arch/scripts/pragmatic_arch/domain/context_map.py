"""Context-map model: parse, normalise and serialise ``context-map.json`` (Book Step 2).

The same JSON shape is used by ``docs/architecture/domain/context-map.json`` and by the
``pragmatic-arch domain`` block of SPEC v1.1 section D, extended with strategic
classification (Core Domain Chart), Bounded Context Canvas fields and per-side
integration patterns::

    {
      "processes":  [{"name": "Patient treatment", "criticality": "critical|normal"}],
      "subdomains": [{"name": "Patient Treatment",
                      "classification": "core|supporting|generic",
                      "decision": "build|buy|outsource",
                      "chart": {"current":   {"differentiation": 0.9, "complexity": "high"},
                                "predicted": {"differentiation": "medium", "complexity": "high",
                                              "classification": "supporting",
                                              "horizon_months": 12, "rationale": "..."}}}],
      "contexts":   [{"name": "Patient Treatment", "subdomain": "Patient Treatment",
                      "complexity": "crud|complicated|complex",
                      "canvas": {"purpose": "...", "roles": ["execution"],
                                 "business_model": ["revenue"], "evolution": "custom-built"},
                      "team": "clinical", "merge_rationale": "", "big_ball_of_mud": false}],
      "external_systems": [{"name": "National Prescription Registry", "kind": "government"}],
      "relations":  [{"upstream": "National Prescription Registry",
                      "downstream": "Drug Prescription",
                      "pattern": ["open-host-service", "anticorruption-layer"],
                      "upstream_patterns": [], "downstream_patterns": [],
                      "interactions": ["Send prescription copy"],
                      "translation_exempt_reason": ""},
                     {"between": ["A", "B"], "pattern": "partnership"}]
    }

Chart coordinates are numbers in ``[0, 1]`` or ``low``/``medium``/``high``. Patterns
are the DDD Crew context-mapping catalogue the book recommends (open-host-service,
published-language, conformist, anticorruption-layer, customer-supplier, partnership,
shared-kernel, separate-ways, big-ball-of-mud) plus the side halves ``customer`` and
``supplier``; abbreviations such as ``OHS``/``ACL``/``CF`` are accepted.

:func:`parse_map` never raises: schema problems are returned as :class:`Problem`
records (turned into ``CTX-`` findings by ``context_map_lint``) and the offending item
or value is dropped, so validation and rendering continue on the rest.

Examples:
    >>> model, problems = parse_map({"processes": [], "subdomains": [],
    ...     "contexts": [{"name": "Billing"}], "relations": []})
    >>> model.contexts[0].name, problems
    ('Billing', ())
    >>> normalise_pattern("ACL")
    'anticorruption-layer'
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

CLASSIFICATIONS: tuple[str, ...] = ("core", "supporting", "generic")
DECISIONS: tuple[str, ...] = ("build", "buy", "outsource")
COMPLEXITIES: tuple[str, ...] = ("crud", "complicated", "complex")
CRITICALITIES: tuple[str, ...] = ("critical", "normal")
LEVELS: tuple[str, ...] = ("low", "medium", "high")
EXTERNAL_KINDS: tuple[str, ...] = ("third-party", "legacy", "government", "saas", "other")
ROLES: tuple[str, ...] = (
    "analysis",
    "enforcer",
    "funnel",
    "execution",
    "engagement",
    "gateway",
    "draft",
    "other",
)
BUSINESS_MODELS: tuple[str, ...] = (
    "revenue",
    "engagement",
    "reputation",
    "compliance",
    "cost-reduction",
    "other",
)
EVOLUTIONS: tuple[str, ...] = ("genesis", "custom-built", "product", "commodity")
_CANVAS_VOCABULARIES = (ROLES, BUSINESS_MODELS, EVOLUTIONS)
REQUIRED_KEYS: tuple[str, ...] = ("processes", "subdomains", "contexts", "relations")
"""Top-level keys of the SPEC v1.1 ``domain`` block (``external_systems`` is optional)."""

_ALIASES: Mapping[str, str] = MappingProxyType(
    {"simple": "crud", "med": "medium", "mid": "medium", "thirdparty": "third-party"}
)


@dataclass(frozen=True)
class PatternInfo:
    """One context-mapping pattern.

    Attributes:
        key: Canonical kebab-case name.
        abbrev: Badge shown on diagrams.
        title: Display title.
        side: ``upstream``, ``downstream``, ``pair`` (customer-supplier), ``symmetric``
            (partnership, shared kernel, separate ways) or ``marker`` (big ball of mud).
    """

    key: str
    abbrev: str
    title: str
    side: str


PATTERNS: Mapping[str, PatternInfo] = MappingProxyType(
    {
        info.key: info
        for info in (
            PatternInfo("open-host-service", "OHS", "Open Host Service", "upstream"),
            PatternInfo("published-language", "PL", "Published Language", "upstream"),
            PatternInfo("supplier", "SUP", "Supplier", "upstream"),
            PatternInfo("conformist", "CF", "Conformist", "downstream"),
            PatternInfo("anticorruption-layer", "ACL", "Anticorruption Layer", "downstream"),
            PatternInfo("customer", "CUS", "Customer", "downstream"),
            PatternInfo("customer-supplier", "C/S", "Customer/Supplier", "pair"),
            PatternInfo("partnership", "Partnership", "Partnership", "symmetric"),
            PatternInfo("shared-kernel", "SK", "Shared Kernel", "symmetric"),
            PatternInfo("separate-ways", "SW", "Separate Ways", "symmetric"),
            PatternInfo("big-ball-of-mud", "BBoM", "Big Ball of Mud", "marker"),
        )
    }
)
"""Context-mapping patterns (DDD Crew cheat sheet, as referenced by the book)."""

PATTERN_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "ohs": "open-host-service",
        "open-host": "open-host-service",
        "pl": "published-language",
        "sup": "supplier",
        "cf": "conformist",
        "acl": "anticorruption-layer",
        "anti-corruption-layer": "anticorruption-layer",
        "cus": "customer",
        "cs": "customer-supplier",
        "c-s": "customer-supplier",
        "cus-sup": "customer-supplier",
        "partner": "partnership",
        "sk": "shared-kernel",
        "sw": "separate-ways",
        "bbom": "big-ball-of-mud",
    }
)
"""Abbreviations and spelling variants accepted for :data:`PATTERNS`."""

Coord = float | str
"""Core Domain Chart coordinate: a number in ``[0, 1]`` or ``low``/``medium``/``high``."""


@dataclass(frozen=True)
class Problem:
    """A schema problem found while parsing (becomes a ``CTX-`` finding).

    Attributes:
        pointer: Location such as ``contexts[2].complexity``.
        message: Human-readable description including the pointer.
        rule_id: ``CTX-SCHEMA``, ``CTX-MISSING-KEY``, ``CTX-INVALID-VALUE`` or
            ``CTX-CANVAS-VALUE``.
        anchor: Text used to locate the line in the source (a name or value).
    """

    pointer: str
    message: str
    rule_id: str
    anchor: str = ""


@dataclass(frozen=True)
class ChartPosition:
    """A position on the Core Domain Chart (x = differentiation, y = model complexity).

    Attributes:
        differentiation: Business differentiation.
        complexity: Model complexity.
        classification: Explicit classification (predicted positions only).
        horizon_months: Prediction horizon.
        rationale: Why the position is expected.
    """

    differentiation: Coord | None = None
    complexity: Coord | None = None
    classification: str | None = None
    horizon_months: int | None = None
    rationale: str = ""


@dataclass(frozen=True)
class Process:
    """A business process from the kickoff list.

    Attributes:
        name: Process name.
        criticality: ``critical`` or ``normal``.
    """

    name: str
    criticality: str = "normal"


@dataclass(frozen=True)
class Subdomain:
    """A subdomain with its strategic classification and sourcing decision.

    Attributes:
        name: Subdomain name.
        classification: ``core``, ``supporting`` or ``generic``.
        decision: ``build``, ``buy`` or ``outsource``.
        current: Current Core Domain Chart position.
        predicted: Predicted position (with optional explicit classification).
    """

    name: str
    classification: str | None = None
    decision: str | None = None
    current: ChartPosition | None = None
    predicted: ChartPosition | None = None


@dataclass(frozen=True)
class BoundedContext:
    """A bounded context with its Bounded Context Canvas essentials.

    Attributes:
        name: Context name.
        subdomains: Subdomains it implements (1:1 by default).
        complexity: ``crud``, ``complicated`` or ``complex``.
        purpose: Canvas purpose (why the context must exist).
        teams: Owning team(s).
        merge_rationale: Why several subdomains share this context.
        roles: Canvas domain roles.
        business_model: Canvas business-model values.
        evolution: Canvas evolution stage.
        big_ball_of_mud: Marks a legacy region to fence off.
    """

    name: str
    subdomains: tuple[str, ...] = ()
    complexity: str | None = None
    purpose: str = ""
    teams: tuple[str, ...] = ()
    merge_rationale: str = ""
    roles: tuple[str, ...] = ()
    business_model: tuple[str, ...] = ()
    evolution: str | None = None
    big_ball_of_mud: bool = False


@dataclass(frozen=True)
class ExternalSystem:
    """A system outside the team's control that appears on the map.

    Attributes:
        name: System name.
        kind: ``third-party``, ``legacy``, ``government``, ``saas`` or ``other``.
    """

    name: str
    kind: str | None = None


@dataclass(frozen=True)
class Relation:
    """An edge of the context map.

    Attributes:
        upstream: Source of truth (first name of ``between`` for symmetric edges).
        downstream: Dependent consumer (second name of ``between``).
        patterns: Patterns given without a side (side inferred per pattern).
        upstream_patterns: Patterns declared on the upstream side.
        downstream_patterns: Patterns declared on the downstream side.
        symmetric: Declared with ``between`` (no upstream/downstream).
        interactions: Messages exchanged (``kind: name``).
        translation_exempt_reason: Why a conformist cannot translate (e.g. regulation).
    """

    upstream: str
    downstream: str
    patterns: tuple[str, ...] = ()
    upstream_patterns: tuple[str, ...] = ()
    downstream_patterns: tuple[str, ...] = ()
    symmetric: bool = False
    interactions: tuple[str, ...] = ()
    translation_exempt_reason: str = ""

    @property
    def all_patterns(self) -> frozenset[str]:
        """Return every pattern on the edge, whatever side it was declared on.

        Returns:
            Canonical pattern names.
        """
        return frozenset(self.patterns + self.upstream_patterns + self.downstream_patterns)

    @property
    def is_symmetric(self) -> bool:
        """Tell whether the edge is symmetric (``between`` or a symmetric pattern).

        Returns:
            ``True`` for partnership, shared kernel, separate ways or ``between`` edges.
        """
        return self.symmetric or any(PATTERNS[p].side == "symmetric" for p in self.all_patterns)


@dataclass(frozen=True)
class ContextMap:
    """The whole strategic map.

    Attributes:
        processes: Kickoff processes.
        subdomains: Subdomains.
        contexts: Bounded contexts.
        external_systems: External systems.
        relations: Edges.
    """

    processes: tuple[Process, ...] = ()
    subdomains: tuple[Subdomain, ...] = ()
    contexts: tuple[BoundedContext, ...] = ()
    external_systems: tuple[ExternalSystem, ...] = ()
    relations: tuple[Relation, ...] = ()

    def kind_of(self, name: str) -> str | None:
        """Tell whether a relation endpoint is a context or an external system.

        Args:
            name: Endpoint name.

        Returns:
            ``context``, ``external`` or ``None`` when unknown.
        """
        if any(c.name == name for c in self.contexts):
            return "context"
        if any(e.name == name for e in self.external_systems):
            return "external"
        return None


EMPTY_MAP = ContextMap()
"""Map returned when the input is not a JSON object."""


# --------------------------------------------------------------------------- vocabulary


def _canonical(raw: str) -> str:
    """Lowercase and kebab-case a vocabulary word, then apply aliases.

    Args:
        raw: Raw value.

    Returns:
        Canonical spelling.
    """
    key = re.sub(r"[\s_/]+", "-", raw.strip().lower())
    return _ALIASES.get(key, key)


def normalise_pattern(raw: str) -> str | None:
    """Map a pattern name or abbreviation to its canonical key.

    Args:
        raw: Pattern as written (``OHS``, ``Anti-corruption layer`` ...).

    Returns:
        Canonical key, or ``None`` when unknown.
    """
    key = _canonical(raw)
    return key if key in PATTERNS else PATTERN_ALIASES.get(key)


def level_of(coord: Coord | None) -> str | None:
    """Bucket a chart coordinate into ``low``/``medium``/``high`` (thirds of ``[0, 1]``).

    Args:
        coord: Coordinate.

    Returns:
        Level, or ``None`` when unknown.
    """
    if coord is None or isinstance(coord, str):
        return coord
    if coord < 1 / 3:
        return "low"
    return "medium" if coord < 2 / 3 else "high"


def region(position: ChartPosition | None) -> str | None:
    """Return the Core Domain Chart region of a position (02b chart rule).

    Generic = low differentiation; Core = high differentiation and high complexity;
    Supporting = everything else.

    Args:
        position: Chart position.

    Returns:
        ``core``, ``supporting``, ``generic`` or ``None`` when undecidable.
    """
    if position is None:
        return None
    diff, cx = level_of(position.differentiation), level_of(position.complexity)
    if diff is None:
        return None
    if diff == "low":
        return "generic"
    if diff == "high" and cx in (None, "high"):
        return "core" if cx else None
    return "supporting"


def side_badges(relation: Relation) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split an edge's patterns into upstream and downstream badges.

    Args:
        relation: Edge.

    Returns:
        ``(upstream badges, downstream badges)`` in declaration order, deduplicated.
    """
    up: list[str] = []
    down: list[str] = []
    for key in relation.patterns + relation.upstream_patterns + relation.downstream_patterns:
        info = PATTERNS[key]
        if info.side in ("upstream", "marker"):
            up.append(info.abbrev)
        elif info.side == "downstream":
            down.append(info.abbrev)
        elif info.side == "pair":
            up.append(PATTERNS["supplier"].abbrev)
            down.append(PATTERNS["customer"].abbrev)
    return tuple(dict.fromkeys(up)), tuple(dict.fromkeys(down))


# --------------------------------------------------------------------------- parsing


class _Problems:
    """Collector of parse problems (a local accumulator, never shared)."""

    def __init__(self) -> None:
        """Start empty."""
        self.items: list[Problem] = []

    def add(
        self, pointer: str, message: str, rule_id: str = "CTX-SCHEMA", anchor: str = ""
    ) -> None:
        """Record a problem.

        Args:
            pointer: Location in the document.
            message: Description (prefixed with the pointer).
            rule_id: Rule id.
            anchor: Text locating the line.
        """
        self.items.append(Problem(pointer, f"{pointer} {message}", rule_id, anchor))

    def missing(self, key: str) -> None:
        """Record a missing required top-level key.

        Args:
            key: The key.
        """
        self.items.append(Problem(key, f"missing required key {key!r}", "CTX-MISSING-KEY", key))


def _choice(
    item: Mapping[str, object],
    key: str,
    choices: Sequence[str],
    where: str,
    problems: _Problems,
) -> str | None:
    """Read an optional vocabulary value.

    Invalid canvas values are reported as ``CTX-CANVAS-VALUE`` (low), everything else
    as ``CTX-INVALID-VALUE``.

    Args:
        item: Object.
        key: Key.
        choices: Allowed canonical values.
        where: Pointer of ``item``.
        problems: Collector.

    Returns:
        Canonical value or ``None`` (missing or invalid).
    """
    raw = item.get(key)
    if raw is None:
        return None
    value = _canonical(raw) if isinstance(raw, str) else None
    if value in choices:
        return value
    rule_id = "CTX-CANVAS-VALUE" if choices in _CANVAS_VOCABULARIES else "CTX-INVALID-VALUE"
    problems.add(
        f"{where}.{key}:",
        f"{json.dumps(raw)} is not one of {', '.join(choices)}",
        rule_id,
        str(raw),
    )
    return None


def _text(item: Mapping[str, object], key: str, where: str, problems: _Problems) -> str:
    """Read an optional free-text value.

    Args:
        item: Object.
        key: Key.
        where: Pointer of ``item``.
        problems: Collector.

    Returns:
        Stripped text (empty when missing or invalid).
    """
    raw = item.get(key)
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.strip()
    problems.add(f"{where}.{key}", "must be a string", anchor=key)
    return ""


def _names(raw: object, pointer: str, problems: _Problems) -> tuple[str, ...]:
    """Read a string or a list of strings.

    Args:
        raw: Value (``None`` means empty).
        pointer: Location.
        problems: Collector.

    Returns:
        Non-empty stripped strings.
    """
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    if isinstance(raw, list) and all(isinstance(v, str) for v in raw):
        return tuple(v.strip() for v in raw if v.strip())
    problems.add(
        pointer, "must be a string or a list of strings", anchor=pointer.rsplit(".", maxsplit=1)[-1]
    )
    return ()


def _choices(
    raw: object, pointer: str, choices: Sequence[str], problems: _Problems
) -> tuple[str, ...]:
    """Read a list of canvas vocabulary values (invalid ones are dropped).

    Args:
        raw: Value.
        pointer: Location.
        choices: Allowed canonical values.
        problems: Collector.

    Returns:
        Valid canonical values, deduplicated.
    """
    kept: list[str] = []
    for name in _names(raw, pointer, problems):
        value = _canonical(name)
        if value in choices:
            kept.append(value)
        else:
            problems.add(
                f"{pointer}:",
                f"{json.dumps(name)} is not one of {', '.join(choices)}",
                "CTX-CANVAS-VALUE",
                name,
            )
    return tuple(dict.fromkeys(kept))


def _coord(raw: object, pointer: str, problems: _Problems) -> Coord | None:
    """Read a chart coordinate.

    Args:
        raw: Value.
        pointer: Location.
        problems: Collector.

    Returns:
        Float in ``[0, 1]``, a level, or ``None``.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and 0 <= raw <= 1:
        return float(raw)
    if isinstance(raw, str) and _canonical(raw) in LEVELS:
        return _canonical(raw)
    problems.add(
        f"{pointer}:",
        f"{json.dumps(raw)} is not a number in [0, 1] or low/medium/high",
        "CTX-INVALID-VALUE",
        str(raw),
    )
    return None


def _horizon(raw: object, pointer: str, problems: _Problems) -> int | None:
    """Read a prediction horizon in months.

    Args:
        raw: Value.
        pointer: Location.
        problems: Collector.

    Returns:
        Non-negative integer or ``None``.
    """
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    problems.add(
        f"{pointer}:",
        f"{json.dumps(raw)} must be a whole number of months >= 0",
        "CTX-INVALID-VALUE",
        str(raw),
    )
    return None


def _position(raw: object, pointer: str, problems: _Problems) -> ChartPosition | None:
    """Read one chart position.

    Args:
        raw: Value.
        pointer: Location.
        problems: Collector.

    Returns:
        The position, or ``None`` when missing or not an object.
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        problems.add(pointer, "must be an object", anchor=pointer.rsplit(".", maxsplit=1)[-1])
        return None
    diff = raw.get("differentiation", raw.get("business_differentiation"))
    cx = raw.get("complexity", raw.get("model_complexity"))
    return ChartPosition(
        _coord(diff, f"{pointer}.differentiation", problems),
        _coord(cx, f"{pointer}.complexity", problems),
        _choice(raw, "classification", CLASSIFICATIONS, pointer, problems),
        _horizon(raw.get("horizon_months"), f"{pointer}.horizon_months", problems),
        _text(raw, "rationale", pointer, problems),
    )


def _subdomain(item: Mapping[str, object], name: str, where: str, problems: _Problems) -> Subdomain:
    """Build a subdomain.

    Args:
        item: Raw object.
        name: Validated name.
        where: Pointer.
        problems: Collector.

    Returns:
        The subdomain.
    """
    chart = item.get("chart")
    current = predicted = None
    if isinstance(chart, Mapping):
        current = _position(chart.get("current"), f"{where}.chart.current", problems)
        predicted = _position(chart.get("predicted"), f"{where}.chart.predicted", problems)
    elif chart is not None:
        problems.add(f"{where}.chart", "must be an object", anchor="chart")
    return Subdomain(
        name,
        _choice(item, "classification", CLASSIFICATIONS, where, problems),
        _choice(item, "decision", DECISIONS, where, problems),
        current,
        predicted,
    )


def _canvas(item: Mapping[str, object], where: str, problems: _Problems) -> Mapping[str, object]:
    """Return the canvas object of a context (empty when absent or invalid).

    Args:
        item: Raw context.
        where: Pointer.
        problems: Collector.

    Returns:
        The canvas mapping.
    """
    canvas = item.get("canvas")
    if canvas is None or isinstance(canvas, Mapping):
        return canvas or {}
    problems.add(f"{where}.canvas", "must be an object", anchor="canvas")
    return {}


def _context(
    item: Mapping[str, object], name: str, where: str, problems: _Problems
) -> BoundedContext:
    """Build a bounded context.

    Args:
        item: Raw object.
        name: Validated name.
        where: Pointer.
        problems: Collector.

    Returns:
        The context.
    """
    canvas = _canvas(item, where, problems)
    single = item.get("subdomain")
    if single is not None and not isinstance(single, str):
        problems.add(f"{where}.subdomain", "must be a string", anchor="subdomain")
        single = None
    subdomains = _names(single, f"{where}.subdomain", problems) + _names(
        item.get("subdomains"), f"{where}.subdomains", problems
    )
    teams = _names(item.get("team", item.get("owner")), f"{where}.team", problems) + _names(
        item.get("teams"), f"{where}.teams", problems
    )
    mud = item.get("big_ball_of_mud", False)
    if not isinstance(mud, bool):
        problems.add(f"{where}.big_ball_of_mud", "must be true or false", anchor="big_ball_of_mud")
        mud = False
    return BoundedContext(
        name=name,
        subdomains=tuple(dict.fromkeys(subdomains)),
        complexity=_choice(item, "complexity", COMPLEXITIES, where, problems),
        purpose=_text(canvas, "purpose", f"{where}.canvas", problems)
        or _text(item, "purpose", where, problems),
        teams=tuple(dict.fromkeys(teams)),
        merge_rationale=_text(item, "merge_rationale", where, problems),
        roles=_choices(canvas.get("roles"), f"{where}.canvas.roles", ROLES, problems),
        business_model=_choices(
            canvas.get("business_model"),
            f"{where}.canvas.business_model",
            BUSINESS_MODELS,
            problems,
        ),
        evolution=_choice(canvas, "evolution", EVOLUTIONS, f"{where}.canvas", problems),
        big_ball_of_mud=mud,
    )


def _patterns(raw: object, pointer: str, problems: _Problems) -> tuple[str, ...]:
    """Read and normalise a pattern list.

    Args:
        raw: String or list of strings.
        pointer: Location.
        problems: Collector.

    Returns:
        Canonical patterns, deduplicated; unknown ones are reported and dropped.
    """
    found: list[str] = []
    for name in _names(raw, pointer, problems):
        key = normalise_pattern(name)
        if key is None:
            problems.add(
                f"{pointer}:", f"unknown pattern {json.dumps(name)}", "CTX-INVALID-VALUE", name
            )
        else:
            found.append(key)
    return tuple(dict.fromkeys(found))


def _interaction(raw: object) -> str | None:
    """Render one interaction entry as text.

    Args:
        raw: String or object with ``kind``/``name``.

    Returns:
        Text such as ``query: Get guidelines``, or ``None`` for unsupported values.
    """
    if isinstance(raw, str):
        return raw.strip() or None
    if not isinstance(raw, Mapping):
        return None
    name, kind = raw.get("name"), raw.get("kind")
    if isinstance(name, str) and name.strip():
        return f"{kind}: {name.strip()}" if isinstance(kind, str) and kind else name.strip()
    return json.dumps(raw, sort_keys=True, default=str)


def _interactions(raw: object, pointer: str, problems: _Problems) -> tuple[str, ...]:
    """Read the interactions of an edge.

    Args:
        raw: List of strings or objects.
        pointer: Location.
        problems: Collector.

    Returns:
        Interaction texts.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list):
        problems.add(pointer, "must be a list", anchor="interactions")
        return ()
    found = [_interaction(v) for v in raw]
    if any(v is None for v in found):
        problems.add(pointer, "entries must be strings or objects", anchor="interactions")
    return tuple(v for v in found if v)


def _endpoints(
    item: Mapping[str, object], where: str, problems: _Problems
) -> tuple[str, str, bool] | None:
    """Read the endpoints of an edge (``upstream``/``downstream`` or ``between``).

    Args:
        item: Raw relation.
        where: Pointer.
        problems: Collector.

    Returns:
        ``(upstream, downstream, symmetric)`` or ``None`` when unusable.
    """
    between = item.get("between")
    if between is not None:
        pair = between if isinstance(between, list) else []
        if len(pair) == 2 and all(isinstance(v, str) and v.strip() for v in pair):
            return pair[0].strip(), pair[1].strip(), True
        problems.add(f"{where}.between", "must list exactly two names", anchor="between")
        return None
    up, down = item.get("upstream"), item.get("downstream")
    if isinstance(up, str) and up.strip() and isinstance(down, str) and down.strip():
        return up.strip(), down.strip(), False
    problems.add(where, "needs 'upstream' and 'downstream' (or 'between') names", anchor="upstream")
    return None


def _relation(item: Mapping[str, object], where: str, problems: _Problems) -> Relation | None:
    """Build an edge.

    Args:
        item: Raw relation.
        where: Pointer.
        problems: Collector.

    Returns:
        The edge, or ``None`` when its endpoints are unusable.
    """
    ends = _endpoints(item, where, problems)
    if ends is None:
        return None
    raw = item.get("pattern", item.get("patterns"))
    return Relation(
        upstream=ends[0],
        downstream=ends[1],
        patterns=_patterns(raw, f"{where}.pattern", problems),
        upstream_patterns=_patterns(
            item.get("upstream_patterns"), f"{where}.upstream_patterns", problems
        ),
        downstream_patterns=_patterns(
            item.get("downstream_patterns"), f"{where}.downstream_patterns", problems
        ),
        symmetric=ends[2],
        interactions=_interactions(item.get("interactions"), f"{where}.interactions", problems),
        translation_exempt_reason=_text(item, "translation_exempt_reason", where, problems),
    )


def _named_items(
    data: Mapping[str, object], key: str, problems: _Problems
) -> list[tuple[Mapping[str, object], str, str]]:
    """Validate a list of named objects.

    Args:
        data: Top-level object.
        key: Section key.
        problems: Collector.

    Returns:
        ``(item, name, pointer)`` for every usable entry (plain strings become
        ``{"name": s}``).
    """
    raw = data.get(key)
    if raw is None:
        if key in REQUIRED_KEYS:
            problems.missing(key)
        return []
    if not isinstance(raw, list):
        problems.add(f"{key!r}", "must be a list", anchor=key)
        return []
    usable: list[tuple[Mapping[str, object], str, str]] = []
    for index, item in enumerate(raw):
        where = f"{key}[{index}]"
        entry = {"name": item} if isinstance(item, str) and key == "processes" else item
        if not isinstance(entry, Mapping):
            problems.add(where, "must be an object", anchor=key)
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            problems.add(f"{where}.name", "must be a non-empty string", anchor=key)
            continue
        usable.append((entry, name.strip(), where))
    return usable


def parse_map(data: object) -> tuple[ContextMap, tuple[Problem, ...]]:
    """Parse a context map leniently.

    Args:
        data: Decoded JSON.

    Returns:
        ``(map, problems)``; unusable entries and values are dropped and reported.
    """
    problems = _Problems()
    if not isinstance(data, Mapping):
        problems.add("$", "context map must be a JSON object")
        return EMPTY_MAP, tuple(problems.items)
    processes = tuple(
        Process(name, _choice(item, "criticality", CRITICALITIES, where, problems) or "normal")
        for item, name, where in _named_items(data, "processes", problems)
    )
    subdomains = tuple(
        _subdomain(item, name, where, problems)
        for item, name, where in _named_items(data, "subdomains", problems)
    )
    contexts = tuple(
        _context(item, name, where, problems)
        for item, name, where in _named_items(data, "contexts", problems)
    )
    externals = tuple(
        ExternalSystem(name, _choice(item, "kind", EXTERNAL_KINDS, where, problems))
        for item, name, where in _named_items(data, "external_systems", problems)
    )
    relations = _relations(data.get("relations"), problems)
    model = ContextMap(processes, subdomains, contexts, externals, relations)
    return model, tuple(problems.items)


def _relations(raw: object, problems: _Problems) -> tuple[Relation, ...]:
    """Parse the relations section.

    Args:
        raw: Value of ``relations``.
        problems: Collector.

    Returns:
        Usable edges in order.
    """
    if raw is None:
        problems.missing("relations")
        return ()
    if not isinstance(raw, list):
        problems.add("'relations'", "must be a list", anchor="relations")
        return ()
    found: list[Relation] = []
    for index, item in enumerate(raw):
        where = f"relations[{index}]"
        if not isinstance(item, Mapping):
            problems.add(where, "must be an object", anchor="relations")
            continue
        relation = _relation(item, where, problems)
        if relation is not None:
            found.append(relation)
    return tuple(found)


# --------------------------------------------------------------------------- serialising


def _position_dict(position: ChartPosition) -> dict[str, object]:
    """Serialise a chart position (only set fields).

    Args:
        position: Position.

    Returns:
        Plain mapping.
    """
    data: dict[str, object] = {}
    for key in ("differentiation", "complexity", "classification", "horizon_months"):
        value = getattr(position, key)
        if value is not None:
            data[key] = value
    if position.rationale:
        data["rationale"] = position.rationale
    return data


def _subdomain_dict(sub: Subdomain) -> dict[str, object]:
    """Serialise a subdomain.

    Args:
        sub: Subdomain.

    Returns:
        Plain mapping.
    """
    data: dict[str, object] = {"name": sub.name}
    if sub.classification:
        data["classification"] = sub.classification
    if sub.decision:
        data["decision"] = sub.decision
    chart = {
        key: _position_dict(pos)
        for key, pos in (("current", sub.current), ("predicted", sub.predicted))
        if pos is not None
    }
    if chart:
        data["chart"] = chart
    return data


def _one_or_many(data: dict[str, object], one: str, many: str, values: tuple[str, ...]) -> None:
    """Store a single value under ``one`` or several under ``many`` (nothing when empty).

    Args:
        data: Target mapping (mutated).
        one: Key for a single value.
        many: Key for a list.
        values: Values.
    """
    if len(values) == 1:
        data[one] = values[0]
    elif values:
        data[many] = list(values)


def _context_dict(ctx: BoundedContext) -> dict[str, object]:
    """Serialise a bounded context.

    Args:
        ctx: Context.

    Returns:
        Plain mapping.
    """
    data: dict[str, object] = {"name": ctx.name}
    _one_or_many(data, "subdomain", "subdomains", ctx.subdomains)
    if ctx.complexity:
        data["complexity"] = ctx.complexity
    canvas: dict[str, object] = {}
    if ctx.purpose:
        canvas["purpose"] = ctx.purpose
    if ctx.roles:
        canvas["roles"] = list(ctx.roles)
    if ctx.business_model:
        canvas["business_model"] = list(ctx.business_model)
    if ctx.evolution:
        canvas["evolution"] = ctx.evolution
    if canvas:
        data["canvas"] = canvas
    _one_or_many(data, "team", "teams", ctx.teams)
    if ctx.merge_rationale:
        data["merge_rationale"] = ctx.merge_rationale
    if ctx.big_ball_of_mud:
        data["big_ball_of_mud"] = True
    return data


def _relation_dict(rel: Relation) -> dict[str, object]:
    """Serialise an edge.

    Args:
        rel: Edge.

    Returns:
        Plain mapping.
    """
    data: dict[str, object] = (
        {"between": [rel.upstream, rel.downstream]}
        if rel.symmetric
        else {"upstream": rel.upstream, "downstream": rel.downstream}
    )
    _one_or_many(data, "pattern", "pattern", rel.patterns)
    for key in ("upstream_patterns", "downstream_patterns", "interactions"):
        values = getattr(rel, key)
        if values:
            data[key] = list(values)
    if rel.translation_exempt_reason:
        data["translation_exempt_reason"] = rel.translation_exempt_reason
    return data


def map_to_dict(model: ContextMap) -> dict[str, object]:
    """Serialise a map to the canonical JSON shape (inverse of :func:`parse_map`).

    Args:
        model: Map.

    Returns:
        JSON-compatible mapping.
    """
    return {
        "processes": [{"name": p.name, "criticality": p.criticality} for p in model.processes],
        "subdomains": [_subdomain_dict(s) for s in model.subdomains],
        "contexts": [_context_dict(c) for c in model.contexts],
        "external_systems": [
            {"name": e.name, **({"kind": e.kind} if e.kind else {})} for e in model.external_systems
        ],
        "relations": [_relation_dict(r) for r in model.relations],
    }

"""``CTX-`` rules: validate a context map against the book's strategic-design guidance.

Pipeline: :func:`~pragmatic_arch.domain.context_map.parse_map` (schema problems) ->
each check in :data:`CHECKS` (a Registry of pure functions returning :class:`Issue`
records) -> findings built with :meth:`Rule.at`, located on a line of the source when
possible, sorted most severe first.

What the rules encode (Book Step 2, paraphrased; "plugin default" marks additions):

* structure: unique names, resolvable references, no self-edges or duplicate edges;
* patterns: OHS / published language / supplier sit upstream, ACL / conformist /
  customer downstream; ACL and conformist exclude each other; partnership, shared
  kernel and separate ways are symmetric and separate ways means no integration;
* upstream is the source of truth, not the caller, so upstream/downstream and
  customer/supplier loops are suspicious;
* classification drives sourcing: core is built in-house, generic is bought;
  positions on the Core Domain Chart should agree with the classification and carry
  a predicted position (classifications age);
* canvas: every context justifies itself with a purpose; several subdomains need a
  merge rationale; several teams in one context is a split signal;
* foreign models (external, legacy, big ball of mud) enter through an ACL unless
  regulation forbids translation; many consumers suggest an open host service.

Examples:
    >>> report = validate_map({"processes": [], "subdomains": [], "contexts": [],
    ...                        "relations": []})
    >>> [f.rule_id for f in report.findings]
    ['CTX-EMPTY']
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.graph import cycles, from_edges
from pragmatic_arch.core.model import Finding, Severity, priority_key
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.domain.context_map import (
    EMPTY_MAP,
    PATTERNS,
    ContextMap,
    Problem,
    Relation,
    parse_map,
    region,
)

_STEP = 2
OHS_CONSUMERS = 3
"""Downstream count from which an open host service is suggested (plugin default)."""

RULES: tuple[Rule, ...] = (
    Rule(
        "CTX-SCHEMA",
        "config",
        Severity.HIGH,
        _STEP,
        "The context map is not in the expected shape.",
        "Fix the JSON so each section is a list of objects with a unique name; the "
        "bounded-contexts skill documents the schema.",
    ),
    Rule(
        "CTX-MISSING-KEY",
        "config",
        Severity.MEDIUM,
        _STEP,
        "A required section of the domain block is missing.",
        "Add the section (an empty list is fine) so later steps can read processes, "
        "subdomains, contexts and relations.",
    ),
    Rule(
        "CTX-INVALID-VALUE",
        "config",
        Severity.MEDIUM,
        _STEP,
        "A value is outside its vocabulary.",
        "Use one of the listed values (classification, sourcing decision, complexity, "
        "criticality, chart level or pattern).",
    ),
    Rule(
        "CTX-CANVAS-VALUE",
        "config",
        Severity.LOW,
        _STEP,
        "A Bounded Context Canvas value is not recognised.",
        "Use the canvas vocabulary for domain roles, business model and evolution, or 'other'.",
    ),
    Rule(
        "CTX-DUPLICATE-NAME",
        "config",
        Severity.HIGH,
        _STEP,
        "Two entries share a name.",
        "Give every process, subdomain, context and external system a unique name so "
        "relations resolve unambiguously.",
    ),
    Rule(
        "CTX-UNKNOWN-REFERENCE",
        "config",
        Severity.HIGH,
        _STEP,
        "A name refers to nothing declared on the map.",
        "Declare the subdomain, context or external system, or fix the spelling.",
    ),
    Rule(
        "CTX-SELF-RELATION",
        "config",
        Severity.MEDIUM,
        _STEP,
        "A context is related to itself.",
        "Remove the edge; a relationship needs two different contexts or systems.",
    ),
    Rule(
        "CTX-PATTERN-SIDE",
        "boundary-violation",
        Severity.MEDIUM,
        _STEP,
        "An integration pattern is declared on the wrong side of the edge.",
        "Open host service, published language and supplier belong upstream; "
        "anticorruption layer, conformist and customer belong downstream; partnership, "
        "shared kernel and separate ways are symmetric.",
    ),
    Rule(
        "CTX-ACL-AND-CONFORMIST",
        "boundary-violation",
        Severity.MEDIUM,
        _STEP,
        "One edge is both an anticorruption layer and conformist.",
        "Pick one: translate the upstream model behind an ACL, or adopt it unchanged as "
        "a conformist (reasonable for a stable internal open host service).",
    ),
    Rule(
        "CTX-SYMMETRIC-MIXED",
        "boundary-violation",
        Severity.MEDIUM,
        _STEP,
        "A symmetric relationship is mixed with directional patterns.",
        "Model partnership, shared kernel or separate ways with 'between' and no "
        "upstream/downstream patterns; separate ways excludes any integration.",
    ),
    Rule(
        "CTX-SEPARATE-WAYS-INTERACTIONS",
        "boundary-violation",
        Severity.MEDIUM,
        _STEP,
        "Separate ways is declared but the edge lists interactions.",
        "Separate ways means no integration: drop the interactions or choose an "
        "integration pattern.",
    ),
    Rule(
        "CTX-CS-CYCLE",
        "cyclic-dependency",
        Severity.MEDIUM,
        _STEP,
        "Customer/supplier relationships form a loop.",
        "Each team would wait on the other's plans; decide who is the source of truth, "
        "or make the teams a partnership.",
        added=True,
    ),
    Rule(
        "CTX-UD-CYCLE",
        "cyclic-dependency",
        Severity.LOW,
        _STEP,
        "Upstream/downstream relationships form a loop.",
        "Upstream means source of truth, not caller; decide which side owns the model, "
        "or treat the pair as a partnership.",
        added=True,
    ),
    Rule(
        "CTX-DUPLICATE-RELATION",
        "config",
        Severity.LOW,
        _STEP,
        "The same pair is related twice.",
        "Merge the entries into one edge listing all its patterns and interactions.",
    ),
    Rule(
        "CTX-GENERIC-BUILT",
        "over-engineering",
        Severity.LOW,
        _STEP,
        "A generic subdomain is built in-house.",
        "Generic areas have mature market solutions: buy unless the process is truly "
        "unique, and record that reason in an ADR.",
    ),
    Rule(
        "CTX-CORE-BOUGHT",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A core subdomain is bought or outsourced.",
        "The core domain is why customers choose you: build it in-house with the best "
        "people, or revisit its classification.",
    ),
    Rule(
        "CTX-CHART-MISMATCH",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "The classification disagrees with the Core Domain Chart position.",
        "On the chart, low differentiation is generic and high differentiation with high "
        "complexity is core; fix the position or the classification.",
        added=True,
    ),
    Rule(
        "CTX-PREDICTED-MOVE",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "A subdomain is predicted to change classification.",
        "Review its build/buy/outsource decision and investment before the move happens.",
    ),
    Rule(
        "CTX-NO-PREDICTION",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "Classified subdomains have no predicted chart position.",
        "Record where each subdomain will sit in 6 to 12 months (competitors, emerging "
        "products) so the classification does not go stale.",
    ),
    Rule(
        "CTX-UNCLASSIFIED",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "Subdomains have no strategic classification.",
        "Classify each as core, supporting or generic to steer investment and sourcing.",
    ),
    Rule(
        "CTX-MERGE-RATIONALE",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A context implements several subdomains without saying why.",
        "Merge subdomains only when they share terms and meaning, rules and workflows, "
        "and communicate often; record that rationale.",
    ),
    Rule(
        "CTX-MULTI-TEAM",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A context is owned by more than one team.",
        "Several teams in one context is a split signal; re-check the boundary along "
        "its processes or variants.",
    ),
    Rule(
        "CTX-NO-PURPOSE",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "A context has no canvas purpose.",
        "Fill the Bounded Context Canvas purpose; a context that cannot justify itself "
        "may not need to exist.",
    ),
    Rule(
        "CTX-ISOLATED-CONTEXT",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "A context has no relationship on the map.",
        "Add its upstream/downstream relations, or 'separate-ways' when it really needs "
        "no integration.",
    ),
    Rule(
        "CTX-UNMAPPED-SUBDOMAIN",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "A subdomain has no bounded context.",
        "Start with one context per subdomain and merge only when the merge signals hold.",
    ),
    Rule(
        "CTX-EMPTY",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "The map declares no bounded contexts.",
        "Derive contexts from the workshop swim lanes and story groups, one per "
        "subdomain to start.",
    ),
    Rule(
        "CTX-NO-CRITICAL-PROCESS",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "No process is marked critical.",
        "Mark the most critical process: model it first, and reuse it later as the "
        "smoke-test scope.",
    ),
    Rule(
        "CTX-CONFORMIST-FOREIGN",
        "boundary-violation",
        Severity.LOW,
        _STEP,
        "A context conforms to an external or legacy model without a stated reason.",
        "Put an anticorruption layer or a gateway context in front of messy, legacy or "
        "third-party models; conform only when regulation forbids translation, and "
        "record why in translation_exempt_reason.",
    ),
    Rule(
        "CTX-FOREIGN-NO-ACL",
        "boundary-violation",
        Severity.INFO,
        _STEP,
        "An external system feeds a context with no declared integration pattern.",
        "Decide how its model enters yours, usually through an anticorruption layer or "
        "a shared gateway context.",
    ),
    Rule(
        "CTX-SHARED-KERNEL",
        "boundary-violation",
        Severity.INFO,
        _STEP,
        "A shared kernel is declared without a partnership.",
        "Sharing part of the model makes the teams mutually dependent: keep the kernel "
        "small and stable and plan its changes together.",
    ),
    Rule(
        "CTX-OHS-CANDIDATE",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "An upstream serves several downstreams without an open host service.",
        "When many consumers integrate with one upstream, publish a defined service "
        "(open host service), possibly with a published language.",
        added=True,
    ),
)
"""Every ``CTX-`` rule (SemVer-major surface: ids are stable)."""

RULE_BY_ID = MappingProxyType({rule.id: rule for rule in RULES})


@dataclass(frozen=True)
class Issue:
    """A rule match before it becomes a located finding.

    Attributes:
        rule: Matched rule.
        message: Specific message.
        key: Fingerprint disambiguator.
        anchor: Name or value used to find the line.
        section: Top-level key under which to look for the anchor.
    """

    rule: Rule
    message: str
    key: str
    anchor: str = ""
    section: str = ""


@dataclass(frozen=True)
class MapReport:
    """Outcome of validating one context map.

    Attributes:
        map: Parsed (normalised) map.
        findings: Findings, most severe first.
    """

    map: ContextMap
    findings: tuple[Finding, ...]

    def summary(self) -> dict[str, int]:
        """Count the map's entries per section.

        Returns:
            ``{"processes": n, "subdomains": n, ...}``.
        """
        m = self.map
        return {
            "processes": len(m.processes),
            "subdomains": len(m.subdomains),
            "contexts": len(m.contexts),
            "external_systems": len(m.external_systems),
            "relations": len(m.relations),
        }


Locator = Callable[[str, str], int | None]
Check = Callable[[ContextMap], Iterable[Issue]]


def _issue(rule_id: str, message: str, key: str, anchor: str = "", section: str = "") -> Issue:
    """Build an issue for a rule id.

    Args:
        rule_id: Rule id from :data:`RULES`.
        message: Specific message.
        key: Fingerprint key.
        anchor: Line anchor.
        section: Section of the anchor.

    Returns:
        The issue.
    """
    return Issue(RULE_BY_ID[rule_id], message, key, anchor, section)


def make_locator(text: str, first_line: int = 1) -> Locator:
    """Build a function finding the line of a quoted name in JSON text.

    Args:
        text: Source JSON (a file or the body of a Markdown block).
        first_line: Line number of the text's first line in its file.

    Returns:
        ``locate(anchor, section="") -> line | None``; the search starts at the line
        naming ``section`` when there is one.
    """
    lines = text.splitlines()

    def locate(anchor: str, section: str = "") -> int | None:
        if not anchor:
            return None
        key = json.dumps(section)
        start = next((i for i, line in enumerate(lines) if key in line), 0) if section else 0
        quoted = json.dumps(anchor, ensure_ascii=False)
        found = next((i for i in range(start, len(lines)) if quoted in lines[i]), None)
        return None if found is None else found + first_line

    return locate


def _problem_issue(problem: Problem) -> Issue:
    """Convert a parse problem into an issue.

    Args:
        problem: Schema problem.

    Returns:
        The issue (section = the pointer's top-level key).
    """
    match = re.match(r"[a-z_]+", problem.pointer.strip("'"))
    section = match.group(0) if match else ""
    return _issue(problem.rule_id, problem.message, problem.pointer, problem.anchor, section)


# --------------------------------------------------------------------------- checks


def _duplicates(m: ContextMap) -> Iterator[Issue]:
    """Report duplicated names per namespace (contexts and externals share one).

    Args:
        m: Map.

    Yields:
        ``CTX-DUPLICATE-NAME`` issues.
    """
    spaces = (
        ("process", "processes", [p.name for p in m.processes]),
        ("subdomain", "subdomains", [s.name for s in m.subdomains]),
        ("name", "contexts", [c.name for c in m.contexts] + [e.name for e in m.external_systems]),
    )
    for label, section, names in spaces:
        for name, count in Counter(names).items():
            if count > 1:
                yield _issue(
                    "CTX-DUPLICATE-NAME",
                    f"{label.capitalize()} name '{name}' is declared {count} times.",
                    f"{label}:{name}",
                    name,
                    section,
                )


def _references(m: ContextMap) -> Iterator[Issue]:
    """Report subdomain and relation-endpoint names that resolve to nothing.

    Args:
        m: Map.

    Yields:
        ``CTX-UNKNOWN-REFERENCE`` issues.
    """
    subdomains = {s.name for s in m.subdomains}
    for ctx in m.contexts:
        for name in ctx.subdomains:
            if name not in subdomains:
                yield _issue(
                    "CTX-UNKNOWN-REFERENCE",
                    f"Context '{ctx.name}' refers to unknown subdomain '{name}'.",
                    f"{ctx.name}->{name}",
                    name,
                    "contexts",
                )
    for rel in m.relations:
        for name in dict.fromkeys((rel.upstream, rel.downstream)):
            if m.kind_of(name) is None:
                yield _issue(
                    "CTX-UNKNOWN-REFERENCE",
                    f"Relation {rel.upstream} -> "
                    f"{rel.downstream} refers to unknown context or system '{name}'.",
                    f"{rel.upstream}->{rel.downstream}:{name}",
                    name,
                    "relations",
                )


def _edge(rel: Relation) -> str:
    """Return a display/key form of an edge.

    Args:
        rel: Edge.

    Returns:
        ``A -> B`` or ``A <-> B``.
    """
    arrow = "<->" if rel.is_symmetric else "->"
    return f"{rel.upstream} {arrow} {rel.downstream}"


def _wrong_sides(rel: Relation) -> list[str]:
    """List the patterns declared on a side they do not belong to.

    Args:
        rel: Edge.

    Returns:
        Descriptions such as ``'anticorruption-layer' listed upstream``.
    """
    upstream_ok = ("upstream", "marker")
    wrong = [
        f"'{p}' listed upstream"
        for p in rel.upstream_patterns
        if PATTERNS[p].side not in upstream_ok
    ]
    wrong += [
        f"'{p}' listed downstream"
        for p in rel.downstream_patterns
        if PATTERNS[p].side != "downstream"
    ]
    return wrong


def _symmetric_conflict(rel: Relation) -> str | None:
    """Explain why an edge mixes symmetric and directional semantics.

    Args:
        rel: Edge.

    Returns:
        Explanation, or ``None`` when consistent.
    """
    sides = {PATTERNS[p].side for p in rel.all_patterns}
    directional = sides & {"upstream", "downstream", "pair"}
    if "separate-ways" in rel.all_patterns and len(rel.all_patterns) > 1:
        return "separate ways is combined with other patterns"
    if directional and ("symmetric" in sides or rel.symmetric):
        return "a symmetric relationship also carries directional patterns"
    return None


def _relation_shape(m: ContextMap) -> Iterator[Issue]:
    """Check each edge's own consistency (self-edge, sides, exclusive patterns).

    Args:
        m: Map.

    Yields:
        Shape issues.
    """
    for rel in m.relations:
        key, anchor = _edge(rel), rel.downstream
        if rel.upstream == rel.downstream:
            yield _issue(
                "CTX-SELF-RELATION",
                f"Relation {key} links '{rel.upstream}' to itself.",
                key,
                anchor,
                "relations",
            )
        for wrong in _wrong_sides(rel):
            yield _issue(
                "CTX-PATTERN-SIDE",
                f"Relation {key}: {wrong}.",
                f"{key}:{wrong}",
                anchor,
                "relations",
            )
        if {"anticorruption-layer", "conformist"} <= rel.all_patterns:
            yield _issue(
                "CTX-ACL-AND-CONFORMIST",
                f"Relation {key} is both an anticorruption layer and conformist.",
                key,
                anchor,
                "relations",
            )
        conflict = _symmetric_conflict(rel)
        if conflict:
            yield _issue(
                "CTX-SYMMETRIC-MIXED", f"Relation {key}: {conflict}.", key, anchor, "relations"
            )
        if "separate-ways" in rel.all_patterns and rel.interactions:
            yield _issue(
                "CTX-SEPARATE-WAYS-INTERACTIONS",
                f"Relation {key} is separate ways "
                f"but lists {len(rel.interactions)} interaction(s).",
                key,
                anchor,
                "relations",
            )
        if "shared-kernel" in rel.all_patterns and "partnership" not in rel.all_patterns:
            yield _issue(
                "CTX-SHARED-KERNEL",
                f"Relation {key} shares a kernel without a partnership.",
                key,
                anchor,
                "relations",
            )


def _is_customer_supplier(rel: Relation) -> bool:
    """Tell whether an edge is a customer/supplier relationship.

    Args:
        rel: Edge.

    Returns:
        ``True`` when it carries customer-supplier, customer or supplier.
    """
    return bool(rel.all_patterns & {"customer-supplier", "customer", "supplier"})


def _directional_edges(m: ContextMap, keep: Callable[[Relation], bool]) -> list[tuple[str, str]]:
    """Return upstream->downstream pairs of non-symmetric, non-self edges.

    Args:
        m: Map.
        keep: Extra edge filter.

    Returns:
        Edge pairs.
    """
    return [
        (r.upstream, r.downstream)
        for r in m.relations
        if not r.is_symmetric and r.upstream != r.downstream and keep(r)
    ]


def _cycles(m: ContextMap) -> Iterator[Issue]:
    """Report customer/supplier loops and other upstream/downstream loops.

    Args:
        m: Map.

    Yields:
        ``CTX-CS-CYCLE`` and ``CTX-UD-CYCLE`` issues.
    """
    cs_loops = cycles(from_edges(_directional_edges(m, _is_customer_supplier)))
    seen = {frozenset(loop) for loop in cs_loops}
    for loop in cs_loops:
        path = " -> ".join((*loop, loop[0]))
        yield _issue("CTX-CS-CYCLE", f"Customer/supplier loop: {path}.", path, loop[0], "relations")
    for loop in cycles(from_edges(_directional_edges(m, lambda _r: True))):
        if frozenset(loop) not in seen:
            path = " -> ".join((*loop, loop[0]))
            yield _issue(
                "CTX-UD-CYCLE", f"Upstream/downstream loop: {path}.", path, loop[0], "relations"
            )


def _duplicate_relations(m: ContextMap) -> Iterator[Issue]:
    """Report pairs related more than once.

    Args:
        m: Map.

    Yields:
        ``CTX-DUPLICATE-RELATION`` issues (one per extra occurrence).
    """
    seen: set[object] = set()
    for rel in m.relations:
        pair: object = (
            frozenset((rel.upstream, rel.downstream))
            if rel.is_symmetric
            else (rel.upstream, rel.downstream)
        )
        if pair in seen:
            yield _issue(
                "CTX-DUPLICATE-RELATION",
                f"Relation {_edge(rel)} is declared more than once.",
                _edge(rel),
                rel.downstream,
                "relations",
            )
        seen.add(pair)


def _sourcing(m: ContextMap) -> Iterator[Issue]:
    """Check classification against sourcing decision and chart positions.

    Args:
        m: Map.

    Yields:
        Strategic issues per subdomain.
    """
    for sub in m.subdomains:
        name, cls = sub.name, sub.classification
        if cls == "generic" and sub.decision == "build":
            yield _issue(
                "CTX-GENERIC-BUILT",
                f"Generic subdomain '{name}' is built in-house.",
                name,
                name,
                "subdomains",
            )
        if cls == "core" and sub.decision in ("buy", "outsource"):
            yield _issue(
                "CTX-CORE-BOUGHT",
                f"Core subdomain '{name}' is set to '{sub.decision}'.",
                name,
                name,
                "subdomains",
            )
        charted = region(sub.current)
        if cls and charted and charted != cls:
            yield _issue(
                "CTX-CHART-MISMATCH",
                f"Subdomain '{name}' is classified {cls} but its chart position reads {charted}.",
                name,
                name,
                "subdomains",
            )
        now = cls or charted
        later = (sub.predicted.classification or region(sub.predicted)) if sub.predicted else None
        if now and later and later != now:
            yield _issue(
                "CTX-PREDICTED-MOVE",
                f"Subdomain '{name}' is predicted to move from {now} to {later}.",
                name,
                name,
                "subdomains",
            )


def _classification_gaps(m: ContextMap) -> Iterator[Issue]:
    """Aggregate subdomains lacking a classification or a predicted position.

    Args:
        m: Map.

    Yields:
        At most one ``CTX-UNCLASSIFIED`` and one ``CTX-NO-PREDICTION`` issue.
    """
    unclassified = [s.name for s in m.subdomains if not s.classification]
    unpredicted = [s.name for s in m.subdomains if s.classification and s.predicted is None]
    if unclassified:
        yield _issue(
            "CTX-UNCLASSIFIED",
            f"Subdomains without classification: {', '.join(unclassified)}.",
            "unclassified",
            unclassified[0],
            "subdomains",
        )
    if unpredicted:
        yield _issue(
            "CTX-NO-PREDICTION",
            f"Subdomains without a predicted chart position: {', '.join(unpredicted)}.",
            "no-prediction",
            unpredicted[0],
            "subdomains",
        )


def _contexts(m: ContextMap) -> Iterator[Issue]:
    """Check canvas essentials and ownership of each context.

    Args:
        m: Map.

    Yields:
        Context issues.
    """
    related = {n for r in m.relations for n in (r.upstream, r.downstream)}
    for ctx in m.contexts:
        name = ctx.name
        if len(ctx.subdomains) > 1 and not ctx.merge_rationale:
            yield _issue(
                "CTX-MERGE-RATIONALE",
                f"Context '{name}' merges {', '.join(ctx.subdomains)} without a merge_rationale.",
                name,
                name,
                "contexts",
            )
        if len(ctx.teams) > 1:
            yield _issue(
                "CTX-MULTI-TEAM",
                f"Context '{name}' is owned by {len(ctx.teams)} teams ({', '.join(ctx.teams)}).",
                name,
                name,
                "contexts",
            )
        if not ctx.purpose:
            yield _issue(
                "CTX-NO-PURPOSE", f"Context '{name}' has no canvas purpose.", name, name, "contexts"
            )
        if len(m.contexts) > 1 and name not in related:
            yield _issue(
                "CTX-ISOLATED-CONTEXT",
                f"Context '{name}' has no relationship on the map.",
                name,
                name,
                "contexts",
            )


def _completeness(m: ContextMap) -> Iterator[Issue]:
    """Check that the map has contexts, every subdomain is mapped and a process is critical.

    Args:
        m: Map.

    Yields:
        Completeness issues.
    """
    if not m.contexts:
        yield _issue("CTX-EMPTY", "The map declares no bounded contexts.", "empty", "contexts")
    mapped = {name for c in m.contexts for name in c.subdomains}
    for sub in m.subdomains:
        if sub.name not in mapped:
            yield _issue(
                "CTX-UNMAPPED-SUBDOMAIN",
                f"Subdomain '{sub.name}' has no bounded context.",
                sub.name,
                sub.name,
                "subdomains",
            )
    if m.processes and not any(p.criticality == "critical" for p in m.processes):
        yield _issue(
            "CTX-NO-CRITICAL-PROCESS", "No process is marked critical.", "critical", "processes"
        )


def _is_foreign(m: ContextMap, rel: Relation) -> bool:
    """Tell whether an edge's upstream model is foreign (external, legacy or mud).

    Args:
        m: Map.
        rel: Edge.

    Returns:
        ``True`` for external systems, contexts marked big ball of mud, or edges marked
        ``big-ball-of-mud``.
    """
    mud = {c.name for c in m.contexts if c.big_ball_of_mud}
    return (
        m.kind_of(rel.upstream) == "external"
        or rel.upstream in mud
        or "big-ball-of-mud" in rel.all_patterns
    )


def _foreign_models(m: ContextMap) -> Iterator[Issue]:
    """Check how foreign upstream models enter the domain.

    Args:
        m: Map.

    Yields:
        ``CTX-CONFORMIST-FOREIGN`` and ``CTX-FOREIGN-NO-ACL`` issues.
    """
    for rel in m.relations:
        if rel.is_symmetric or not _is_foreign(m, rel):
            continue
        key = _edge(rel)
        patterns = rel.all_patterns
        if "conformist" in patterns and not rel.translation_exempt_reason:
            yield _issue(
                "CTX-CONFORMIST-FOREIGN",
                f"'{rel.downstream}' conforms to the foreign "
                f"model of '{rel.upstream}' without translation_exempt_reason.",
                key,
                rel.downstream,
                "relations",
            )
        elif not patterns & {"conformist", "anticorruption-layer"}:
            yield _issue(
                "CTX-FOREIGN-NO-ACL",
                f"'{rel.downstream}' consumes '{rel.upstream}' "
                "with no anticorruption layer or conformist decision.",
                key,
                rel.downstream,
                "relations",
            )


def _open_host_candidates(m: ContextMap) -> Iterator[Issue]:
    """Suggest an open host service for upstreams with many consumers.

    Args:
        m: Map.

    Yields:
        ``CTX-OHS-CANDIDATE`` issues.
    """
    consumers: defaultdict[str, set[str]] = defaultdict(set)
    published: set[str] = set()
    for rel in m.relations:
        if rel.is_symmetric or rel.upstream == rel.downstream:
            continue
        consumers[rel.upstream].add(rel.downstream)
        if "open-host-service" in rel.all_patterns:
            published.add(rel.upstream)
    for upstream, downs in sorted(consumers.items()):
        if len(downs) >= OHS_CONSUMERS and upstream not in published:
            yield _issue(
                "CTX-OHS-CANDIDATE",
                f"'{upstream}' serves {len(downs)} downstream "
                "contexts without an open host service.",
                upstream,
                upstream,
                "relations",
            )


CHECKS: tuple[Check, ...] = (
    _duplicates,
    _references,
    _relation_shape,
    _cycles,
    _duplicate_relations,
    _sourcing,
    _classification_gaps,
    _contexts,
    _completeness,
    _foreign_models,
    _open_host_candidates,
)
"""Registry of map checks, run in order (open for extension)."""


def _finding(issue: Issue, path: str, locate: Locator) -> Finding:
    """Turn an issue into a finding located in the source.

    Args:
        issue: Issue.
        path: Source path ("" for in-memory data: no location).
        locate: Line locator.

    Returns:
        The finding.
    """
    line = locate(issue.anchor, issue.section) if path else None
    return issue.rule.at(
        path or None, line, evidence=issue.anchor, key=issue.key, message=issue.message
    )


def validate_map(data: object, *, path: str = "", text: str = "", first_line: int = 1) -> MapReport:
    """Parse and validate a context map.

    Args:
        data: Decoded JSON (any value; non-objects are reported).
        path: Repository-relative source path for finding locations.
        text: Source JSON text (to locate lines); optional.
        first_line: Line of ``text``'s first line in the file (Markdown blocks).

    Returns:
        The normalised map and its findings, most severe first.
    """
    model, problems = parse_map(data)
    issues = [_problem_issue(p) for p in problems]
    if isinstance(data, Mapping):  # a non-object has nothing further worth checking
        issues += [issue for check in CHECKS for issue in check(model)]
    locate = make_locator(text, first_line)
    findings = sorted((_finding(i, path, locate) for i in issues), key=priority_key)
    return MapReport(model, tuple(findings))


def unreadable(path: str, reason: str) -> MapReport:
    """Report a context map that could not be decoded at all.

    Args:
        path: Source path.
        reason: Why (invalid JSON, no ``domain`` block ...).

    Returns:
        A report with an empty map and one ``CTX-SCHEMA`` finding.
    """
    finding = RULE_BY_ID["CTX-SCHEMA"].at(
        path or None, None, key="unreadable", message=f"The context map cannot be read: {reason}."
    )
    return MapReport(EMPTY_MAP, (finding,))

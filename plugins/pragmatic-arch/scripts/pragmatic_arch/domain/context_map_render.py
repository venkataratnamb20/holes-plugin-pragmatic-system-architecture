"""Render a context map as a Mermaid flowchart plus Markdown tables (Book Step 2).

The diagram follows the book's context-map notation: one box per bounded context
(annotated with classification, complexity and owning team), external systems as
double-edged boxes, an arrow from upstream (source of truth) to downstream labelled
``U <upstream badges> → D <downstream badges>`` (OHS, PL, SUP / ACL, CF, CUS),
symmetric relationships (partnership, shared kernel) as two-headed links and separate
ways as a dotted line. Unknown endpoints are still drawn (dashed red) so a broken map
renders instead of failing. Classification colours: core amber, supporting blue,
generic grey, external pink.

Examples:
    >>> from pragmatic_arch.domain.context_map import parse_map
    >>> model, _ = parse_map({"contexts": [{"name": "A"}, {"name": "B"}],
    ...     "relations": [{"upstream": "A", "downstream": "B", "pattern": "OHS"}]})
    >>> 'ctx_a -->|"U OHS → D"| ctx_b' in render_mermaid(model)
    True
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from pragmatic_arch.core.textutil import sanitize_line
from pragmatic_arch.domain.context_map import (
    PATTERNS,
    BoundedContext,
    ChartPosition,
    ContextMap,
    Coord,
    Relation,
    side_badges,
)
from pragmatic_arch.domain.mermaid import edge, fence, label, make_ids, node

CLASS_DEFS: tuple[str, ...] = (
    "classDef core fill:#fde68a,stroke:#b45309,color:#111",
    "classDef supporting fill:#bfdbfe,stroke:#1d4ed8,color:#111",
    "classDef generic fill:#e5e7eb,stroke:#4b5563,color:#111",
    "classDef unclassified fill:#ffffff,stroke:#9ca3af,color:#111",
    "classDef external fill:#fbcfe8,stroke:#be185d,color:#111",
    "classDef unknown fill:#ffffff,stroke:#dc2626,stroke-dasharray:4 3,color:#111",
)
"""Node styles per classification (core amber, supporting blue, generic grey ...)."""

_INDENT = "  "


def _classification(model: ContextMap, ctx: BoundedContext) -> str:
    """Return a context's classification, taken from its first classified subdomain.

    Args:
        model: Map.
        ctx: Context.

    Returns:
        ``core``, ``supporting``, ``generic`` or ``unclassified``.
    """
    by_name = {s.name: s.classification for s in model.subdomains}
    return next((c for c in (by_name.get(n) for n in ctx.subdomains) if c), "unclassified")


def _context_label(model: ContextMap, ctx: BoundedContext) -> str:
    """Build a context's two-line label.

    Args:
        model: Map.
        ctx: Context.

    Returns:
        Escaped label (name, then classification · complexity · team).
    """
    details = [_classification(model, ctx)]
    details += [ctx.complexity] if ctx.complexity else []
    details += list(ctx.teams)
    details += ["BBoM"] if ctx.big_ball_of_mud else []
    return f"{label(ctx.name)}<br/>{label(' · '.join(details))}"


def _unknown_names(model: ContextMap) -> list[str]:
    """List relation endpoints that are neither contexts nor external systems.

    Args:
        model: Map.

    Returns:
        Names in order of first appearance.
    """
    names = (n for r in model.relations for n in (r.upstream, r.downstream))
    return list(dict.fromkeys(n for n in names if model.kind_of(n) is None))


def _titles(relation: Relation) -> str:
    """Join the titles of an edge's patterns.

    Args:
        relation: Edge.

    Returns:
        ``Partnership + Shared Kernel`` (``symmetric`` when there are none).
    """
    keys = dict.fromkeys(
        relation.patterns + relation.upstream_patterns + relation.downstream_patterns
    )
    return " + ".join(PATTERNS[k].title for k in keys) or "symmetric"


def _direction_text(relation: Relation) -> str:
    """Build the ``U <badges> → D <badges>`` label of a directional edge.

    Args:
        relation: Edge.

    Returns:
        Label text.
    """
    up, down = side_badges(relation)
    upstream = " ".join(["U", "+".join(up)]).strip()
    downstream = " ".join(["D", "+".join(down)]).strip()
    return f"{upstream} → {downstream}"


def _edge_line(relation: Relation, ids: Mapping[str, str]) -> str:
    """Render one relation as a Mermaid edge.

    Args:
        relation: Edge.
        ids: Name to node id.

    Returns:
        Edge statement.
    """
    source, target = ids[relation.upstream], ids[relation.downstream]
    if "separate-ways" in relation.all_patterns:
        return edge(source, target, _titles(relation), "dotted-line")
    if relation.is_symmetric:
        return edge(source, target, _titles(relation), "both")
    return edge(source, target, _direction_text(relation))


def render_mermaid(model: ContextMap) -> str:
    """Render the map as a Mermaid ``flowchart LR``.

    Args:
        model: Map (any parsed map renders, valid or not).

    Returns:
        Diagram source ending with a newline.
    """
    contexts = make_ids((c.name for c in model.contexts), "ctx_")
    externals = make_ids((e.name for e in model.external_systems), "ext_")
    unknown = make_ids(_unknown_names(model), "unk_")
    ids = {**unknown, **externals, **contexts}
    lines = [
        "flowchart LR",
        f"{_INDENT}%% context map: U = upstream (source of truth), D = downstream",
    ]
    if not model.contexts:
        lines.append(f"{_INDENT}%% no bounded contexts declared")
    declared: dict[str, tuple[str, str, str]] = {}  # node id -> (label, shape, class)
    for ctx in model.contexts:
        declared.setdefault(
            contexts[ctx.name],
            (_context_label(model, ctx), "box", _classification(model, ctx)),
        )
    for ext in model.external_systems:
        kind = f"external · {ext.kind}" if ext.kind else "external"
        text = f"{label(ext.name)}<br/>{label(kind)}"
        declared.setdefault(externals[ext.name], (text, "subroutine", "external"))
    for name, node_id in unknown.items():
        declared[node_id] = (f"{label(name)}<br/>(unknown)", "box", "unknown")
    lines += [_INDENT + node(i, text, shape) for i, (text, shape, _) in declared.items()]
    lines += [_INDENT + _edge_line(r, ids) for r in model.relations]
    lines += [_INDENT + d for d in CLASS_DEFS]
    lines += [f"{_INDENT}class {i} {cls}" for i, (_, _, cls) in declared.items()]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- tables


def _cell(text: str) -> str:
    """Make text safe for a Markdown table cell.

    Args:
        text: Raw text.

    Returns:
        Single-line, redacted text with pipes escaped.
    """
    return sanitize_line(text, max_len=200).replace("|", "\\|")


def _row(cells: Iterable[str]) -> str:
    """Render one table row.

    Args:
        cells: Raw cell texts.

    Returns:
        ``| a | b |``.
    """
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _table(title: str, header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """Render a titled table (nothing when there are no rows).

    Args:
        title: Section title.
        header: Column names.
        rows: Rows of raw cells.

    Returns:
        Markdown lines.
    """
    if not rows:
        return []
    return [
        f"### {title}",
        "",
        _row(header),
        "|" + "---|" * len(header),
        *(_row(r) for r in rows),
        "",
    ]


def _coord_text(value: Coord | None) -> str:
    """Format one chart coordinate.

    Args:
        value: Coordinate.

    Returns:
        ``0.9``, ``high`` or ``?``.
    """
    if value is None:
        return "?"
    return value if isinstance(value, str) else f"{value:g}"


def chart_cell(position: ChartPosition | None) -> str:
    """Format a Core Domain Chart position for a table cell.

    Args:
        position: Position.

    Returns:
        ``differentiation / complexity``, prefixed by an explicit classification and
        followed by the horizon when known.
    """
    if position is None:
        return ""
    parts = [position.classification] if position.classification else []
    if position.differentiation is not None or position.complexity is not None:
        coords = f"{_coord_text(position.differentiation)} / {_coord_text(position.complexity)}"
        parts.append(f"at {coords}" if parts else coords)
    text = " ".join(parts)
    return f"{text} ({position.horizon_months} months)" if position.horizon_months else text


def _pattern_cell(relation: Relation) -> str:
    """Summarise an edge's patterns for the relations table.

    Args:
        relation: Edge.

    Returns:
        ``OHS → ACL`` or ``Partnership (symmetric)``.
    """
    if relation.is_symmetric:
        return f"{_titles(relation)} (symmetric)"
    up, down = side_badges(relation)
    return f"{'+'.join(up) or '-'} → {'+'.join(down) or '-'}"


def render_tables(model: ContextMap) -> str:
    """Render the map's Markdown tables (contexts, relations, chart, externals, processes).

    Args:
        model: Map.

    Returns:
        Markdown ending with a newline.
    """
    by_name = {s.name: s for s in model.subdomains}
    contexts = [
        [
            c.name,
            ", ".join(c.subdomains),
            _classification(model, c),
            ", ".join(
                filter(None, (getattr(by_name.get(n), "decision", None) for n in c.subdomains))
            ),
            c.complexity or "",
            ", ".join(c.teams),
            c.purpose,
        ]
        for c in model.contexts
    ]
    lines = _table(
        "Bounded contexts",
        (
            "Context",
            "Subdomain(s)",
            "Classification",
            "Decision",
            "Complexity",
            "Team(s)",
            "Purpose",
        ),
        contexts,
    ) or ["### Bounded contexts", "", "_No bounded contexts._", ""]
    lines += _table(
        "Relations",
        ("Upstream", "Downstream", "Patterns", "Interactions"),
        [
            [r.upstream, r.downstream, _pattern_cell(r), "; ".join(r.interactions)]
            for r in model.relations
        ],
    )
    lines += _table(
        "Subdomains (Core Domain Chart)",
        (
            "Subdomain",
            "Classification",
            "Decision",
            "Current (differentiation / complexity)",
            "Predicted",
        ),
        [
            [
                s.name,
                s.classification or "",
                s.decision or "",
                chart_cell(s.current),
                chart_cell(s.predicted),
            ]
            for s in model.subdomains
        ],
    )
    lines += _table(
        "External systems",
        ("Name", "Kind"),
        [[e.name, e.kind or ""] for e in model.external_systems],
    )
    lines += _table(
        "Processes", ("Process", "Criticality"), [[p.name, p.criticality] for p in model.processes]
    )
    return "\n".join(lines).rstrip("\n") + "\n"


def render_markdown(model: ContextMap, *, title: str = "Context map") -> str:
    """Render the Mermaid diagram and the tables as one Markdown section.

    Args:
        model: Map.
        title: Section heading.

    Returns:
        Markdown ending with a newline.
    """
    return f"## {title}\n\n{fence(render_mermaid(model))}\n{render_tables(model)}"

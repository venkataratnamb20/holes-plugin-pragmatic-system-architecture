"""Safe Mermaid ``flowchart`` building blocks and a structural checker.

Every label that reaches a diagram comes from a user's workshop file, so it is
sanitised (control characters, ANSI, secrets), length-capped and entity-escaped before
being quoted. Node identifiers are ASCII slugs with a type prefix, which avoids
Mermaid's reserved words (``end``) and the ``o``/``x`` edge-letter pitfalls.

:func:`lint_flowchart` checks the subset of Mermaid this package emits (balanced
quotes and brackets, every edge endpoint declared, subgraphs closed); renderers are
tested against it.

Examples:
    >>> ids = make_ids(["Drug Prescription"], "ctx_")
    >>> edge(ids["Drug Prescription"], "ext_registry", "D ACL")
    'ctx_drug_prescription -->|"D ACL"| ext_registry'
    >>> label('Say "hi"')
    'Say #quot;hi#quot;'
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from pragmatic_arch.core.textutil import sanitize_line

_ESCAPES: tuple[tuple[str, str], ...] = (
    ("#", "#35;"),  # first: every other escape introduces a '#'
    ('"', "#quot;"),
    ("<", "#lt;"),
    (">", "#gt;"),
    ("`", "#96;"),
    ("|", "#124;"),
)

SHAPES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "box": ("[", "]"),
        "round": ("(", ")"),
        "stadium": ("([", "])"),
        "subroutine": ("[[", "]]"),
        "hexagon": ("{{", "}}"),
        "flag": (">", "]"),
        "parallelogram": ("[/", "/]"),
    }
)
"""Node shape name to Mermaid opening/closing delimiters (around the quoted label)."""

ARROWS: Mapping[str, str] = MappingProxyType(
    {"solid": "-->", "dotted": "-.->", "both": "<-->", "line": "---", "dotted-line": "-.-"}
)
"""Edge style name to Mermaid link syntax."""

_ID = r"[A-Za-z][A-Za-z0-9_]*"
_HEADER = re.compile(r"^(?:flowchart|graph)(?:\s+(?:TB|TD|BT|RL|LR))?$")
_NODE = re.compile(rf"^({_ID})\s*(?:\[|\(|\{{|>)")
_EDGE = re.compile(rf'^({_ID})\s+(?:<-->|-->|-\.->|---|-\.-)(?:\|"[^"]*"\|)?\s+({_ID})$')
_SUBGRAPH = re.compile(rf'^subgraph\s+({_ID})(?:\s*\["[^"]*"\])?$')
_DIRECTIVES = ("classDef ", "class ", "style ", "linkStyle ", "direction ")
_QUOTED = re.compile(r'"[^"]*"')
_PAIRS = {")": "(", "]": "[", "}": "{"}


def label(text: str, *, max_len: int = 80) -> str:
    """Make untrusted text safe inside a double-quoted Mermaid label.

    Args:
        text: Raw label text.
        max_len: Maximum length before escaping.

    Returns:
        Single-line, redacted, entity-escaped text.
    """
    safe = sanitize_line(text, max_len=max_len)
    for raw, escaped in _ESCAPES:
        safe = safe.replace(raw, escaped)
    return safe


def make_ids(names: Iterable[str], prefix: str) -> dict[str, str]:
    """Assign a unique ASCII node identifier to each distinct name.

    Args:
        names: Display names in a stable order (duplicates keep their first id).
        prefix: Identifier prefix starting with a letter other than ``o``/``x``.

    Returns:
        Name to identifier.
    """
    ids: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        if name in ids:
            continue
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "n"
        candidate, n = f"{prefix}{slug}", 1
        while candidate in used:
            n += 1
            candidate = f"{prefix}{slug}_{n}"
        ids[name] = candidate
        used.add(candidate)
    return ids


def node(node_id: str, text: str, shape: str = "box") -> str:
    """Render a node declaration.

    Args:
        node_id: Identifier from :func:`make_ids`.
        text: Label; already escaped with :func:`label` when it is user text.
        shape: Key of :data:`SHAPES`.

    Returns:
        A statement such as ``a(["Patient"])``.
    """
    opening, closing = SHAPES[shape]
    return f'{node_id}{opening}"{text}"{closing}'


def edge(source: str, target: str, text: str = "", style: str = "solid") -> str:
    """Render an edge, optionally labelled.

    Args:
        source: Source identifier.
        target: Target identifier.
        text: Raw label text (escaped here); empty for no label.
        style: Key of :data:`ARROWS`.

    Returns:
        A statement such as ``a -->|"x"| b``.
    """
    arrow = ARROWS[style]
    return f'{source} {arrow}|"{label(text)}"| {target}' if text else f"{source} {arrow} {target}"


def fence(source: str) -> str:
    """Wrap Mermaid source in a Markdown code fence.

    Args:
        source: Diagram source ending with a newline.

    Returns:
        The fenced block ending with a newline.
    """
    return f"```mermaid\n{source}```\n"


def _balanced(line: str) -> bool:
    """Check bracket balance outside quoted labels (flag nodes open with ``>``).

    Args:
        line: One statement.

    Returns:
        ``True`` when (), [] and {} are balanced.
    """
    bare = _QUOTED.sub("", line)
    flag = re.match(rf"^{_ID}>", bare)
    if flag:
        bare = bare[: flag.end() - 1] + "[" + bare[flag.end() :]
    stack: list[str] = []
    for char in bare:
        if char in "([{":
            stack.append(char)
        elif char in _PAIRS and (not stack or stack.pop() != _PAIRS[char]):
            return False
    return not stack


def _statement_problem(line: str, number: int, depth: int) -> tuple[str | None, int]:
    """Classify one statement, returning a problem (if any) and the new subgraph depth.

    Args:
        line: Stripped statement.
        number: 1-based line number.
        depth: Open subgraphs before this line.

    Returns:
        ``(problem or None, depth after the line)``.
    """
    if line.count('"') % 2:
        return f"line {number}: unbalanced quotes", depth
    if not _balanced(line):
        return f"line {number}: unbalanced brackets", depth
    if _SUBGRAPH.match(line):
        return None, depth + 1
    if line == "end":
        return (f"line {number}: 'end' without subgraph", 0) if depth == 0 else (None, depth - 1)
    if line.startswith(_DIRECTIVES) or _EDGE.match(line) or _NODE.match(line):
        return None, depth
    return f"line {number}: unrecognised statement", depth


def lint_flowchart(text: str) -> tuple[str, ...]:
    """Check the Mermaid subset emitted by this package.

    Args:
        text: Diagram source.

    Returns:
        Problems such as ``"line 3: undeclared node 'b'"`` (empty when well formed).
    """
    lines = text.splitlines()
    if not lines or not _HEADER.match(lines[0].strip()):
        return ("line 1: expected 'flowchart' header",)
    problems: list[str] = []
    declared: set[str] = set()
    edges: list[tuple[int, str, str]] = []
    depth = 0
    for number, raw in enumerate(lines[1:], 2):
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        problem, depth = _statement_problem(line, number, depth)
        if problem:
            problems.append(problem)
            continue
        found = _SUBGRAPH.match(line) or _NODE.match(line)
        linked = _EDGE.match(line)
        if linked:
            edges.append((number, linked.group(1), linked.group(2)))
        elif found:
            declared.add(found.group(1))
    for number, *ends in edges:
        problems += [f"line {number}: undeclared node {e!r}" for e in ends if e not in declared]
    if depth:
        problems.append("unclosed subgraph")
    return tuple(problems)

r"""Composite-availability mini-language: tokenizer, recursive-descent parser, evaluator.

Grammar (case-insensitive keywords, whitespace ignored)::

    expr      := group | component
    group     := ("serial" | "parallel") "(" expr ("," expr)* ")"
    component := [label ":"] number ["%"]          # number is a percentage, 0..100
    label     := [A-Za-z_][A-Za-z0-9_.-]*

Book Step 3 (P4/F3/F4): components on one request path are *serial* and multiply;
a fallback or failover pair is *parallel*: ``1 - (1 - A)(1 - B)``. The plugin
generalises parallel groups to n members, assuming independent failures and full
takeover. Arithmetic is exact (``fractions.Fraction``) so a chain can never "round up"
past its weakest member; rounding happens only for display.

The input is never evaluated as code: a hand-written recursive-descent parser builds a
small immutable AST (:class:`Component`, :class:`Group`) with length and depth limits.

Examples:
    >>> node = parse("serial(99.9, parallel(db:99.5, replica:99.5))")
    >>> to_text(node)
    'serial(99.9, parallel(db:99.5, replica:99.5))'
    >>> decimal_text(availability(node))
    '0.998975025'
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import TypeAlias

from pragmatic_arch.calc.common import MINUS, TIMES, CalcInputError, exact, fmt_pct

OPERATORS: frozenset[str] = frozenset({"serial", "parallel"})
MAX_EXPRESSION_CHARS = 4096
"""Longest accepted expression (plugin safety limit)."""
MAX_DEPTH = 32
"""Deepest accepted group nesting (plugin safety limit; keeps recursion bounded)."""
_PREFIX = "composite expression: "


@dataclass(frozen=True)
class Component:
    """A leaf: one component's availability.

    Attributes:
        percent: Availability as an exact percentage in ``[0, 100]``.
        label: Optional name, e.g. ``db``.
    """

    percent: Fraction
    label: str = ""


@dataclass(frozen=True)
class Group:
    """A serial chain or a parallel (fallback/failover) group.

    Attributes:
        op: ``serial`` or ``parallel``.
        children: Member nodes, in input order.
    """

    op: str
    children: tuple[Node, ...]


Node: TypeAlias = Component | Group


@dataclass(frozen=True)
class Token:
    """A lexical token.

    Attributes:
        kind: ``number``, ``ident``, ``punct`` or ``end``.
        text: Source text (empty for ``end``).
        column: 1-based column of the first character.
    """

    kind: str
    text: str
    column: int


@dataclass(frozen=True)
class CompositeStep:
    """Worked evaluation of one node, so users can follow the arithmetic.

    Attributes:
        kind: ``component``, ``serial`` or ``parallel``.
        label: Component label (empty for groups or unlabelled components).
        expression: Canonical text of the sub-expression.
        formula: Human formula over the children's values, e.g. ``99.9% x 99.5%``.
        availability_pct: Resulting availability in percent.
        children: Steps for the members of a group.
    """

    kind: str
    label: str
    expression: str
    formula: str
    availability_pct: float
    children: tuple[CompositeStep, ...] = ()


_TOKEN_RE = re.compile(
    r"(?P<ws>\s+)"
    r"|(?P<number>\d+(?:\.\d*)?|\.\d+)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_.\-]*)"
    r"|(?P<punct>[(),:%])"
)


def tokenize(text: str) -> tuple[Token, ...]:
    """Split an expression into tokens (whitespace dropped, ``end`` token appended).

    Args:
        text: Expression source.

    Returns:
        Tokens with 1-based columns.

    Raises:
        CalcInputError: On a character that starts no token.
    """
    tokens: list[Token] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            raise CalcInputError(
                f"{_PREFIX}unexpected character {text[position]!r} at column {position + 1}"
            )
        kind = match.lastgroup or ""
        if kind != "ws":
            tokens.append(Token(kind, match.group(), position + 1))
        position = match.end()
    tokens.append(Token("end", "", len(text) + 1))
    return tuple(tokens)


def _describe(token: Token) -> str:
    """Describe a token for error messages.

    Args:
        token: Token.

    Returns:
        ``end of expression`` or the quoted token text.
    """
    return "end of expression" if token.kind == "end" else repr(token.text)


def _expected(token: Token, what: str) -> CalcInputError:
    """Build a parse error for an unexpected token.

    Args:
        token: Offending token.
        what: Description of what the grammar allows here.

    Returns:
        The error to raise.
    """
    return CalcInputError(
        f"{_PREFIX}expected {what} at column {token.column}, found {_describe(token)}"
    )


def parse(text: str) -> Node:
    """Parse an availability expression into an AST.

    Args:
        text: E.g. ``"serial(99.9, parallel(99.5, 99.5), 99.95)"``.

    Returns:
        The root node.

    Raises:
        CalcInputError: On syntax errors, values above 100 %, or inputs that are too long
            or nested too deeply.
    """
    if len(text) > MAX_EXPRESSION_CHARS:
        raise CalcInputError(f"{_PREFIX}longer than {MAX_EXPRESSION_CHARS} characters")
    tokens = tokenize(text)
    node, index = _parse_expr(tokens, 0, 0)
    tail = tokens[index]
    if tail.kind != "end":
        raise CalcInputError(
            f"{_PREFIX}unexpected {_describe(tail)} at column {tail.column} "
            "after a complete expression"
        )
    return node


def _parse_expr(tokens: Sequence[Token], index: int, depth: int) -> tuple[Node, int]:
    """Parse ``expr`` starting at ``index``.

    Args:
        tokens: Token stream (ends with an ``end`` token).
        index: Current position.
        depth: Current group nesting.

    Returns:
        ``(node, next_index)``.

    Raises:
        CalcInputError: On syntax errors or excessive nesting.
    """
    token = tokens[index]
    if token.kind == "number":
        return _parse_component(tokens, index, "")
    if token.kind == "ident":
        following = tokens[index + 1]
        if following.text == "(":
            op = token.text.lower()
            if op not in OPERATORS:
                raise CalcInputError(
                    f"{_PREFIX}unknown function {token.text!r} at column {token.column} "
                    "(use serial(...) or parallel(...))"
                )
            if depth >= MAX_DEPTH:
                raise CalcInputError(f"{_PREFIX}nests deeper than {MAX_DEPTH} levels")
            return _parse_group(tokens, index + 2, op, depth + 1)
        if following.text == ":":
            return _parse_component(tokens, index + 2, token.text)
        raise _expected(following, "'(' or ':'")
    raise _expected(token, "a percentage, serial(...) or parallel(...)")


def _parse_group(tokens: Sequence[Token], index: int, op: str, depth: int) -> tuple[Group, int]:
    """Parse the comma-separated members of a group after its ``(``.

    Args:
        tokens: Token stream.
        index: Position of the first member.
        op: ``serial`` or ``parallel``.
        depth: Nesting depth of this group.

    Returns:
        ``(group, index_after_closing_paren)``.

    Raises:
        CalcInputError: On syntax errors.
    """
    children: list[Node] = []
    while True:
        child, index = _parse_expr(tokens, index, depth)
        children.append(child)
        token = tokens[index]
        if token.text == ",":
            index += 1
        elif token.text == ")":
            return Group(op, tuple(children)), index + 1
        else:
            raise _expected(token, "',' or ')'")


def _parse_component(tokens: Sequence[Token], index: int, label: str) -> tuple[Component, int]:
    """Parse ``number ["%"]`` at ``index``.

    Args:
        tokens: Token stream.
        index: Position of the number.
        label: Label already read (may be empty).

    Returns:
        ``(component, next_index)``.

    Raises:
        CalcInputError: When no number is present or it exceeds 100.
    """
    token = tokens[index]
    if token.kind != "number":
        raise _expected(token, "a percentage")
    value = Fraction(token.text)
    if value > 100:
        raise CalcInputError(
            f"{_PREFIX}availability {token.text}% at column {token.column} is above 100%"
        )
    index += 1
    if tokens[index].text == "%":
        index += 1
    return Component(value, label), index


def decimal_text(value: Fraction, max_places: int = 12) -> str:
    """Render a fraction as decimal text, exact when it terminates within ``max_places``.

    Args:
        value: Exact value.
        max_places: Decimal places kept (rounded half up beyond that).

    Returns:
        Text without trailing zeros, e.g. ``"0.998975025"``.
    """
    sign = "-" if value < 0 else ""
    scale = 10**max_places
    scaled = math.floor(abs(value) * scale + Fraction(1, 2))
    integer, fraction = divmod(scaled, scale)
    digits = str(fraction).rjust(max_places, "0").rstrip("0")
    text = f"{integer}.{digits}" if digits else str(integer)
    return "0" if text == "0" else sign + text


def to_text(node: Node) -> str:
    """Render a node in canonical form (lower-case operators, ``", "`` separators).

    ``parse(to_text(n)) == n`` for every parsed node.

    Args:
        node: AST node.

    Returns:
        Canonical expression text.
    """
    if isinstance(node, Component):
        number = decimal_text(node.percent, max_places=60)
        return f"{node.label}:{number}" if node.label else number
    return f"{node.op}({', '.join(to_text(child) for child in node.children)})"


def serial(values: Iterable[Fraction | float]) -> Fraction:
    """Availability of a serial chain: the product of its members (book F3).

    Args:
        values: Member availabilities as fractions of 1.

    Returns:
        Exact product (1 for an empty chain).
    """
    result = Fraction(1)
    for value in values:
        result *= exact(value)
    return result


def parallel(values: Iterable[Fraction | float]) -> Fraction:
    """Availability of a redundant group: ``1 - Π(1 - Aᵢ)`` (book F4, generalised).

    Args:
        values: Member availabilities as fractions of 1.

    Returns:
        Exact availability (0 for an empty group).
    """
    down = Fraction(1)
    for value in values:
        down *= 1 - exact(value)
    return 1 - down


def availability(node: Node) -> Fraction:
    """Evaluate a node to an exact availability fraction in ``[0, 1]``.

    Args:
        node: AST node.

    Returns:
        Availability as a fraction of 1.
    """
    if isinstance(node, Component):
        return node.percent / 100
    values = [availability(child) for child in node.children]
    return serial(values) if node.op == "serial" else parallel(values)


def components(node: Node) -> tuple[Component, ...]:
    """List the leaves of a node in input order.

    Args:
        node: AST node.

    Returns:
        All components.
    """
    if isinstance(node, Component):
        return (node,)
    return tuple(leaf for child in node.children for leaf in components(child))


def _pct(value: Fraction) -> str:
    """Format an availability fraction as a percentage for formulas.

    Args:
        value: Availability as a fraction of 1.

    Returns:
        E.g. ``"99.9975%"``.
    """
    return fmt_pct(float(value * 100), 7)


def explain(node: Node) -> CompositeStep:
    """Evaluate a node keeping every intermediate value (the "working").

    Args:
        node: AST node.

    Returns:
        A tree of :class:`CompositeStep` mirroring the AST.
    """
    value = availability(node)
    if isinstance(node, Component):
        return CompositeStep(
            "component", node.label, to_text(node), _pct(value), float(value * 100)
        )
    children = tuple(explain(child) for child in node.children)
    shares = [availability(child) for child in node.children]
    if node.op == "serial":
        formula = f" {TIMES} ".join(_pct(v) for v in shares)
    else:
        formula = f"1 {MINUS} " + f" {TIMES} ".join(f"(1 {MINUS} {_pct(v)})" for v in shares)
    return CompositeStep(node.op, "", to_text(node), formula, float(value * 100), children)

r"""Deployment analyzer: deployables, infrastructure and the service call graph.

Book Step 4 (choose the deployment strategy) and Step 1 (pragmatism): the analyzer
inventories every *deployment unit* a repository declares and the infrastructure it
leans on, then looks for the conditions the book warns cancel the benefits of
distribution:

* ``DEP-DISTRIBUTED-MONOLITH`` - two or more units that share a database, import each
  other's code or share a domain library (the book never uses the name; the plugin
  groups the conditions it warns about under it, hence ``added``);
* ``DEP-SYNC-CHAIN`` - synchronous service-to-service calls: one service calling five or
  more others is the book's red flag; chains of three or more hops and call cycles are
  plugin thresholds (``added``);
* ``DEP-LOCKSTEP-CI`` - one pipeline that deploys every unit without path filters;
* ``DEP-OVERENGINEERING`` - more units than active contributors, heavy infrastructure
  against a tiny stated load, or Kubernetes for one or two single-replica services;
* ``DEP-SINGLE-REPLICA`` - a gateway, broker or database running as one instance
  (the book asks for more than one gateway instance, three broker nodes and a database
  replica); severity follows the SLA from the environment artifact.

Design (Pipeline of pure stages): file index → deployable discovery (a Registry of
Strategy functions, one per technology) → merge into logical services → infrastructure
catalogue → call graph → rules. Side effects are limited to reading the snapshot; cross-
analyzer inputs arrive through ``ctx.results`` (``database``, ``history``) and
``ctx.facts`` (imports, commits).

The module also ships a small, safe, stdlib-only YAML reader (:func:`parse_yaml`) that
is adequate for Docker Compose, Kubernetes manifests and CI workflows, plus the hook
helper :func:`infra_additions`.

YAML reader limits (documented contract): block mappings and sequences, compact
``- key: value`` items, single- and multi-line flow collections, plain/quoted/block
scalars, comments, anchors, aliases and ``<<`` merge keys, tags (ignored) and multiple
documents are supported. Complex keys (``? key``), YAML type resolution (every scalar is
text; ``~``/``null``/empty are ``None``), multi-line flow scalars beyond
:data:`MAX_FLOW_LINES` lines and nesting deeper than :data:`MAX_YAML_DEPTH` are not;
anything it cannot make sense of is skipped line by line. It never raises.

Examples:
    >>> doc = parse_yaml("services:\n  web:\n    image: redis:7\n")[0]
    >>> y_text(y_get(doc, "services", "web", "image"))
    'redis:7'
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import cached_property
from itertools import pairwise
from types import MappingProxyType
from typing import TypeAlias

from pragmatic_arch.core.artifacts import parse_blocks
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.graph import cycles, strongly_connected_components
from pragmatic_arch.core.metrics import Deployable, DeploymentMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import line_index, tokens

# =========================================================================== YAML reader

MAX_YAML_DEPTH = 64
"""Deepest nesting the YAML reader descends into (deeper blocks become ``None``)."""

MAX_FLOW_LINES = 200
"""Longest multi-line flow collection or quoted scalar the reader accumulates."""

MAX_YAML_LINES = 100_000
"""Lines read from one YAML text (the rest is ignored)."""

_NULLS = frozenset({"", "~", "null", "Null", "NULL"})
_DOC_START = re.compile(r"^---(?:[ \t]|$)")
_DOC_END = re.compile(r"^\.\.\.(?:[ \t]|$)")
_KEY_COLON = re.compile(r":(?=[ \t]|$)")
_BLOCK_HEADER = re.compile(r"^[|>](?:[1-9][+-]?|[+-][1-9]?)?$")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}
_NOT_KEY_START = frozenset("[{?*&!|>%@`#")
_QUOTE_OPENERS = frozenset(" \t:-[{,")


@dataclass(frozen=True)
class YScalar:
    """A scalar (always text: the reader performs no type resolution).

    Attributes:
        text: Value, or ``None`` for null/empty.
        line: 1-based line in the source text.
    """

    text: str | None
    line: int


@dataclass(frozen=True)
class YSeq:
    """A sequence.

    Attributes:
        items: Item nodes in order.
        line: Line of the first item.
    """

    items: tuple[YNode, ...]
    line: int


@dataclass(frozen=True)
class YMap:
    """A mapping (duplicate keys: the last one wins on lookup, like common parsers).

    Attributes:
        entries: ``(key, value)`` pairs in document order (merged keys last).
        line: Line of the first key.
        key_lines: Line of each entry's key, parallel to ``entries``.
    """

    entries: tuple[tuple[str, YNode], ...]
    line: int
    key_lines: tuple[int, ...] = ()

    @cached_property
    def _index(self) -> dict[str, int]:
        """Key to position of its last occurrence."""
        return {key: pos for pos, (key, _) in enumerate(self.entries)}

    def get(self, key: str) -> YNode | None:
        """Look up a value.

        Args:
            key: Key text.

        Returns:
            The value node, or ``None`` when absent.
        """
        pos = self._index.get(key)
        return None if pos is None else self.entries[pos][1]

    def line_of(self, key: str) -> int | None:
        """Return the line of a key.

        Args:
            key: Key text.

        Returns:
            1-based line, or ``None`` when absent.
        """
        pos = self._index.get(key)
        return None if pos is None else self.key_lines[pos]

    def keys(self) -> tuple[str, ...]:
        """Return the keys in document order.

        Returns:
            Keys (duplicates kept).
        """
        return tuple(key for key, _ in self.entries)


YNode: TypeAlias = "YScalar | YSeq | YMap"
"""Any node produced by :func:`parse_yaml`."""


def y_get(node: YNode | None, *keys: str) -> YNode | None:
    """Walk nested mappings.

    Args:
        node: Starting node.
        *keys: Keys to follow.

    Returns:
        The node at the end of the path, or ``None`` when any step is missing or not a
        mapping.
    """
    for key in keys:
        if not isinstance(node, YMap):
            return None
        node = node.get(key)
    return node


def y_text(node: YNode | None) -> str | None:
    """Return a scalar's text.

    Args:
        node: Any node.

    Returns:
        The text, or ``None`` for non-scalars and nulls.
    """
    return node.text if isinstance(node, YScalar) else None


def y_items(node: YNode | None) -> tuple[YNode, ...]:
    """Return a sequence's items.

    Args:
        node: Any node.

    Returns:
        The items (empty for non-sequences).
    """
    return node.items if isinstance(node, YSeq) else ()


def y_entries(node: YNode | None) -> tuple[tuple[str, YNode], ...]:
    """Return a mapping's entries.

    Args:
        node: Any node.

    Returns:
        ``(key, value)`` pairs (empty for non-mappings).
    """
    return node.entries if isinstance(node, YMap) else ()


@dataclass
class _Doc:
    """Mutable cursor state of one document parse (private to :func:`parse_yaml`)."""

    raw: list[str]
    indent: list[int]
    text: list[str]
    number: list[int]
    anchors: dict[str, YNode] = field(default_factory=dict)

    @property
    def size(self) -> int:
        """Return the number of lines."""
        return len(self.raw)

    def next_content(self, i: int) -> int:
        """Return the first index at or after ``i`` holding content.

        Args:
            i: Start index.

        Returns:
            Index of a non-blank, non-comment line, or :attr:`size`.
        """
        while i < len(self.text) and not self.text[i]:
            i += 1
        return i


def _strip_comment(line: str) -> str:
    """Remove a trailing ``# comment`` while honouring quoted scalars.

    Args:
        line: Raw line.

    Returns:
        The line without its comment.
    """
    if "#" not in line:
        return line
    quote = ""
    prev = " "
    i = 0
    while i < len(line):
        char = line[i]
        if quote:
            if quote == '"' and char == "\\":
                i += 2
                continue
            if char == quote:
                if quote == "'" and line.startswith("''", i):
                    i += 2
                    continue
                quote = ""
        elif char in "\"'" and prev in _QUOTE_OPENERS:
            quote = char
        elif char == "#" and prev in " \t":
            return line[:i]
        prev = char
        i += 1
    return line


def _is_item(text: str) -> bool:
    """Tell whether content starts a block sequence item.

    Args:
        text: Stripped content.

    Returns:
        ``True`` for ``-`` alone or ``-`` followed by whitespace.
    """
    return text == "-" or text.startswith(("- ", "-\t"))


def _quoted_end(text: str) -> int:
    """Find the end of the quoted scalar starting at ``text[0]``.

    Args:
        text: Text starting with a quote character.

    Returns:
        Index just past the closing quote, or -1 when unterminated.
    """
    quote = text[0]
    i = 1
    while i < len(text):
        char = text[i]
        if quote == '"' and char == "\\":
            i += 2
            continue
        if char == quote:
            if quote == "'" and text.startswith("''", i):
                i += 2
                continue
            return i + 1
        i += 1
    return -1


def _unquote(token: str) -> str:
    """Decode a complete quoted scalar.

    Args:
        token: Quoted text including both quotes.

    Returns:
        The decoded value.
    """
    body = token[1:-1]
    if token[0] == "'":
        return body.replace("''", "'")
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), body)


def _split_key(text: str) -> tuple[str, str] | None:
    """Split ``key: value`` content.

    Args:
        text: Stripped content (not a sequence item).

    Returns:
        ``(key, rest)`` or ``None`` when the content is not a mapping entry.
    """
    if not text or text[0] in _NOT_KEY_START:
        return None
    if text[0] in "\"'":
        end = _quoted_end(text)
        rest = text[end:].lstrip() if end > 0 else ""
        if not rest.startswith(":") or rest[1:2] not in ("", " ", "\t"):
            return None
        return _unquote(text[:end]), rest[1:].strip()
    found = _KEY_COLON.search(text)
    key = text[: found.start()].rstrip() if found else ""
    if not found or not key:
        return None
    return key, text[found.end() :].strip()


def _take_props(rest: str) -> tuple[str | None, str]:
    """Strip a leading anchor (``&name``) and/or tag (``!tag``).

    Args:
        rest: Value text.

    Returns:
        ``(anchor name or None, remaining text)``.
    """
    anchor = None
    for _ in range(2):
        if rest[:1] in ("&", "!"):
            parts = rest[1:].split(None, 1)
            if rest[0] == "&":
                anchor = parts[0] if parts else ""
            rest = parts[1].strip() if len(parts) > 1 else ""
    return anchor, rest


def _make_map(entries: list[tuple[str, YNode, int]], line: int) -> YMap:
    """Build a mapping, applying ``<<`` merge keys (explicit keys win).

    Args:
        entries: ``(key, value, key line)`` in document order.
        line: Line of the mapping.

    Returns:
        The mapping.
    """
    explicit = [entry for entry in entries if entry[0] != "<<"]
    seen = {key for key, _, _ in explicit}
    merged: list[tuple[str, YNode, int]] = []
    for key, value, _ in entries:
        if key != "<<":
            continue
        for source in value.items if isinstance(value, YSeq) else (value,):
            if not isinstance(source, YMap):
                continue
            for (name, node), name_line in zip(source.entries, source.key_lines, strict=False):
                if name not in seen:
                    seen.add(name)
                    merged.append((name, node, name_line))
    rows = explicit + merged
    return YMap(tuple((key, value) for key, value, _ in rows), line, tuple(ln for _, _, ln in rows))


# ---------------------------------------------------------------- flow collections


def _skip_ws(text: str, pos: int) -> int:
    """Advance past spaces and tabs.

    Args:
        text: Flow text.
        pos: Start position.

    Returns:
        First non-blank position (or ``len(text)``).
    """
    while pos < len(text) and text[pos] in " \t":
        pos += 1
    return pos


def _flow_plain_end(text: str, pos: int) -> int:
    """Find where a plain flow scalar ends.

    Args:
        text: Flow text.
        pos: Start of the scalar.

    Returns:
        Index of the terminating delimiter (or ``len(text)``).
    """
    end = pos
    while end < len(text) and text[end] not in ",]}":
        if text[end] == ":" and (end + 1 == len(text) or text[end + 1] in " ,]}"):
            break
        end += 1
    return end


def _flow(
    text: str, pos: int, line: int, anchors: dict[str, YNode], depth: int
) -> tuple[YNode, int]:
    """Parse one flow node.

    Args:
        text: Flow text.
        pos: Start position.
        line: Source line for every node.
        anchors: Known anchors.
        depth: Nesting depth.

    Returns:
        ``(node, position after it)``.
    """
    pos = _skip_ws(text, pos)
    if pos >= len(text):
        return YScalar(None, line), pos
    if depth > MAX_YAML_DEPTH:
        return YScalar(text[pos:].strip(), line), len(text)
    if text[pos] in "[{":
        return _flow_collection(text, pos, line, anchors, depth)
    return _flow_scalar(text, pos, line, anchors)


def _flow_scalar(text: str, pos: int, line: int, anchors: dict[str, YNode]) -> tuple[YNode, int]:
    """Parse a quoted, alias or plain flow scalar.

    Args:
        text: Flow text.
        pos: Start position (not blank).
        line: Source line.
        anchors: Known anchors.

    Returns:
        ``(node, position after it)``.
    """
    if text[pos] in "\"'":
        end = _quoted_end(text[pos:])
        if end < 0:
            return YScalar(text[pos + 1 :].strip() or None, line), len(text)
        return YScalar(_unquote(text[pos : pos + end]), line), pos + end
    end = _flow_plain_end(text, pos)
    value = text[pos:end].strip()
    if value.startswith("*"):
        return anchors.get(value[1:].strip(), YScalar(None, line)), end
    return YScalar(None if value in _NULLS else value, line), end


def _flow_collection(
    text: str, pos: int, line: int, anchors: dict[str, YNode], depth: int
) -> tuple[YNode, int]:
    """Parse a ``[...]`` or ``{...}`` collection (tolerates missing closers).

    Args:
        text: Flow text.
        pos: Position of the opening bracket.
        line: Source line.
        anchors: Known anchors.
        depth: Nesting depth.

    Returns:
        ``(YSeq or YMap, position after the closer)``.
    """
    is_map = text[pos] == "{"
    closer = "}" if is_map else "]"
    items: list[YNode] = []
    entries: list[tuple[str, YNode, int]] = []
    pos += 1
    while True:
        pos = _skip_ws(text, pos)
        if pos >= len(text):
            break
        if text[pos] == closer:
            pos += 1
            break
        if text[pos] == ",":
            pos += 1
            continue
        node, end = _flow(text, pos, line, anchors, depth + 1)
        pos = max(end, pos + 1)
        if not is_map:
            items.append(node)
            continue
        value: YNode = YScalar(None, line)
        pos = _skip_ws(text, pos)
        if pos < len(text) and text[pos] == ":":
            value, end = _flow(text, pos + 1, line, anchors, depth + 1)
            pos = max(end, pos + 1)
        entries.append((y_text(node) or "", value, line))
    if is_map:
        return _make_map(entries, line), pos
    return YSeq(tuple(items), line), pos


# ---------------------------------------------------------------- block structure


def _block_scalar(doc: _Doc, i: int, floor: int, *, folded: bool) -> tuple[YNode, int]:
    """Read a ``|`` or ``>`` block scalar.

    Args:
        doc: Document state.
        i: Index of the header line.
        floor: Indentation of the owner; deeper (or blank) lines belong to the scalar.
        folded: ``True`` for ``>`` (lines joined with spaces).

    Returns:
        ``(scalar, next index)``.
    """
    j = i + 1
    body: list[str] = []
    while j < doc.size and (not doc.raw[j].strip() or doc.indent[j] > floor):
        body.append(doc.raw[j])
        j += 1
    widths = [len(line) - len(line.lstrip(" ")) for line in body if line.strip()]
    cut = min(widths, default=0)
    lines = [line[cut:].rstrip() if line.strip() else "" for line in body]
    while lines and not lines[-1]:
        lines.pop()
    joined = (" " if folded else "\n").join(lines)
    return YScalar(joined or None, doc.number[i]), j


def _flow_value(doc: _Doc, i: int, rest: str, floor: int, depth: int) -> tuple[YNode, int]:
    """Read a flow collection that may continue on following deeper lines.

    Args:
        doc: Document state.
        i: Index of the line where it starts.
        rest: Text from the opening bracket.
        floor: Indentation of the owner.
        depth: Nesting depth.

    Returns:
        ``(node, next index)``.
    """
    buffer = rest
    j = i + 1
    while (
        buffer.count("[") + buffer.count("{") > buffer.count("]") + buffer.count("}")
        and j < doc.size
        and j - i < MAX_FLOW_LINES
        and (not doc.text[j] or doc.indent[j] > floor or doc.text[j][0] in "]}")
    ):
        buffer += " " + doc.text[j]
        j += 1
    node, _ = _flow(buffer, 0, doc.number[i], doc.anchors, depth)
    return node, j


def _quoted_value(doc: _Doc, i: int, rest: str, floor: int) -> tuple[YNode, int]:
    """Read a quoted scalar, possibly spanning deeper continuation lines.

    Args:
        doc: Document state.
        i: Index of its first line.
        rest: Text from the opening quote.
        floor: Indentation of the owner.

    Returns:
        ``(scalar, next index)``.
    """
    line = doc.number[i]
    buffer = rest
    j = i + 1
    end = _quoted_end(buffer)
    while (
        end < 0
        and j < doc.size
        and j - i < MAX_FLOW_LINES
        and (not doc.text[j] or doc.indent[j] > floor)
    ):
        buffer += " " + doc.raw[j].strip()
        j += 1
        end = _quoted_end(buffer)
    if end > 0:
        return YScalar(_unquote(buffer[:end]), line), j
    return YScalar(" ".join(buffer[1:].split()) or None, line), j


def _plain_value(doc: _Doc, i: int, rest: str, floor: int) -> tuple[YNode, int]:
    """Read a plain scalar and its deeper continuation lines.

    Args:
        doc: Document state.
        i: Index of its first line.
        rest: Text on the first line.
        floor: Indentation of the owner.

    Returns:
        ``(scalar, next index)``.
    """
    parts = [rest]
    j = i + 1
    while True:
        k = doc.next_content(j)
        if k >= doc.size or doc.indent[k] <= floor or _split_key(doc.text[k]) is not None:
            break
        parts.append(doc.text[k])
        j = k + 1
    value = " ".join(parts)
    return YScalar(None if value in _NULLS else value, doc.number[i]), j


def _value(doc: _Doc, i: int, rest: str, floor: int, depth: int) -> tuple[YNode, int]:
    """Read an inline value (alias, block, flow, quoted or plain scalar).

    Args:
        doc: Document state.
        i: Index of the line holding the value.
        rest: Non-empty value text (properties already removed).
        floor: Indentation of the owner.
        depth: Nesting depth.

    Returns:
        ``(node, next index)``, the index always greater than ``i``.
    """
    if rest.startswith("*"):
        return doc.anchors.get(rest[1:].strip(), YScalar(None, doc.number[i])), i + 1
    if _BLOCK_HEADER.match(rest):
        return _block_scalar(doc, i, floor, folded=rest.startswith(">"))
    if rest[0] in "[{":
        return _flow_value(doc, i, rest, floor, depth)
    if rest[0] in "\"'":
        return _quoted_value(doc, i, rest, floor)
    return _plain_value(doc, i, rest, floor)


def _child(doc: _Doc, i: int, ind: int, depth: int) -> tuple[YNode, int]:
    """Read the block value of a key whose inline value is empty.

    Args:
        doc: Document state.
        i: Index of the key line.
        ind: Indentation of the key.
        depth: Nesting depth.

    Returns:
        ``(node, next index)``.
    """
    j = doc.next_content(i + 1)
    if j < doc.size and doc.indent[j] > ind:
        return _parse_at(doc, j, ind, depth + 1)
    if j < doc.size and doc.indent[j] == ind and _is_item(doc.text[j]):
        return _seq(doc, j, ind, depth + 1)
    return YScalar(None, doc.number[i]), i + 1


def _map(doc: _Doc, i: int, ind: int, depth: int) -> tuple[YNode, int]:
    """Read a block mapping whose keys sit at indentation ``ind``.

    Args:
        doc: Document state.
        i: Index of the first key.
        ind: Key indentation.
        depth: Nesting depth.

    Returns:
        ``(mapping, next index)``.
    """
    entries: list[tuple[str, YNode, int]] = []
    line = doc.number[i]
    while True:
        i = doc.next_content(i)
        if i >= doc.size or doc.indent[i] < ind:
            break
        text = doc.text[i]
        pair = None if doc.indent[i] > ind or _is_item(text) else _split_key(text)
        if pair is None:
            if doc.indent[i] == ind and _is_item(text):
                break
            i += 1  # stray line (template directive, bad indentation): skip it
            continue
        key, rest = pair
        key_line = doc.number[i]
        anchor, rest = _take_props(rest)
        node, i = _value(doc, i, rest, ind, depth + 1) if rest else _child(doc, i, ind, depth)
        if anchor:
            doc.anchors[anchor] = node
        entries.append((key, node, key_line))
    return _make_map(entries, line), i


def _seq(doc: _Doc, i: int, ind: int, depth: int) -> tuple[YNode, int]:
    """Read a block sequence whose dashes sit at indentation ``ind``.

    Args:
        doc: Document state.
        i: Index of the first item.
        ind: Dash indentation.
        depth: Nesting depth.

    Returns:
        ``(sequence, next index)``.
    """
    items: list[YNode] = []
    line = doc.number[i]
    while True:
        i = doc.next_content(i)
        if i >= doc.size or doc.indent[i] != ind or not _is_item(doc.text[i]):
            break
        text = doc.text[i]
        anchor, rest = _take_props(text[1:].strip())
        node: YNode
        if not rest:
            j = doc.next_content(i + 1)
            if j < doc.size and doc.indent[j] > ind:
                node, i = _parse_at(doc, j, ind, depth + 1)
            else:
                node, i = YScalar(None, doc.number[i]), i + 1
        elif _is_item(rest) or _split_key(rest) is not None:
            doc.indent[i] = ind + len(text) - len(rest)  # compact item: re-read in place
            doc.text[i] = rest
            node, i = _parse_at(doc, i, ind, depth + 1)
        else:
            node, i = _value(doc, i, rest, ind, depth + 1)
        if anchor:
            doc.anchors[anchor] = node
        items.append(node)
    return YSeq(tuple(items), line), i


def _parse_at(doc: _Doc, i: int, floor: int, depth: int) -> tuple[YNode, int]:
    """Read the node starting on content line ``i``.

    Args:
        doc: Document state.
        i: Index of a content line.
        floor: Indentation of the owner (scalar continuation lines must be deeper).
        depth: Nesting depth.

    Returns:
        ``(node, next index)``, the index always greater than ``i``.
    """
    if depth > MAX_YAML_DEPTH:
        j = i + 1
        while j < doc.size and (not doc.text[j] or doc.indent[j] > floor):
            j += 1
        return YScalar(None, doc.number[i]), j
    ind = doc.indent[i]
    text = doc.text[i]
    if _is_item(text):
        return _seq(doc, i, ind, depth)
    if _split_key(text) is not None:
        return _map(doc, i, ind, depth)
    anchor, rest = _take_props(text)
    node, j = _value(doc, i, rest, floor, depth) if rest else (YScalar(None, doc.number[i]), i + 1)
    if anchor:
        doc.anchors[anchor] = node
    return node, j


def _parse_document(lines: list[tuple[int, str]]) -> YNode | None:
    """Parse one document's lines.

    Args:
        lines: ``(line number, raw line)`` pairs.

    Returns:
        The root node, or ``None`` for an empty document.
    """
    raw = [text for _, text in lines]
    doc = _Doc(
        raw=raw,
        indent=[len(text) - len(text.lstrip(" ")) for text in raw],
        text=[_strip_comment(text).strip() for text in raw],
        number=[number for number, _ in lines],
    )
    start = doc.next_content(0)
    if start >= doc.size:
        return None
    return _parse_at(doc, start, -1, 0)[0]


def parse_yaml(text: str) -> tuple[YNode, ...]:
    r"""Parse YAML text into its non-empty documents (never raises).

    Args:
        text: YAML source (``\r\n`` line endings accepted).

    Returns:
        One root node per non-empty document, in order.

    Examples:
        >>> [y_text(y_get(d, "kind")) for d in parse_yaml("kind: A\n---\nkind: B\n")]
        ['A', 'B']
    """
    documents: list[YNode] = []
    current: list[tuple[int, str]] = []

    def flush() -> None:
        node = _parse_document(current)
        if node is not None:
            documents.append(node)
        current.clear()

    for number, raw in enumerate(text.split("\n")[:MAX_YAML_LINES], 1):
        line = raw.rstrip("\r")
        if _DOC_START.match(line) or _DOC_END.match(line):
            flush()
        elif current or not line.startswith("%"):
            current.append((number, line))
    flush()
    return tuple(documents)


# ============================================================ infrastructure catalogue
# Data-driven registries (open/closed): adding a technology means adding a table row.

COMPONENT_ROLES: Mapping[str, str] = MappingProxyType(
    {
        "redis": "cache", "memcached": "cache",
        "kafka": "broker", "rabbitmq": "broker", "nats": "broker", "activemq": "broker",
        "pulsar": "broker", "mqtt": "broker", "sqs": "broker", "sns": "broker",
        "servicebus": "broker", "eventhubs": "broker", "pubsub": "broker", "kinesis": "broker",
        "zookeeper": "coordination", "consul": "coordination", "etcd": "coordination",
        "elasticsearch": "search", "solr": "search", "meilisearch": "search",
        "postgres": "db", "mysql": "db", "sqlserver": "db", "oracle": "db", "mongo": "db",
        "cassandra": "db", "dynamodb": "db", "cosmosdb": "db", "neo4j": "db",
        "clickhouse": "db", "influxdb": "db", "couchdb": "db", "cockroachdb": "db",
        "rds": "db", "cloudsql": "db",
        "nginx": "gateway", "traefik": "gateway", "envoy": "gateway", "kong": "gateway",
        "haproxy": "gateway", "apisix": "gateway", "krakend": "gateway", "yarp": "gateway",
        "ocelot": "gateway", "api-gateway": "gateway", "caddy": "gateway",
        "keycloak": "identity", "vault": "secrets", "minio": "storage",
        "prometheus": "observability", "grafana": "observability", "jaeger": "observability",
        "zipkin": "observability", "otel-collector": "observability", "loki": "observability",
        "kubernetes": "orchestration",
    }
)  # fmt: skip
"""Canonical infrastructure component name → role (cache, broker, db, gateway ...)."""

HEAVY_ROLES: frozenset[str] = frozenset({"broker", "cache", "search", "orchestration"})
"""Roles that count as heavy infrastructure for the over-engineering check (Step 1)."""

_IMAGE_COMPONENTS: Mapping[str, str] = MappingProxyType(
    {
        "postgres": "postgres", "postgresql": "postgres", "postgis": "postgres",
        "timescaledb": "postgres", "pgvector": "postgres", "mysql": "mysql",
        "mariadb": "mysql", "mssql/server": "sqlserver", "azure-sql-edge": "sqlserver",
        "mongo": "mongo", "mongodb": "mongo", "redis": "redis", "valkey": "redis",
        "memcached": "memcached", "rabbitmq": "rabbitmq", "kafka": "kafka",
        "redpanda": "kafka", "zookeeper": "zookeeper", "nats": "nats",
        "eclipse-mosquitto": "mqtt", "emqx": "mqtt", "activemq": "activemq",
        "artemis": "activemq", "pulsar": "pulsar", "elasticsearch": "elasticsearch",
        "opensearch": "elasticsearch", "solr": "solr", "meilisearch": "meilisearch",
        "cassandra": "cassandra", "neo4j": "neo4j", "clickhouse-server": "clickhouse",
        "clickhouse": "clickhouse", "influxdb": "influxdb", "couchdb": "couchdb",
        "cockroach": "cockroachdb", "nginx": "nginx", "nginx-unprivileged": "nginx",
        "traefik": "traefik", "envoy": "envoy", "kong": "kong", "haproxy": "haproxy",
        "apisix": "apisix", "krakend": "krakend", "caddy": "caddy", "keycloak": "keycloak",
        "vault": "vault", "consul": "consul", "etcd": "etcd", "minio": "minio",
        "prometheus": "prometheus", "grafana": "grafana", "all-in-one": "jaeger",
        "jaeger": "jaeger", "zipkin": "zipkin", "opentelemetry-collector": "otel-collector",
        "opentelemetry-collector-contrib": "otel-collector", "loki": "loki",
    }
)  # fmt: skip
_IMAGE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("redis", "redis"), ("cp-kafka", "kafka"), ("cp-zookeeper", "zookeeper"),
    ("kafka", "kafka"), ("rabbitmq", "rabbitmq"), ("postgres", "postgres"),
    ("elasticsearch", "elasticsearch"), ("opensearch", "elasticsearch"),
)  # fmt: skip
_TOOLING_IMAGES: frozenset[str] = frozenset(
    {
        "wiremock", "mailhog", "mailpit", "maildev", "adminer", "pgadmin4", "pgadmin",
        "mongo-express", "redis-commander", "redisinsight", "kafka-ui", "akhq", "kafdrop",
        "localstack", "smtp4dev", "selenium", "playwright", "cypress", "swagger-ui",
        "mockserver", "azurite", "dynamodb-local",
    }
)  # fmt: skip
_TOOLING_WORDS: frozenset[str] = frozenset(
    {
        "test", "tests", "testing", "e2e", "playwright", "cypress", "selenium", "mock",
        "mocks", "stub", "stubs", "fake", "wiremock", "mailhog", "mailpit", "maildev",
        "adminer", "pgadmin", "localstack", "devcontainer", "storybook", "migrate",
        "migration", "migrations", "migrator", "seed", "seeder", "prestart", "docs",
        "swagger",
    }
)  # fmt: skip

_PACKAGES: Mapping[str, Mapping[str, str]] = MappingProxyType(
    {
        "npm": {
            "redis": "redis", "ioredis": "redis", "@redis/client": "redis", "bullmq": "redis",
            "bull": "redis", "memcached": "memcached", "memjs": "memcached",
            "kafkajs": "kafka", "node-rdkafka": "kafka",
            "@confluentinc/kafka-javascript": "kafka", "amqplib": "rabbitmq",
            "amqp-connection-manager": "rabbitmq", "rascal": "rabbitmq", "nats": "nats",
            "mqtt": "mqtt", "@aws-sdk/client-sqs": "sqs", "sqs-consumer": "sqs",
            "@aws-sdk/client-sns": "sns", "@azure/service-bus": "servicebus",
            "@azure/event-hubs": "eventhubs", "@google-cloud/pubsub": "pubsub",
            "@elastic/elasticsearch": "elasticsearch", "elasticsearch": "elasticsearch",
            "@opensearch-project/opensearch": "elasticsearch", "mongodb": "mongo",
            "mongoose": "mongo", "pg": "postgres", "postgres": "postgres",
            "pg-promise": "postgres", "mysql": "mysql", "mysql2": "mysql",
            "mssql": "sqlserver", "tedious": "sqlserver", "cassandra-driver": "cassandra",
            "neo4j-driver": "neo4j", "@aws-sdk/client-dynamodb": "dynamodb",
            "@azure/cosmos": "cosmosdb",
        },
        "pypi": {
            "redis": "redis", "aioredis": "redis", "redis-py-cluster": "redis",
            "pymemcache": "memcached", "python-memcached": "memcached",
            "kafka-python": "kafka", "confluent-kafka": "kafka", "aiokafka": "kafka",
            "pika": "rabbitmq", "aio-pika": "rabbitmq", "nats-py": "nats",
            "paho-mqtt": "mqtt", "elasticsearch": "elasticsearch",
            "elasticsearch-dsl": "elasticsearch", "opensearch-py": "elasticsearch",
            "pymongo": "mongo", "motor": "mongo", "mongoengine": "mongo",
            "psycopg2": "postgres", "psycopg2-binary": "postgres", "psycopg": "postgres",
            "asyncpg": "postgres", "pg8000": "postgres", "mysqlclient": "mysql",
            "pymysql": "mysql", "mysql-connector-python": "mysql", "aiomysql": "mysql",
            "pymssql": "sqlserver", "cassandra-driver": "cassandra", "neo4j": "neo4j",
            "azure-servicebus": "servicebus", "azure-eventhub": "eventhubs",
            "google-cloud-pubsub": "pubsub", "clickhouse-driver": "clickhouse",
            "influxdb-client": "influxdb",
        },
        "nuget": {
            "stackexchange.redis": "redis",
            "microsoft.extensions.caching.stackexchangeredis": "redis",
            "aspire.stackexchange.redis": "redis", "aspire.hosting.redis": "redis",
            "confluent.kafka": "kafka", "aspire.hosting.kafka": "kafka",
            "rabbitmq.client": "rabbitmq", "masstransit.rabbitmq": "rabbitmq",
            "aspire.rabbitmq.client": "rabbitmq", "aspire.hosting.rabbitmq": "rabbitmq",
            "easynetq": "rabbitmq", "nats.client": "nats", "nats.net": "nats",
            "azure.messaging.servicebus": "servicebus",
            "masstransit.azure.servicebus.core": "servicebus",
            "azure.messaging.eventhubs": "eventhubs", "nest": "elasticsearch",
            "elasticsearch.net": "elasticsearch",
            "elastic.clients.elasticsearch": "elasticsearch",
            "opensearch.client": "elasticsearch", "mongodb.driver": "mongo",
            "npgsql": "postgres", "npgsql.entityframeworkcore.postgresql": "postgres",
            "aspire.npgsql": "postgres",
            "aspire.npgsql.entityframeworkcore.postgresql": "postgres",
            "aspire.hosting.postgresql": "postgres", "mysqlconnector": "mysql",
            "mysql.data": "mysql", "pomelo.entityframeworkcore.mysql": "mysql",
            "microsoft.data.sqlclient": "sqlserver", "system.data.sqlclient": "sqlserver",
            "microsoft.entityframeworkcore.sqlserver": "sqlserver",
            "microsoft.azure.cosmos": "cosmosdb", "yarp.reverseproxy": "yarp",
            "ocelot": "ocelot",
        },
        "maven": {
            "spring-boot-starter-data-redis": "redis", "jedis": "redis",
            "lettuce-core": "redis", "redisson": "redis", "spring-kafka": "kafka",
            "kafka-clients": "kafka", "spring-cloud-starter-stream-kafka": "kafka",
            "spring-boot-starter-amqp": "rabbitmq", "amqp-client": "rabbitmq",
            "spring-rabbit": "rabbitmq", "jnats": "nats",
            "spring-boot-starter-data-elasticsearch": "elasticsearch",
            "elasticsearch-java": "elasticsearch",
            "elasticsearch-rest-high-level-client": "elasticsearch",
            "spring-boot-starter-data-mongodb": "mongo", "mongodb-driver-sync": "mongo",
            "mongo-java-driver": "mongo", "postgresql": "postgres",
            "r2dbc-postgresql": "postgres", "mysql-connector-java": "mysql",
            "mysql-connector-j": "mysql", "mariadb-java-client": "mysql",
            "mssql-jdbc": "sqlserver", "spring-boot-starter-data-cassandra": "cassandra",
            "spring-cloud-starter-gateway": "api-gateway",
        },
        "go": {
            "github.com/redis/go-redis": "redis", "github.com/go-redis/redis": "redis",
            "github.com/gomodule/redigo": "redis", "github.com/segmentio/kafka-go": "kafka",
            "github.com/ibm/sarama": "kafka", "github.com/shopify/sarama": "kafka",
            "github.com/confluentinc/confluent-kafka-go": "kafka",
            "github.com/twmb/franz-go": "kafka", "github.com/rabbitmq/amqp091-go": "rabbitmq",
            "github.com/streadway/amqp": "rabbitmq", "github.com/nats-io/nats.go": "nats",
            "github.com/elastic/go-elasticsearch": "elasticsearch",
            "github.com/olivere/elastic": "elasticsearch",
            "go.mongodb.org/mongo-driver": "mongo", "github.com/jackc/pgx": "postgres",
            "github.com/lib/pq": "postgres", "github.com/go-sql-driver/mysql": "mysql",
            "github.com/microsoft/go-mssqldb": "sqlserver",
            "github.com/denisenkom/go-mssqldb": "sqlserver",
            "github.com/bradfitz/gomemcache": "memcached",
        },
    }
)  # fmt: skip
_TERRAFORM: tuple[tuple[str, str], ...] = (
    ("aws_elasticache_", "redis"), ("aws_msk_", "kafka"), ("aws_mq_", "rabbitmq"),
    ("aws_sqs_", "sqs"), ("aws_sns_", "sns"), ("aws_kinesis_", "kinesis"),
    ("aws_db_instance", "rds"), ("aws_rds_", "rds"), ("aws_dynamodb_", "dynamodb"),
    ("aws_opensearch_", "elasticsearch"), ("aws_elasticsearch_", "elasticsearch"),
    ("aws_eks_", "kubernetes"), ("aws_api_gateway", "api-gateway"),
    ("aws_apigatewayv2", "api-gateway"), ("azurerm_redis_", "redis"),
    ("azurerm_servicebus_", "servicebus"), ("azurerm_eventhub", "eventhubs"),
    ("azurerm_kubernetes_", "kubernetes"), ("azurerm_cosmosdb_", "cosmosdb"),
    ("azurerm_postgresql_", "postgres"), ("azurerm_mssql_", "sqlserver"),
    ("azurerm_sql_", "sqlserver"), ("azurerm_mysql_", "mysql"),
    ("azurerm_api_management", "api-gateway"), ("google_redis_", "redis"),
    ("google_pubsub_", "pubsub"), ("google_container_cluster", "kubernetes"),
    ("google_sql_", "cloudsql"), ("kubernetes_", "kubernetes"), ("helm_release", "kubernetes"),
)  # fmt: skip
_OPERATOR_KINDS: Mapping[str, str] = MappingProxyType(
    {
        "Kafka": "kafka", "KafkaNodePool": "kafka", "RabbitmqCluster": "rabbitmq",
        "Elasticsearch": "elasticsearch", "RedisFailover": "redis", "RedisCluster": "redis",
        "PerconaServerMongoDB": "mongo", "MongoDBCommunity": "mongo",
        "PostgresCluster": "postgres", "postgresql": "postgres",
    }
)  # fmt: skip
_ASPIRE: Mapping[str, str] = MappingProxyType(
    {
        "redis": "redis", "valkey": "redis", "garnet": "redis", "rabbitmq": "rabbitmq",
        "kafka": "kafka", "postgres": "postgres", "mysql": "mysql", "sqlserver": "sqlserver",
        "mongodb": "mongo", "elasticsearch": "elasticsearch", "nats": "nats",
        "azureservicebus": "servicebus", "azureeventhubs": "eventhubs",
        "azurecosmosdb": "cosmosdb", "azureredis": "redis", "yarp": "yarp",
        "keycloak": "keycloak", "oracle": "oracle",
        "azurepostgresflexibleserver": "postgres",
    }
)  # fmt: skip

_COMPOSE_NAME = re.compile(r"^(?:docker-)?compose(?:[.-][\w.-]*)?\.ya?ml$")
_JSON_PAIR = re.compile(r'"(@?[\w.-]+(?:/[\w.-]+)?)"\s*:\s*"[^"\s]*"')
_PIP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_PYPROJECT_STRING = re.compile(
    r"[\"']([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]\"']*\])?\s*(?:[<>=!~;@ ]|[\"'])"
)
# ReDoS: line-anchored patterns use ``[ \t]*``; ``^\s*`` spans newlines and goes quadratic on
# runs of blank lines (a regex cannot be interrupted by the review deadline).
_PYPROJECT_KEY = re.compile(r"^[ \t]*([A-Za-z0-9][A-Za-z0-9._-]*)[ \t]*=[ \t]*[\"'{]", re.MULTILINE)
_NUGET = re.compile(r"(?:Include|Update)\s*=\s*\"([^\"]+)\"")
_MAVEN = re.compile(r"<artifactId>\s*([^<\s]+)\s*</artifactId>")
_GRADLE = re.compile(r"[\"']([\w.-]+):([\w.-]+)(?::[^\"'\s]*)?[\"']")
_GOMOD = re.compile(
    r"^[ \t]*(?:require[ \t]+)?([\w.-]+\.[a-z]{2,}/\S+)[ \t]+v\d", re.MULTILINE | re.I
)
_TF_RESOURCE = re.compile(r"\bresource\s+\"([a-z0-9_]+)\"")
_TF_IMAGE = re.compile(r"\bimage\s*[=:]\s*\"([^\"]+)\"")
_CHART_DEP = re.compile(r"^[ \t]*-[ \t]*name:[ \t]*[\"']?([\w.-]+)", re.MULTILINE)
_IMAGE_LINE = re.compile(r"^[ \t]*(?:-[ \t]*)?image:[ \t]*[\"']?([^\s\"'#]+)", re.MULTILINE)
_KIND_LINE = re.compile(r"^[ \t]*kind:[ \t]*[\"']?(\w+)", re.MULTILINE)
_CNPG = re.compile(r"^[ \t]*apiVersion:[ \t]*postgresql\.cnpg\.io", re.MULTILINE)
_ASPIRE_ADD = re.compile(r"\.Add(\w+?)(?:Container)?\s*(?:<[^>]*>)?\s*\(")


def _image_segments(image: str) -> list[str]:
    """Split an image reference into lowercase repository segments (no registry/tag).

    Args:
        image: Reference such as ``ghcr.io/acme/api:1.2`` or ``redis@sha256:...``.

    Returns:
        Path segments, e.g. ``["acme", "api"]``.
    """
    ref = image.strip().strip("'\"").lower().split("@", 1)[0]
    parts = [part for part in ref.split("/") if part]
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        parts = parts[1:]
    if parts:
        parts[-1] = parts[-1].split(":", 1)[0]
    return parts


def is_tooling_image(image: str) -> bool:
    """Tell whether an image is development tooling (mocks, mail catchers, admin UIs).

    Args:
        image: Image reference.

    Returns:
        ``True`` when any repository segment is a known tooling image.
    """
    return any(part in _TOOLING_IMAGES for part in _image_segments(image))


def image_component(image: str) -> str | None:
    """Map a container image (or a chart/service name) to an infrastructure component.

    Args:
        image: Image reference or bare name.

    Returns:
        Canonical component (``postgres``, ``kafka`` ...), or ``None`` for application
        and tooling images.

    Examples:
        >>> image_component("bitnami/postgresql:16"), image_component("acme/orders:1")
        ('postgres', None)
    """
    parts = _image_segments(image)
    if not parts or is_tooling_image(image):
        return None
    last = parts[-1]
    found = _IMAGE_COMPONENTS.get("/".join(parts[-2:])) or _IMAGE_COMPONENTS.get(last)
    if found:
        return found
    return next((comp for prefix, comp in _IMAGE_PREFIXES if last.startswith(prefix)), None)


def manifest_kind(path: str, text: str = "") -> str | None:
    """Classify a file that can declare infrastructure.

    Args:
        path: Repository-relative path.
        text: File content (needed to recognise Kubernetes YAML and Aspire hosts).

    Returns:
        ``npm``, ``pip``, ``pyproject``, ``nuget``, ``maven``, ``gradle``, ``gomod``,
        ``terraform``, ``helm-chart``, ``compose``, ``k8s``, ``aspire`` or ``None``.
    """
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    by_name = {
        "package.json": "npm",
        "pyproject.toml": "pyproject",
        "pipfile": "pyproject",
        "directory.packages.props": "nuget",
        "pom.xml": "maven",
        "go.mod": "gomod",
        "chart.yaml": "helm-chart",
    }
    rules = (
        (name in by_name, by_name.get(name)),
        (name.startswith("requirements") and name.endswith((".txt", ".in")), "pip"),
        (name.endswith((".csproj", ".fsproj", ".vbproj")), "nuget"),
        (name.startswith("build.gradle"), "gradle"),
        (name.endswith(".tf"), "terraform"),
        (bool(_COMPOSE_NAME.match(name)), "compose"),
        (name.endswith((".yml", ".yaml")) and "apiVersion" in text and "kind:" in text, "k8s"),
        (name.endswith(".cs") and "DistributedApplication" in text, "aspire"),
    )
    return next((kind for matched, kind in rules if matched), None)


def _pypi(name: str) -> str:
    """Normalise a Python distribution name (PEP 503).

    Args:
        name: Raw name.

    Returns:
        Lowercase name with ``-`` separators.
    """
    return re.sub(r"[-_.]+", "-", name).lower()


def _npm_names(text: str) -> list[tuple[str, int]]:
    """Dependency names of a package.json (or fragment) with their offsets.

    Args:
        text: package.json text.

    Returns:
        ``(name, offset)`` pairs; ``devDependencies`` are skipped when the JSON parses.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return [(m.group(1), m.start()) for m in _JSON_PAIR.finditer(text)]
    sections = ("dependencies", "optionalDependencies", "peerDependencies")
    found: list[tuple[str, int]] = []
    for section in sections if isinstance(data, dict) else ():
        deps = data.get(section)
        for name in deps if isinstance(deps, dict) else ():
            found.append((name, max(text.find(f'"{name}"'), 0)))
    return found


def _pip_names(text: str) -> list[tuple[str, int]]:
    """Requirement names of a requirements file with their offsets.

    Args:
        text: requirements text.

    Returns:
        ``(normalised name, offset)`` pairs (options and comments skipped).
    """
    found = []
    offset = 0
    for line in text.split("\n"):
        content = line.split("#", 1)[0].strip()
        match = _PIP_NAME.match(content)
        if match and not content.startswith("-"):
            found.append((_pypi(match.group(0)), offset))
        offset += len(line) + 1
    return found


Candidates = list[tuple[str | None, int]]
"""``(component or None, offset)`` pairs found in one manifest."""


def _by_table(table: str, pattern: re.Pattern[str], group: int = 1) -> Callable[[str], Candidates]:
    """Build an extractor that looks regex matches up in a package table.

    Args:
        table: Key of :data:`_PACKAGES`.
        pattern: Regex capturing the package name.
        group: Capturing group holding the name.

    Returns:
        Extractor function.
    """
    names = _PACKAGES[table]
    return lambda text: [
        (names.get(m.group(group).lower()), m.start()) for m in pattern.finditer(text)
    ]


def _npm(text: str) -> Candidates:
    """Components from a package.json (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    return [(_PACKAGES["npm"].get(n.lower()), at) for n, at in _npm_names(text)]


def _pip(text: str) -> Candidates:
    """Components from a requirements file (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    return [(_PACKAGES["pypi"].get(n), at) for n, at in _pip_names(text)]


def _pyproject(text: str) -> Candidates:
    """Components from pyproject.toml / Pipfile (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    hits = [*_PYPROJECT_STRING.finditer(text), *_PYPROJECT_KEY.finditer(text)]
    return [(_PACKAGES["pypi"].get(_pypi(m.group(1))), m.start()) for m in hits]


def _gomod(text: str) -> Candidates:
    """Components from go.mod (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    names = _PACKAGES["go"]
    return [
        (names.get(re.sub(r"/v\d+$", "", m.group(1).lower())), m.start())
        for m in _GOMOD.finditer(text)
    ]


def _terraform(text: str) -> Candidates:
    """Components from Terraform resources and images (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    resources = [
        (next((c for p, c in _TERRAFORM if m.group(1).startswith(p)), None), m.start())
        for m in _TF_RESOURCE.finditer(text)
    ]
    return resources + [(image_component(m.group(1)), m.start()) for m in _TF_IMAGE.finditer(text)]


def _images(text: str) -> Candidates:
    """Components from ``image:`` lines (compose; Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    return [(image_component(m.group(1)), m.start()) for m in _IMAGE_LINE.finditer(text)]


def _k8s(text: str) -> Candidates:
    """Components from Kubernetes images and operator kinds (Strategy).

    Args:
        text: Content.

    Returns:
        Candidates.
    """
    kinds = [(_OPERATOR_KINDS.get(m.group(1)), m.start()) for m in _KIND_LINE.finditer(text)]
    return _images(text) + kinds + [("postgres", m.start()) for m in _CNPG.finditer(text)]


EXTRACTORS: Mapping[str, Callable[[str], Candidates]] = MappingProxyType(
    {
        "npm": _npm,
        "pip": _pip,
        "pyproject": _pyproject,
        "nuget": _by_table("nuget", _NUGET),
        "maven": _by_table("maven", _MAVEN),
        "gradle": _by_table("maven", _GRADLE, 2),
        "gomod": _gomod,
        "terraform": _terraform,
        "helm-chart": lambda text: [
            (image_component(m.group(1)), m.start()) for m in _CHART_DEP.finditer(text)
        ],
        "aspire": lambda text: [
            (_ASPIRE.get(m.group(1).lower()), m.start()) for m in _ASPIRE_ADD.finditer(text)
        ],
        "compose": _images,
        "k8s": _k8s,
    }
)
"""Component extractor per manifest kind (Strategy Registry)."""


def _hits_of_kind(kind: str | None, text: str) -> tuple[tuple[str, int], ...]:
    """Components declared in a text of a known manifest kind.

    Args:
        kind: Manifest kind (``None`` → nothing).
        text: Content.

    Returns:
        ``(component, first line)`` pairs ordered by line, then name.
    """
    if kind is None:
        return ()
    to_line = line_index(text)
    first: dict[str, int] = {}
    for component, offset in EXTRACTORS[kind](text):
        if component and component not in first:
            first[component] = to_line(offset)
    return tuple(sorted(first.items(), key=lambda item: (item[1], item[0])))


def component_hits(path: str, text: str) -> tuple[tuple[str, int], ...]:
    r"""List infrastructure components a manifest declares.

    Args:
        path: Repository-relative path (decides the manifest kind).
        text: File content.

    Returns:
        ``(component, first line)`` pairs; empty for files that are not manifests.

    Examples:
        >>> component_hits("requirements.txt", "flask\nredis==5\n")
        (('redis', 2),)
    """
    return _hits_of_kind(manifest_kind(path, text), text)


def classify_service(name: str, image: str | None, *, built: bool) -> tuple[str, str | None]:
    """Decide whether a declared service is application code, infrastructure or tooling.

    Args:
        name: Service name (compose key, k8s ``metadata.name``, directory ...).
        image: Container image, when declared.
        built: ``True`` when the unit is built from this repository's sources.

    Returns:
        ``(role, component)``; role is ``app``, ``infra``, ``tooling`` or ``unknown``
        (neither image nor build, e.g. a compose override), component set for infra.
    """
    if set(tokens(name)) & _TOOLING_WORDS or (image and is_tooling_image(image)):
        return "tooling", None
    component = image_component(name if built else image or "")
    if component:
        return "infra", component
    return ("app" if built or image else "unknown"), None


def _compose_services(text: str) -> tuple[tuple[str, YMap, int], ...]:
    """Service declarations of a compose file (or of a fragment of its ``services``).

    Args:
        text: Compose YAML.

    Returns:
        ``(name, service mapping, key line)`` triples.
    """
    docs = parse_yaml(text)
    root = docs[0] if docs else None
    services = y_get(root, "services")
    fragment = not isinstance(services, YMap)
    container = root if fragment else services
    found = []
    if isinstance(container, YMap):
        for (name, node), line in zip(container.entries, container.key_lines, strict=False):
            if isinstance(node, YMap) and (
                not fragment or node.get("image") is not None or node.get("build") is not None
            ):
                found.append((name, node, line))
    return tuple(found)


_WORKLOAD_KINDS: Mapping[str, str] = MappingProxyType(
    {
        "Deployment": "k8s-deployment",
        "StatefulSet": "k8s-statefulset",
        "DaemonSet": "k8s-daemonset",
        "CronJob": "k8s-cronjob",
        "Rollout": "k8s-rollout",
        "DeploymentConfig": "openshift",
    }
)
"""Kubernetes workload kinds that make a deployable (one-off ``Job``s do not)."""


def _pod_spec(doc: YNode) -> YNode | None:
    """Return a workload's pod spec.

    Args:
        doc: Kubernetes document.

    Returns:
        ``spec.template.spec`` (or the CronJob job template's), when present.
    """
    if y_text(y_get(doc, "kind")) == "CronJob":
        return y_get(doc, "spec", "jobTemplate", "spec", "template", "spec")
    return y_get(doc, "spec", "template", "spec")


def _containers(doc: YNode) -> tuple[YNode, ...]:
    """Return a workload's containers.

    Args:
        doc: Kubernetes document.

    Returns:
        Container nodes (empty when absent).
    """
    return y_items(y_get(_pod_spec(doc), "containers"))


def _workload(doc: YNode) -> tuple[str, str | None] | None:
    """Identify a Kubernetes workload document.

    Args:
        doc: Kubernetes document.

    Returns:
        ``(metadata.name, first container image)``, or ``None`` for other kinds or
        unnamed workloads.
    """
    name = y_text(y_get(doc, "metadata", "name"))
    if y_text(y_get(doc, "kind")) not in _WORKLOAD_KINDS or not name:
        return None
    images = (y_text(y_get(c, "image")) for c in _containers(doc))
    return name, next((image for image in images if image), None)


def _app_names(kind: str, text: str) -> set[str]:
    """Names of application services declared in a compose or Kubernetes text.

    Args:
        kind: ``compose`` or ``k8s``.
        text: Content.

    Returns:
        Application service names.
    """
    names: set[str] = set()
    if kind == "compose":
        for name, node, _ in _compose_services(text):
            image = y_text(node.get("image"))
            if classify_service(name, image, built=node.get("build") is not None)[0] == "app":
                names.add(name)
        return names
    for doc in parse_yaml(text):
        workload = _workload(doc)
        if workload and classify_service(workload[0], workload[1], built=False)[0] == "app":
            names.add(workload[0])
    return names


_HOOK_TEXT_LIMIT = 262_144


def infra_additions(path: str, old_text: str, new_text: str) -> tuple[str, ...]:
    r"""List infrastructure an edit introduces (hook helper; pure, fast).

    Compares the components (and, for compose and Kubernetes files, the application
    services) declared before and after an edit of a manifest: compose, Kubernetes,
    Terraform, Helm ``Chart.yaml``, Aspire hosts and dependency manifests
    (``package.json``, ``requirements*.txt``, ``pyproject.toml``, ``*.csproj``,
    ``pom.xml``, ``build.gradle*``, ``go.mod``). Fragments (an ``Edit``'s strings) work.

    Args:
        path: Edited file path.
        old_text: Previous content (or replaced fragment; ``""`` for new files).
        new_text: New content (or replacement fragment).

    Returns:
        Sorted names newly introduced: components such as ``redis`` or ``kafka`` and
        ``service:<name>`` for new application services; empty for other files.

    Examples:
        >>> infra_additions("requirements.txt", "flask\n", "flask\nkafka-python\n")
        ('kafka',)
    """
    old = old_text[:_HOOK_TEXT_LIMIT]
    new = new_text[:_HOOK_TEXT_LIMIT]
    kind = manifest_kind(path, new) or manifest_kind(path, old)
    added = {c for c, _ in _hits_of_kind(kind, new)} - {c for c, _ in _hits_of_kind(kind, old)}
    if kind in ("compose", "k8s"):
        fresh = _app_names(kind, new) - _app_names(kind, old)
        added |= {f"service:{name}" for name in fresh}
    return tuple(sorted(added))


# ================================================================ deployable discovery

_TOOLING_DIRS: frozenset[str] = frozenset(
    {
        "test", "tests", "testing", "e2e", "__tests__", "spec", "specs", "examples",
        "example", "samples", "sample", "docs", "doc", ".devcontainer", "devcontainer",
        "fixtures", "testdata", "test-data", "benchmarks", "benchmark", "playground",
    }
)  # fmt: skip
_INFRA_DIRS: frozenset[str] = frozenset(
    {
        "db", "database", "postgres", "postgresql", "mysql", "redis", "nginx", "proxy",
        "reverse-proxy", "gateway", "rabbitmq", "kafka", "mongo", "mongodb",
        "elasticsearch", "broker", "cache", "search",
    }
)  # fmt: skip
_GENERIC_DIRS: frozenset[str] = frozenset(
    {"src", "source", "app", "docker", "deploy", "deployment", "server", "code", "container"}
)
_CODE_KINDS: frozenset[str] = frozenset(
    {"dotnet", "spring-boot", "node", "azure-functions", "serverless", "sam"}
)
_SUFFIX_WORDS: frozenset[str] = frozenset(
    {"api", "service", "svc", "app", "server", "srv", "microservice", "ms"}
)
_KIND_RANK: tuple[tuple[str, int], ...] = (
    ("k8s-", 0), ("openshift", 0), ("helm", 1), ("compose", 2), ("serverless", 3),
    ("sam", 3), ("azure-functions", 3), ("dockerfile", 4),
)  # fmt: skip
_FROM = re.compile(r"^[ \t]*FROM[ \t]+(?:--\S+[ \t]+)*(\S+)", re.IGNORECASE | re.MULTILINE)
_SDK = re.compile(r"<Project\s+Sdk\s*=\s*\"([^\"]+)\"")
_EXE = re.compile(r"<OutputType>\s*Exe\s*</OutputType>", re.IGNORECASE)
_DOTNET_SKIP = re.compile(
    r"<IsTestProject>\s*true|Microsoft\.NET\.Test\.Sdk|\"xunit|\"nunit|MSTest\.TestFramework"
    r"|<IsAspireHost>\s*true|Aspire\.AppHost\.Sdk|Aspire\.Hosting\.AppHost|<UseMaui>\s*true"
    r"|WinExe|WindowsDesktop|<UseWPF>\s*true|<UseWindowsForms>\s*true|<PackAsTool>\s*true",
    re.IGNORECASE,
)
_HOST_PROGRAM = re.compile(
    r"WebApplication\.Create|Host\.Create(?:Default|Application)Builder|static\s+(?:async\s+)?"
    r"(?:void|Task|int|Task<int>)\s+Main\s*\("
)
_SPRING_GRADLE = re.compile(
    r"(?:id\s*\(?\s*[\"']org\.springframework\.boot[\"']\s*\)?(?![^\n]*apply\s+false)"
    r"|apply\s+plugin:\s*[\"']org\.springframework\.boot[\"'])"
)
_TEMPLATE_WORKLOAD = re.compile(
    r"^[ \t]*kind:[ \t]*(?:Deployment|StatefulSet|DaemonSet|CronJob|Rollout)\b", re.MULTILINE
)


@dataclass(frozen=True)
class EnvVar:
    """One environment variable given to a unit (compose or Kubernetes).

    Attributes:
        name: Variable name (empty for a whole ``envFrom`` secret).
        value: Literal value, when set inline.
        secret: Secret (or config map) it is read from, when referenced.
        path: Declaring file.
        line: Declaring line.
    """

    name: str
    value: str | None
    secret: str | None
    path: str
    line: int


@dataclass(frozen=True)
class Unit:
    """One declaration of something that gets deployed.

    Attributes:
        name: Declared name (compose key, ``metadata.name``, project or directory).
        kind: ``dockerfile``, ``compose``, ``k8s-deployment``, ``helm``, ``dotnet`` ...
        path: Declaring file.
        line: Declaring line.
        role: ``app``, ``infra``, ``tooling`` or ``unknown``.
        component: Infrastructure component, for infra units.
        source_dir: Directory of the code it is built from (``""`` = repository root).
        image: Container image, when declared.
        replicas: Instance count (``None`` when unknown or templated).
        replicas_line: Line of the ``replicas`` setting, when explicit.
        env: Environment variables it receives.
    """

    name: str
    kind: str
    path: str
    line: int
    role: str = "app"
    component: str | None = None
    source_dir: str | None = None
    image: str | None = None
    replicas: int | None = None
    replicas_line: int | None = None
    env: tuple[EnvVar, ...] = ()


@dataclass(frozen=True)
class Service:
    """A logical deployable: every declaration of the same unit merged together.

    Attributes:
        name: Display name (from the highest-priority declaration).
        role: ``app``, ``infra`` or ``tooling``.
        component: Infrastructure component (infra services).
        units: Declarations, highest priority first (k8s, Helm, compose ...).
        source_dir: Code directory (``None`` for image-only services).
        aliases: Normalised names it is known by (for call-graph matching).
    """

    name: str
    role: str
    component: str | None
    units: tuple[Unit, ...]
    source_dir: str | None
    aliases: frozenset[str]

    @property
    def primary(self) -> Unit:
        """Return the highest-priority declaration."""
        return self.units[0]

    @property
    def env(self) -> tuple[EnvVar, ...]:
        """Return the environment of every declaration."""
        return tuple(var for unit in self.units for var in unit.env)


def service_key(name: str) -> str:
    """Normalise a service name for matching (``Basket.API`` → ``basket``).

    Args:
        name: Any service, project, host or env-var prefix.

    Returns:
        Lowercase dash-joined words without trailing ``api``/``service``-like words.

    Examples:
        >>> service_key("Ordering.API"), service_key("ORDER_PROCESSOR"), service_key("api")
        ('ordering', 'order-processor', 'api')
    """
    words = list(tokens(name)) or [name.lower()]
    while len(words) > 1 and words[-1] in _SUFFIX_WORDS:
        words.pop()
    return "-".join(words)


def _base(path: str) -> str:
    """Return the lowercase file name of a path.

    Args:
        path: POSIX path.

    Returns:
        Base name.
    """
    return path.rsplit("/", 1)[-1].lower()


def _dir(path: str) -> str:
    """Return the directory of a path (``""`` at the root).

    Args:
        path: POSIX path.

    Returns:
        Directory.
    """
    return posixpath.dirname(path)


def _tooling_path(path: str) -> bool:
    """Tell whether a file lives in tests, examples, docs or similar directories.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when any directory segment is a tooling directory.
    """
    return any(seg.lower() in _TOOLING_DIRS for seg in path.split("/")[:-1])


def _under(path: str, directory: str) -> bool:
    """Tell whether a path lies in a directory (``""`` contains everything).

    Args:
        path: POSIX path.
        directory: Directory.

    Returns:
        ``True`` when inside.
    """
    return not directory or path.startswith(directory + "/")


def _dir_name(directory: str, root_name: str) -> str:
    """Name a unit after its directory, skipping generic folders such as ``src``.

    Args:
        directory: Source directory (``""`` = root).
        root_name: Repository name.

    Returns:
        The closest non-generic directory name, or the repository name.
    """
    parts = [part for part in directory.split("/") if part]
    while parts and parts[-1].lower() in _GENERIC_DIRS:
        parts.pop()
    return parts[-1] if parts else root_name


def _int_at(node: YNode | None) -> tuple[int | None, int | None]:
    """Read an integer setting.

    Args:
        node: Value node.

    Returns:
        ``(value or None when absent/templated, line or None when absent)``.
    """
    text = (y_text(node) or "").strip()
    return (int(text) if text.isdigit() else None), (node.line if node is not None else None)


@dataclass(frozen=True)
class _Repo:
    """The snapshot plus memoised parses shared by the discovery strategies."""

    snap: RepoSnapshot

    @cached_property
    def root_name(self) -> str:
        """Name used for units at the repository root."""
        return self.snap.root.name or "app"

    @cached_property
    def chart_dirs(self) -> tuple[str, ...]:
        """Directories holding a Helm ``Chart.yaml``."""
        return tuple(_dir(f.path) for f in self.snap.files if _base(f.path) == "chart.yaml")

    @cached_property
    def k8s_docs(self) -> tuple[tuple[str, YNode], ...]:
        """``(path, document)`` for every Kubernetes manifest (Helm templates excluded)."""
        templates = tuple(d + "/templates/" if d else "templates/" for d in self.chart_dirs)
        found: list[tuple[str, YNode]] = []
        for f in self.snap.files:
            if (
                f.language != "yaml"
                or _COMPOSE_NAME.match(_base(f.path))
                or f.path.startswith((".github/", ".gitlab", *templates))
                or _tooling_path(f.path)
            ):
                continue
            text = self.snap.read(f.path)
            if "apiVersion" in text and "kind:" in text:
                found.extend((f.path, doc) for doc in parse_yaml(text))
        return tuple(found)

    @cached_property
    def autoscaled(self) -> frozenset[str]:
        """Names targeted by a HorizontalPodAutoscaler."""
        return frozenset(
            y_text(y_get(doc, "spec", "scaleTargetRef", "name")) or ""
            for _, doc in self.k8s_docs
            if y_text(y_get(doc, "kind")) == "HorizontalPodAutoscaler"
        )


def _dockerfiles(repo: _Repo) -> Iterator[Unit]:
    """Discover Dockerfiles (Strategy). Single-stage infra images in infra dirs are infra.

    Args:
        repo: Repository.

    Yields:
        One unit per Dockerfile.
    """
    for f in repo.snap.files:
        if f.language != "dockerfile" or _tooling_path(f.path):
            continue
        if set(tokens(f.path.rsplit("/", 1)[-1])) & _TOOLING_WORDS:
            continue
        text = repo.snap.read(f.path)
        froms = list(_FROM.finditer(text))
        directory = _dir(f.path)
        name = _dir_name(directory, repo.root_name)
        image = froms[-1].group(1) if froms else None
        component = image_component(image or "")
        infra = (
            component is not None
            and len(froms) == 1
            and bool({service_key(name), *tokens(name)} & (_INFRA_DIRS | {component}))
        )
        yield Unit(
            name,
            "dockerfile",
            f.path,
            line_index(text)(froms[0].start()) if froms else 1,
            role="infra" if infra else "app",
            component=component if infra else None,
            source_dir=directory,
            image=image,
        )


def _build_dir(base: str, build: YNode | None) -> str | None:
    """Resolve the source directory of a compose ``build`` setting.

    Args:
        base: Directory of the compose file.
        build: ``build`` value (string context or mapping).

    Returns:
        Directory of the Dockerfile, or ``None`` when absent, remote or outside the repo.
    """
    context: str | None = y_text(build)
    dockerfile = ""
    if isinstance(build, YMap):
        context = y_text(build.get("context")) or "."
        dockerfile = y_text(build.get("dockerfile")) or ""
    if not context or "://" in context or context.startswith("git@"):
        return None
    target = posixpath.normpath(posixpath.join(base, context, posixpath.dirname(dockerfile)))
    if target == ".." or target.startswith("../") or target.startswith("/"):
        return None
    return "" if target == "." else target


def _key_lines(node: YNode | None) -> tuple[int, ...]:
    """Return a mapping's key lines.

    Args:
        node: Any node.

    Returns:
        Key lines (empty for non-mappings).
    """
    return node.key_lines if isinstance(node, YMap) else ()


def _compose_env(node: YNode | None, path: str) -> Iterator[EnvVar]:
    """Read a compose ``environment`` (mapping or ``KEY=value`` list).

    Args:
        node: ``environment`` value.
        path: Compose file.

    Yields:
        Variables.
    """
    for (key, value), line in zip(y_entries(node), _key_lines(node), strict=False):
        yield EnvVar(key, y_text(value), None, path, line)
    for item in y_items(node):
        name, _, text = (y_text(item) or "").partition("=")
        if name.strip():
            yield EnvVar(name.strip(), text or None, None, path, item.line)


def _compose(repo: _Repo) -> Iterator[Unit]:
    """Discover Docker Compose services (Strategy).

    Args:
        repo: Repository.

    Yields:
        One unit per service per compose file.
    """
    for f in repo.snap.files:
        if not _COMPOSE_NAME.match(_base(f.path)) or _tooling_path(f.path):
            continue
        for name, node, line in _compose_services(repo.snap.read(f.path)):
            image = y_text(node.get("image"))
            build = node.get("build")
            role, component = classify_service(name, image, built=build is not None)
            if build is not None and role == "app":
                role = "unknown"  # the Dockerfile it builds knows better (app or infra)
            replicas, replicas_line = _int_at(y_get(node, "deploy", "replicas"))
            yield Unit(
                name,
                "compose",
                f.path,
                line,
                role,
                component,
                _build_dir(_dir(f.path), build),
                image,
                replicas,
                replicas_line,
                tuple(_compose_env(node.get("environment"), f.path)),
            )


def _k8s_env(doc: YNode, path: str) -> Iterator[EnvVar]:
    """Read container ``env`` and ``envFrom`` entries of a workload.

    Args:
        doc: Workload document.
        path: Manifest path.

    Yields:
        Variables (``envFrom`` secrets with an empty name).
    """
    for container in _containers(doc):
        for item in y_items(y_get(container, "env")):
            name = y_text(y_get(item, "name"))
            if name:
                value = y_text(y_get(item, "value"))
                secret = y_text(y_get(item, "valueFrom", "secretKeyRef", "name"))
                yield EnvVar(name, value, secret, path, item.line)
        for item in y_items(y_get(container, "envFrom")):
            source = y_text(y_get(item, "secretRef", "name"))
            if source:
                yield EnvVar("", None, source, path, item.line)


def _operator(doc: YNode) -> tuple[str, YNode | None, str] | None:
    """Recognise an operator-managed broker or database cluster.

    Args:
        doc: Kubernetes document.

    Returns:
        ``(component, replica-count node, name)`` or ``None``.
    """
    kind = y_text(y_get(doc, "kind"))
    api = y_text(y_get(doc, "apiVersion")) or ""
    name = y_text(y_get(doc, "metadata", "name")) or (kind or "").lower()
    if kind == "Kafka":
        return "kafka", y_get(doc, "spec", "kafka", "replicas"), name
    if kind == "RabbitmqCluster":
        return "rabbitmq", y_get(doc, "spec", "replicas"), name
    if kind == "Cluster" and api.startswith("postgresql.cnpg.io"):
        return "postgres", y_get(doc, "spec", "instances"), name
    return None


def _kubernetes(repo: _Repo) -> Iterator[Unit]:
    """Discover Kubernetes workloads and operator clusters (Strategy).

    Args:
        repo: Repository.

    Yields:
        One unit per workload; missing ``replicas`` defaults to Kubernetes' 1.
    """
    for path, doc in repo.k8s_docs:
        line = (doc.line_of("kind") if isinstance(doc, YMap) else None) or doc.line
        operator = _operator(doc)
        if operator:
            cluster, size, cluster_name = operator
            count, count_line = _int_at(size)
            yield Unit(
                cluster_name,
                "k8s-operator",
                path,
                line,
                "infra",
                cluster,
                replicas=1 if size is None else count,
                replicas_line=count_line,
            )
            continue
        workload = _workload(doc)
        if not workload:
            continue
        name, image = workload
        kind = _WORKLOAD_KINDS[y_text(y_get(doc, "kind")) or ""]
        role, component = classify_service(name, image, built=False)
        node = y_get(doc, "spec", "replicas")
        count, count_line = _int_at(node)
        scalable = kind not in ("k8s-daemonset", "k8s-cronjob")
        replicas = (1 if node is None else count) if scalable else None
        yield Unit(
            name, kind, path, line, "app" if role == "unknown" else role, component, None,
            image, replicas, count_line, tuple(_k8s_env(doc, path)),
        )  # fmt: skip


def _helm(repo: _Repo) -> Iterator[Unit]:
    """Discover Helm application charts (Strategy); library and umbrella charts are skipped.

    Args:
        repo: Repository.

    Yields:
        One unit per chart whose templates declare a workload.
    """
    for directory in repo.chart_dirs:
        path = f"{directory}/Chart.yaml" if directory else "Chart.yaml"
        if _tooling_path(path) or not repo.snap.has(path):
            continue
        docs = parse_yaml(repo.snap.read(path))
        chart = docs[0] if docs else None
        templates = f"{directory}/templates/" if directory else "templates/"
        has_workload = any(
            f.path.startswith(templates) and _TEMPLATE_WORKLOAD.search(repo.snap.read(f.path))
            for f in repo.snap.files
        )
        if y_text(y_get(chart, "type")) == "library" or not has_workload:
            continue
        name = y_text(y_get(chart, "name")) or posixpath.basename(directory) or repo.root_name
        role, component = classify_service(name, None, built=True)
        yield Unit(name, "helm", path, 1, role, component)


def _serverless(repo: _Repo) -> Iterator[Unit]:
    """Discover Serverless Framework, AWS SAM and Azure Functions apps (Strategy).

    Args:
        repo: Repository.

    Yields:
        One unit per function app (deployed as a whole).
    """
    snap = repo.snap
    for f in snap.files:
        base = _base(f.path)
        directory = _dir(f.path)
        name = posixpath.basename(directory) or repo.root_name
        if _tooling_path(f.path):
            continue
        if base in ("serverless.yml", "serverless.yaml"):
            docs = parse_yaml(snap.read(f.path))
            declared = y_get(docs[0] if docs else None, "service")
            label = y_text(declared) or y_text(y_get(declared, "name"))
            yield Unit(label or name, "serverless", f.path, 1, source_dir=directory)
        elif base.endswith(("template.yaml", "template.yml")) and (
            "AWS::Serverless::Function" in snap.read(f.path)
        ):
            yield Unit(name, "sam", f.path, 1, source_dir=directory)
        elif base == "host.json" and any(
            _under(g.path, directory)
            and (
                _base(g.path) in ("function.json", "function_app.py")
                or (g.path.endswith(".csproj") and "AzureFunctionsVersion" in snap.read(g.path))
            )
            for g in snap.files
        ):
            yield Unit(name, "azure-functions", f.path, 1, source_dir=directory)


def _dotnet(repo: _Repo) -> Iterator[Unit]:
    """Discover runnable .NET projects (Strategy).

    Runnable means a web/worker SDK, ``Exe`` output or a host ``Program.cs``; test,
    Aspire host, desktop/MAUI, tooling and dotnet-tool projects are skipped.

    Args:
        repo: Repository.

    Yields:
        One unit per runnable project.
    """
    snap = repo.snap
    for f in snap.files:
        if not f.path.endswith((".csproj", ".fsproj")) or _tooling_path(f.path):
            continue
        text = snap.read(f.path)
        stem = f.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        found = _SDK.search(text)
        sdk = found.group(1) if found else ""
        if _DOTNET_SKIP.search(text) or "test" in sdk.lower():
            continue
        if stem.lower().endswith(("tests", "test")) or set(tokens(stem)) & _TOOLING_WORDS:
            continue
        directory = _dir(f.path)
        program = f"{directory}/Program.cs" if directory else "Program.cs"
        functions = "AzureFunctionsVersion" in text
        runnable = (
            sdk.endswith((".Web", ".Worker"))
            or bool(_EXE.search(text))
            or bool(_HOST_PROGRAM.search(snap.read(program)))
        )
        if functions or runnable:
            kind = "azure-functions" if functions else "dotnet"
            yield Unit(stem, kind, f.path, 1, source_dir=directory)


def _spring(repo: _Repo) -> Iterator[Unit]:
    """Discover Spring Boot applications (Strategy).

    An application is a module applying the Boot build plugin with a
    ``@SpringBootApplication`` class under ``src/main``.

    Args:
        repo: Repository.

    Yields:
        One unit per application module.
    """
    snap = repo.snap
    mains = [
        f.path
        for f in snap.files
        if _base(f.path).endswith(("application.java", "application.kt"))
        and "/src/main/" in f"/{f.path}"
    ]
    for f in snap.files:
        base = _base(f.path)
        if base != "pom.xml" and not base.startswith("build.gradle"):
            continue
        text = snap.read(f.path)
        if base == "pom.xml":
            boot = "spring-boot-maven-plugin" in text and not re.search(
                r"<packaging>\s*pom\s*</packaging>", text
            )
        else:
            boot = bool(_SPRING_GRADLE.search(text))
        directory = _dir(f.path)
        main_dir = f"{directory}/src/main/" if directory else "src/main/"
        name = _dir_name(directory, repo.root_name)
        if (
            boot
            and not set(tokens(name)) & _TOOLING_WORDS
            and any(
                p.startswith(main_dir) and "@SpringBootApplication" in snap.read(p) for p in mains
            )
        ):
            yield Unit(name, "spring-boot", f.path, 1, source_dir=directory)


def _node_apps(repo: _Repo) -> Iterator[Unit]:
    """Discover Node.js apps with a start script under ``services/`` or ``apps/`` (Strategy).

    Args:
        repo: Repository.

    Yields:
        One unit per app package.
    """
    for f in repo.snap.files:
        segments = f.path.split("/")
        if _base(f.path) != "package.json" or _tooling_path(f.path):
            continue
        if not any(seg in ("services", "apps") for seg in segments[:-2]):
            continue
        data = _json(repo.snap.read(f.path))
        scripts = data.get("scripts")
        directory = _dir(f.path)
        name = posixpath.basename(directory)
        if (
            isinstance(scripts, dict)
            and {"start", "start:prod", "serve"} & set(scripts)
            and not set(tokens(name)) & _TOOLING_WORDS
        ):
            yield Unit(name, "node", f.path, 1, source_dir=directory)


def _json(text: str) -> dict[str, object]:
    """Parse a JSON object leniently.

    Args:
        text: JSON text.

    Returns:
        The object, or an empty dict when invalid or not an object.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


DISCOVERERS: tuple[Callable[[_Repo], Iterable[Unit]], ...] = (
    _kubernetes,
    _helm,
    _compose,
    _serverless,
    _dockerfiles,
    _dotnet,
    _spring,
    _node_apps,
)
"""Deployable discovery strategies (Registry): add one function per new technology."""


def _rank(unit: Unit) -> int:
    """Priority of a declaration when naming a merged service (lower wins).

    Args:
        unit: Declaration.

    Returns:
        Rank.
    """
    return next((rank for prefix, rank in _KIND_RANK if unit.kind.startswith(prefix)), 5)


def _related(a: Unit, b: Unit) -> bool:
    """Tell whether two declarations describe the same deployable.

    Same code directory; or same normalised name when either has no directory or one
    directory contains the other (two same-named projects elsewhere stay apart); or a
    container build whose directory encloses exactly this code project (decided by the
    caller).

    Args:
        a: Declaration.
        b: Declaration.

    Returns:
        ``True`` when they should be merged.
    """
    if a.source_dir is not None and a.source_dir == b.source_dir:
        return True
    if service_key(a.name) != service_key(b.name):
        return False
    if a.source_dir is None or b.source_dir is None:
        return True
    return _under(a.source_dir, b.source_dir) or _under(b.source_dir, a.source_dir)


def merge_units(units: Sequence[Unit]) -> tuple[Service, ...]:
    """Merge declarations of the same deployable (Union-Find over :func:`_related`).

    A Dockerfile or compose build whose directory encloses exactly one runnable code
    project (``.csproj``, Spring Boot, Node app ...) is merged with that project.

    Args:
        units: Declarations from every strategy.

    Returns:
        Logical services, sorted by name.
    """
    parent = list(range(len(units)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(units):
        for j in range(i):
            if _related(a, units[j]):
                parent[find(i)] = find(j)
    for i, box in enumerate(units):
        if box.kind not in ("dockerfile", "compose") or box.source_dir is None:
            continue
        inside = {
            find(j)
            for j, code in enumerate(units)
            if code.kind in _CODE_KINDS
            and code.source_dir is not None
            and code.source_dir != box.source_dir
            and _under(code.source_dir, box.source_dir)
        }
        if len(inside) == 1:
            parent[find(i)] = inside.pop()
    groups: dict[int, list[Unit]] = {}
    for i, unit in enumerate(units):
        groups.setdefault(find(i), []).append(unit)
    return tuple(sorted((_service(g) for g in groups.values()), key=lambda s: s.name))


def _service(group: list[Unit]) -> Service:
    """Build one logical service from its declarations.

    Args:
        group: Declarations of one deployable.

    Returns:
        The service.
    """
    ordered = tuple(sorted(group, key=lambda u: (_rank(u), u.path, u.line)))
    roles = {unit.role for unit in ordered}
    role = next((r for r in ("app", "infra", "tooling") if r in roles), "app")
    dirs = [unit.source_dir for unit in ordered if unit.source_dir is not None]
    aliases = {service_key(unit.name) for unit in ordered}
    aliases |= {service_key(_dir_name(d, "")) for d in dirs if d}
    aliases.discard("")
    return Service(
        name=ordered[0].name,
        role=role,
        component=next((u.component for u in ordered if u.component), None),
        units=ordered,
        source_dir=max(dirs, key=len) if dirs else None,
        aliases=frozenset(aliases),
    )


def discover(snap: RepoSnapshot) -> tuple[Service, ...]:
    """Inventory every deployable and infrastructure service a repository declares.

    Args:
        snap: Repository snapshot.

    Returns:
        Logical services (application, infrastructure and tooling).
    """
    repo = _Repo(snap)
    return merge_units([unit for strategy in DISCOVERERS for unit in strategy(repo)])


# ========================================================================= call graph

EXTERNAL_PREFIX = "external:"
"""Prefix of call-graph nodes that stand for third-party HTTP APIs."""

_CODE_LANGUAGES: frozenset[str] = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "ruby", "php"}
)
_HASH_COMMENTS: frozenset[str] = frozenset({"python", "ruby", "shell", "yaml", "other"})
_URL = re.compile(r"\b(?:https?|grpcs?|wss?|h2c)(?:\+https?)?://([A-Za-z0-9_.-]+)", re.I)
_ENV_REF = re.compile(
    r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*?)_(?:SERVICE_|SVC_|API_)?"
    r"(?:URL|URI|HOST|HOSTNAME|ADDR|ADDRESS|ENDPOINT|BASE_URL)\b"
)
_CAMEL_REF = re.compile(
    r"\b([A-Za-z][A-Za-z0-9]*?)(?:__|:)?(?:Service|Api)?(?:Url|Uri|BaseUrl|Endpoint)\b"
)
_CLIENT = re.compile(
    r"\b(?:fetch|axios|got|ky|superagent|needle|undici|requests|httpx|aiohttp|urllib3?"
    r"|urlopen|HttpClient|AddHttpClient|AddGrpcClient|GrpcChannel|RestTemplate|WebClient"
    r"|RestClient|FeignClient|OkHttpClient|HttpURLConnection|Faraday|HTTParty|curl_init"
    r"|Guzzle|MapForwarder|http\.(?:Get|Post|Do|NewRequest\w*)|grpc\.(?:Dial|NewClient))\b"
)
_URL_CONTEXT = re.compile(r"(?i)url|uri|host|endpoint|base_?address")
_LOCAL_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal", "::1"}  # noqa: S104
)
_DOC_HOSTS: tuple[str, ...] = (
    "w3.org", "github.com", "githubusercontent.com", "schemastore.org", "microsoft.com",
    "aka.ms", "mozilla.org", "readthedocs.io", "json-schema.org", "example.com",
)  # fmt: skip
_SLASH_COMMENT = re.compile(r"(?<![:/])//")
_HASH_COMMENT = re.compile(r"(?:^|\s)#")


@dataclass(frozen=True)
class CallEdge:
    """A synchronous call from one deployable to another (or to an external API).

    Attributes:
        source: Calling service.
        target: Called service, or ``external:<host>``.
        path: File holding the evidence.
        line: Evidence line.
        evidence: Evidence text.
        client: ``True`` when the evidence line itself makes the HTTP/gRPC call.
    """

    source: str
    target: str
    path: str
    line: int
    evidence: str
    client: bool


def _resolver(services: Sequence[Service]) -> Callable[[str], str | None]:
    """Build a name resolver for application services (exact, plural, unique suffix).

    Args:
        services: Application services.

    Returns:
        Function mapping a raw host/env prefix to a service name, or ``None``.
    """
    table: dict[str, set[str]] = {}
    for service in services:
        for alias in service.aliases:
            table.setdefault(alias, set()).add(service.name)

    def resolve(raw: str) -> str | None:
        key = service_key(raw)
        if len(key) < 2:
            return None
        for candidate in (key, f"{key}s", key[:-1] if key.endswith("s") else key):
            names = table.get(candidate, set())
            if len(names) == 1:
                return next(iter(names))
        suffix = {n for alias, ns in table.items() if alias.endswith(f"-{key}") for n in ns}
        return next(iter(suffix)) if len(suffix) == 1 else None

    return resolve


def _host_target(host: str, resolve: Callable[[str], str | None], context: str) -> str | None:
    """Turn a URL host into a call-graph node.

    Args:
        host: Host part of a URL.
        resolve: Service resolver.
        context: The line it appears on (externals need a URL-ish setting name).

    Returns:
        Service name, ``external:<host>`` or ``None``.
    """
    host = host.lower().rstrip(".")
    if host in _LOCAL_HOSTS:
        return None
    if "." not in host or ".svc" in host or host.endswith(".cluster.local"):
        return resolve(host.split(".", 1)[0])
    if host.endswith(_DOC_HOSTS) or not _URL_CONTEXT.search(context):
        return None
    return EXTERNAL_PREFIX + host


def _code_part(line: str, language: str) -> str:
    """Drop comments from one source line (heuristic, language-aware).

    Args:
        line: Source line.
        language: Snapshot language.

    Returns:
        The code part of the line.
    """
    pattern = _HASH_COMMENT if language in _HASH_COMMENTS else _SLASH_COMMENT
    stripped = line.lstrip()
    if stripped.startswith(("/*", "* ", "<!--")):
        return ""
    found = pattern.search(line)
    return line[: found.start()] if found else line


def _is_config(path: str) -> bool:
    """Tell whether a file is service configuration (``.env``, appsettings, application.yml).

    Args:
        path: POSIX path.

    Returns:
        ``True`` for configuration files scanned for URLs and connection strings.
    """
    base = _base(path)
    return (
        base.startswith(".env")
        or base.endswith(".env")
        or (base.startswith("appsettings") and base.endswith(".json"))
        or (
            base.startswith(("application", "bootstrap"))
            and base.endswith((".yml", ".yaml", ".properties"))
        )
    )


@dataclass(frozen=True)
class _Code:
    """Facts read from one service's source and configuration files."""

    edges: tuple[CallEdge, ...]
    refs: frozenset[str]
    db_targets: tuple[tuple[str, str, int], ...]
    scanned: bool


def _refs_on(code: str) -> Iterator[tuple[str, str]]:
    """Yield ``(full reference, service-ish prefix)`` for env/config references on a line.

    Args:
        code: Comment-free line.

    Yields:
        Pairs such as ``("INVENTORY_URL", "INVENTORY")``.
    """
    for match in _ENV_REF.finditer(code):
        yield match.group(0), match.group(1)
    for match in _CAMEL_REF.finditer(code):
        yield match.group(0), match.group(1)


def _scan_file(
    service: str, path: str, text: str, language: str, resolve: Callable[[str], str | None]
) -> tuple[list[CallEdge], set[str], list[tuple[str, str, int]]]:
    """Read call edges, env references and DB connection targets from one file.

    Args:
        service: Owning service.
        path: File path.
        text: File content.
        language: Snapshot language.
        resolve: Service resolver.

    Returns:
        ``(edges, referenced setting names, (db target, path, line) triples)``.
    """
    config = _is_config(path)
    calls = config or bool(_CLIENT.search(text))
    edges: list[CallEdge] = []
    refs: set[str] = set()
    targets: list[tuple[str, str, int]] = []
    for number, line in enumerate(text.split("\n"), 1):
        code = _code_part(line, "other" if config else language)
        found: set[str] = set()
        for full, prefix in _refs_on(code):
            refs.add(full)
            found.add(resolve(prefix) or "")
        for match in _URL.finditer(code):
            found.add(_host_target(match.group(1), resolve, code) or "")
        if config:
            targets.extend((target, path, number) for target in _db_targets(code))
        client = bool(_CLIENT.search(code))
        for target in sorted(found - {"", service}) if calls else ():
            edges.append(CallEdge(service, target, path, number, code.strip(), client))
    return edges, refs, targets


def _scan_services(
    snap: RepoSnapshot, services: Sequence[Service], expired: Callable[[], bool]
) -> tuple[dict[str, _Code], bool]:
    """Scan the code of every application service once.

    Args:
        snap: Snapshot.
        services: Application services.
        expired: Deadline probe.

    Returns:
        ``(facts per service name, True when the deadline cut the scan short)``.
    """
    resolve = _resolver(services)
    owned = sorted(
        ((s.source_dir, s.name) for s in services if s.source_dir is not None),
        key=lambda item: -len(item[0]),
    )
    found: dict[str, tuple[list[CallEdge], set[str], list[tuple[str, str, int]]]] = {
        name: ([], set(), []) for _, name in owned
    }
    scanned: set[str] = set()
    for f in snap.files:
        if (f.language not in _CODE_LANGUAGES and not _is_config(f.path)) or _tooling_path(f.path):
            continue
        owner = next((name for d, name in owned if _under(f.path, d)), None)
        if owner is None:
            continue
        if expired():
            return _freeze(found, scanned), True
        scanned.add(owner)
        edges, refs, targets = _scan_file(owner, f.path, snap.read(f.path), f.language, resolve)
        found[owner][0].extend(edges)
        found[owner][1].update(refs)
        found[owner][2].extend(targets)
    return _freeze(found, scanned), False


def _freeze(
    found: Mapping[str, tuple[list[CallEdge], set[str], list[tuple[str, str, int]]]],
    scanned: set[str],
) -> dict[str, _Code]:
    """Convert scan accumulators to immutable facts.

    Args:
        found: Accumulators per service.
        scanned: Services with at least one scanned file.

    Returns:
        Facts per service.
    """
    return {
        name: _Code(tuple(edges), frozenset(refs), tuple(targets), name in scanned)
        for name, (edges, refs, targets) in found.items()
    }


def _config_edges(
    service: Service, code: _Code | None, resolve: Callable[[str], str | None]
) -> Iterator[CallEdge]:
    """Derive call edges from a service's deployment environment (compose, k8s).

    A variable counts only when the service has no scanned code or its code reads that
    variable (shared compose anchors otherwise wire every service to every other).

    Args:
        service: Application service.
        code: Its code facts.
        resolve: Service resolver.

    Yields:
        Edges.
    """
    for var in service.env:
        if code is not None and code.scanned and var.name not in code.refs:
            continue
        value = var.value or ""
        hosts = [_host_target(m.group(1), resolve, var.name) for m in _URL.finditer(value)]
        target = next((h for h in hosts if h), None)
        found = _ENV_REF.fullmatch(var.name)
        if target is None and found:
            target = resolve(found.group(1))
        if target and target != service.name:
            evidence = f"{var.name}: {value}" if value else var.name
            yield CallEdge(service.name, target, var.path, var.line, evidence, False)


def _best_edges(edges: Iterable[CallEdge]) -> dict[tuple[str, str], CallEdge]:
    """Keep the most telling evidence per ``(source, target)`` pair.

    Args:
        edges: Candidate edges.

    Returns:
        One edge per pair, preferring lines that make the call, then path and line order.
    """
    best: dict[tuple[str, str], CallEdge] = {}
    for edge in sorted(edges, key=lambda e: (not e.client, e.path, e.line)):
        best.setdefault((edge.source, edge.target), edge)
    return best


def chain_depths(graph: Mapping[str, frozenset[str]]) -> dict[str, int]:
    """Longest synchronous chain (in hops) starting at every node; terminates on cycles.

    Strongly connected components are condensed first; a component of ``k`` services
    contributes ``k - 1`` hops (the longest simple path inside a cycle), so cycles never
    cause unbounded walks.

    Args:
        graph: Adjacency mapping (targets may be absent as keys).

    Returns:
        Hops per node (0 for sinks).

    Examples:
        >>> chain_depths({"a": frozenset({"b"}), "b": frozenset({"c"})})["a"]
        2
    """
    components = strongly_connected_components(graph)
    owner = {node: index for index, comp in enumerate(components) for node in comp}
    depth: dict[int, int] = {}
    for index, comp in enumerate(components):  # sinks first (reverse topological order)
        nexts = {owner[t] for n in comp for t in graph.get(n, frozenset())} - {index}
        depth[index] = len(comp) - 1 + max((1 + depth[s] for s in nexts), default=0)
    return {node: depth[owner[node]] for node in owner}


def _longest_path(
    graph: Mapping[str, frozenset[str]], depths: Mapping[str, int], start: str
) -> list[str]:
    """Reconstruct a longest simple chain from ``start`` (greedy on depths).

    Args:
        graph: Call graph.
        depths: Result of :func:`chain_depths`.
        start: First node.

    Returns:
        Nodes along the chain.
    """
    path = [start]
    while True:
        options = sorted(t for t in graph.get(path[-1], frozenset()) if t not in path)
        if not options:
            return path
        path.append(max(options, key=lambda t: (depths.get(t, 0), t)))


# ===================================================================== coupling signals

_DB_URL = re.compile(
    r"\b(postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|sqlserver|mssql)://"
    r"(?:[^@/\s]*@)?([A-Za-z0-9_.-]+)(?::\d+)?(?:/([A-Za-z0-9_.-]*))?",
    re.IGNORECASE,
)
_ADO = re.compile(
    r"(?i)(?:host|server|data source)\s*=\s*([^;\"']+);"
    r".*?(?:database|initial catalog)\s*=\s*([^;\"']+)"
)
_DB_NAME = re.compile(
    r"(?i)database|datasource|connectionstring|postgres|mysql|mongo|sql|(?:^|_)db(?:_|$)"
)
_DOMAIN_WORDS: frozenset[str] = frozenset(
    {"model", "models", "domain", "domains", "entity", "entities", "aggregate", "aggregates"}
)
_CONTRACT_WORDS: frozenset[str] = frozenset(
    {"contract", "contracts", "event", "events", "integration", "message", "messages",
     "proto", "protos", "schema", "schemas", "client", "sdk"}
)  # fmt: skip
_PROJECT_REF = re.compile(r"<(ProjectReference|Compile)\s+Include\s*=\s*\"([^\"]+)\"")
_GRADLE_PROJECT = re.compile(r"project\(\s*[\"']:([\w:.-]+)[\"']\s*\)")
_PATH_DEP = re.compile(r"(?:path\s*=\s*[\"']|-e\s+|file:|=>\s*)(\.\.?/[^\s\"',}]+)")


def _db_targets(text: str) -> Iterator[str]:
    """Database identities named by connection strings in a text.

    Args:
        text: One line or value.

    Yields:
        ``scheme://host/db`` identities (local hosts skipped).
    """
    for match in _DB_URL.finditer(text):
        host = match.group(2).lower()
        if host not in _LOCAL_HOSTS:
            family = match.group(1).lower().split("+")[0].replace("postgresql", "postgres")
            yield f"{family}://{host}/{(match.group(3) or '').lower()}"
    for match in _ADO.finditer(text):
        host = match.group(1).strip().lower().split(":")[0].split(",")[0]
        if host not in _LOCAL_HOSTS:
            yield f"ado://{host}/{match.group(2).strip().lower()}"


def _env_db_targets(service: Service) -> Iterator[tuple[str, str, int]]:
    """Database identities a service receives through its deployment environment.

    Args:
        service: Application service.

    Yields:
        ``(identity, path, line)``; secrets count when the variable or secret looks DB-ish.
    """
    for var in service.env:
        for target in _db_targets(var.value or ""):
            yield target, var.path, var.line
        if var.secret and (_DB_NAME.search(var.name) or _DB_NAME.search(var.secret)):
            yield f"secret:{var.secret}", var.path, var.line


@dataclass(frozen=True)
class Signal:
    """Evidence that deployables are coupled (distributed-monolith inputs).

    Attributes:
        kind: ``shared-domain-lib``, ``cross-service-import`` or ``shared-db``.
        path: Evidence file.
        line: Evidence line.
        detail: Short human description.
    """

    kind: str
    path: str
    line: int | None
    detail: str


_SIGNAL_ORDER = ("shared-domain-lib", "cross-service-import", "shared-db")


def _shared_db_signals(
    services: Sequence[Service], code: Mapping[str, _Code], results: Mapping[str, AnalyzerResult]
) -> Iterator[Signal]:
    """Shared-database evidence: the database analyzer's findings, then shared connections.

    Args:
        services: Application services.
        code: Code facts per service.
        results: Earlier analyzer results.

    Yields:
        Signals.
    """
    database = results.get("database")
    for finding in database.findings if database else ():
        if finding.category == "shared-database" and finding.location is not None:
            yield Signal("shared-db", finding.location.path, finding.location.line, finding.message)
    users: dict[str, dict[str, tuple[str, int]]] = {}
    for service in services:
        facts = code.get(service.name)
        for target, path, line in (
            *_env_db_targets(service),
            *(facts.db_targets if facts else ()),
        ):
            users.setdefault(target, {}).setdefault(service.name, (path, line))
    for target, by_service in sorted(users.items()):
        if len(by_service) >= 2:
            path, line = min(by_service.values())
            names = ", ".join(sorted(by_service))
            yield Signal("shared-db", path, line, f"{names} share database {target}")


def _resolve_rel(base: str, ref: str) -> str | None:
    r"""Resolve a relative reference (``..\X\X.csproj``, ``../common``) to a repo path.

    Args:
        base: Directory of the referencing file.
        ref: Relative reference.

    Returns:
        Normalised repository path, or ``None`` when it leaves the repository.
    """
    target = posixpath.normpath(posixpath.join(base, ref.replace("\\", "/")))
    return None if target.startswith("..") or target.startswith("/") else target


Link = tuple[str, str, int]
"""``(target directory or file, evidence path, evidence line)``."""


def _npm_links(snap: RepoSnapshot, directory: str) -> Iterator[Link]:
    """Workspace packages a Node service depends on.

    Args:
        snap: Snapshot.
        directory: Service directory.

    Yields:
        Links to package directories.
    """
    workspace: dict[object, str] = {
        _json(snap.read(f.path)).get("name"): _dir(f.path)
        for f in snap.files
        if _base(f.path) == "package.json"
    }
    package = f"{directory}/package.json" if directory else "package.json"
    text = snap.read(package)
    data = _json(text)
    for section in ("dependencies", "peerDependencies", "optionalDependencies"):
        deps = data.get(section)
        for name in deps if isinstance(deps, dict) else ():
            if name in workspace:
                yield workspace[name], package, _line_of(text, f'"{name}"')


def _dotnet_links(snap: RepoSnapshot, service: Service) -> Iterator[Link]:
    """Projects (transitively) and linked source files a .NET service references.

    Args:
        snap: Snapshot.
        service: Application service.

    Yields:
        Links to referenced project directories.
    """
    queue = [u.path for u in service.units if u.kind in ("dotnet", "azure-functions")]
    seen: set[str] = set(queue)
    while queue:
        project = queue.pop(0)
        text = snap.read(project)
        for match in _PROJECT_REF.finditer(text):
            target = _resolve_rel(_dir(project), match.group(2))
            if target is None:
                continue
            yield _dir(target), project, line_index(text)(match.start())
            if match.group(1) == "ProjectReference" and target not in seen:
                seen.add(target)
                queue.append(target)


def _build_links(snap: RepoSnapshot, directory: str) -> Iterator[Link]:
    """Sibling Maven/Gradle modules and path dependencies (pip, Poetry, Go).

    Args:
        snap: Snapshot.
        directory: Service directory.

    Yields:
        Links to module directories.
    """
    artifacts = {
        m.group(1): _dir(f.path)
        for f in snap.files
        if _base(f.path) == "pom.xml"
        for m in [_MAVEN.search(re.sub(r"(?s)<parent>.*?</parent>", "", snap.read(f.path)))]
        if m
    }
    names = (
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "pyproject.toml",
        "requirements.txt",
        "go.mod",
    )
    for name in names:
        manifest = f"{directory}/{name}" if directory else name
        text = snap.read(manifest)
        to_line = line_index(text)
        for match in _MAVEN.finditer(text):
            if artifacts.get(match.group(1)) not in (None, directory):
                yield artifacts[match.group(1)], manifest, to_line(match.start())
        for match in _GRADLE_PROJECT.finditer(text):
            yield match.group(1).replace(":", "/"), manifest, to_line(match.start())
        for match in _PATH_DEP.finditer(text):
            target = _resolve_rel(directory, match.group(1))
            if target is not None:
                yield target, manifest, to_line(match.start())


def _manifest_links(snap: RepoSnapshot, service: Service) -> Iterator[Link]:
    """Directories a service's build manifests depend on inside the repository.

    Args:
        snap: Snapshot.
        service: Application service with a source directory.

    Yields:
        Links from npm, .NET and JVM/Python/Go manifests.
    """
    directory = service.source_dir or ""
    yield from _npm_links(snap, directory)
    yield from _dotnet_links(snap, service)
    yield from _build_links(snap, directory)


def _line_of(text: str, needle: str) -> int:
    """Return the 1-based line of the first occurrence of a needle (1 when absent).

    Args:
        text: Text.
        needle: Substring.

    Returns:
        Line number.
    """
    return line_index(text)(max(text.find(needle), 0))


def _import_links(
    snap: RepoSnapshot, service: Service, facts_imports: Mapping[str, Sequence[ImportEdge]]
) -> Iterator[tuple[str, str, int]]:
    """Files a service's code imports from outside its directory (shared ``ctx.facts``).

    Args:
        snap: Snapshot.
        service: Application service.
        facts_imports: Import edges per source file.

    Yields:
        ``(imported file path, importing file, line)``.
    """
    directory = service.source_dir or ""
    for source, edges in facts_imports.items():
        if not _under(source, directory):
            continue
        for edge in edges:
            if edge.kind.startswith("using"):
                continue  # C# namespaces span projects: only project references are precise
            target = edge.resolved
            if target is None and edge.target.startswith("."):
                target = _resolve_rel(_dir(source), edge.target)
            if target and not _under(target, directory) and (snap.has(target) or "/" in target):
                yield target, source, edge.line


def _lib_root(path: str, libs: Iterable[str]) -> str:
    """Pick the library directory an imported file belongs to.

    Args:
        path: Imported file or directory.
        libs: Known library directories (from manifests).

    Returns:
        The longest known library containing it, else its top-level directory (two
        levels under container directories such as ``libs/`` or ``packages/``).
    """
    known = [lib for lib in libs if path == lib or _under(path, lib)]
    if known:
        return max(known, key=len)
    parts = path.split("/")
    containers = {"libs", "lib", "packages", "shared", "common", "src", "modules"}
    depth = 2 if parts[0] in containers and len(parts) > 2 else 1
    return "/".join(parts[:depth])


def is_domain_library(snap: RepoSnapshot, directory: str) -> bool:
    """Tell whether a shared library carries domain types (not contracts or plumbing).

    Args:
        snap: Snapshot.
        directory: Library directory.

    Returns:
        ``True`` when its path or its top folders are named like a domain model
        (``models``, ``domain``, ``entities`` ...) and it is not a contracts package.
    """
    own = set(tokens(directory.replace("/", " ")))
    if own & _CONTRACT_WORDS:
        return False
    if own & _DOMAIN_WORDS:
        return True
    prefix = f"{directory}/" if directory else ""
    inside = (f.path[len(prefix) :] for f in snap.files if f.path.startswith(prefix))
    return any(set(tokens(" ".join(rel.split("/")[:-1][:3]))) & _DOMAIN_WORDS for rel in inside)


def coupling_signals(
    snap: RepoSnapshot,
    services: Sequence[Service],
    code: Mapping[str, _Code],
    ctx: Context,
) -> tuple[Signal, ...]:
    """Collect distributed-monolith evidence between application services.

    Args:
        snap: Snapshot.
        services: Application services.
        code: Code facts per service.
        ctx: Context (``results["database"]`` and ``facts.imports()`` are read).

    Returns:
        Signals, strongest kind first.
    """
    signals = list(_shared_db_signals(services, code, ctx.results))
    dirs = {s.source_dir: s.name for s in services if s.source_dir}
    usage: dict[str, dict[str, tuple[str, int]]] = {}
    imports = ctx.facts.imports()
    coded = [s for s in services if s.source_dir is not None]
    declared = [(s, *link) for s in coded for link in _manifest_links(snap, s)]
    imported = [(s, *link) for s in coded for link in _import_links(snap, s, imports)]
    libs = [target for _, target, _, _ in declared if target not in dirs]
    for service, target, path, line in (*declared, *imported):
        owner = next((n for d, n in dirs.items() if target == d or _under(target, d)), None)
        if owner == service.name:
            continue
        if owner is not None:
            detail = f"{service.name} references code of {owner}"
            signals.append(Signal("cross-service-import", path, line, detail))
            continue
        usage.setdefault(_lib_root(target, libs), {}).setdefault(service.name, (path, line))
    for lib, users in sorted(usage.items()):
        if len(users) >= 2 and is_domain_library(snap, lib):
            manifest = next(
                (p for p in (f"{lib}/package.json", f"{lib}/pom.xml") if snap.has(p)), None
            )
            path, line = (
                (manifest, _line_of(snap.read(manifest), '"name"'))
                if manifest
                else min(users.values())
            )
            detail = f"domain library {lib} is shared by {', '.join(sorted(users))}"
            signals.append(Signal("shared-domain-lib", path, line, detail))
    return tuple(sorted(signals, key=lambda s: (_SIGNAL_ORDER.index(s.kind), s.path, s.line or 0)))


# ============================================================================== rules

DISTRIBUTED_MONOLITH = Rule(
    "DEP-DISTRIBUTED-MONOLITH",
    "distributed-monolith",
    Severity.HIGH,
    4,
    "Deployables share data or code, so they cannot change or ship independently.",
    "Give each unit its own data and let units talk only through APIs or events; share "
    "technical building blocks as a versioned package, never domain types. If the units "
    "always change together, fold them back into one modular monolith.",
    confidence="medium",
    added=True,
)
SYNC_CHAIN = Rule(
    "DEP-SYNC-CHAIN",
    "sync-call-chain",
    Severity.HIGH,
    4,
    "One service calls five or more other services synchronously.",
    "Merge services that talk this often, or move the calls to events through a broker "
    "with outbox, inbox and a dead-letter queue; keep direct calls for operations that "
    "need an immediate, strongly consistent answer.",
    confidence="medium",
)
SYNC_CHAIN_ADDED = replace(SYNC_CHAIN, severity=Severity.MEDIUM, added=True)
"""Variant used for the plugin's depth and cycle thresholds (same rule id)."""
LOCKSTEP_CI = Rule(
    "DEP-LOCKSTEP-CI",
    "distributed-monolith",
    Severity.MEDIUM,
    4,
    "One pipeline deploys every service together without path filters.",
    "Give each deployable its own pipeline triggered by changes to its own paths so one "
    "service can ship or roll back alone; services that always ship together are one unit.",
    confidence="medium",
    added=True,
)
OVERENGINEERING = Rule(
    "DEP-OVERENGINEERING",
    "over-engineering",
    Severity.MEDIUM,
    1,
    "The deployment setup looks heavier than the team and load justify.",
    "Start with the simplest deployment the drivers justify, usually one unit with clear "
    "modules, and tie every infrastructure component to a measured driver in an ADR; "
    "extract units only when numbers show the need.",
    confidence="medium",
    added=True,
)
SINGLE_REPLICA = Rule(
    "DEP-SINGLE-REPLICA",
    "infra-misconfiguration",
    Severity.MEDIUM,
    4,
    "A gateway, broker or database runs as a single instance.",
    "Run more than one gateway instance, three broker nodes and a database with a "
    "replica, or record the accepted single point of failure against the SLA in an ADR.",
)
RULES: tuple[Rule, ...] = (
    DISTRIBUTED_MONOLITH,
    SYNC_CHAIN,
    LOCKSTEP_CI,
    OVERENGINEERING,
    SINGLE_REPLICA,
)
"""Rules of the deployment analyzer."""

THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {
        "sync_chain_depth": 3,  # added: hops in one synchronous chain
        "sync_fan_out": 5,  # book: one operation calling five services is a red flag
        "deployables_per_dev": 1.0,  # added
        "overengineering_min_deployables": 3,  # added
        "min_commits_90d": 10,  # added: below this the history says nothing
        "tiny_rps": 10,  # added: stated peak load treated as tiny
    }
)
"""Default thresholds (overridable under ``thresholds`` in ``.pragmatic-arch.json``)."""

_CI_DEPLOY = re.compile(
    r"(?i)\b(?:kubectl\s+(?:apply|set\s+image|rollout\s+restart|replace|create)"
    r"|helm(?:file)?\s+(?:upgrade|install|sync|apply)|docker(?:-|\s+)compose\b.*\b(?:up|push)\b"
    r"|docker\s+(?:push|stack\s+deploy)|skaffold\s+(?:run|deploy)|argocd\s+app\s+sync"
    r"|terraform\s+apply|pulumi\s+up|(?:serverless|sls|sam|cdk)\s+deploy|azd\s+(?:up|deploy)"
    r"|az\s+(?:containerapp|webapp|functionapp|aks)\b.*\b(?:up|deploy|update|create)\b"
    r"|gcloud\s+(?:run|app)\s+deploy|aws\s+ecs\s+update-service|fly(?:ctl)?\s+deploy"
    r"|heroku\s+container:release|kustomize\s+build"
    r"|uses:\s*(?:azure/k8s-deploy|azure/webapps-deploy|aws-actions/amazon-ecs-deploy"
    r"|google-github-actions/deploy-cloudrun))"
)
_CI_WHOLESALE = re.compile(
    r"\*\.ya?ml|\bfor\s+\w+\s+in\b|kubectl\s+apply\s+(?:-\w+\s+)*-[fk]\s+[\w./-]+/(?:[\s'\"]|$)"
    r"|docker(?:-|\s+)compose\s+(?:-f\s+\S+\s+)*(?:up|push|build)(?:\s+-\S+)*\s*$"
)
_CI_PATH_FILTER = re.compile(
    r"(?m)^[ \t]*(?:-[ \t]*)?(?:changes|paths|changesets|includePaths):|path-filtering"
    r"|changeset\s*[\"']"
)
_BOT = re.compile(r"(?i)\[bot\]|dependabot|renovate|github-actions|bot@")
_GATEWAY_WORDS = frozenset({"gateway", "ingress"})


def _is_ci(path: str) -> bool:
    """Tell whether a file is a CI/CD pipeline definition.

    Args:
        path: POSIX path.

    Returns:
        ``True`` for GitHub Actions, GitLab, Azure Pipelines, Bitbucket, CircleCI,
        Jenkins and Cloud Build files.
    """
    base = _base(path)
    yaml = base.endswith((".yml", ".yaml"))
    return (
        (path.startswith(".github/workflows/") and yaml)
        or base in (".gitlab-ci.yml", "bitbucket-pipelines.yml", "jenkinsfile")
        or path == ".circleci/config.yml"
        or (base.startswith(("azure-pipelines", "cloudbuild")) and yaml)
    )


def _path_filtered(path: str, text: str) -> bool:
    """Tell whether a pipeline only runs for changes to some paths.

    Args:
        path: Pipeline file.
        text: Its content.

    Returns:
        ``True`` with ``paths``/``paths-ignore`` triggers (GitHub) or the equivalent
        change filters of other CI systems.
    """
    if not path.startswith(".github/"):
        return bool(_CI_PATH_FILTER.search(text))
    docs = parse_yaml(text)
    trigger = y_get(docs[0] if docs else None, "on")
    return any(
        y_get(trigger, event, key) is not None
        for event in ("push", "pull_request", "pull_request_target")
        for key in ("paths", "paths-ignore")
    )


def _mentions(text: str, service: Service) -> bool:
    """Tell whether a pipeline names a service (name, alias or directory).

    Args:
        text: Lowercase pipeline text.
        service: Application service.

    Returns:
        ``True`` when mentioned as a whole word.
    """
    words = {service.name.lower(), *service.aliases}
    if service.source_dir:
        words.add(service.source_dir.lower())
    return any(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in words if w)


def _lockstep(snap: RepoSnapshot, apps: Sequence[Service], coupled: bool) -> Iterator[Finding]:
    """Find pipelines that deploy every application service together (Step 4 isolation).

    Args:
        snap: Snapshot.
        apps: Application services (two or more).
        coupled: Distributed-monolith signals exist (raises severity).

    Yields:
        Findings.
    """
    for f in snap.files:
        if not _is_ci(f.path):
            continue
        text = snap.read(f.path)
        if _path_filtered(f.path, text):
            continue
        lines = [(n, _code_part(line, "yaml")) for n, line in enumerate(text.split("\n"), 1)]
        deploys = [(n, code) for n, code in lines if _CI_DEPLOY.search(code)]
        wholesale = [(n, code) for n, code in deploys if _CI_WHOLESALE.search(code)]
        covered = [s.name for s in apps if _mentions(text.lower(), s)]
        if deploys and (wholesale or len(covered) == len(apps)):
            line, code = (wholesale or deploys)[0]
            message = (
                f"{f.path} deploys all {len(apps)} services together on every change "
                "(no path filters), so no service can ship or roll back on its own."
            )
            yield LOCKSTEP_CI.at(
                f.path,
                line,
                evidence=code,
                key="lockstep",
                message=message,
                severity=Severity.HIGH if coupled else None,
            )


def _sync_findings(
    apps: Sequence[Service],
    edges: Mapping[tuple[str, str], CallEdge],
    spec: AnalyzerSpec,
    cfg: Config,
) -> Iterator[Finding]:
    """Report fan-out (book), long chains and cycles (plugin thresholds).

    Args:
        apps: Application services.
        edges: Best edge per ``(source, target)``.
        spec: Analyzer spec (thresholds).
        cfg: Configuration.

    Yields:
        Findings.
    """
    graph: dict[str, frozenset[str]] = {}
    for source, target in edges:
        graph[source] = graph.get(source, frozenset()) | {target}
    names = {s.name for s in apps}
    fan_limit = int(spec.threshold(cfg, "sync_fan_out"))
    for source in sorted(graph):
        internal = sorted(t for t in graph[source] if t in names)
        if len(internal) >= fan_limit:
            edge = edges[(source, internal[0])]
            message = (
                f"{source} calls {len(internal)} services synchronously "
                f"({', '.join(internal)}); the book treats five as a red flag."
            )
            yield SYNC_CHAIN.at(
                edge.path,
                edge.line,
                evidence=edge.evidence,
                key=f"fan-out:{source}",
                message=message,
            )
    depths = chain_depths(graph)
    limit = int(spec.threshold(cfg, "sync_chain_depth"))
    deep = {n for n in names if depths.get(n, 0) >= limit}
    callers = {t: {s for s, tt in edges if tt == t} for _, t in edges}
    roots = sorted(n for n in deep if not callers.get(n, set()) & deep) or sorted(deep)[:1]
    reported: set[tuple[str, str]] = set()
    for root in roots:
        path = _longest_path(graph, depths, root)
        chain = " -> ".join(path)
        for hop, pair in enumerate(pairwise(path), 1):
            if pair[1].startswith(EXTERNAL_PREFIX) or pair in reported:
                continue
            reported.add(pair)
            edge = edges[pair]
            where = "starts" if hop == 1 else f"is hop {hop} of"
            message = (
                f"{pair[0]} calls {pair[1]} synchronously and {where} a "
                f"{depths[root]}-hop call chain ({chain})."
            )
            yield SYNC_CHAIN_ADDED.at(
                edge.path,
                edge.line,
                evidence=edge.evidence,
                key=f"chain:{pair[0]}->{pair[1]}",
                message=message,
            )
    for cycle in cycles(graph):  # edges never loop on one service, so cycles span two+
        edge = edges[(cycle[0], cycle[1])]
        message = f"Services call each other synchronously in a cycle ({' -> '.join(cycle)})."
        yield SYNC_CHAIN_ADDED.at(
            edge.path,
            edge.line,
            evidence=edge.evidence,
            key=f"cycle:{','.join(cycle)}",
            message=message,
        )


def environment_block(snap: RepoSnapshot, cfg: Config) -> Mapping[str, object]:
    """Read the Step 3 environment block (SLA, load, team) from the docs directory.

    Args:
        snap: Snapshot.
        cfg: Configuration (``docs_dir``).

    Returns:
        The first valid ``environment`` block, or an empty mapping.
    """
    prefix = cfg.docs_dir.strip("/") + "/"
    for f in snap.files:
        if f.language != "markdown" or not f.path.startswith(prefix):
            continue
        for block in parse_blocks(snap.read(f.path), path=f.path):
            if block.kind == "environment" and block.data is not None:
                return block.data
    return MappingProxyType({})


def _number(value: object) -> float | None:
    """Read a JSON number (booleans excluded).

    Args:
        value: Any JSON value.

    Returns:
        The number as float, or ``None``.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def sla_percent(environment: Mapping[str, object]) -> float | None:
    """Return the SLA as a percentage (accepts ``99.9`` and ``0.999``).

    Args:
        environment: Environment block.

    Returns:
        Percentage, or ``None`` when not stated.
    """
    sla = _number(environment.get("sla"))
    return sla * 100 if sla is not None and 0 < sla <= 1 else sla


def _sla_severity(sla: float | None) -> Severity:
    """Scale a single-instance risk with the availability target.

    Args:
        sla: SLA percentage or ``None``.

    Returns:
        HIGH from 99.9%, MEDIUM from 99% (or unknown), LOW below.
    """
    if sla is None:
        return Severity.MEDIUM
    if sla >= 99.9:
        return Severity.HIGH
    return Severity.MEDIUM if sla >= 99 else Severity.LOW


def _single_replicas(
    services: Sequence[Service], autoscaled: frozenset[str], sla: float | None
) -> Iterator[Finding]:
    """Flag single-instance gateways, brokers and databases in Kubernetes (Step 4).

    Args:
        services: All services.
        autoscaled: Workloads with a HorizontalPodAutoscaler.
        sla: SLA percentage, when stated.

    Yields:
        Findings (brokers with two nodes are LOW: the book prefers three).
    """
    for service in services:
        role = COMPONENT_ROLES.get(service.component or "")
        if role is None and set(tokens(service.name)) & _GATEWAY_WORDS:
            role = "gateway"
        if role not in ("gateway", "broker", "db"):
            continue
        for unit in service.units:
            count = unit.replicas
            if not unit.kind.startswith("k8s-") or count is None or unit.name in autoscaled:
                continue
            wanted = 3 if role == "broker" else 2
            if count >= wanted:
                continue
            severity = _sla_severity(sla) if count <= 1 else Severity.LOW
            message = (
                f"{role.capitalize()} {unit.name} runs {count} instance(s); the book asks for "
                f"{'three broker nodes' if role == 'broker' else 'at least two instances'}"
                f"{f' and the SLA is {sla:g}%' if sla is not None else ''}."
            )
            yield SINGLE_REPLICA.at(
                unit.path,
                unit.replicas_line or unit.line,
                evidence=f"{unit.kind} {unit.name} replicas: {count}",
                key=unit.name,
                message=message,
                severity=severity,
            )


def _team(ctx: Context) -> tuple[int, int]:
    """Active human contributors and commits over the last 90 days.

    Uses the ``history`` analyzer's metrics when present, else the shared commits.

    Args:
        ctx: Context.

    Returns:
        ``(authors, commits)``; bots are not counted as authors.
    """
    history = ctx.results.get("history")
    metrics = history.metrics if history else {}
    authors, commits = metrics.get("active_authors_90d"), metrics.get("commits_90d")
    if isinstance(authors, int) and isinstance(commits, int):
        return authors, commits
    cutoff = (ctx.now - timedelta(days=90)).timestamp()
    recent = [c for c in ctx.facts.commits() if c.timestamp >= cutoff]
    humans = {
        c.email.lower() or c.author for c in recent if not _BOT.search(f"{c.author} {c.email}")
    }
    return len(humans), len(recent)


def _team_overengineering(
    apps: Sequence[Service], spec: AnalyzerSpec, cfg: Config, ctx: Context
) -> Iterator[Finding]:
    """More deployables than active contributors (Step 1 pitfall; plugin thresholds).

    Args:
        apps: Application services.
        spec: Analyzer spec (thresholds).
        cfg: Configuration.
        ctx: Context (history metrics or shared commits).

    Yields:
        At most one finding, anchored at the first deployable declaration.
    """
    if not apps or len(apps) < spec.threshold(cfg, "overengineering_min_deployables"):
        return
    authors, commits = _team(ctx)
    if commits < spec.threshold(cfg, "min_commits_90d"):
        return
    ratio = len(apps) / authors if authors else float(len(apps))
    if ratio > spec.threshold(cfg, "deployables_per_dev"):
        anchor = min((s.primary for s in apps), key=lambda u: (u.path, u.line))
        message = (
            f"{len(apps)} deployables for {authors} active contributor(s) in 90 days "
            f"({ratio:.1f} per person)."
        )
        yield OVERENGINEERING.at(
            anchor.path, anchor.line, evidence=message, key="team", message=message
        )


def _scale_overengineering(
    components: Mapping[str, tuple[str, int]],
    environment: Mapping[str, object],
    limit: float,
) -> Iterator[Finding]:
    """Heavy infrastructure against a tiny stated load (Step 1, Step 3 numbers).

    Args:
        components: Infrastructure component → first declaration.
        environment: Environment block (``rps_peak`` or ``rps_avg``).
        limit: Load (requests per second) treated as tiny.

    Yields:
        At most one finding, anchored at the first heavy component.
    """
    rps = _number(environment.get("rps_peak"))
    rps = _number(environment.get("rps_avg")) if rps is None else rps
    heavy = sorted(c for c in components if COMPONENT_ROLES.get(c) in HEAVY_ROLES)
    if rps is not None and heavy and rps <= limit:
        path, line = components[heavy[0]]
        message = f"{', '.join(heavy)} declared for a stated load of {rps:g} requests per second."
        yield OVERENGINEERING.at(path, line, evidence=message, key="scale", message=message)


def _k8s_overengineering(apps: Sequence[Service], autoscaled: frozenset[str]) -> Iterator[Finding]:
    """Kubernetes for one or two single-replica services without autoscaling (Step 1).

    Args:
        apps: Application services.
        autoscaled: Workloads with an autoscaler.

    Yields:
        At most one LOW finding.
    """
    k8s = [u for s in apps for u in s.units if u.kind.startswith("k8s-")]
    tiny = all((u.replicas or 1) <= 1 and u.name not in autoscaled for u in k8s)
    if k8s and len(apps) <= 2 and tiny:
        unit = min(k8s, key=lambda u: (u.path, u.line))
        message = (
            f"Kubernetes manifests for {len(apps)} single-replica service(s) without "
            "autoscaling; a simpler host may meet the quality attributes."
        )
        yield OVERENGINEERING.at(
            unit.path,
            unit.line,
            evidence=message,
            key="k8s",
            message=message,
            severity=Severity.LOW,
        )


def infra_components(snap: RepoSnapshot, services: Sequence[Service]) -> dict[str, tuple[str, int]]:
    """Locate every infrastructure component the repository declares or depends on.

    Args:
        snap: Snapshot.
        services: Discovered services.

    Returns:
        Component → ``(path, line)`` of its first declaration.
    """
    found: dict[str, tuple[str, int]] = {}
    for service in services:
        unit = service.primary
        if service.component:
            found.setdefault(service.component, (unit.path, unit.line))
        if any(u.kind.startswith("k8s-") or u.kind == "helm" for u in service.units):
            found.setdefault("kubernetes", (unit.path, unit.line))
    for f in snap.files:
        if _tooling_path(f.path) or f.path.startswith(".github/"):
            continue
        base = _base(f.path)
        needs_text = base.endswith((".yml", ".yaml")) or (
            base.endswith(".cs") and "apphost" in f.path.lower()
        )
        text = snap.read(f.path) if needs_text else ""
        kind = manifest_kind(f.path, text)
        if kind is None:
            continue
        for component, line in _hits_of_kind(kind, text or snap.read(f.path)):
            found.setdefault(component, (f.path, line))
    return dict(sorted(found.items()))


def _distributed_monolith(apps: Sequence[Service], signals: Sequence[Signal]) -> Iterator[Finding]:
    """One system-level finding summarising the coupling between deployables.

    Args:
        apps: Application services.
        signals: Coupling signals, strongest first.

    Yields:
        At most one finding, anchored at the strongest signal.
    """
    if len(apps) < 2 or not signals:
        return
    kinds = {s.kind for s in signals}
    details = list(dict.fromkeys(s.detail for s in signals))
    more = f" (+{len(details) - 3} more)" if len(details) > 3 else ""
    message = f"{len(apps)} deployables are coupled: {'; '.join(details[:3])}{more}."
    strong = len(kinds) >= 2 or "cross-service-import" in kinds
    first = signals[0]
    yield DISTRIBUTED_MONOLITH.at(
        first.path,
        first.line,
        evidence=first.detail,
        key="system",
        message=message,
        severity=None if strong else Severity.MEDIUM,
    )


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Run the deployment analyzer (Pipeline: discover → scan → signals → rules).

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context (``results``, ``facts``, clock and deadline).

    Returns:
        Findings plus ``deployables``, ``deployable_count``, ``infra_components`` and
        ``service_call_graph`` metrics.
    """
    repo = _Repo(snap)
    services = merge_units([unit for strategy in DISCOVERERS for unit in strategy(repo)])
    apps = [s for s in services if s.role == "app"]
    distributed = len(apps) >= 2
    code, partial = _scan_services(snap, apps, ctx.expired) if distributed else ({}, False)
    resolve = _resolver(apps)
    config_edges = (e for s in apps for e in _config_edges(s, code.get(s.name), resolve))
    edges = _best_edges([*(e for facts in code.values() for e in facts.edges), *config_edges])
    signals = coupling_signals(snap, apps, code, ctx) if distributed else ()
    environment = environment_block(snap, cfg)
    components = infra_components(snap, services)
    findings = [
        *_distributed_monolith(apps, signals),
        *(_sync_findings(apps, edges, ANALYZER, cfg) if distributed else ()),
        *(_lockstep(snap, apps, bool(signals)) if distributed else ()),
        *_team_overengineering(apps, ANALYZER, cfg, ctx),
        *_scale_overengineering(components, environment, ANALYZER.threshold(cfg, "tiny_rps")),
        *_k8s_overengineering(apps, repo.autoscaled),
        *_single_replicas(services, repo.autoscaled, sla_percent(environment)),
    ]
    graph: dict[str, list[str]] = {s.name: [] for s in apps}
    for source, target in sorted(edges):
        graph[source].append(target)
    metrics: DeploymentMetrics = {
        "deployables": [_deployable(s) for s in apps],
        "deployable_count": len(apps),
        "infra_components": sorted(components),
        "service_call_graph": graph,
    }
    errors: tuple[str, ...] = ()
    if partial:
        metrics["partial"] = True
        errors = ("deadline reached while scanning service code; call graph is partial",)
    return AnalyzerResult("deployment", sort_findings(findings), metrics, errors)


def _deployable(service: Service) -> Deployable:
    """Describe an application service for the metrics.

    Args:
        service: Application service.

    Returns:
        ``{name, kind, path, replicas}`` of its primary declaration.
    """
    unit = service.primary
    return {"name": service.name, "kind": unit.kind, "path": unit.path, "replicas": unit.replicas}


ANALYZER = AnalyzerSpec(
    name="deployment",
    steps=(1, 4),
    rules=RULES,
    run=run,
    budget_s=15.0,
    thresholds=THRESHOLDS,
)
"""The deployment analyzer (registered by ``pragmatic_arch.analyzers``)."""

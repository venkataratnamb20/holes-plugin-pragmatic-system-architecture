"""Property-based tests: the YAML reader, component scanners and call-graph depth."""

from __future__ import annotations

import itertools
from datetime import datetime, timezone
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch.analyzers.deployment import (
    ANALYZER,
    YMap,
    YNode,
    YScalar,
    YSeq,
    chain_depths,
    component_hits,
    infra_additions,
    parse_yaml,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.registry import Context

YAML_CHARS = st.sampled_from(list(" \t\n-:#'\"[]{},&*!|>%@`~?abcXYZ019=./\\\r"))
yaml_text = st.lists(YAML_CHARS, max_size=300).map("".join)
scalar_text = st.from_regex(r"[a-z][a-z0-9_]{0,8}", fullmatch=True).filter(lambda s: s != "null")


def walk(node: YNode) -> list[int]:
    if isinstance(node, YMap):
        return [node.line, *node.key_lines, *(n for _, v in node.entries for n in walk(v))]
    if isinstance(node, YSeq):
        return [node.line, *(n for item in node.items for n in walk(item))]
    return [node.line]


@settings(max_examples=400)
@given(yaml_text | st.text(max_size=300))
def test_yaml_reader_never_crashes_and_lines_are_in_range(text: str) -> None:
    docs = parse_yaml(text)
    total = text.count("\n") + 1
    for doc in docs:
        assert all(1 <= line <= total for line in walk(doc))


plain = st.recursive(
    scalar_text,
    lambda inner: (
        st.lists(inner, min_size=1, max_size=3)
        | st.dictionaries(scalar_text, inner, min_size=1, max_size=3)
    ),
    max_leaves=12,
)


def dump(value: object, indent: int = 0) -> str:
    pad = " " * indent
    if isinstance(value, dict):
        out = []
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                out.append(f"{pad}{key}:\n{dump(item, indent + 2)}")
            else:
                out.append(f"{pad}{key}: {item}\n")
        return "".join(out)
    assert isinstance(value, list)
    out = []
    for item in value:
        if isinstance(item, (dict, list)):
            out.append(f"{pad}-\n{dump(item, indent + 2)}")
        else:
            out.append(f"{pad}- {item}\n")
    return "".join(out)


def plain_of(node: YNode) -> object:
    if isinstance(node, YMap):
        return {key: plain_of(value) for key, value in node.entries}
    if isinstance(node, YSeq):
        return [plain_of(item) for item in node.items]
    assert isinstance(node, YScalar)
    return node.text


@given(st.dictionaries(scalar_text, plain, min_size=1, max_size=4))
def test_yaml_reader_round_trips_block_documents(value: dict[str, object]) -> None:
    docs = parse_yaml(dump(value))
    assert len(docs) == 1
    assert plain_of(docs[0]) == value


MANIFESTS = st.sampled_from(
    [
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "A.csproj",
        "pom.xml",
        "build.gradle",
        "go.mod",
        "main.tf",
        "Chart.yaml",
        "docker-compose.yml",
        "k8s/x.yaml",
        "AppHost.cs",
        "notes.md",
    ]
)


@settings(max_examples=300)
@given(MANIFESTS, yaml_text | st.text(max_size=200), yaml_text | st.text(max_size=200))
def test_infra_additions_is_total_sorted_and_reflexive(path: str, old: str, new: str) -> None:
    added = infra_additions(path, old, new)
    assert list(added) == sorted(set(added))
    assert infra_additions(path, new, new) == ()
    for _, line in component_hits(path, new):
        assert 1 <= line <= new.count("\n") + 1


graphs = st.dictionaries(
    st.sampled_from("abcdefgh"),
    st.frozensets(st.sampled_from("abcdefgh"), max_size=4),
    max_size=8,
)


def brute_longest(graph: dict[str, frozenset[str]], start: str) -> int:
    best = 0
    stack = [(start, frozenset({start}), 0)]
    while stack:
        node, seen, hops = stack.pop()
        best = max(best, hops)
        for nxt in graph.get(node, frozenset()):
            if nxt not in seen:
                stack.append((nxt, seen | {nxt}, hops + 1))
    return best


@settings(max_examples=300)
@given(graphs)
def test_chain_depths_terminate_and_bound_simple_paths(graph: dict[str, frozenset[str]]) -> None:
    depths = chain_depths(graph)
    nodes = set(graph) | set(itertools.chain.from_iterable(graph.values()))
    assert set(depths) == nodes
    for node in nodes:
        assert brute_longest(graph, node) <= depths[node] <= max(len(nodes) - 1, 0)


@settings(max_examples=150)
@given(graphs.map(lambda g: {k: frozenset(t for t in v if t > k) for k, v in g.items()}))
def test_chain_depths_are_exact_on_acyclic_graphs(graph: dict[str, frozenset[str]]) -> None:
    depths = chain_depths(graph)
    for node, depth in depths.items():
        assert depth == brute_longest(graph, node)


FILE_NAMES = st.sampled_from(
    [
        "docker-compose.yml",
        "k8s/a.yaml",
        ".github/workflows/cd.yml",
        "services/a/package.json",
        "services/b/package.json",
        "services/a/Dockerfile",
        "src/A/A.csproj",
        "services/a/src/x.ts",
        "docs/architecture/environment.md",
        "Chart.yaml",
        "templates/d.yaml",
    ]
)


@settings(max_examples=150, deadline=None)
@given(st.dictionaries(FILE_NAMES, yaml_text | st.text(max_size=150), max_size=8))
def test_analyzer_never_crashes_on_arbitrary_trees(files: dict[str, str]) -> None:
    ctx = Context(now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    result = ANALYZER(snapshot_from_texts(files, root=Path("/p")), parse_config({}), ctx)
    assert result.metrics["deployable_count"] == len(result.metrics["deployables"])  # type: ignore[arg-type]

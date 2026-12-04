"""Property tests for pragmatic_arch.core.graph (SCC partition and cycle soundness)."""

from __future__ import annotations

import itertools

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.graph import (
    Graph,
    cycles,
    from_edges,
    nodes,
    reachable,
    strongly_connected_components,
)

_names = st.sampled_from([f"m{i}" for i in range(12)])
_graphs = st.lists(st.tuples(_names, _names), max_size=40).map(from_edges)


def _has_edge(g: Graph, a: str, b: str) -> bool:
    return b in g.get(a, frozenset())


@given(g=_graphs)
def test_scc_partition_covers_all_nodes_exactly_once(g: Graph) -> None:
    sccs = strongly_connected_components(g)
    flat = [n for component in sccs for n in component]
    assert sorted(flat) == sorted(nodes(g))
    assert all(component for component in sccs)


@given(g=_graphs)
def test_scc_membership_equals_mutual_reachability(g: Graph) -> None:
    index = {n: i for i, c in enumerate(strongly_connected_components(g)) for n in c}
    reach = {n: reachable(g, n) | {n} for n in nodes(g)}
    for a in nodes(g):
        for b in nodes(g):
            same = index[a] == index[b]
            assert same == (b in reach[a] and a in reach[b])


@given(g=_graphs)
def test_every_reported_cycle_is_a_real_simple_cycle(g: Graph) -> None:
    for cycle in cycles(g):
        assert len(set(cycle)) == len(cycle)
        closed = (*cycle, cycle[0])
        for a, b in itertools.pairwise(closed):
            assert _has_edge(g, a, b)


@given(g=_graphs)
def test_cycles_are_deterministic(g: Graph) -> None:
    rebuilt = {k: frozenset(sorted(v, reverse=True)) for k, v in reversed(list(g.items()))}
    assert cycles(g) == cycles(rebuilt)


@given(
    dag_edges=st.lists(
        st.tuples(st.integers(0, 14), st.integers(0, 14)).filter(lambda e: e[0] < e[1]),
        max_size=30,
    ),
    ring=st.lists(st.integers(0, 14), min_size=1, max_size=6, unique=True),
)
def test_injected_cycles_are_always_found(
    dag_edges: list[tuple[int, int]], ring: list[int]
) -> None:
    edges = [(f"n{a:02d}", f"n{b:02d}") for a, b in dag_edges]
    ring_names = [f"n{i:02d}" for i in ring]
    edges += list(zip(ring_names, ring_names[1:] + ring_names[:1], strict=True))
    g = from_edges(edges)
    found = cycles(g)
    containing = [c for c in strongly_connected_components(g) if set(ring_names) <= c]
    assert len(containing) == 1
    assert any(set(cycle) <= containing[0] for cycle in found)


@given(
    dag_edges=st.lists(
        st.tuples(st.integers(0, 14), st.integers(0, 14)).filter(lambda e: e[0] < e[1]),
        max_size=30,
    )
)
def test_dags_have_no_cycles(dag_edges: list[tuple[int, int]]) -> None:
    g = from_edges((f"n{a:02d}", f"n{b:02d}") for a, b in dag_edges)
    assert cycles(g) == ()
    assert all(len(c) == 1 for c in strongly_connected_components(g))

"""Unit tests for pragmatic_arch.core.graph."""

from __future__ import annotations

from pragmatic_arch.core.graph import (
    cycles,
    fan_in,
    fan_out,
    from_edges,
    nodes,
    reachable,
    strongly_connected_components,
)


def test_from_edges_builds_adjacency_with_sink_nodes() -> None:
    g = from_edges([("a", "b"), ("a", "c"), ("b", "c")])
    assert g == {"a": frozenset({"b", "c"}), "b": frozenset({"c"}), "c": frozenset()}


def test_nodes_include_targets_without_keys() -> None:
    assert nodes({"a": frozenset({"z"})}) == frozenset({"a", "z"})


def test_scc_of_dag_are_singletons_in_reverse_topological_order() -> None:
    g = from_edges([("a", "b"), ("b", "c")])
    assert strongly_connected_components(g) == (
        frozenset({"c"}),
        frozenset({"b"}),
        frozenset({"a"}),
    )


def test_scc_groups_mutually_reachable_nodes() -> None:
    g = from_edges([("a", "b"), ("b", "a"), ("b", "c"), ("c", "d"), ("d", "c"), ("e", "e")])
    sccs = strongly_connected_components(g)
    assert set(sccs) == {frozenset({"a", "b"}), frozenset({"c", "d"}), frozenset({"e"})}


def test_scc_handles_deep_chains_without_recursion_limit() -> None:
    edges = [(f"n{i:05d}", f"n{i + 1:05d}") for i in range(5000)]
    edges.append(("n05000", "n00000"))
    (component,) = strongly_connected_components(from_edges(edges))
    assert len(component) == 5001


def test_cycles_returns_shortest_cycle_through_smallest_node() -> None:
    g = from_edges([("b", "c"), ("c", "a"), ("a", "b"), ("a", "c"), ("c", "b")])
    assert cycles(g) == (("a", "c"),)


def test_cycles_reports_self_loops_and_ignores_dags() -> None:
    g = from_edges([("x", "x"), ("p", "q")])
    assert cycles(g) == (("x",),)
    assert cycles(from_edges([("a", "b")])) == ()


def test_cycles_one_per_component_sorted() -> None:
    g = from_edges([("d", "c"), ("c", "d"), ("b", "a"), ("a", "b"), ("a", "a")])
    assert cycles(g) == (("a", "b"), ("c", "d"))


def test_fan_in_and_fan_out_ignore_self_loops() -> None:
    g = from_edges([("a", "b"), ("c", "b"), ("b", "b"), ("b", "d")])
    assert fan_in(g) == {"a": 0, "b": 2, "c": 0, "d": 1}
    assert fan_out(g) == {"a": 1, "b": 1, "c": 1, "d": 0}


def test_reachable_excludes_start_unless_on_a_cycle() -> None:
    g = from_edges([("a", "b"), ("b", "c"), ("c", "b")])
    assert reachable(g, "a") == frozenset({"b", "c"})
    assert reachable(g, "b") == frozenset({"b", "c"})
    assert reachable(g, "zzz") == frozenset()


def test_empty_graph() -> None:
    assert strongly_connected_components({}) == ()
    assert cycles({}) == ()
    assert fan_in({}) == {}

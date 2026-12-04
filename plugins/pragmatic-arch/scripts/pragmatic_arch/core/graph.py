"""Directed-graph algorithms for dependency analysis (module graphs, service call graphs).

Graphs are adjacency mappings ``node -> frozenset(successors)``; nodes that only appear
as targets are still nodes. All algorithms are iterative (no recursion limit on deep
chains) and deterministic: they visit nodes and successors in sorted order.

Book Step 7: cycles between modules are the first symptom of eroding boundaries, so
:func:`cycles` reports one concrete, verifiable cycle per tangled component.

Examples:
    >>> g = from_edges([("billing", "catalog"), ("catalog", "billing")])
    >>> cycles(g)
    (('billing', 'catalog'),)
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator, Mapping

Graph = Mapping[str, frozenset[str]]
"""Adjacency mapping from a node to the nodes it depends on."""


def from_edges(edges: Iterable[tuple[str, str]]) -> dict[str, frozenset[str]]:
    """Build a graph from ``(source, target)`` pairs; every endpoint becomes a key.

    Args:
        edges: Directed edges.

    Returns:
        Adjacency mapping including sink nodes with empty successor sets.
    """
    adjacency: dict[str, set[str]] = {}
    for source, target in edges:
        adjacency.setdefault(source, set()).add(target)
        adjacency.setdefault(target, set())
    return {node: frozenset(succ) for node, succ in sorted(adjacency.items())}


def nodes(g: Graph) -> frozenset[str]:
    """Return every node, including targets that have no entry of their own.

    Args:
        g: Graph.

    Returns:
        The node set.
    """
    return frozenset(g).union(*g.values()) if g else frozenset()


def _successors(g: Graph, node: str) -> list[str]:
    """Return a node's successors in sorted order.

    Args:
        g: Graph.
        node: Node.

    Returns:
        Sorted successors (empty for sinks).
    """
    return sorted(g.get(node, frozenset()))


def strongly_connected_components(g: Graph) -> tuple[frozenset[str], ...]:
    """Partition the nodes into strongly connected components (iterative Tarjan).

    Args:
        g: Graph.

    Returns:
        Components in reverse topological order of the condensation (sinks first).
    """
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[frozenset[str]] = []
    counter = 0
    for root in sorted(nodes(g)):
        if root in index:
            continue
        work: list[tuple[str, Iterator[str]]] = [(root, iter(_successors(g, root)))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, successors = work[-1]
            child = next(successors, None)
            if child is None:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    result.append(_pop_component(stack, on_stack, node))
            elif child not in index:
                index[child] = low[child] = counter
                counter += 1
                stack.append(child)
                on_stack.add(child)
                work.append((child, iter(_successors(g, child))))
            elif child in on_stack:
                low[node] = min(low[node], index[child])
    return tuple(result)


def _pop_component(stack: list[str], on_stack: set[str], root: str) -> frozenset[str]:
    """Pop one finished component off Tarjan's stack.

    Args:
        stack: Tarjan's node stack (mutated).
        on_stack: Membership set mirroring ``stack`` (mutated).
        root: Component root.

    Returns:
        The component's nodes.
    """
    members = []
    while True:
        member = stack.pop()
        on_stack.discard(member)
        members.append(member)
        if member == root:
            return frozenset(members)


def _shortest_cycle_through(g: Graph, start: str, component: frozenset[str]) -> tuple[str, ...]:
    """Find the shortest cycle through ``start`` that stays inside ``component`` (BFS).

    Args:
        g: Graph.
        start: Node on the cycle.
        component: Strongly connected component containing ``start`` (size >= 2).

    Returns:
        At least two distinct nodes in edge order starting at ``start``; the closing
        edge back to ``start`` is implied.
    """
    parent: dict[str, str] = {}
    queue = deque([start])
    closing: str | None = None
    while closing is None:
        # Never empty: in a strongly connected component every node reaches ``start``.
        node = queue.popleft()
        successors = _successors(g, node)
        if node != start and start in successors:
            closing = node
            continue
        for succ in successors:
            if succ != start and succ in component and succ not in parent:
                parent[succ] = node
                queue.append(succ)
    path = [closing]
    while path[-1] != start:
        path.append(parent[path[-1]])
    return tuple(reversed(path))


def cycles(g: Graph) -> tuple[tuple[str, ...], ...]:
    """Return one representative cycle per cyclic strongly connected component.

    Components of two or more nodes yield the shortest multi-node cycle through their
    smallest node (self-loops are ignored there); single nodes with a self-loop yield
    ``(node,)``. Each cycle lists distinct nodes in edge order and the edge from the
    last node back to the first is implied.

    Args:
        g: Graph.

    Returns:
        Cycles sorted lexicographically.
    """
    found = []
    for component in strongly_connected_components(g):
        start = min(component)
        if len(component) > 1:
            found.append(_shortest_cycle_through(g, start, component))
        elif start in g.get(start, frozenset()):
            found.append((start,))
    return tuple(sorted(found))


def fan_in(g: Graph) -> dict[str, int]:
    """Count distinct predecessors of every node (self-loops ignored).

    Args:
        g: Graph.

    Returns:
        Node to number of other nodes depending on it.
    """
    counts = dict.fromkeys(sorted(nodes(g)), 0)
    for source, targets in g.items():
        for target in targets - {source}:
            counts[target] += 1
    return counts


def fan_out(g: Graph) -> dict[str, int]:
    """Count distinct successors of every node (self-loops ignored).

    Args:
        g: Graph.

    Returns:
        Node to number of other nodes it depends on.
    """
    return {node: len(g.get(node, frozenset()) - {node}) for node in sorted(nodes(g))}


def reachable(g: Graph, start: str) -> frozenset[str]:
    """Return nodes reachable from ``start`` through at least one edge.

    Args:
        g: Graph.
        start: Origin node (may be absent from the graph).

    Returns:
        Reachable nodes; ``start`` is included only when it lies on a cycle.
    """
    seen: set[str] = set()
    queue = deque(_successors(g, start))
    while queue:
        node = queue.popleft()
        if node not in seen:
            seen.add(node)
            queue.extend(_successors(g, node))
    return frozenset(seen)

"""Property tests for the ``modules`` analyzer: cycles found, no crashes, sorted output."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch.analyzers.modules import ANALYZER, check_file, public_checker
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.graph import strongly_connected_components
from pragmatic_arch.core.model import AnalyzerResult, sort_findings
from pragmatic_arch.core.registry import Context
from pragmatic_arch.facts_impl import LazyFacts
from pragmatic_arch.lang.discovery import DEFAULT_PUBLIC

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)
NAMES = [f"m{i}" for i in range(6)]
EDGES = st.sets(st.tuples(st.sampled_from(NAMES), st.sampled_from(NAMES)), max_size=14)


def _analyse(files: dict[str, str]) -> AnalyzerResult:
    snap = snapshot_from_texts(files)
    cfg = Config()
    return ANALYZER(snap, cfg, Context(now=NOW, facts=LazyFacts(snap, cfg, None, now=NOW)))


def _repo(edges: set[tuple[str, str]]) -> dict[str, str]:
    files = {f"modules/{name}/api.py": "" for name in NAMES}
    for source, target in sorted(edges):
        if source != target:
            files[f"modules/{source}/api.py"] += f"from modules.{target} import api\n"
    return files


@given(edges=EDGES)
@settings(max_examples=60)
def test_every_injected_module_cycle_is_detected(edges: set[tuple[str, str]]) -> None:
    graph: dict[str, set[str]] = {name: set() for name in NAMES}
    for source, target in edges:
        if source != target:
            graph[source].add(target)
    tangles = [
        c
        for c in strongly_connected_components({k: frozenset(v) for k, v in graph.items()})
        if len(c) > 1
    ]
    result = _analyse(_repo(edges))
    reported = [frozenset(f.key.split("<->")) for f in result.findings if f.rule_id == "MOD-CYCLE"]
    for tangle in tangles:
        assert any(nodes <= tangle for nodes in reported), tangle
    for nodes in reported:
        assert any(nodes <= tangle for tangle in tangles), nodes
    assert len(result.metrics["cycles"]) == len(tangles)


FILE_NAMES = st.sampled_from(
    [
        "modules/a/api.py",
        "modules/a/x.py",
        "modules/b/index.ts",
        "modules/b/x.ts",
        "modules/c/C.cs",
        "modules/c/C.csproj",
        "shared/s.py",
        "controllers/c.py",
        "services/s.py",
        "models/m.py",
        "app.py",
    ]
)
TEXT = st.one_of(
    st.text(max_size=200),
    st.lists(
        st.sampled_from(
            [
                "import ",
                "from modules.",
                "a.internal ",
                "b ",
                "import api\n",
                "class Order",
                "requests.get('http://localhost') ",
                "._x\n",
                "\n",
                "using ",
                ";",
                '"',
            ]
        ),
        max_size=30,
    ).map("".join),
)


@given(files=st.dictionaries(FILE_NAMES, TEXT, max_size=8))
@settings(max_examples=60)
def test_analyzer_never_raises_and_output_is_sorted(files: dict[str, str]) -> None:
    result = _analyse(files)
    assert result.findings == sort_findings(result.findings)
    assert result.metrics["module_count"] >= 0


MM = ModuleMap(
    {"a": ("modules/a",), "b": ("modules/b",)},
    {"a": DEFAULT_PUBLIC, "b": DEFAULT_PUBLIC},
)


@given(name=FILE_NAMES, text=TEXT)
@settings(max_examples=100)
def test_check_file_never_raises(name: str, text: str) -> None:
    for finding in check_file(name, text, MM, Config()):
        assert finding.location is not None
        assert finding.location.path == name


PATH_PART = st.sampled_from(
    ["modules", "a", "b", "api.py", "index.ts", "src", "Contracts", "x.Contracts",
     "IntegrationEvents", "internal", "events.py", "Root.java", "__init__.py", "deep",
     "public", "z.cs"]
)  # fmt: skip
CUSTOM = ModuleMap(
    {"a": ("modules/a",), "b": ("modules/b/**",), "c": ("x/*/c",)},
    {"a": DEFAULT_PUBLIC, "b": ("index.ts", "public/**"), "c": ("**",)},
)


@given(parts=st.lists(PATH_PART, min_size=1, max_size=6))
def test_public_checker_matches_module_map(parts: list[str]) -> None:
    path = "/".join(parts)
    for mm in (MM, CUSTOM):
        assert public_checker(mm)(path) == mm.is_public(path)


class _CountingGraph(dict[str, frozenset[str]]):
    """Graph that counts successor lookups (a deterministic complexity probe)."""

    lookups = 0

    def get(self, key: str, default: object = None) -> object:  # type: ignore[override]
        self.lookups += 1
        return super().get(key, default)


def test_cycle_paths_on_a_5000_module_tangle_is_fast() -> None:
    # A ring of 5,000 modules with a mutual pair every 50 modules, plus 1,667 separate
    # three-module rings without pairs. Pairs must come from edges (not every member pair:
    # quadratic per SCC) and representatives must be indexed by SCC (not scanned per SCC).
    import time

    from pragmatic_arch.analyzers.modules import _cycle_paths

    size = 5000
    names = [f"m{i:05d}" for i in range(size)]
    graph: dict[str, set[str]] = {name: {names[(i + 1) % size]} for i, name in enumerate(names)}
    for i in range(0, size, 50):
        graph[names[i + 1]].add(names[i])
    for t in range(size // 3):
        ring = [f"t{t:04d}{k}" for k in "abc"]
        for k in range(3):
            graph[ring[k]] = {ring[(k + 1) % 3]}
    frozen = _CountingGraph({node: frozenset(targets) for node, targets in graph.items()})
    start = time.perf_counter()
    paths = _cycle_paths(frozen)
    elapsed = time.perf_counter() - start
    # Old implementation: ~0.7 s and 12.5 M lookups (every member pair of the ring).
    assert elapsed < 0.3
    edges = sum(len(targets) for targets in frozen.values())
    assert frozen.lookups < 10 * (len(frozen) + edges)
    tangle = [path for path, component in paths if len(component) == size]
    assert len(tangle) == size // 50
    assert all(len(path) == 2 for path in tangle)
    triangles = [path for path, component in paths if len(component) == 3]
    assert len(triangles) == size // 3
    assert all(path[0].endswith("a") and len(path) == 3 for path in triangles)

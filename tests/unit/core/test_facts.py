"""Unit tests for pragmatic_arch.core.facts."""

from __future__ import annotations

from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import (
    EMPTY_FACTS,
    Facts,
    ImportEdge,
    ModuleMap,
    StaticFacts,
    module_edges,
)
from pragmatic_arch.core.gitio import Commit

MAP = ModuleMap(
    modules={
        "billing": ("src/modules/billing/**",),
        "billing-core": ("src/modules/billing/core",),
        "catalog": ("./src/modules/catalog/",),
        "svc": ("services/*/api",),
        "misc": ("lib/*.py",),
    },
    public={"billing": ("api.py", "contracts/**"), "svc": ("routes/**",)},
    complexity={"billing": "complex"},
)


def test_module_of_prefers_longest_literal_prefix() -> None:
    assert MAP.module_of("src/modules/billing/api.py") == "billing"
    assert MAP.module_of("src/modules/billing/core/x.py") == "billing-core"
    assert MAP.module_of("src/modules/catalog/item.py") == "catalog"
    assert MAP.module_of("src/modules/catalog") == "catalog"
    assert MAP.module_of("src/modules/other/x.py") is None


def test_module_of_supports_glob_roots() -> None:
    assert MAP.module_of("services/orders/api/routes/x.py") == "svc"
    assert MAP.module_of("services/orders/web/x.py") is None
    assert MAP.module_of("lib/util.py") == "misc"
    assert MAP.locate("services/orders/api/routes/x.py") == ("svc", "services")


def test_is_public_uses_module_relative_anchored_globs() -> None:
    assert MAP.is_public("src/modules/billing/api.py")
    assert MAP.is_public("src/modules/billing/contracts/v1/invoice.py")
    assert not MAP.is_public("src/modules/billing/internal/api.py")
    assert not MAP.is_public("src/modules/billing/repo.py")
    assert MAP.is_public("src/modules/catalog/anything.py")
    assert MAP.is_public("README.md")
    assert MAP.is_public("services/orders/api/routes/x.py") is False


def test_from_config() -> None:
    cfg = parse_config(
        {
            "modules": [
                {
                    "name": "billing",
                    "paths": ["src/billing/**"],
                    "public": ["api.py"],
                    "complexity": "complex",
                },
                {"name": "catalog", "paths": ["src/catalog/**"]},
            ]
        }
    )
    mm = ModuleMap.from_config(cfg)
    assert dict(mm.modules) == {"billing": ("src/billing/**",), "catalog": ("src/catalog/**",)}
    assert dict(mm.public) == {"billing": ("api.py",)}
    assert dict(mm.complexity) == {"billing": "complex"}
    assert ModuleMap.from_config(parse_config({})).module_of("x.py") is None


def test_static_facts_satisfy_the_protocol() -> None:
    edge = ImportEdge("a.py", "b", 1, "import", "b.py")
    commit = Commit("s", "A", "a@x", 1, "msg", (), ())
    facts: Facts = StaticFacts(MAP, {"a.py": (edge,)}, (commit,))
    assert facts.module_map() is MAP
    assert facts.imports() == {"a.py": (edge,)}
    assert facts.commits() == (commit,)
    assert EMPTY_FACTS.module_map().modules == {}
    assert EMPTY_FACTS.imports() == {}
    assert EMPTY_FACTS.commits() == ()


def test_module_edges_lift_resolved_imports() -> None:
    imports = {
        "src/modules/billing/api.py": (
            ImportEdge(
                "src/modules/billing/api.py", "catalog", 1, "import", "src/modules/catalog/item.py"
            ),
            ImportEdge("src/modules/billing/api.py", "os", 2, "import", None),
            ImportEdge(
                "src/modules/billing/api.py", "self", 3, "from", "src/modules/billing/repo.py"
            ),
            ImportEdge("src/modules/billing/api.py", "x", 4, "from", "vendor/x.py"),
        ),
        "scripts/tool.py": (
            ImportEdge("scripts/tool.py", "b", 1, "import", "src/modules/billing/api.py"),
        ),
    }
    graph = module_edges(MAP, imports)
    assert graph["billing"] == frozenset({"catalog"})
    assert graph["catalog"] == frozenset()
    assert set(graph) == set(MAP.modules)

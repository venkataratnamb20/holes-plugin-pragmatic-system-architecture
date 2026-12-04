"""Unit tests for the ``modules`` analyzer rules (positive and negative fixtures per rule)."""

from __future__ import annotations

import doctest
import itertools
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from pragmatic_arch.analyzers import modules as mod
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Severity
from pragmatic_arch.core.registry import Context
from pragmatic_arch.facts_impl import LazyFacts
from pragmatic_arch.lang.discovery import DEFAULT_PUBLIC

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)


def run(
    files: Mapping[str, str], config: dict[str, object] | None = None, **ctx: object
) -> AnalyzerResult:
    snap = snapshot_from_texts(files)
    cfg = parse_config(config or {})
    facts = LazyFacts(snap, cfg, None, now=NOW)
    return mod.ANALYZER(snap, cfg, Context(now=NOW, facts=facts, **ctx))  # type: ignore[arg-type]


def rules(result: AnalyzerResult) -> list[tuple[str, str, int | None]]:
    return [
        (f.rule_id, f.location.path if f.location else "", f.location.line if f.location else None)
        for f in result.findings
    ]


MODMONO = {
    "shop/__init__.py": "",
    "shop/billing/__init__.py": "",
    "shop/billing/api.py": (
        "from shop.loans import api as loans_api\nfrom shop.loans.events import Done\n"
    ),
    "shop/billing/handlers.py": "from shop.loans.events import Done\n",
    "shop/billing/rates.py": (
        "from shop.catalog.infra.repo import Repo\nfrom shop.catalog import api\n"
    ),
    "shop/loans/__init__.py": "",
    "shop/loans/api.py": (
        "from shop.billing import api as billing_api\nfrom shop.catalog import api\n"
    ),
    "shop/loans/events.py": "class Done: ...\n",
    "shop/catalog/__init__.py": "",
    "shop/catalog/api.py": "from shop.catalog.infra.repo import Repo\n",
    "shop/catalog/infra/__init__.py": "",
    "shop/catalog/infra/repo.py": "class Repo: ...\n",
    "shop/shared/events.py": "class EventBus: ...\nclass DeadLetter: ...\n",
    "shop/app.py": "from shop.catalog.infra.repo import Repo\n",
    "tests/test_x.py": "from shop.catalog.infra.repo import Repo\n",
}


def test_modular_monolith_boundary_and_cycle() -> None:
    result = run(MODMONO)
    assert rules(result) == [
        ("MOD-INTERNAL-IMPORT", "shop/billing/rates.py", 1),
        ("MOD-CYCLE", "shop/loans/api.py", 1),
    ]
    cycle = result.findings[1]
    assert cycle.severity is Severity.MEDIUM
    assert cycle.added
    assert "loans -> billing has the fewest imports (1)" in cycle.message
    assert result.metrics["cycles"] == [["billing", "loans"]]
    assert result.metrics["module_count"] == 3
    assert result.metrics["module_graph"] == {
        "billing": ["catalog", "loans"],
        "catalog": [],
        "loans": ["billing", "catalog"],
    }


def test_event_subscriptions_never_close_a_cycle() -> None:
    files = {
        "mods/a/api.py": "from mods.b.events import E\n",
        "mods/a/events.py": "",
        "mods/b/api.py": "from mods.a.events import F\n",
        "mods/b/events.py": "",
    }
    result = run(files)
    assert rules(result) == []
    assert result.metrics["module_graph"] == {"a": ["b"], "b": ["a"]}
    assert result.metrics["cycles"] == []


def test_cycle_anchor_skips_event_statements() -> None:
    files = {
        "mods/a/api.py": "from mods.b.events import E\nfrom mods.b import api\n",
        "mods/b/events.py": "",
        "mods/b/api.py": "from mods.a import api\nfrom mods.a import api as x2\n",
    }
    finding = run(files).findings[0]
    assert (finding.rule_id, finding.location.line if finding.location else None) == (
        "MOD-CYCLE",
        2,
    )


def test_three_module_tangle_without_mutual_pair_is_high() -> None:
    files = {
        "mods/a/api.py": "from mods.b import api\n",
        "mods/b/api.py": "from mods.c import api\n",
        "mods/c/api.py": "from mods.a import api\n",
        "mods/d/api.py": "from mods.a import api\nfrom mods.e import api\n",
        "mods/e/api.py": "from mods.d import api\nfrom mods.a import api\n",
    }
    result = run(files)
    cycles = [f for f in result.findings if f.rule_id == "MOD-CYCLE"]
    assert [(f.key, f.severity) for f in cycles] == [
        ("a<->b<->c", Severity.HIGH),
        ("d<->e", Severity.MEDIUM),
    ]
    assert result.metrics["cycles"] == [["a", "b", "c"], ["d", "e"]]


def test_mutual_pairs_inside_a_bigger_tangle() -> None:
    files = {
        "mods/a/api.py": "from mods.b import api\nfrom mods.c import api\n",
        "mods/b/api.py": "from mods.a import api\n",
        "mods/c/api.py": "from mods.a import api\n",
    }
    cycles = [f for f in run(files).findings if f.rule_id == "MOD-CYCLE"]
    assert [f.key for f in cycles] == ["a<->b", "a<->c"]
    assert all("in a cycle among 3 modules" in f.message for f in cycles)


def test_cycle_message_names_the_size_of_its_strongly_connected_component() -> None:
    files = {
        "mods/a/api.py": "from mods.b import api\n",
        "mods/b/api.py": "from mods.a import api\n",
    }
    (cycle,) = [f for f in run(files).findings if f.rule_id == "MOD-CYCLE"]
    assert cycle.message == (
        "Modules a, b depend on each other (a -> b -> a) in a cycle among 2 modules; "
        "a -> b has the fewest imports (1) and is the cheapest edge to invert."
    )


def test_flat_python_units_fallback() -> None:
    files = {
        "app.py": "import billing\nimport reports\n",
        "billing.py": "from app import get_db\n",
        "reports.py": "import app\nimport billing\nbilling._apply(1)\n",
        "src/lib/x.py": "",
        "src/tool.py": "from lib import x\n",
        "tests/test_app.py": "import billing\nbilling._apply(1)\n",
    }
    result = run(files)
    assert rules(result) == [
        ("MOD-CYCLE", "app.py", 1),
        ("MOD-CYCLE", "app.py", 2),
        ("MOD-INTERNAL-IMPORT", "reports.py", 3),
    ]
    assert result.findings[0].message.startswith("Units app, billing")
    assert result.metrics["module_count"] == 0


def test_declared_modules_undeclared_dependency_and_public_override() -> None:
    files = {
        "src/a/x.py": (
            "from src.b.internal import y\nfrom src.c.deep import z\nfrom src.d import q\n"
        ),
        "src/b/internal.py": "",
        "src/c/deep.py": "",
        "src/d/q.py": "",
        "src/e/x.py": "from src.b.internal import y\n",
    }
    config = {
        "modules": [
            {"name": "a", "paths": ["src/a/**"], "allowed_deps": ["b"]},
            {"name": "b", "paths": ["src/b"]},
            {"name": "c", "paths": ["src/c"], "public": ["**"]},
            {"name": "d", "paths": ["src/d"], "public": ["q.py"]},
            {"name": "e", "paths": ["src/e"], "allowed_deps": []},
        ],
        "thresholds": {"god_module_min_modules": 99},
    }
    result = run(files, config)
    assert rules(result) == [
        ("MOD-INTERNAL-IMPORT", "src/a/x.py", 1),
        ("MOD-UNDECLARED-DEP", "src/a/x.py", 2),
        ("MOD-UNDECLARED-DEP", "src/a/x.py", 3),
        ("MOD-INTERNAL-IMPORT", "src/e/x.py", 1),
        ("MOD-UNDECLARED-DEP", "src/e/x.py", 1),
    ]
    undeclared = [f for f in result.findings if f.rule_id == "MOD-UNDECLARED-DEP"]
    assert "allowed_deps (b)" in undeclared[0].message
    assert "allowed_deps (none)" in undeclared[2].message


def test_self_http_rules() -> None:
    files = {
        "modules/a/api.py": (
            "import requests\n"
            "r = requests.get(f'{settings.SELF_URL}/b/x')\n"
            "# requests.get('http://localhost:8000/x')\n"
            "requests.post('http://localhost:8000/b')\n"
            "requests.get(EXTERNAL_URL)\n"
        ),
        "modules/b/api.ts": "const r = await fetch(`${process.env.APP_URL}/a`);\n",
        "modules/b/notes.md": "fetch('http://localhost')",
        "modules/c/Client.cs": 'client.BaseAddress = new Uri("http://127.0.0.1:5000");\n',
        "modules/c/test_x.py": "requests.get('http://localhost:1')\n",
        "modules/d/quiet.py": "x = 1\n",
        "modules/d/main.go": 'http.Get("http://localhost:8080/x")\n',
    }
    found = [(p, line) for rule, p, line in rules(run(files)) if rule == "MOD-SELF-HTTP"]
    assert found == [
        ("modules/a/api.py", 2),
        ("modules/a/api.py", 4),
        ("modules/b/api.ts", 1),
        ("modules/c/Client.cs", 1),
    ]


def test_localhost_is_not_self_when_modules_ship_their_own_images() -> None:
    files = {
        "services/a/Dockerfile": "FROM x\n",
        "services/b/Dockerfile.dev": "FROM x\n",
        "services/a/client.ts": "await fetch('http://localhost:3001/x');\nfetch(SELF_URL);\n",
        "services/b/x.ts": "",
        "Dockerfile": "FROM x\n",
    }
    found = [(p, line) for rule, p, line in rules(run(files)) if rule == "MOD-SELF-HTTP"]
    assert found == [("services/a/client.ts", 2)]


def test_is_event_contract() -> None:
    mm = ModuleMap({"a": ("mods/a",), "b": ("x/**",)})
    assert mod.is_event_contract(mm, "mods/a/events.py")
    assert mod.is_event_contract(mm, "x/Billing.IntegrationEvents/E.cs")
    assert not mod.is_event_contract(mm, "mods/a/domain/events.py")
    assert not mod.is_event_contract(mm, "elsewhere/events.py")


def test_self_http_lines_helper() -> None:
    assert mod.self_http_lines("x = 1", allow_localhost=True) == ()
    assert mod.self_http_lines("fetch('http://localhost')", allow_localhost=True) == (1,)
    assert mod.self_http_lines("fetch('http://localhost')", allow_localhost=False) == ()


def test_god_module() -> None:
    big = "x = 1\n" * 80
    files = {
        "modules/a/x.py": big,
        "modules/b/x.py": "x = 1\n\n",
        "modules/c/x.py": "x = 1\n",
        "modules/d/x.py": "x = 1\n",
        "modules/a/test_x.py": big,
    }
    result = run(files)
    god = [f for f in result.findings if f.rule_id == "MOD-GOD-MODULE"]
    assert [(f.location.path if f.location else "", f.key) for f in god] == [("modules/a", "a")]
    assert "threshold 50%" in god[0].message
    assert result.metrics["module_loc"] == {"a": 80, "b": 1, "c": 1, "d": 1}
    assert result.metrics["modules"]["a"] == {"files": 1, "loc": 80}


def test_partial_line_count_never_reports_a_god_module() -> None:
    # The deadline fires after module a is counted: b, c and d would count 0 lines and
    # make a look like it holds all of the code.
    files = {f"modules/{name}/x.py": "x = 1\n" * 10 for name in "abcd"}
    ticks = itertools.count()
    result = run(files, deadline=0.5, clock=lambda: float(next(ticks)))
    assert result.metrics["partial"] is True
    assert result.metrics["module_loc"]["a"] == 10
    assert not [f for f in result.findings if f.rule_id == "MOD-GOD-MODULE"]
    assert result.errors[0].startswith("budget:")


def test_god_module_needs_three_modules_and_twice_the_even_split() -> None:
    two = {"modules/a/x.py": "x = 1\n" * 90, "modules/b/x.py": "x = 1\n"}
    assert not [f for f in run(two).findings if f.rule_id == "MOD-GOD-MODULE"]
    even = {
        "modules/a/x.py": "x\n" * 45,
        "modules/b/x.py": "x\n" * 30,
        "modules/c/x.py": "x\n" * 25,
    }
    assert not [f for f in run(even).findings if f.rule_id == "MOD-GOD-MODULE"]
    empty = {"modules/a/x.py": "", "modules/b/x.py": "", "modules/c/x.py": ""}
    assert not [f for f in run(empty).findings if f.rule_id == "MOD-GOD-MODULE"]
    custom = {"thresholds": {"god_module_share": 0.9, "god_module_min_modules": 2}}
    assert not [f for f in run(two, custom).findings if f.rule_id == "MOD-GOD-MODULE"]


def test_technical_layer_root() -> None:
    files = {
        "controllers/a.py": "",
        "services/a.py": "",
        "repositories/a.py": "",
    }
    result = run(files)
    assert rules(result) == [("MOD-TECHNICAL-LAYER-ROOT", ".", None)]
    assert result.findings[0].evidence == "controllers/, repositories/, services/"
    nested = {f"app/{k}": v for k, v in files.items()}
    assert rules(run(nested)) == [("MOD-TECHNICAL-LAYER-ROOT", "app", None)]
    assert (
        rules(run({"app/orders/a.py": "", "app/billing/a.py": "", "app/services/a.py": ""})) == []
    )


def test_domain_types_in_building_blocks() -> None:
    files = {
        "services/orders/x.ts": "",
        "services/payments/x.ts": "",
        "services/user-access/x.ts": "",
        "services/ui/x.ts": "",
        "common/models/src/order.ts": "// class OrderNote\nexport interface Order {\n}\n",
        "common/models/src/payment.ts": "export type PaymentStatus = 'X';\n",
        "common/models/src/access.ts": "export class UserAccessToken {}\nclass Access {}\n",
        "common/models/src/clock.ts": "export class Clock {}\n",
        "common/models/src/readme.md": "class Order",
        "common/models/src/order.test.ts": "class Order {}\n",
        "shared/plain.py": "class EventBus: ...\n",
    }
    result = run(files)
    found = [
        (p, line) for rule, p, line in rules(result) if rule == "MOD-DOMAIN-IN-BUILDING-BLOCKS"
    ]
    assert found == [
        ("common/models/src/access.ts", 1),
        ("common/models/src/order.ts", 2),
        ("common/models/src/payment.ts", 1),
    ]
    order = next(f for f in result.findings if f.key == "Order")
    assert "concept of module orders" in order.message


def test_building_blocks_without_modules_are_quiet() -> None:
    assert rules(run({"common/x.ts": "export class Order {}\n"})) == []


SHARED_PACKAGE = {
    "services/orders/src/routes.ts": 'import { Order } from "../../../common/models/src/order";\n',
    "services/payments/src/gateway.ts": (
        'import { PaymentStatus } from "../../../common/models/src/payment";\n'
    ),
    "services/shipping/src/x.ts": "export const x = 1;\n",
    "common/models/package.json": '{\n  "name": "@shop/models",\n  "version": "3.14.0"\n}\n',
    "common/models/src/order.ts": "export interface Order {\n}\n",
    "common/models/src/payment.ts": "export type PaymentStatus = 'X';\n",
}


def deployment(*names: str) -> dict[str, AnalyzerResult]:
    deployables = [{"name": n, "kind": "k8s-deployment", "path": f"k8s/{n}.yaml"} for n in names]
    metrics = {"deployable_count": len(names), "deployables": deployables}
    return {"deployment": AnalyzerResult("deployment", (), metrics)}


def building_block_paths(result: AnalyzerResult) -> list[str]:
    return [p for rule, p, _ in rules(result) if rule == "MOD-DOMAIN-IN-BUILDING-BLOCKS"]


def test_versioned_package_shared_by_two_deployables_is_left_to_deployment() -> None:
    # Book Step 7 stage 3: a versioned building-blocks package referenced by separate
    # deployment units; the deployment analyzer reports its domain types as coupling.
    shared = run(SHARED_PACKAGE, results=deployment("orders-service", "Payments.API", "shipping"))
    assert building_block_paths(shared) == []


def test_in_process_building_blocks_keep_the_domain_rule() -> None:
    expected = ["common/models/src/order.ts", "common/models/src/payment.ts"]
    assert building_block_paths(run(SHARED_PACKAGE)) == expected
    one_unit = run(SHARED_PACKAGE, results=deployment("shop"))
    assert building_block_paths(one_unit) == expected
    unversioned = {**SHARED_PACKAGE, "common/models/package.json": '{"name": "@shop/models"}\n'}
    two_units = deployment("orders", "payments")
    assert building_block_paths(run(unversioned, results=two_units)) == expected
    one_user = {**SHARED_PACKAGE, "services/payments/src/gateway.ts": "export const y = 2;\n"}
    assert building_block_paths(run(one_user, results=two_units)) == expected
    odd = {"deployment": AnalyzerResult("deployment", (), {"deployables": ["orders", {"x": 1}]})}
    assert building_block_paths(run(SHARED_PACKAGE, results=odd)) == expected


def test_modules_analyzer_reads_deployment_results() -> None:
    assert mod.ANALYZER.requires == ("deployment",)


@pytest.mark.parametrize(
    ("path", "text", "versioned"),
    [
        ("lib/package.json", '{"version": "1.2.0"}', True),
        ("lib/package.json", '{"name": "lib"}', False),
        ("lib/pyproject.toml", '[project]\nname = "lib"\nversion = "0.3.0"\n', True),
        ("lib/pyproject.toml", '[project]\nname = "lib"\ndynamic = ["version"]\n', False),
        ("lib/setup.cfg", "[metadata]\nversion = 1.0\n", True),
        ("lib/setup.py", 'setup(name="lib", version="1.0")\n', True),
        ("lib/Cargo.toml", '[package]\nversion = "0.1.0"\n', True),
        ("lib/pom.xml", "<project><version>2.0</version></project>", True),
        ("lib/go.mod", "module example.com/lib\n", True),
        ("lib/Shared.Kernel.csproj", "<Project><Version>1.0.0</Version></Project>", True),
        ("lib/Kernel.csproj", "<Project><PackageVersion>1.0</PackageVersion></Project>", True),
        ("lib/Shared.Kernel.csproj", '<Project Sdk="Microsoft.NET.Sdk"></Project>', False),
        ("lib/README.md", "version = 1", False),
    ],
)
def test_versioned_manifest(path: str, text: str, versioned: bool) -> None:
    assert mod.versioned_manifest(path, text) is versioned


def test_unit_keys_ignore_generic_suffixes_and_plurals() -> None:
    assert mod.unit_key("Payments.API") == mod.unit_key("payment-service") == "payment"
    assert mod.unit_key("services/orders") == "order"
    assert mod.unit_key("api") == ""


def test_noun_helpers() -> None:
    assert mod.noun_phrases(["Payments", "a/Categories", "ui", "Boxes", "Glass"]) == {
        ("payment",): "Payments",
        ("category",): "a/Categories",
        ("box",): "Boxes",
        ("glass",): "Glass",
    }
    assert mod.domain_declaration("class Order: ...\n", {}) is None
    assert mod.domain_declaration("class Clock: ...\n", {("order",): "orders"}) is None


def test_deadline_makes_results_partial() -> None:
    files = {"modules/a/x.py": "x\n", "modules/b/x.py": "x\n", "shared/x.py": "class A: ...\n"}
    result = run(files, deadline=0.0, clock=lambda: 1.0)
    assert result.metrics["partial"] is True
    assert result.errors
    assert result.errors[0].startswith("budget:")
    ticks = itertools.count()
    later = run(
        {
            "modules/alpha/x.py": "x\n",
            "modules/beta/x.py": "x\n",
            "shared/x.py": "class Alpha: ...\n",
        },
        deadline=1.5,
        clock=lambda: float(next(ticks)),
    )
    assert later.metrics["partial"] is True
    assert not [f for f in later.findings if f.rule_id == "MOD-DOMAIN-IN-BUILDING-BLOCKS"]


def test_empty_facts_still_report_structure() -> None:
    snap = snapshot_from_texts({"controllers/a.py": "", "services/a.py": "", "models/a.py": ""})
    result = mod.ANALYZER(snap, Config(), Context(now=NOW))
    assert rules(result) == [("MOD-TECHNICAL-LAYER-ROOT", ".", None)]


def test_python_units() -> None:
    snap = snapshot_from_texts(
        {"app.py": "", "src/pkg/a.py": "", "src/top.py": "", "src": "", "tests/test_a.py": ""}
    )
    assert mod.python_units(snap) == {"app.py": "app", "src/pkg/a.py": "pkg", "src/top.py": "top"}


MM = ModuleMap(
    {"billing": ("toolshed/billing",), "catalog": ("toolshed/catalog",), "web": ("web",)},
    {"billing": DEFAULT_PUBLIC, "catalog": DEFAULT_PUBLIC, "web": DEFAULT_PUBLIC},
)


def test_check_file_flags_internal_imports_only() -> None:
    text = (
        "from toolshed.catalog.infrastructure.repository import Repo\n"
        "from toolshed.catalog import api\n"
        "from toolshed.catalog import Repo\n"
        "from toolshed.billing.domain import x\n"
        "import requests\n"
        "from toolshed.catalog import _secret\n"
        "requests.get('http://localhost:8000/catalog')\n"
    )
    found = mod.check_file("toolshed/billing/x.py", text, MM, Config())
    assert [(f.rule_id, f.location.line if f.location else None) for f in found] == [
        ("MOD-INTERNAL-IMPORT", 1),
        ("MOD-INTERNAL-IMPORT", 6),
        ("MOD-SELF-HTTP", 7),
    ]
    assert found[0].evidence.startswith("from toolshed.catalog.infrastructure")


def test_check_file_skips_tests_unowned_ambiguous_and_non_http_files() -> None:
    text = "from toolshed.catalog.infrastructure.repository import Repo\n"
    assert mod.check_file("toolshed/billing/test_x.py", text, MM, Config()) == ()
    assert mod.check_file("other/x.py", text, MM, Config()) == ()
    ambiguous = ModuleMap({"a": ("x/a",), "b": ("x/a/b",)})
    assert mod.check_file("x/c/y.py", "from x.a import b\n", ambiguous, Config()) == ()
    ts = 'import { r } from "../toolshed/catalog/internal/r";\n'
    assert [f.rule_id for f in mod.check_file("web/a.ts", ts, MM, Config())] == [
        "MOD-INTERNAL-IMPORT"
    ]
    project = '<Project><ProjectReference Include="..\\catalog\\Internal\\I.csproj"/></Project>'
    found = mod.check_file("toolshed/billing/B.csproj", project, MM, Config())
    assert [f.rule_id for f in found] == ["MOD-INTERNAL-IMPORT"]
    assert mod.check_file("toolshed/billing/x.py", "import os\n", MM, Config()) == ()


def test_check_file_undeclared_dependency() -> None:
    cfg = parse_config(
        {
            "modules": [
                {"name": "billing", "paths": ["toolshed/billing"], "allowed_deps": []},
                {"name": "catalog", "paths": ["toolshed/catalog"]},
            ]
        }
    )
    mm = replace(MM, modules={k: v for k, v in MM.modules.items() if k != "web"})
    text = "from toolshed.catalog import api\nfrom toolshed.catalog import api as again\n"
    found = mod.check_file("toolshed/billing/x.py", text, mm, cfg)
    assert [(f.rule_id, f.location.line if f.location else None) for f in found] == [
        ("MOD-UNDECLARED-DEP", 1)
    ]


@pytest.mark.parametrize("rule", mod.RULES)
def test_every_rule_is_registered_with_the_analyzer(rule: object) -> None:
    assert rule in mod.ANALYZER.rules


def test_static_facts_are_honoured() -> None:
    snap = snapshot_from_texts({"a/x.py": "", "b/y.py": ""})
    facts = StaticFacts(ModuleMap({"a": ("a",), "b": ("b",)}))
    result = mod.ANALYZER(snap, Config(), Context(now=NOW, facts=facts))
    assert result.metrics["module_count"] == 2
    assert result.findings == ()


def test_docstring_examples() -> None:
    assert doctest.testmod(mod).failed == 0

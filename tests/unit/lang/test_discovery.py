"""Unit tests for module discovery (Chain of Responsibility)."""

from __future__ import annotations

import json

import pytest

from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.lang import discovery as d


def _roots(files: dict[str, str] | list[str]) -> dict[str, tuple[str, ...]]:
    texts = files if isinstance(files, dict) else dict.fromkeys(files, "")
    snap = snapshot_from_texts(texts)
    return dict(d.discover_modules(snap, parse_config({})).modules)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/a.py", True),
        ("src/__tests__/a.ts", True),
        ("src/Fitnet.Contracts.IntegrationTests/A.cs", True),
        ("src/Fitnet.Test/A.cs", True),
        ("pkg/test_a.py", True),
        ("pkg/a_test.go", True),
        ("conftest.py", True),
        ("web/a.spec.tsx", True),
        ("web/a.test.mjs", True),
        ("src/FooTest.java", True),
        ("src/FooTests.cs", True),
        ("src/FooIT.kt", True),
        ("src/latest/a.py", False),
        ("src/contest.py", False),
        ("src/app.py", False),
    ],
)
def test_is_test_path(path: str, expected: bool) -> None:
    assert d.is_test_path(path) is expected


def test_name_vocabulary() -> None:
    assert d.normalise_name("Fitnet.Common") == "common"
    assert d.is_building_block("building-blocks")
    assert d.is_building_block("SharedKernel")
    assert not d.is_building_block("billing")
    assert d.is_test_dir("a/UnitTests")
    assert not d.is_test_dir("a/b")


def test_containers_take_children_with_code() -> None:
    files = [
        "src/modules/billing/api.py",
        "src/modules/orders/x.ts",
        "src/modules/shared/x.py",
        "src/modules/tests/x.py",
        "src/modules/_internal/x.py",
        "src/modules/.hidden/x.py",
        "src/modules/docs/readme.md",
        "src/modules/billing_tests/test_x.py",
        "a/b/c/modules/deep/x.py",
        "common/modules/x/y.py",
        "packages/ui/index.ts",
    ]
    assert _roots(files) == {
        "billing": ("src/modules/billing",),
        "orders": ("src/modules/orders",),
        "ui": ("packages/ui",),
    }


def test_dotnet_modules_segment_and_folder_convention() -> None:
    files = [
        "src/Acme.Modules.Billing.Api/Acme.Modules.Billing.Api.csproj",
        "src/Acme.Modules.Billing.Api/A.cs",
        "x/Payments/Acme.Modules.Payments.Core/Acme.Modules.Payments.Core.csproj",
        "x/Payments/Acme.Modules.Payments.Core/A.cs",
        "x/Acme.Modules.csproj",
        "tests/Acme.Modules.Tests.Core/Acme.Modules.Tests.Core.csproj",
        "tests/Acme.Modules.Tests.Core/T.cs",
        "Src/Passes/Fitnet.Passes.Api/Fitnet.Passes.Api.csproj",
        "Src/Passes/Fitnet.Passes.Api/P.cs",
        "Src/Contracts/Fitnet.Contracts.Core/Fitnet.Contracts.Core.csproj",
        "Src/Contracts/Fitnet.Contracts.Core/C.cs",
        "Src/Fitnet/Fitnet.csproj",
        "Src/Fitnet/Program.cs",
        "Src/Api/Fitnet.Api.Host/Fitnet.Api.Host.csproj",
        "Src/Api/Fitnet.Api.Host/H.cs",
        "Solo/Lonely/Acme.Lonely.Api/Acme.Lonely.Api.csproj",
        "Solo/Lonely/Acme.Lonely.Api/L.cs",
        "Flat/Orders/Acme.Orders.Core.csproj",
        "Flat/Orders/O.cs",
        "Flat/Stock/Acme.Stock.Core.csproj",
        "Flat/Stock/S.cs",
    ]
    assert _roots(files) == {
        "Acme.Modules.Billing.Api": ("src/Acme.Modules.Billing.Api",),
        "Contracts": ("Src/Contracts",),
        "Orders": ("Flat/Orders",),
        "Passes": ("Src/Passes",),
        "Payments": ("x/Payments",),
        "Stock": ("Flat/Stock",),
    }


def test_marker_files() -> None:
    files = [
        "Src/Fitnet/Passes/PassesModule.cs",
        "Src/Fitnet/Offers/OffersModule.cs",
        "Src/Fitnet/Offers/Data/Database/DatabaseModule.cs",
        "Src/Fitnet/Common/Clock/ClockModule.cs",
        "Src/Fitnet/Common/Events/EventsModule.cs",
        "Src/X.Infrastructure/EventBus/EventBusModule.cs",
        "Src/X.Infrastructure/Mediation/MediationModule.cs",
        "web/src/orders/orders.module.ts",
        "web/src/config/config.module.ts",
        "module.py",
    ]
    assert _roots(files) == {
        "Offers": ("Src/Fitnet/Offers",),
        "Passes": ("Src/Fitnet/Passes",),
    }


def test_python_facades_and_django_apps() -> None:
    files = [
        "toolshed/__init__.py",
        "toolshed/billing/api.py",
        "toolshed/loans/facade.py",
        "toolshed/catalog/api/__init__.py",
        "toolshed/shared/api.py",
        "toolshed/notes/x.py",
        "api.py",
        "site/shop/apps.py",
        "site/shop/models.py",
        "site/blog/apps.py",
        "site/blog/models.py",
        "site/core/apps.py",
        "site/core/models.py",
        "site/lonely/apps.py",
    ]
    assert _roots(files) == {
        "billing": ("toolshed/billing",),
        "blog": ("site/blog",),
        "catalog": ("toolshed/catalog",),
        "loans": ("toolshed/loans",),
        "shop": ("site/shop",),
    }


def test_java_root_packages() -> None:
    files = [
        "src/main/java/com/acme/shop/Application.java",
        "src/main/java/com/acme/shop/orders/Order.java",
        "src/main/java/com/acme/shop/billing/internal/Invoice.java",
        "src/main/java/com/acme/shop/config/Config.java",
        "svc/src/main/kotlin/io/x/Main.kt",
        "svc/src/main/kotlin/io/x/stock/S.kt",
        "svc/src/main/kotlin/io/x/pricing/P.kt",
        "layered/src/main/java/a/b/controller/C.java",
        "layered/src/main/java/a/b/service/S.java",
    ]
    assert _roots(files) == {
        "billing": ("src/main/java/com/acme/shop/billing",),
        "orders": ("src/main/java/com/acme/shop/orders",),
        "pricing": ("svc/src/main/kotlin/io/x/pricing",),
        "stock": ("svc/src/main/kotlin/io/x/stock",),
    }


def test_merge_keeps_outermost_and_names_clashes_by_prefix() -> None:
    files = [
        "a/modules/billing/x.py",
        "b/services/billing/x.py",
        "b/services/billing/sub/api.py",
        "b/services/billing/other/api.py",
    ]
    assert _roots(files) == {
        "a/billing": ("a/modules/billing",),
        "b/billing": ("b/services/billing",),
    }
    names = d.unique_names(["x/Passes", "x/y/Passes"])
    assert names == {"x/Passes": "x/Passes", "x/y/Passes": "x/y/Passes"}


def test_declared_modules_get_default_public_and_complexity_sources() -> None:
    cfg = parse_config(
        {
            "docs_dir": "docs/arch",
            "modules": [
                {"name": "billing", "paths": ["src/billing/**"], "complexity": "crud"},
                {"name": "Loans", "paths": ["src/loans"], "public": ["**"]},
                {"name": "other", "paths": ["src/other"]},
            ],
        }
    )
    declared = d.declared_modules(cfg)
    assert declared.public["billing"] == d.DEFAULT_PUBLIC
    assert declared.public["Loans"] == ("**",)
    assert dict(declared.complexity) == {"billing": "crud"}
    domain = {"contexts": [{"name": "loans", "complexity": "complex"}, "junk", {"name": "x"}]}
    snap = snapshot_from_texts(
        {
            "docs/arch/context-map.json": json.dumps(domain),
            "docs/arch/bad/context-map.json": "[1]",
            "docs/arch/broken/context-map.json": "{",
            "docs/arch/domain.md": "```pragmatic-arch domain\n"
            + json.dumps({"contexts": [{"name": "Other", "complexity": "complicated"}]})
            + "\n```\n",
            "docs/arch/notes.txt": "",
            "src/billing/api.py": "",
        }
    )
    found = d.discover_modules(snap, cfg)
    assert dict(found.complexity) == {
        "billing": "crud",
        "Loans": "complex",
        "other": "complicated",
    }
    assert found.public == declared.public


def test_inferred_modules_take_complexity_from_domain_blocks() -> None:
    domain = {"contexts": [{"name": "Billing", "complexity": "complex"}], "contexts2": []}
    snap = snapshot_from_texts(
        {
            "modules/billing/x.py": "",
            "modules/orders/x.py": "",
            "docs/architecture/context-map.json": json.dumps(domain),
            "docs/architecture/x.md": "```pragmatic-arch domain\n{\n```\n",
        }
    )
    found = d.discover_modules(snap, parse_config({}))
    assert dict(found.complexity) == {"billing": "complex"}
    assert found.public["orders"] == d.DEFAULT_PUBLIC


def test_default_public_surface_heuristics() -> None:
    mm = ModuleMap({"m": ("m",)}, {"m": d.DEFAULT_PUBLIC})
    public = [
        "m/__init__.py",
        "m/api.py",
        "m/events.py",
        "m/contracts/x.py",
        "m/index.ts",
        "m/src/index.ts",
        "m/Root.java",
        "m/Module.cs",
        "m/Application/Contracts/IModule.cs",
        "m/Fitnet.Passes.IntegrationEvents/E.cs",
        "m/IntegrationEvents/X.csproj",
    ]
    private = [
        "m/domain/events.py",
        "m/infrastructure/repository.py",
        "m/handlers.py",
        "m/internal/Repo.java",
        "m/Application/Users/Create.cs",
        "m/src/internal/x.ts",
    ]
    assert all(mm.is_public(p) for p in public)
    assert not any(mm.is_public(p) for p in private)


def test_module_roots_and_building_blocks() -> None:
    mm = ModuleMap({"a": ("src/modules/a/**",), "b": ("svc/*/b",), "c": ("c",)})
    assert d.module_roots(mm) == ("c", "src/modules/a", "svc")
    snap = snapshot_from_texts(
        {
            "src/BuildingBlocks/Domain/Entity.cs": "",
            "src/BuildingBlocks/Shared/X.cs": "",
            "common/models/src/order.ts": "",
            "c/shared/x.py": "",
            "tests/shared/x.py": "",
            "docs/common/readme.md": "",
            "lib/Fitnet.Common/Clock.cs": "",
        }
    )
    view = d.directory_view(snap)
    assert d.building_block_dirs(view, mm) == ("common", "lib/Fitnet.Common", "src/BuildingBlocks")


def test_layered_dirs() -> None:
    files = {
        "app/controllers/a.py": "",
        "app/services/a.py": "",
        "app/repositories/a.py": "",
        "app/models/a.py": "",
        "app/controllers/inner/services/x.py": "",
        "app/controllers/inner/repositories/x.py": "",
        "app/controllers/inner/views/x.py": "",
        "biz/controllers/a.py": "",
        "biz/services/a.py": "",
        "biz/repositories/a.py": "",
        "biz/orders/a.py": "",
        "biz/billing/a.py": "",
        "biz/catalog/a.py": "",
        "biz/loans/a.py": "",
        "onegroup/models/a.py": "",
        "onegroup/entities/a.py": "",
        "onegroup/dtos/a.py": "",
        "tests/controllers/a.py": "",
        "tests/services/a.py": "",
        "tests/repositories/a.py": "",
        "mod/m/controllers/a.py": "",
        "mod/m/services/a.py": "",
        "mod/m/repositories/a.py": "",
        "host/controllers/a.py": "",
        "host/services/a.py": "",
        "host/repositories/a.py": "",
        "host/sub/m2/x.py": "",
    }
    mm = ModuleMap({"m": ("mod/m",), "m2": ("host/sub/m2",)})
    view = d.directory_view(snapshot_from_texts(files))
    assert d.layered_dirs(view, mm) == (
        ("app", ("controllers", "models", "repositories", "services")),
    )

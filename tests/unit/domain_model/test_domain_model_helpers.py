"""Edge cases of the ``domain_model`` extraction helpers (Python AST and regex-lite)."""

from __future__ import annotations

import dataclasses
import textwrap

import pytest

from pragmatic_arch.analyzers import domain_model as dm
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.registry import Context


def _src(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def test_python_mutation_shapes_are_resolved() -> None:
    code = _src(
        """
        class SyncService:
            def run(self, orders, a, b):
                holder.order = Order()
                a.status, b.total = 1, 2
                first, *rest.items = [1, 2, 3]
                orders[0].status = "x"
        """
    )
    facts = dm.python_facts("app/services.py", code)
    candidates = sorted(sorted(m.candidates) for m in facts.mutations)
    assert candidates == [["A"], ["B"], ["Holder"], ["Rest"]]


def test_python_frozen_decorators_and_string_annotations() -> None:
    code = _src(
        """
        @attrs.frozen
        class Money:
            amount: int


        class Person:
            ssn: "Optional[str]"
            age: "int"

            def __init__(self) -> None:
                count = 0
                other.value = 1
                self.nick = "n"
        """
    )
    facts = dm.python_facts("crm/domain/person.py", code)
    by_name = {c.name: c for c in facts.classes}
    assert by_name["Money"].mutable is False
    person = by_name["Person"]
    assert [(f.name, f.plain_string) for f in person.fields] == [
        ("ssn", True),
        ("age", False),
        ("nick", False),
    ]


def test_declared_and_callable_name_edge_cases() -> None:
    assert dm._declared("+", "java") is None
    assert dm._declared("static ", "java") is None
    assert dm._callable_name("(x)") is None
    assert dm._callable_name("public T Get<T>(Class<T> c)") == ("Get", 9)
    assert dm._callable("(x)", 0, (0, 3), None, "A") is None


def test_java_static_blocks_and_semicolons_inside_parentheses() -> None:
    code = _src(
        """
        public class Order {
            static { init(); }
            public int X = Foo(a; b);
            public String status;
        }
        """
    )
    [cls] = dm.clike_facts("src/domain/Order.java", code, "java").classes
    assert [f.name for f in cls.fields] == ["X", "status"]
    assert cls.data_holder is True


def test_service_self_writes_are_not_mutations() -> None:
    code = "class OrderService { pay() { this.status = 1; super.x = 2; order.status = 3; } }"
    facts = dm.clike_facts("src/services.ts", code, "typescript")
    assert [sorted(m.candidates) for m in facts.mutations] == [["Order"]]


def test_anonymous_class_expressions_and_bodyless_functions() -> None:
    code = _src(
        """
        const A = class extends Base { run() { return 1; } };
        declare function shape(x: number): void;
        function broken(a, b
        """
    )
    facts = dm.clike_facts("src/a.ts", code, "typescript")
    assert facts.classes == ()
    assert facts.methods == ()


def test_complexity_index_falls_through_to_folder_contexts(context: Context) -> None:
    docs = render_block("release", {"strategy": "basic"}) + render_block(
        "domain", {"contexts": [{"name": "Shop", "complexity": "complex"}]}
    )
    files = {
        "docs/architecture/release.md": docs,
        "docs/architecture/notes.txt": "plain text",
        "shop/billing/model.py": "x = 1\n",
    }
    cfg = parse_config({"modules": [{"name": "billing", "paths": ["shop/billing/**"]}]})
    ctx = dataclasses.replace(context, facts=StaticFacts(ModuleMap.from_config(cfg)))
    index = dm.complexity_index(snapshot_from_texts(files), cfg, ctx)
    assert index.of("shop/billing/model.py") == "complex"
    assert index.of("elsewhere/model.py") is None


@pytest.mark.parametrize(
    ("path", "skipped"),
    [
        ("src/order.py", False),
        ("src/contest.py", False),
        ("tests/test_order.py", True),
        ("src/test_order.py", True),
        ("src/order_test.py", True),
        ("src/conftest.py", True),
        ("web/src/order.test.tsx", True),
        ("src/OrderTests.cs", True),
        ("db/migrations/0001.py", True),
        ("src/.hidden", False),
    ],
)
def test_is_skipped_path(path: str, skipped: bool) -> None:
    assert dm.is_skipped_path(path) is skipped


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ssn", ("a government id", "low")),
        ("cardNumber", ("payment card data", "low")),
        ("emailAddress", ("an e-mail address", "info")),
        ("card_number_masked", None),
        ("nickname", None),
    ],
)
def test_sensitive_kind(name: str, expected: tuple[str, str] | None) -> None:
    found = dm._sensitive_kind(name)
    assert (None if found is None else (found[0], found[1].value)) == expected


@pytest.mark.parametrize(
    ("path", "domain"),
    [
        ("shop/billing/domain/model.py", True),
        ("src/Ordering.API/Model/Order.cs", True),
        ("src/Identity.API/Models/AccountViewModels/LoginViewModel.cs", False),
        ("src/ClientApp/Models/Catalog/CatalogItem.cs", False),
        ("frontend/src/models/user.ts", False),
        ("src/api/handlers.py", False),
        ("src/util/helpers.py", False),
    ],
)
def test_is_domain_path(path: str, domain: bool) -> None:
    assert dm.is_domain_path(path) is domain


@pytest.mark.parametrize(
    ("name", "excluded"),
    [
        ("Order", False),
        ("LoginViewModel", True),
        ("CatalogReadModel", True),
        ("Model", False),
        ("UserModel", False),
        ("OrderDto", True),
        ("Meta", True),
        ("_", True),
    ],
)
def test_excluded_name(name: str, excluded: bool) -> None:
    assert dm._excluded_name(name) is excluded


def test_minified_and_static_files_are_skipped(context: Context) -> None:
    branches = "".join(f"if(x=={i}){{return {i}}}" for i in range(60))
    minified = f"function decide(x){{{branches}}}\n" * 3
    readable = f"function decide(x){{{branches}}}\n".replace("}", "}\n")
    files = {"app/bundle.js": minified, "app/static/lib.js": readable, "app/rules.js": readable}
    result = dm.ANALYZER(snapshot_from_texts(files), parse_config({}), context)
    assert [f.location.path for f in result.findings if f.location] == ["app/rules.js"]

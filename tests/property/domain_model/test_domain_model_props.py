"""Property tests for ``domain_model``: robustness and the CRUD guarantee (R3 P0)."""

from __future__ import annotations

import ast
import dataclasses
from datetime import datetime, timezone

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.domain_model import ANALYZER, count_conditionals, mask_code
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import Context

CTX = Context(now=datetime(2026, 1, 15, tzinfo=timezone.utc))

CODE_PIECES = st.sampled_from(
    [
        "class ", "Order", " ", "{", "}", "(", ")", ";", "=", "==", "=>", "if ", "case ",
        "&&", "||", " ? ", "\n", '"', "'", "`", "/*", "*/", "//", "@", "[", "]", "<", ">",
        "public ", "private ", "set; ", "get; ", "order.status = 1;", "def f(x):\n",
        "    ", ":", "@dataclass\n", "self.x = 1\n", "repo.save(a)", "_orderRepository.Add(",
        "function g(", "record ", "interface ", "static ", "new Order(", "setStatus(",
        "ssn: str\n", "email", "\\", "${", "\"\"\"", "@\"",
    ]
)  # fmt: skip
CODE_TEXT = st.lists(CODE_PIECES, max_size=60).map("".join)
ANY_TEXT = st.one_of(st.text(max_size=400), CODE_TEXT)
FILES = (
    "shop/billing/domain/model.py",
    "shop/billing/services.py",
    "src/Ordering/Domain/Order.cs",
    "src/Ordering/App/OrderService.cs",
    "src/ordering/models/order.ts",
    "src/ordering/domain/Order.java",
    "web/app.js",
)


def _check(result: AnalyzerResult) -> None:
    assert result.analyzer == "domain_model"
    keys = [(f.location.path if f.location else "", f.location.line or 0) for f in result.findings]
    assert keys == sorted(keys)
    assert isinstance(result.metrics["domain_classes"], int)
    ratio = result.metrics["anemic_ratio"]
    assert ratio is None or 0.0 <= float(ratio) <= 1.0  # type: ignore[arg-type]


@given(st.lists(ANY_TEXT, min_size=len(FILES), max_size=len(FILES)))
def test_never_crashes_on_arbitrary_text(texts: list[str]) -> None:
    result = ANALYZER(
        snapshot_from_texts(dict(zip(FILES, texts, strict=True))), parse_config({}), CTX
    )
    _check(result)


@given(ANY_TEXT)
def test_mask_code_preserves_offsets_and_lines(text: str) -> None:
    masked = mask_code(text)
    assert len(masked) == len(text)
    assert [i for i, c in enumerate(masked) if c == "\n"] == [
        i for i, c in enumerate(text) if c == "\n"
    ]
    assert mask_code(masked) == masked


ENTITY_SHAPES = st.fixed_dictionaries(
    {
        "fields": st.integers(min_value=1, max_value=4),
        "behaviour": st.booleans(),
        "frozen": st.booleans(),
        "services": st.integers(min_value=0, max_value=4),
        "noise": ANY_TEXT,
    }
)


def _project(shape: dict[str, object]) -> dict[str, str]:
    fields = "".join(f"    f{i}: int\n" for i in range(int(shape["fields"])))  # type: ignore[call-overload]
    behaviour = (
        "\n    def close(self) -> None:\n        self.f0 = 0\n" if shape["behaviour"] else ""
    )
    decorator = "@dataclass(frozen=True)\n" if shape["frozen"] else "@dataclass\n"
    files = {"shop/billing/domain/model.py": f"{decorator}class Order:\n{fields}{behaviour}"}
    for i in range(int(shape["services"])):  # type: ignore[call-overload]
        files[f"shop/billing/app/s{i}.py"] = (
            f"class Step{i}Service:\n    def run(self, order):\n        order.f0 = {i}\n"
        )
    files["shop/billing/noise.py"] = str(shape["noise"])
    return files


def _anemic(files: dict[str, str], complexity: str | None) -> bool:
    modules = [{"name": "billing", "paths": ["shop/billing/**"]}]
    if complexity:
        modules[0]["complexity"] = complexity
    cfg = parse_config({"modules": modules})
    ctx = dataclasses.replace(CTX, facts=StaticFacts(ModuleMap.from_config(cfg)))
    result = ANALYZER(snapshot_from_texts(files), cfg, ctx)
    return any(f.rule_id == "DOM-ANEMIC" for f in result.findings)


@given(ENTITY_SHAPES)
def test_anemic_never_fires_for_crud_modules(shape: dict[str, object]) -> None:
    assert not _anemic(_project(shape), "crud")


@given(ENTITY_SHAPES)
def test_anemic_in_complex_modules_matches_the_smell(shape: dict[str, object]) -> None:
    expected = not shape["behaviour"] and not shape["frozen"] and int(shape["services"]) >= 2  # type: ignore[call-overload]
    assert _anemic(_project(shape), "complex") is expected


@given(st.integers(min_value=0, max_value=30), st.integers(min_value=0, max_value=10))
def test_conditional_count_is_exact(ifs: int, extra_operands: int) -> None:
    body = "".join(f"    if x == {i}:\n        pass\n" for i in range(ifs))
    cond = " and ".join(["a"] * (extra_operands + 1))
    code = f"def f(x, a):\n{body}    y = {cond}\n"
    tree = ast.parse(code)
    assert count_conditionals(ast.walk(tree.body[0])) == ifs + extra_operands

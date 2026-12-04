"""Unit tests for the ``tests_shape`` analyzer pipeline (in-memory snapshots)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime

import pytest

from pragmatic_arch.analyzers.tests_shape import ANALYZER, THRESHOLDS
from pragmatic_arch.analyzers.tests_shape.analyzer import (
    APP_LEVEL,
    ModuleName,
    _anchor,
    _import_targets,
    _name_tokens,
    _shared_depth,
    _token_owner,
    attribute,
)
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult, Severity
from pragmatic_arch.core.registry import Context

Snap = Callable[[Mapping[str, str]], RepoSnapshot]


def _py_tests(n: int, marker: str = "") -> str:
    head = f"import pytest\npytestmark = pytest.mark.{marker}\n" if marker else ""
    return head + "".join(f"def test_{i}(): pass\n" for i in range(n))


def _js_tests(n: int) -> str:
    return "".join(f"test('case {i}', async () => {{}});\n" for i in range(n))


def _run(
    snap: RepoSnapshot, ctx: Context, config: Mapping[str, object] | None = None
) -> AnalyzerResult:
    return ANALYZER(snap, parse_config(dict(config or {})), ctx)


def _rules(result: AnalyzerResult) -> list[tuple[str, str]]:
    return [(f.rule_id, f.severity.value) for f in result.findings]


def test_spec_contract() -> None:
    assert ANALYZER.name == "tests_shape"
    assert ANALYZER.steps == (6,)
    assert {r.id for r in ANALYZER.rules} == {
        "TST-NONE", "TST-INVERTED", "TST-SHAPE-MISMATCH", "TST-FAKE-INFRA", "TST-FLAKY-MARKER",
    }  # fmt: skip
    assert dict(ANALYZER.thresholds) == dict(THRESHOLDS)


def test_no_tests_with_code_is_missing_tests(make_snapshot: Snap, context: Context) -> None:
    result = _run(make_snapshot({"app.py": "print(1)\n", "README.md": "# x\n"}), context)
    assert _rules(result) == [("TST-NONE", "high")]
    assert result.metrics["shape"] == "none"
    assert result.metrics["test_files"] == 0


def test_no_code_no_finding(make_snapshot: Snap, context: Context) -> None:
    assert _run(make_snapshot({"README.md": "# x\n"}), context).findings == ()


def test_healthy_pyramid_has_no_findings_and_full_metrics(
    make_snapshot: Snap, context: Context
) -> None:
    snap = make_snapshot(
        {
            "tests/unit/test_a.py": _py_tests(8),
            "tests/integration/test_b.py": _py_tests(3),
            "tests/e2e/test_c.py": _py_tests(1),
            "tests/test_plain.py": _py_tests(1),
            "app/main.py": "x = 1\n",
        }
    )
    result = _run(snap, context)
    assert result.findings == ()
    metrics = result.metrics
    assert metrics["shape"] == "pyramid"
    assert metrics["counts"] == {"unit": 9, "integration": 3, "e2e": 1, "other": 0}
    assert metrics["per_module"] == {APP_LEVEL: metrics["counts"]}
    assert metrics["recommended_shape"] == "pyramid"
    assert metrics["test_files"] == 4
    assert metrics["low_confidence_files"] == ["tests/test_plain.py"]
    assert metrics["separate"] == {"architecture": 0, "performance": 0, "contract": 0}
    assert metrics["profile"] == {
        "legacy": False, "greenfield": False, "api_centric": False, "distributed": False,
    }  # fmt: skip
    assert "critical_processes_covered" not in metrics
    assert "partial" not in metrics


def test_inverted_pyramid_is_medium(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {
            "e2e/a.spec.ts": _js_tests(9),
            "e2e/b.spec.ts": _js_tests(3),
            "tests/integration/test_a.py": _py_tests(2),
        }
    )
    result = _run(snap, context)
    [finding] = result.findings
    assert (finding.rule_id, finding.severity, finding.confidence) == (
        "TST-INVERTED", Severity.MEDIUM, "high",
    )  # fmt: skip
    assert finding.location is not None
    assert finding.location.path == "e2e"
    assert finding.message.startswith("12 E2E vs 2 integration vs 0 unit")


def test_small_pure_e2e_suite_is_too_few_to_judge_never_inverted(
    make_snapshot: Snap, context: Context
) -> None:
    # Below the minimum sample the shape is insufficient-data (test-reviewer rule): no
    # TST-INVERTED, only an INFO note that the suite has no unit or integration tests.
    result = _run(
        make_snapshot({"tests/test_app.py": '"""Smoke tests."""\n' + _py_tests(2)}), context
    )
    [finding] = result.findings
    assert (finding.rule_id, finding.category, finding.severity) == (
        "TST-NONE", "missing-tests", Severity.INFO,
    )  # fmt: skip
    assert finding.location is None
    assert finding.message == (
        "Too few tests to judge the test shape: 2 E2E test cases and no unit or integration "
        "tests (a shape needs at least 10 cases)."
    )
    assert result.metrics["shape"] == "insufficient-data"


def test_one_e2e_case_reads_in_the_singular(make_snapshot: Snap, context: Context) -> None:
    [finding] = _run(make_snapshot({"tests/e2e/test_a.py": _py_tests(1)}), context).findings
    assert finding.message.startswith("Too few tests to judge the test shape: 1 E2E test case ")


def test_small_mixed_suite_is_not_judged(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {"tests/unit/test_a.py": _py_tests(1), "tests/e2e/test_b.py": _py_tests(3)}
    )
    assert _run(snap, context).findings == ()


def test_legacy_flag_makes_inversion_info(make_snapshot: Snap, context: Context) -> None:
    block = render_block("testing", {"legacy": True, "critical_processes": []})
    snap = make_snapshot(
        {"docs/architecture/testing.md": block, "tests/e2e/test_a.py": _py_tests(12)}
    )
    result = _run(snap, context)
    assert _rules(result) == [("TST-INVERTED", "info")]
    assert result.metrics["recommended_shape"] == "inverted"


def test_old_repo_without_unit_tests_is_legacy(
    make_snapshot: Snap, context: Context, fake_git: Callable[..., object]
) -> None:
    old = int(context.now.timestamp()) - 10 * 365 * 24 * 3600
    ctx = replace(context, git=fake_git({"log": f"{old}\n"}))  # type: ignore[arg-type]
    result = _run(make_snapshot({"tests/e2e/test_a.py": _py_tests(12)}), ctx)
    assert _rules(result) == [("TST-INVERTED", "info")]
    assert result.metrics["profile"]["legacy"] is True  # type: ignore[index]


def test_young_repo_gets_the_e2e_first_note(
    make_snapshot: Snap, context: Context, fake_git: Callable[..., object]
) -> None:
    ctx = replace(context, git=fake_git({"log": f"{int(context.now.timestamp()) - 3600}\n"}))  # type: ignore[arg-type]
    [finding] = _run(make_snapshot({"tests/e2e/test_a.py": _py_tests(12)}), ctx).findings
    assert "under a year old" in finding.message


def test_young_repo_started_by_a_bulk_import_is_not_new_code(
    make_snapshot: Snap, context: Context, fake_git: Callable[..., object]
) -> None:
    root = int(context.now.timestamp()) - 3600
    git = fake_git(
        {
            ("log", "--max-parents=0", "--format=%ct", "HEAD"): f"{root}\n",
            ("log", "--max-parents=0", "--format=%s", "HEAD"): (
                "Import vetdesk from the old clinic server\n"
            ),
        }
    )
    ctx = replace(context, git=git)  # type: ignore[arg-type]
    result = _run(make_snapshot({"tests/e2e/test_a.py": _py_tests(12)}), ctx)
    [finding] = result.findings
    assert (finding.rule_id, finding.severity) == ("TST-INVERTED", Severity.MEDIUM)
    assert "if this is new code" not in finding.message
    assert "under a year old" not in finding.message
    assert "so this is not new code" in finding.message
    assert "bulk import of existing code ('Import vetdesk from the old clinic server')" in (
        finding.message
    )
    assert result.metrics["profile"]["greenfield"] is False  # type: ignore[index]


def test_hourglass_is_a_low_mismatch(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {
            "tests/unit/test_a.py": _py_tests(10),
            "tests/integration/test_b.py": _py_tests(1),
            "tests/e2e/test_c.py": _py_tests(9),
        }
    )
    result = _run(snap, context)
    assert _rules(result) == [("TST-SHAPE-MISMATCH", "low")]
    assert result.findings[0].key == "hourglass"
    assert result.findings[0].added is True


def test_legacy_code_is_never_a_shape_mismatch(make_snapshot: Snap, context: Context) -> None:
    block = render_block("testing", {"legacy": True, "critical_processes": []})
    snap = make_snapshot(
        {
            "docs/architecture/testing.md": block,
            "tests/unit/test_a.py": _py_tests(10),
            "tests/integration/test_b.py": _py_tests(1),
            "tests/e2e/test_c.py": _py_tests(9),
        }
    )
    assert _run(snap, context).findings == ()


def test_api_centric_unit_only_is_medium(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {
            "app/routes.py": "@app.get('/items')\ndef items(): ...\n",
            "app/other.py": "x = 1\n",
            "tests/unit/test_a.py": _py_tests(12),
        }
    )
    result = _run(snap, context)
    assert result.metrics["recommended_shape"] == "diamond"
    assert _rules(result) == [("TST-SHAPE-MISMATCH", "medium")]


def test_ui_code_is_not_api_centric(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {
            "openapi.yaml": "openapi: 3.0.0\n",
            "web/App.tsx": "export const App = () => null;\n",
            "tests/unit/test_a.py": _py_tests(12),
        }
    )
    result = _run(snap, context)
    assert result.metrics["profile"]["api_centric"] is False  # type: ignore[index]
    assert result.findings == ()


def test_integration_only_against_a_pyramid_is_low(make_snapshot: Snap, context: Context) -> None:
    result = _run(make_snapshot({"tests/integration/test_a.py": _py_tests(12)}), context)
    assert _rules(result) == [("TST-SHAPE-MISMATCH", "low")]


def test_per_module_judgement_uses_configured_complexity(
    make_snapshot: Snap, context: Context
) -> None:
    files = {
        "app/billing/core.py": "x = 1\n",
        "app/catalog/core.py": "x = 1\n",
        "tests/integration/test_billing.py": _py_tests(9),
        "tests/unit/test_billing.py": _py_tests(1),
        "tests/unit/test_catalog.py": _py_tests(6),
    }
    config = {
        "modules": [
            {"name": "billing", "paths": ["app/billing/**"], "complexity": "complex"},
            {"name": "catalog", "paths": ["app/catalog/**"], "complexity": "crud"},
        ]
    }
    cfg = parse_config(config)
    ctx = replace(context, facts=StaticFacts(ModuleMap.from_config(cfg)))
    result = ANALYZER(make_snapshot(files), cfg, ctx)
    mismatches = {(f.key, f.severity.value) for f in result.findings}
    assert mismatches == {("billing", "medium"), ("catalog", "medium")}
    billing = next(f for f in result.findings if f.key == "billing")
    assert billing.location is not None
    assert billing.location.path == "app/billing"
    assert result.metrics["recommended_shape"] == "per-module"
    assert result.metrics["module_verdicts"]["billing"] == {  # type: ignore[index]
        "complexity": "complex",
        "shape": "diamond",
        "recommended": "pyramid",
        "verdict": "mismatch",
    }


def test_per_module_complexity_from_the_domain_block(make_snapshot: Snap, context: Context) -> None:
    domain = render_block("domain", {"contexts": [{"name": "Billing", "complexity": "crud"}]})
    files = {
        "docs/architecture/domain.md": domain,
        "app/billing/core.py": "x = 1\n",
        "tests/integration/test_billing.py": _py_tests(8),
        "tests/unit/test_billing.py": _py_tests(1),
    }
    ctx = replace(context, facts=StaticFacts(ModuleMap({"billing": ("app/billing",)})))
    result = _run(make_snapshot(files), ctx)
    assert result.metrics["module_verdicts"]["billing"]["verdict"] == "match"  # type: ignore[index]
    assert result.metrics["recommended_shape"] == "diamond"
    assert _rules(result) == []


def test_untested_module_is_reported(make_snapshot: Snap, context: Context) -> None:
    files = {
        "services/orders/src/a.ts": "x", "services/orders/src/b.ts": "x",
        "services/orders/test/a.test.ts": _js_tests(2),
        "services/payments/src/a.ts": "x", "services/payments/src/b.ts": "x",
        "services/payments/src/c.ts": "x",
        "services/tiny/src/a.ts": "x",
    }  # fmt: skip
    units = ModuleMap(
        {"orders": ("services/orders",), "payments": ("services/payments",),
         "tiny": ("services/tiny",)}
    )  # fmt: skip
    result = _run(make_snapshot(files), replace(context, facts=StaticFacts(units)))
    [finding] = result.findings
    assert (finding.rule_id, finding.severity, finding.key) == (
        "TST-NONE",
        Severity.MEDIUM,
        "payments",
    )
    assert finding.location is not None
    assert finding.location.path == "services/payments"
    assert result.metrics["per_module"]["payments"]["unit"] == 0  # type: ignore[index]


def test_no_module_findings_when_no_module_is_tested(make_snapshot: Snap, context: Context) -> None:
    files = {"services/a/src/x.ts": "x", "services/a/src/y.ts": "x", "services/a/src/z.ts": "x",
             "tests/unit/test_a.py": _py_tests(1)}  # fmt: skip
    ctx = replace(context, facts=StaticFacts(ModuleMap({"a": ("services/a",)})))
    assert _run(make_snapshot(files), ctx).findings == ()


def test_deployable_fallback_and_distribution(make_snapshot: Snap, context: Context) -> None:
    files = {}
    for name in ("a", "b", "c"):
        files[f"services/{name}/Dockerfile"] = "FROM x"
        files[f"services/{name}/package.json"] = "{}"
        files[f"services/{name}/src/index.ts"] = "x"
    files["services/a/test/x.test.ts"] = _js_tests(2)
    result = _run(make_snapshot(files), context)
    assert result.metrics["profile"]["distributed"] is True  # type: ignore[index]
    assert result.metrics["recommended_shape"] == "diamond"
    per_module = result.metrics["per_module"]
    assert isinstance(per_module, dict)
    assert set(per_module) == {"a", "b", "c"}


def test_e2e_scope_and_critical_process_coverage(make_snapshot: Snap, context: Context) -> None:
    block = render_block(
        "testing", {"critical_processes": ["Place order"], "target_shape": "pyramid"}
    )
    files = {
        "docs/architecture/testing.md": block,
        "tests/unit/test_a.py": _py_tests(20),
        "tests/integration/test_b.py": _py_tests(5),
        "e2e/checkout.spec.ts": "test('places an order', f);\n" + _js_tests(4),
    }
    result = _run(make_snapshot(files), context)
    assert [(f.rule_id, f.key) for f in result.findings] == [("TST-SHAPE-MISMATCH", "e2e-scope")]
    assert result.metrics["critical_processes_covered"] == {
        "total": 1, "covered": ["Place order"], "missing": [],
    }  # fmt: skip


def test_fake_infrastructure_against_production_postgres(
    make_snapshot: Snap, context: Context
) -> None:
    files = {
        "requirements.txt": "psycopg2\n",
        "tests/integration/test_a.py": 'URL = "sqlite://:memory:"\n' + _py_tests(1),
        "tests/unit/test_b.py": _py_tests(1),
        "pytest.ini": "[pytest]\naddopts = --reruns 2\n",
    }
    result = _run(make_snapshot(files), context)
    assert {(f.rule_id, f.location.path if f.location else "") for f in result.findings} == {
        ("TST-FAKE-INFRA", "tests/integration/test_a.py"),
        ("TST-FLAKY-MARKER", "pytest.ini"),
    }


def test_thresholds_come_from_configuration(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {"tests/e2e/test_a.py": _py_tests(3), "tests/unit/test_b.py": _py_tests(1)}
    )
    assert _run(snap, context).findings == ()
    result = _run(snap, context, {"thresholds": {"test_min_cases": 2}})
    assert _rules(result) == [("TST-INVERTED", "medium")]
    assert result.metrics["shape"] == "inverted"


def test_deadline_yields_a_partial_result(make_snapshot: Snap, context: Context) -> None:
    ctx = replace(context, deadline=0.0, clock=lambda: 1.0)
    result = _run(make_snapshot({"tests/unit/test_a.py": _py_tests(3)}), ctx)
    assert result.metrics["partial"] is True
    assert result.errors == ("stopped at the deadline; results are partial",)


class _BrokenFacts(StaticFacts):
    def module_map(self) -> ModuleMap:
        raise RuntimeError("boom")


def test_broken_module_map_falls_back(make_snapshot: Snap, context: Context) -> None:
    result = _run(
        make_snapshot({"tests/unit/test_a.py": _py_tests(1)}),
        replace(context, facts=_BrokenFacts()),
    )
    assert result.errors == ("module map unavailable: RuntimeError: boom",)


def test_name_tokens_and_token_owner() -> None:
    units = ModuleMap(
        {
            "ch1/Contracts": ("ch1/src/Contracts/**",),
            "ch2/Contracts": ("ch2/src/Contracts/**",),
            "user_access": ("src/user_access",),
            "api": ("src/api",),
            "empty": (),
        }
    )
    names = _name_tokens(units)
    assert [n.name for n in names] == ["user_access", "ch1/Contracts", "ch2/Contracts", "empty"]
    assert names[1] == ModuleName("ch1/Contracts", ("contracts",), "ch1/src/Contracts")
    path = "ch1/src/Tests/Contracts/a.cs"
    assert _token_owner(("tests", "contracts"), names, path) == "ch1/Contracts"
    assert _token_owner(("contracts",), names, "other/x.cs") is None
    assert _token_owner(("nothing",), names, path) is None


@pytest.mark.parametrize(
    ("family", "text", "path", "expected"),
    [
        ("python", "from .model import X\nimport app.billing.api\n", "app/tests/test_a.py",
         ["app/tests/model", "src/app/tests/model", "app/billing/api", "src/app/billing/api"]),
        ("js", "import x from '../src/pricing';\nconst y = require('lodash');",
         "svc/test/a.test.ts", ["svc/src/pricing", "lodash"]),
        ("java", "import static com.shop.billing.Api.call;\n", "A.java",
         ["com.shop.billing.Api.call"]),
        ("csharp", "using Shop.Billing.Domain;\n", "A.cs", ["Shop.Billing.Domain"]),
        ("gherkin", "Feature: x", "a.feature", []),
    ],
)  # fmt: skip
def test_import_targets(family: str, text: str, path: str, expected: list[str]) -> None:
    assert _import_targets(family, text, path) == expected


def test_import_targets_are_capped() -> None:
    text = "".join(f"import mod{i}\n" for i in range(300))
    assert len(_import_targets("python", text, "t.py")) == 200


def test_attribute_by_location_tokens_imports_and_ambiguity() -> None:
    units = ModuleMap({"billing": ("app/billing",), "catalog": ("app/catalog",)})
    names = _name_tokens(units)
    assert attribute("app/billing/tests/test_a.py", "", units, names) == "billing"
    assert attribute("tests/unit/test_catalog_model.py", "", units, names) == "catalog"
    text = "from app.billing.api import X\nfrom app.billing.model import Y\nimport app.catalog\n"
    assert attribute("tests/unit/test_invoice.py", text, units, names) == "billing"
    tie = "from app.billing import X\nfrom app.catalog import Y\n"
    assert attribute("tests/unit/test_x.py", tie, units, names) == APP_LEVEL
    assert attribute("tests/unit/test_x.py", "import os\n", units, names) == APP_LEVEL


def test_shared_depth() -> None:
    assert _shared_depth("a/b", "a/b") == 2
    assert _shared_depth("a/b/c.cs", "a/x") == 1


def test_dotnet_test_projects_are_read(make_snapshot: Snap, context: Context) -> None:
    files = {
        "tests/Shop.Api.Tests/Shop.Api.Tests.csproj": '<PackageReference Include="xunit" />'
        '<PackageReference Include="Microsoft.AspNetCore.Mvc.Testing" />',
        "tests/Shop.Api.Tests/OrdersApi.cs": "public class OrdersApi { [Fact] public void A(){} }",
        "src/Shop/TestDataSeeder.cs": "class TestDataSeeder { }",
        "src/Shop/Orders.cs": "class Orders { }",
        "src/Shop/Spec.cs": "[Fact] void NotATest(){}",
    }
    result = _run(make_snapshot(files), context)
    assert result.metrics["counts"]["integration"] == 1  # type: ignore[index]
    assert result.metrics["test_files"] == 1


def test_anchor() -> None:
    assert _anchor([]) is None
    assert _anchor(["a/b.py"]) == "a/b.py"
    assert _anchor(["e2e/a.ts", "e2e/sub/b.ts"]) == "e2e"
    assert _anchor(["a.ts", "e2e/b.ts"]) is None


def test_runs_against_now(context: Context) -> None:
    assert isinstance(context.now, datetime)

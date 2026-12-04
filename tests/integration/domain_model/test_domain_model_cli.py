"""Integration: ``pa scan domain_model`` on small on-disk repositories (and examples/)."""

from __future__ import annotations

import io
import json
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli

MakeRepo = Callable[..., Path]
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"


def _src(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def _scan(root: Path, *analyzers: str) -> list[dict[str, object]]:
    out = io.StringIO()
    code = cli.main(
        ["--format", "json", "scan", *analyzers, "--path", str(root)],
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == 0
    results = json.loads(out.getvalue())["result"]["results"]
    return [r for r in results if r["analyzer"] in analyzers]


CONFIG = {
    "modules": [
        {"name": "treatment", "paths": ["clinic/treatment/**"], "complexity": "complex"},
        {"name": "reporting", "paths": ["clinic/reporting/**"], "complexity": "crud"},
    ]
}
ENTITY = _src(
    """
    from dataclasses import dataclass


    @dataclass
    class Plan:
        id: int
        status: str
    """
)
SERVICES = _src(
    """
    class ApprovePlanHandler:
        def handle(self, plan) -> None:
            plan.status = "approved"


    class RejectPlanService:
        def run(self, plan) -> None:
            plan.status = "rejected"
    """
)


@pytest.fixture
def clinic(make_repo: MakeRepo) -> Path:
    files = {".pragmatic-arch.json": json.dumps(CONFIG)}
    for module in ("treatment", "reporting"):
        files[f"clinic/{module}/domain/model.py"] = ENTITY
        files[f"clinic/{module}/handlers.py"] = SERVICES
    return make_repo(files)


def test_anemic_only_in_the_complex_module(clinic: Path) -> None:
    [result] = _scan(clinic, "domain_model")
    findings = result["findings"]
    assert isinstance(findings, list)
    anemic = [f for f in findings if f["rule_id"] == "DOM-ANEMIC"]
    assert [f["location"]["path"] for f in anemic] == ["clinic/treatment/domain/model.py"]
    assert anemic[0]["severity"] == "medium"
    metrics = result["metrics"]
    assert isinstance(metrics, dict)
    assert metrics["domain_classes"] == 2
    assert metrics["anemic_ratio"] == 1.0


def test_inline_suppression_applies(clinic: Path) -> None:
    model = clinic / "clinic/treatment/domain/model.py"
    model.write_text(
        model.read_text().replace("class Plan:", "class Plan:  # pa-ignore[DOM-ANEMIC]: legacy")
    )
    [result] = _scan(clinic, "domain_model")
    assert not [f for f in result["findings"] if f["rule_id"] == "DOM-ANEMIC"]  # type: ignore[union-attr, index]


def test_csharp_project(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "src/Billing/Billing.Domain/Invoice.cs": "public class Invoice\n{\n"
            "    public string Iban { get; set; }\n    public decimal Total { get; set; }\n}\n",
            "src/Billing/Billing.App/Handlers.cs": "public class IssueHandler\n{\n"
            "    public void Handle(Invoice invoice) { invoice.Total = 1; }\n}\n"
            "public class PayService\n{\n"
            "    public void Pay(Invoice invoice) { invoice.Total = 0; }\n}\n",
        }
    )
    [result] = _scan(root, "domain_model")
    rules = sorted((f["rule_id"], f["severity"]) for f in result["findings"])  # type: ignore[union-attr, index]
    assert rules == [("DOM-ANEMIC", "info"), ("DOM-PRIMITIVE-SENSITIVE", "low")]


@pytest.mark.parametrize(
    ("example", "forbidden"),
    [
        ("modmonolith-py", {"DOM-ANEMIC", "DOM-COMPLEX-METHOD", "DOM-MULTI-AGGREGATE-TX"}),
        ("distributed-monolith-ts", {"DOM-ANEMIC", "DOM-PRIMITIVE-SENSITIVE"}),
    ],
)
def test_examples_have_no_false_positives(example: str, forbidden: set[str]) -> None:
    root = EXAMPLES / example
    if not root.is_dir():
        pytest.skip(f"examples/{example} not packaged yet")
    [result] = _scan(root, "domain_model")
    assert not {f["rule_id"] for f in result["findings"]} & forbidden  # type: ignore[union-attr, index]

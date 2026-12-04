"""Integration: ``pa scan holism`` on small on-disk repositories (and examples/)."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.analyzers import load_analyzers_with_errors

MakeRepo = Callable[..., Path]
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"


def _scan(root: Path, *analyzers: str) -> dict[str, dict[str, object]]:
    out = io.StringIO()
    code = cli.main(
        ["--format", "json", "scan", *analyzers, "--path", str(root)],
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == 0
    return {r["analyzer"]: r for r in json.loads(out.getvalue())["result"]["results"]}


def _rules(result: dict[str, object]) -> list[str]:
    findings = result["findings"]
    assert isinstance(findings, list)
    return sorted(f["rule_id"] for f in findings)


def test_service_without_decision_log(make_repo: MakeRepo) -> None:
    root = make_repo({"app/main.py": "print(1)\n", "Dockerfile": "FROM python:3.12\n"})
    holism = _scan(root, "holism")["holism"]
    assert "HOL-NO-ADR" in _rules(holism)
    metrics = holism["metrics"]
    assert isinstance(metrics, dict)
    assert set(metrics["areas"]) == {
        "ci", "tests", "iac", "monitoring", "security_tooling", "adr", "docs", "release"
    }  # fmt: skip


def test_decision_log_and_disabled_gap_rule(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "app/main.py": "print(1)\n",
            "Dockerfile": "FROM python:3.12\n",
            "architecture-decision-log/0001-record-architecture-decisions.md": "# 1. Record\n",
            ".pragmatic-arch.json": json.dumps({"disabled_rules": ["HOL-GAP"]}),
        }
    )
    assert _rules(_scan(root, "holism")["holism"]) == []


def test_holism_reads_the_deployment_result(make_repo: MakeRepo) -> None:
    specs, _ = load_analyzers_with_errors(["deployment", "holism"], strict=False)
    if [s.name for s in specs] != ["deployment", "holism"]:
        pytest.skip("deployment analyzer not available")
    root = make_repo({"app/main.py": "print(1)\n", "Dockerfile": "FROM python:3.12\n"})
    results = _scan(root, "deployment", "holism")
    count = results["deployment"]["metrics"]["deployable_count"]  # type: ignore[index]
    [finding] = [f for f in results["holism"]["findings"] if f["rule_id"] == "HOL-NO-ADR"]  # type: ignore[union-attr]
    assert f"{count} deployable" in finding["message"]
    assert "deployment analyzer" in finding["message"]


@pytest.mark.parametrize(
    ("example", "present", "rules"),
    [
        ("modmonolith-py", {"adr", "ci", "tests", "docs"}, set()),
        ("legacy-bbom-py", {"tests", "docs"}, {"HOL-NO-ADR"}),
        ("distributed-monolith-ts", {"adr", "ci", "iac", "release"}, set()),
    ],
)
def test_examples(example: str, present: set[str], rules: set[str]) -> None:
    root = EXAMPLES / example
    if not root.is_dir():
        pytest.skip(f"examples/{example} not packaged yet")
    holism = _scan(root, "holism")["holism"]
    areas = holism["metrics"]["areas"]  # type: ignore[index]
    assert present <= {a for a, v in areas.items() if v["present"]}
    assert rules == set(_rules(holism)) - {"HOL-GAP"}

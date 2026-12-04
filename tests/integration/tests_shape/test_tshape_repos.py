"""Integration tests: the ``tests_shape`` analyzer on fixture repositories on disk.

Fixture repos mirror the test-bed samples (modular monolith pyramid, legacy smoke-only
suite, three-service TypeScript system) and run through the registry, the review
facade and the ``pa scan`` CLI. When the test-bed samples themselves are present, the
exact counts from their answer keys are checked too.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch.analyzers import load_analyzers
from pragmatic_arch.cli import main
from pragmatic_arch.core.config import load_config
from pragmatic_arch.core.fs import snapshot
from pragmatic_arch.core.gitio import make_runner
from pragmatic_arch.core.registry import Context
from pragmatic_arch.review import ReviewOptions, run_review

NOW = datetime(2026, 7, 10, tzinfo=timezone.utc)
TESTBED = Path("/home/claude/work/testbed/samples")


def _py(n: int, marker: str = "") -> str:
    head = f"import pytest\n\npytestmark = pytest.mark.{marker}\n\n" if marker else ""
    return head + "".join(f"def test_{i}():\n    assert True\n\n" for i in range(n))


MODMONOLITH = {
    "pyproject.toml": '[project]\nname = "toolshed"\ndependencies = []\n',
    "toolshed/billing/api.py": "def bill():\n    return 1\n",
    "toolshed/billing/domain/model.py": "class Invoice:\n    pass\n",
    "toolshed/loans/api.py": "def borrow():\n    return 1\n",
    "tests/conftest.py": "import sqlite3\n",
    "tests/unit/test_invoice.py": "from toolshed.billing.domain.model import Invoice\n"
    + "import pytest\n\n@pytest.mark.parametrize('days', [1, 2, 3, 4, 5])\n"
    + "def test_days(days):\n    assert days\n\n"
    + _py(10),
    "tests/unit/test_loan_model.py": "from toolshed.loans.api import borrow\n" + _py(11),
    "tests/integration/test_billing_api.py": _py(9, "integration"),
    "tests/integration/test_loans_api.py": _py(8, "integration"),
    "tests/e2e/test_lending_flow.py": _py(2, "e2e"),
}


def _review_result(root: Path) -> dict[str, object]:
    cfg = load_config(root)
    ctx = Context(now=NOW)
    options = ReviewOptions(write_cache=False, with_stage=False, with_journey=False)
    report = run_review(root, cfg, ctx, load_analyzers(["tests_shape"]), options)
    result = report.result("tests_shape")
    assert result is not None
    return {"metrics": dict(result.metrics), "findings": result.findings}


def test_modular_monolith_pyramid_has_no_findings(make_repo: Callable[..., Path]) -> None:
    root = make_repo(MODMONOLITH)
    review = _review_result(root)
    metrics = review["metrics"]
    assert isinstance(metrics, dict)
    assert metrics["counts"] == {"unit": 26, "integration": 17, "e2e": 2, "other": 0}
    assert metrics["shape"] == "pyramid"
    assert review["findings"] == ()


def test_legacy_smoke_suite_is_too_small_to_judge(git_repo: Callable[..., Path]) -> None:
    root = git_repo(
        {
            "requirements.txt": "flask\npsycopg2\n",
            "app.py": "from flask import Flask\napp = Flask(__name__)\n",
            "billing.py": "def total(items):\n    return sum(items)\n",
            "tests/test_app.py": '"""Smoke tests against the clinic database."""\n'
            "from app import app\n\n" + _py(2),
        }
    )
    snap = snapshot(root)
    [spec] = load_analyzers(["tests_shape"])
    result = spec(snap, load_config(root), Context(now=NOW, git=make_runner(root)))
    [finding] = result.findings
    # Two cases are too few to call the suite inverted: an INFO note on the missing layers.
    assert (finding.rule_id, finding.category, finding.severity.value) == (
        "TST-NONE", "missing-tests", "info",
    )  # fmt: skip
    assert finding.message.startswith("Too few tests to judge the test shape: 2 E2E")
    assert result.metrics["shape"] == "insufficient-data"


def test_distributed_services_report_the_untested_service(
    make_repo: Callable[..., Path],
) -> None:
    files: dict[str, str] = {}
    for name in ("inventory", "orders", "payments"):
        files[f"services/{name}/Dockerfile"] = "FROM node:20\n"
        files[f"services/{name}/package.json"] = json.dumps({"name": name})
        for module in ("routes", "server", "repository", "gateway"):
            files[f"services/{name}/src/{module}.ts"] = "router.post('/x', handler);\n"
    files["services/orders/test/pricing.test.ts"] = "it('prices', () => {});\n" * 4
    files["services/inventory/test/allocation.test.ts"] = "it('allocates', () => {});\n" * 3
    root = make_repo(files)
    out = io.StringIO()
    code = main(
        ["scan", "tests_shape", "--path", str(root), "--format", "json", "--fail-on", "none"],
        stdout=out,
    )
    assert code == 0
    payload = json.loads(out.getvalue())
    text = json.dumps(payload)
    assert "TST-NONE" in text
    assert "services/payments" in text


SAMPLES = [
    ("modmonolith-py", {"unit": 38, "integration": 17, "e2e": 2, "other": 0}, "pyramid", []),
    ("legacy-bbom-py", {"unit": 0, "integration": 0, "e2e": 2, "other": 0}, "insufficient-data",
     ["TST-NONE"]),
    ("distributed-monolith-ts", {"unit": 7, "integration": 0, "e2e": 0, "other": 0},
     "insufficient-data", ["TST-NONE"]),
]  # fmt: skip


@pytest.mark.skipif(not TESTBED.is_dir(), reason="test-bed samples not available")
@pytest.mark.parametrize(("name", "counts", "shape", "rules"), SAMPLES)
def test_testbed_samples(name: str, counts: dict[str, int], shape: str, rules: list[str]) -> None:
    root = TESTBED / name
    snap = snapshot(root, git=None)
    [spec] = load_analyzers(["tests_shape"])
    result = spec(snap, load_config(root), Context(now=NOW))
    assert result.metrics["counts"] == counts
    assert result.metrics["shape"] == shape
    assert sorted({f.rule_id for f in result.findings}) == rules

"""Integration test: every real analyzer emits only the metric keys its contract declares."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pragmatic_arch.core.config import default_config
from pragmatic_arch.core.metrics import unknown_keys
from pragmatic_arch.core.registry import Context
from pragmatic_arch.review import ReviewOptions, run_review

FILES = {
    "src/billing/service.py": "def pay(amount):\n    return amount\n",
    "src/billing/models.py": "class Invoice:\n    total = 0\n",
    "tests/test_billing.py": "def test_pay():\n    assert True\n",
    "docker-compose.yml": "services:\n  app:\n    image: app\n  db:\n    image: postgres\n",
    "migrations/001.sql": "CREATE TABLE invoices (id int);\n",
    ".github/workflows/ci.yml": "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n",
}


def test_real_analyzers_emit_only_declared_metric_keys(
    make_repo: Callable[..., Path],
    fixed_now: datetime,
    fake_git_history: Callable[..., Callable[..., str]],
) -> None:
    root = make_repo(FILES)
    ctx = Context(now=fixed_now, git=fake_git_history())
    report = run_review(root, default_config(), ctx, options=ReviewOptions(write_cache=False))
    undeclared = {
        r.analyzer: unknown_keys(r.analyzer, r.metrics)
        for r in report.results
        if unknown_keys(r.analyzer, r.metrics)
    }
    assert undeclared == {}
    assert {"history", "tests_shape", "messaging"} <= {r.analyzer for r in report.results}

"""Integration tests: the deployment analyzer on disk repos, through review and the CLI."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.analyzers import load_analyzers_with_errors
from pragmatic_arch.analyzers.deployment import ANALYZER
from pragmatic_arch.core.config import load_config
from pragmatic_arch.core.fs import snapshot
from pragmatic_arch.core.registry import Context
from pragmatic_arch.review import ReviewOptions, run_review

MakeRepo = Callable[..., Path]
NOW = datetime(2026, 7, 10, tzinfo=timezone.utc)
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"

DISTRIBUTED = {
    "docker-compose.yml": (
        "services:\n"
        "  db:\n    image: postgres:16\n"
        "  orders:\n    build: ./services/orders\n"
        "    environment:\n      DATABASE_URL: postgres://u:p@db/shop\n"
        "      STOCK_URL: http://stock:80\n"
        "  stock:\n    build: ./services/stock\n"
        "    environment:\n      DATABASE_URL: postgres://u:p@db/shop\n"
    ),
    "services/orders/Dockerfile": "FROM python:3.12\nCOPY . .\n",
    "services/stock/Dockerfile": "FROM python:3.12\nCOPY . .\n",
    "services/orders/app.py": (
        "import os, httpx\nSTOCK = os.environ['STOCK_URL']\nhttpx.get(STOCK)\n"
    ),
    "services/stock/app.py": "print('stock')\n",
    ".github/workflows/cd.yml": (
        "on: push\njobs:\n  cd:\n    steps:\n      - run: docker compose build\n"
        "      - run: docker compose push\n"
    ),
}


def analyze(root: Path) -> list[tuple[str, str | None]]:
    cfg = load_config(root, {})
    result = ANALYZER(snapshot(root, git=None), cfg, Context(now=NOW))
    return [(f.rule_id, f.location.path if f.location else None) for f in result.findings]


def test_distributed_fixture_on_disk(make_repo: MakeRepo) -> None:
    root = make_repo(DISTRIBUTED)
    assert analyze(root) == [
        ("DEP-LOCKSTEP-CI", ".github/workflows/cd.yml"),
        ("DEP-DISTRIBUTED-MONOLITH", "docker-compose.yml"),
    ]


def test_registry_and_review_pipeline(make_repo: MakeRepo) -> None:
    root = make_repo(DISTRIBUTED)
    loaded, errors = load_analyzers_with_errors(["deployment"], strict=True)
    assert errors == ()
    report = run_review(
        root,
        load_config(root, {}),
        Context(now=NOW),
        loaded,
        ReviewOptions(write_cache=False, with_stage=False, with_journey=False),
    )
    metrics = report.metrics("deployment")
    assert metrics["deployable_count"] == 2
    assert metrics["service_call_graph"] == {"orders": ["stock"], "stock": []}
    assert {f.rule_id for f in report.findings} == {"DEP-LOCKSTEP-CI", "DEP-DISTRIBUTED-MONOLITH"}


def test_scan_cli_json(make_repo: MakeRepo) -> None:
    root = make_repo(DISTRIBUTED)
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--format",
            "json",
            "scan",
            "deployment",
            "--path",
            str(root),
            "--fail-on",
            "high",
            "--now",
            NOW.isoformat(),
        ],
        stdout=out,
        stderr=err,
    )
    assert code == 1, err.getvalue()
    payload = json.loads(out.getvalue())
    rules = {f["rule_id"] for r in payload["result"]["results"] for f in r["findings"]}
    assert rules == {"DEP-LOCKSTEP-CI", "DEP-DISTRIBUTED-MONOLITH"}


@pytest.mark.skipif(not (EXAMPLES / "distributed-monolith-ts").is_dir(), reason="examples absent")
def test_example_distributed_monolith_is_flagged() -> None:
    found = analyze(EXAMPLES / "distributed-monolith-ts")
    assert ("DEP-DISTRIBUTED-MONOLITH", "common/models/package.json") in found
    assert ("DEP-LOCKSTEP-CI", ".github/workflows/deploy.yml") in found
    chain = {path for rule, path in found if rule == "DEP-SYNC-CHAIN"}
    assert chain == {
        "services/orders/src/inventoryClient.ts",
        "services/inventory/src/paymentsClient.ts",
    }


@pytest.mark.parametrize("name", ["legacy-bbom-py", "modmonolith-py"])
def test_monolith_examples_are_not_distributed(name: str) -> None:
    root = EXAMPLES / name
    if not root.is_dir():
        pytest.skip("examples absent")
    found = analyze(root)
    assert all(rule not in ("DEP-DISTRIBUTED-MONOLITH", "DEP-SYNC-CHAIN") for rule, _ in found)

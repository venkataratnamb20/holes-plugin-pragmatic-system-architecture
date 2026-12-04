"""Integration tests: the release analyzer on on-disk fixture repos, real git and the CLI."""

from __future__ import annotations

import io
import json
import os
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.analyzers import load_analyzers_with_errors
from pragmatic_arch.analyzers.release import ANALYZER, BREAKING_MIGRATION, NO_CI, STALE_FLAG
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot
from pragmatic_arch.core.gitio import make_runner
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import Context
from pragmatic_arch.facts_impl import LazyFacts

MakeRepo = Callable[..., Path]
NOW = datetime(2026, 7, 10, tzinfo=timezone.utc)

LEGACY = {
    "app.py": "from flask import Flask\napp = Flask(__name__)\n",
    "Dockerfile": "FROM python:3.11\n",
    "migrations/001_init.sql": "CREATE TABLE owners (id SERIAL PRIMARY KEY, phone VARCHAR(30));\n",
    "migrations/003_online_booking.sql": (
        "ALTER TABLE appointments ADD COLUMN booked_online BOOLEAN NOT NULL DEFAULT FALSE;\n"
    ),
    "migrations/004_rename_owner_phone.sql": (
        "-- The SMS provider only accepts mobile numbers.\n"
        "ALTER TABLE owners RENAME COLUMN phone TO mobile_phone;\n"
    ),
    "tests/test_app.py": "def test_home():\n    assert True\n",
}

MODMONOLITH = {
    ".github/workflows/ci.yml": (
        "name: ci\non:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  test:\n"
        "    runs-on: ubuntu-24.04\n    steps:\n      - uses: actions/checkout@v4\n"
        "      - name: Unit tests\n        run: python -m pytest -q tests/unit\n"
    ),
    "toolshed/app.py": "x = 1\n",
    "migrations/loans/0002_add_returned_condition.sql": (
        "-- Nullable so that the previous release keeps working.\n"
        "ALTER TABLE loans.loans ADD COLUMN returned_condition TEXT;\n"
    ),
    "tests/unit/test_loans.py": "def test_loan():\n    assert True\n",
}

DISTRIBUTED = {
    ".github/workflows/deploy.yml": (
        "name: build-and-deploy\non:\n  push:\n    branches: [main]\njobs:\n  build:\n"
        "    steps:\n      - run: npm test\n  deploy:\n    needs: [build]\n"
        "    environment: production\n    steps:\n      - name: Deploy all services together\n"
        "        run: |\n          for f in k8s/*.yaml; do kubectl apply -f -; done\n"
    ),
    "k8s/orders.yaml": "apiVersion: apps/v1\nkind: Deployment\nspec:\n  replicas: 3\n",
    "services/orders/src/index.ts": "export const x = 1;\n",
    "db/migrations/0003_price_in_cents.sql": (
        "-- Money is stored in integer cents everywhere else.\n"
        "ALTER TABLE products ALTER COLUMN unit_price TYPE INTEGER"
        " USING (unit_price * 100)::INTEGER;\n"
        "ALTER TABLE products RENAME COLUMN unit_price TO price_cents;\n"
    ),
}


def analyze(root: Path, git: bool = False) -> AnalyzerResult:
    snap = snapshot(root, git=None)
    cfg = parse_config({})
    runner = make_runner(root) if git else None
    return ANALYZER(
        snap, cfg, Context(now=NOW, git=runner, facts=LazyFacts(snap, cfg, runner, now=NOW))
    )


def located(result: AnalyzerResult) -> list[tuple[str, str | None, int | None]]:
    return [
        (
            f.rule_id,
            f.location.path if f.location else None,
            f.location.line if f.location else None,
        )
        for f in result.findings
    ]


def test_legacy_project(make_repo: MakeRepo) -> None:
    result = analyze(make_repo(LEGACY))
    assert located(result) == [
        (NO_CI.id, None, None),
        (BREAKING_MIGRATION.id, "migrations/004_rename_owner_phone.sql", 2),
    ]
    assert result.metrics["automation"] == "unknown"


def test_modular_monolith_project_is_clean(make_repo: MakeRepo) -> None:
    result = analyze(make_repo(MODMONOLITH))
    assert result.findings == ()
    assert result.metrics["ci_systems"] == ["github-actions"]
    assert result.metrics["automation"] == "manual"


def test_distributed_monolith_project(make_repo: MakeRepo) -> None:
    result = analyze(make_repo(DISTRIBUTED))
    assert located(result) == [
        (BREAKING_MIGRATION.id, "db/migrations/0003_price_in_cents.sql", 2),
        (BREAKING_MIGRATION.id, "db/migrations/0003_price_in_cents.sql", 3),
    ]
    assert result.metrics["automation"] == "continuous-deployment"
    assert result.metrics["deploy_strategy"] == "rolling"
    evidence = result.metrics["automation_evidence"]
    assert isinstance(evidence, list)
    assert evidence[0].startswith(".github/workflows/deploy.yml:3 ")


def _git(root: Path, *args: str, when: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Ada",
        "GIT_AUTHOR_EMAIL": "ada@example.invalid",
        "GIT_COMMITTER_NAME": "Ada",
        "GIT_COMMITTER_EMAIL": "ada@example.invalid",
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


def test_stale_flags_with_real_git_history(git_repo: Callable[..., Path]) -> None:
    root = git_repo(
        {
            "src/checkout.py": (
                "def pay():\n    if flags.is_enabled('old-checkout'):\n        return 1\n"
            ),
            "migrations/001.sql": "CREATE TABLE t (a int);\n",
        }
    )
    (root / "src/checkout.py").write_text(
        "def pay():\n    if flags.is_enabled('old-checkout'):\n        return 1\n"
        "    if flags.is_enabled('new-checkout'):\n        return 2\n",
        encoding="utf-8",
    )
    _git(root, "add", "-A", when="2026-07-01T00:00:00+00:00")
    _git(
        root,
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "flag",
        when="2026-07-01T00:00:00+00:00",
    )
    result = analyze(root, git=True)
    stale = [f for f in result.findings if f.rule_id == STALE_FLAG.id]
    assert [f.key for f in stale] == ["old-checkout"]
    assert "first seen 2026-01-01" in stale[0].message
    assert result.errors == ()


def _pa(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, modules=("pragmatic_arch.review",))
    return code, out.getvalue()


def test_cli_scan_release_json_and_fail_on(make_repo: MakeRepo) -> None:
    root = make_repo(DISTRIBUTED)
    code, out = _pa(
        "scan", "release", "--path", str(root), "--format", "json", "--now", NOW.isoformat()
    )
    assert code == 0
    envelope = json.loads(out)
    [release] = [r for r in envelope["result"]["results"] if r["analyzer"] == "release"]
    assert release["metrics"]["automation"] == "continuous-deployment"
    assert {f["rule_id"] for f in release["findings"]} == {BREAKING_MIGRATION.id}
    code, _ = _pa(
        "scan", "release", "--path", str(root), "--fail-on", "high", "--now", NOW.isoformat()
    )
    assert code == 1


def test_registry_loads_release_strictly() -> None:
    found, errors = load_analyzers_with_errors(["release"], strict=True)
    assert [spec.name for spec in found] == ["release"]
    assert errors == ()


@pytest.mark.parametrize("name", ["legacy", "modmonolith", "distributed"])
def test_analysis_is_deterministic(make_repo: MakeRepo, tmp_path: Path, name: str) -> None:
    files = {"legacy": LEGACY, "modmonolith": MODMONOLITH, "distributed": DISTRIBUTED}[name]
    first = analyze(make_repo(tmp_path / "a", files))
    second = analyze(make_repo(tmp_path / "b", files))
    assert first == second

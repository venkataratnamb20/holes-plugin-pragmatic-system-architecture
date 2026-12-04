"""Integration tests: the ``modules`` analyzer through the review pipeline and ``pa scan``.

Tiny repositories are written to ``tmp_path``; the test-bed samples and OSS repositories are
used when present (they live outside this repository, so those tests skip elsewhere).
"""

from __future__ import annotations

import io
import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.analyzers.modules import ANALYZER
from pragmatic_arch.core.config import load_config
from pragmatic_arch.core.registry import Context
from pragmatic_arch.review import ReviewOptions, run_review

MakeRepo = Callable[..., Path]
NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)
TESTBED = Path("/home/claude/work/testbed")

PY_REPO = {
    "toolshed/__init__.py": "",
    "toolshed/billing/__init__.py": "",
    "toolshed/billing/api.py": "from toolshed.loans import api as loans\n",
    "toolshed/billing/rates.py": (
        "from toolshed.catalog.infrastructure.repository import Repo  # internal\n"
    ),
    "toolshed/loans/__init__.py": "",
    "toolshed/loans/api.py": "from toolshed.billing import api as billing\n",
    "toolshed/catalog/__init__.py": "",
    "toolshed/catalog/api.py": "",
    "toolshed/catalog/infrastructure/__init__.py": "",
    "toolshed/catalog/infrastructure/repository.py": "class Repo: ...\n",
}


def _modules(root: Path) -> list[tuple[str, str, int | None]]:
    """Return the modules findings of a review, sorted by path and line."""
    report = run_review(
        root,
        load_config(root),
        Context(now=NOW),
        [ANALYZER],
        ReviewOptions(write_cache=False, with_stage=False, with_journey=False),
    )
    found = [
        (f.rule_id, f.location.path if f.location else "", f.location.line if f.location else None)
        for f in report.findings
    ]
    return sorted(found, key=lambda item: (item[1], item[2] or 0, item[0]))


def test_review_pipeline_reports_boundary_and_cycle(make_repo: MakeRepo) -> None:
    root = make_repo(PY_REPO)
    assert _modules(root) == [
        ("MOD-CYCLE", "toolshed/billing/api.py", 1),
        ("MOD-INTERNAL-IMPORT", "toolshed/billing/rates.py", 1),
    ]


def test_inline_suppression_and_declared_modules(make_repo: MakeRepo) -> None:
    files = dict(PY_REPO)
    files["toolshed/billing/rates.py"] = (
        "# pa-ignore[MOD-INTERNAL-IMPORT]: migration in progress\n"
        + files["toolshed/billing/rates.py"]
    )
    files[".pragmatic-arch.json"] = json.dumps(
        {
            "modules": [
                {"name": "billing", "paths": ["toolshed/billing/**"], "allowed_deps": []},
                {"name": "loans", "paths": ["toolshed/loans"], "allowed_deps": ["billing"]},
            ]
        }
    )
    assert _modules(make_repo(files)) == [
        ("MOD-CYCLE", "toolshed/billing/api.py", 1),
        ("MOD-UNDECLARED-DEP", "toolshed/billing/api.py", 1),
    ]


def test_typescript_workspace_and_csharp_projects(make_repo: MakeRepo) -> None:
    files = {
        "packages/billing/package.json": json.dumps({"name": "@shop/billing"}),
        "packages/orders/package.json": json.dumps({"name": "@shop/orders"}),
        "packages/orders/src/index.ts": 'import { r } from "@shop/billing/internal/rates";\n',
        "packages/billing/src/index.ts": "export const x = 1;\n",
        "packages/billing/src/internal/rates.ts": "export const r = 1;\n",
        "src/Modules/Reg/Infra/Reg.Infra.csproj": (
            '<Project><ProjectReference Include="..\\..\\Users\\App\\Users.App.csproj" /></Project>'
        ),
        "src/Modules/Users/App/Users.App.csproj": "<Project/>",
        "src/Modules/Users/App/Create.cs": "namespace Acme.Users.App;\n",
        "src/Modules/Reg/Infra/Gateway.cs": "using Acme.Users.App;\nnamespace Acme.Reg;\n",
    }
    found = _modules(make_repo(files))
    assert found == [
        ("MOD-INTERNAL-IMPORT", "packages/orders/src/index.ts", 1),
        ("MOD-INTERNAL-IMPORT", "src/Modules/Reg/Infra/Gateway.cs", 1),
        ("MOD-INTERNAL-IMPORT", "src/Modules/Reg/Infra/Reg.Infra.csproj", 1),
    ]


def test_pa_scan_modules_json(make_repo: MakeRepo) -> None:
    root = make_repo(PY_REPO)
    out = io.StringIO()
    code = cli.main(
        ["scan", "modules", "--path", str(root), "--format", "json", "--fail-on", "none"],
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == 0
    payload = json.loads(out.getvalue())
    text = json.dumps(payload)
    assert "MOD-CYCLE" in text
    assert "MOD-INTERNAL-IMPORT" in text


def _sample(name: str) -> Path:
    path = TESTBED / name
    if not path.is_dir():
        pytest.skip(f"test bed {name} not available")
    return path


@pytest.mark.slow
def test_modmonolith_sample_recall_and_precision() -> None:
    found = _modules(_sample("samples/modmonolith-py"))
    assert found == [
        ("MOD-INTERNAL-IMPORT", "toolshed/billing/infrastructure/tool_rates.py", 10),
        ("MOD-CYCLE", "toolshed/loans/api.py", 9),
    ]


@pytest.mark.slow
def test_legacy_and_distributed_samples() -> None:
    legacy = _modules(_sample("samples/legacy-bbom-py"))
    assert legacy == [
        ("MOD-CYCLE", "app.py", 13),
        ("MOD-CYCLE", "app.py", 15),
        ("MOD-INTERNAL-IMPORT", "reports.py", 52),
    ]
    distributed = _modules(_sample("samples/distributed-monolith-ts"))
    assert {rule for rule, *_ in distributed} == {"MOD-DOMAIN-IN-BUILDING-BLOCKS"}


@pytest.mark.slow
@pytest.mark.parametrize(
    ("repo", "minimum_modules"),
    [("oss/modular-monolith-with-ddd", 5), ("oss/evolutionary-architecture-by-example", 8)],
)
def test_oss_smoke_runs_fast_without_crashing(repo: str, minimum_modules: int) -> None:
    root = _sample(repo)
    started = time.monotonic()
    report = run_review(
        root,
        load_config(root),
        Context(now=NOW),
        [ANALYZER],
        ReviewOptions(write_cache=False, with_stage=False, with_journey=False),
    )
    assert time.monotonic() - started < 20
    result = report.result("modules")
    assert result is not None
    assert not result.errors
    assert result.metrics["module_count"] >= minimum_modules

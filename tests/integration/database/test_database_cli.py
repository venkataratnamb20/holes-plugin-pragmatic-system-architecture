"""Integration: ``pa scan database`` on small repositories written to disk."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

from pragmatic_arch import cli

MakeRepo = Callable[..., Path]

SHOP = {
    "services/orders/Dockerfile": "FROM node:20\n",
    "services/payments/Dockerfile": "FROM node:20\n",
    "services/orders/package.json": '{"dependencies": {"@shop/models": "*"}}',
    "services/payments/package.json": '{"dependencies": {"@shop/models": "*"}}',
    "common/models/package.json": '{"name": "@shop/models"}',
    "common/models/src/db.ts": "export const pool = new Pool({ connectionString: url });\n",
    "db/migrations/0001.sql": "CREATE TABLE orders (id uuid);\nCREATE TABLE payments (id uuid);\n",
    "services/orders/src/repo.ts": 'const q = "INSERT INTO orders (id) VALUES ($1)";\n',
    "services/payments/src/repo.ts": (
        'const a = "INSERT INTO payments (id) VALUES ($1)";\n'
        "const b = \"UPDATE orders SET status = 'PAID' WHERE id = $1\";\n"
    ),
    "docker-compose.yml": (
        "services:\n"
        "  db:\n    image: postgres:16\n"
        "  orders:\n    build: ./services/orders\n    environment: &env\n"
        "      DATABASE_URL: postgres://shop:s3cr3t-Passw0rd@db:5432/shop\n"
        "  payments:\n    build: ./services/payments\n    environment: *env\n"
    ),
}


def _scan(root: Path) -> dict[str, object]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--format", "json", "scan", "database", "--path", str(root)],
        stdout=out,
        stderr=err,
        modules=("pragmatic_arch.review",),
    )
    assert code == 0, err.getvalue()
    return json.loads(out.getvalue())["result"]


def _findings(result: dict[str, object]) -> list[tuple[str, str, str]]:
    found = []
    for entry in result["results"]:  # type: ignore[union-attr]
        for f in entry["findings"]:
            found.append((f["rule_id"], f["location"]["path"], f["severity"]))
    return sorted(found)


def test_services_sharing_one_database(make_repo: MakeRepo) -> None:
    result = _scan(make_repo(SHOP))
    assert _findings(result) == [
        ("DB-CROSS-MODULE-QUERY", "services/payments/src/repo.ts", "high"),
        ("DB-SHARED-CONNECTION", "common/models/src/db.ts", "high"),
        ("DB-SHARED-CONNECTION", "docker-compose.yml", "high"),
    ]
    assert "s3cr3t-Passw0rd" not in json.dumps(result)


def test_schema_per_module_monolith_is_quiet(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "migrations/catalog/0001.sql": "CREATE TABLE catalog.tools (id int);\n",
            "migrations/loans/0001.sql": "CREATE TABLE loans.loans (id int);\n",
            "shop/catalog/repo.py": 'q = "SELECT * FROM catalog.tools"\n',
            "shop/loans/repo.py": 'q = "SELECT * FROM loans.loans"\n',
        }
    )
    result = _scan(root)
    assert _findings(result) == []
    metrics = next(r["metrics"] for r in result["results"] if r["analyzer"] == "database")
    assert metrics["schema_per_module"] is True

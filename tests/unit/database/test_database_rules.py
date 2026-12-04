"""Behaviour of the ``database`` analyzer rules on small in-memory repositories."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from pragmatic_arch.analyzers.database import ANALYZER, RULES, UNOWNED
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context

CFG = parse_config({})


def _run(
    files: Mapping[str, str],
    ctx: Context,
    modules: Mapping[str, tuple[str, ...]] | None = None,
) -> AnalyzerResult:
    if modules is not None:
        ctx = replace(ctx, facts=StaticFacts(ModuleMap(MappingProxyType(dict(modules)))))
    return ANALYZER(snapshot_from_texts(files), CFG, ctx)


def _ids(result: AnalyzerResult) -> list[tuple[str, str, int | None, Severity]]:
    return [
        (
            f.rule_id,
            f.location.path if f.location else "",
            f.location.line if f.location else None,
            f.severity,
        )
        for f in result.findings
    ]


def _by_rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


def test_spec_shape() -> None:
    assert ANALYZER.name == "database"
    assert ANALYZER.steps == (4, 7)
    assert ANALYZER.requires == ()
    assert {r.id for r in RULES} == {
        "DB-SHARED-TABLE",
        "DB-CROSS-MODULE-QUERY",
        "DB-SHARED-CONNECTION",
        "DB-NO-SCHEMA-PER-MODULE",
    }
    assert all(r.category == "shared-database" for r in RULES)


def test_empty_repository(context: Context) -> None:
    result = _run({}, context)
    assert result.findings == ()
    assert result.metrics == {"tables_by_owner": {}}
    assert result.errors == ()


MODMONO = {
    "src/billing/models.py": (
        "class Invoice(Base):\n"
        '    __tablename__ = "invoices"\n'
        '    __table_args__ = {"schema": "billing"}\n'
    ),
    "src/loans/repo.py": (
        "def overdue(conn):\n"
        '    return conn.execute("SELECT * FROM loans.loans l JOIN billing.invoices i ON 1=1")\n'
        "def own(conn):\n"
        '    return conn.execute("SELECT * FROM loans.loans")\n'
    ),
    "src/loans/models.py": (
        'class Loan(Base):\n    __tablename__ = "loans"\n    __table_args__ = {"schema": "loans"}\n'
    ),
    "tests/test_loans.py": 'conn.execute("SELECT * FROM billing.invoices")\n',
}
MODULES = {"billing": ("src/billing/**",), "loans": ("src/loans/**",)}


def test_cross_module_query_inside_one_unit_is_medium(context: Context) -> None:
    result = _run(MODMONO, context, MODULES)
    assert _ids(result) == [("DB-CROSS-MODULE-QUERY", "src/loans/repo.py", 2, Severity.MEDIUM)]
    finding = result.findings[0]
    assert finding.message == "loans reads table billing.invoices owned by billing."
    assert finding.confidence == "medium"
    assert finding.key == "loans->billing:billing.invoices"
    assert result.metrics == {
        "tables_by_owner": {"billing": ["billing.invoices"], "loans": ["loans.loans"]},
        "schema_per_module": True,
    }


def test_shared_table_and_missing_schema_per_module(context: Context) -> None:
    files = {
        "src/a/models.py": 'class C(Base):\n    __tablename__ = "customers"\n',
        "src/b/schema.sql": "CREATE TABLE customers (id int);\nCREATE TABLE outbox (id int);\n",
        "src/a/outbox.sql": "CREATE TABLE outbox (id int);\n",
    }
    result = _run(files, context, {"a": ("src/a/**",), "b": ("src/b/**",)})
    shared = _by_rule(result, "DB-SHARED-TABLE")
    assert [(f.location.path, f.severity, f.message) for f in shared if f.location] == [
        ("src/a/models.py", Severity.MEDIUM, "Table customers is declared by a, b.")
    ]
    info = _by_rule(result, "DB-NO-SCHEMA-PER-MODULE")
    assert len(info) == 1
    assert info[0].severity == Severity.INFO
    assert info[0].message == "Modules without a schema of their own: a, b."
    assert result.metrics["schema_per_module"] is False


def test_schema_named_directories_act_as_modules(context: Context) -> None:
    files = {
        "migrations/catalog/0001.sql": "CREATE TABLE catalog.tools (id int);\n",
        "migrations/loans/0001.sql": "CREATE TABLE loans.loans (id int);\n",
        "app/loans/repo.py": 'q = "SELECT * FROM loans.loans l JOIN catalog.tools t ON 1=1"\n',
        "app/catalog/repo.py": 'q = "SELECT * FROM catalog.tools"\n',
        "app/shared/db.py": 'q = "SELECT * FROM catalog.tools"\n',
    }
    result = _run(files, context)
    assert _ids(result) == [("DB-CROSS-MODULE-QUERY", "app/loans/repo.py", 1, Severity.MEDIUM)]
    assert result.metrics["tables_by_owner"] == {
        "catalog": ["catalog.tools"],
        "loans": ["loans.loans"],
    }


def test_single_schema_directory_is_not_enough(context: Context) -> None:
    files = {
        "migrations/catalog/0001.sql": "CREATE TABLE catalog.tools (id int);\n",
        "app/loans/repo.py": 'q = "SELECT * FROM catalog.tools"\n',
    }
    result = _run(files, context)
    assert result.findings == ()
    assert result.metrics == {"tables_by_owner": {UNOWNED: ["catalog.tools"]}}


SERVICES = {
    "services/orders/Dockerfile": "FROM node\n",
    "services/inventory/Dockerfile": "FROM node\n",
    "services/payments/Dockerfile": "FROM node\n",
    "services/orders/package.json": (
        '{"name": "@shop/orders", "dependencies": {"@shop/models": "*"}}'
    ),
    "services/inventory/package.json": '{"dependencies": {"@shop/models": "*"}}',
    "services/payments/package.json": '{"dependencies": {"express": "*"}}',
    "common/models/package.json": '{"name": "@shop/models"}',
    "common/models/src/db.ts": "export const pool = new Pool({ connectionString: url });\n",
    "common/models/src/other.ts": "export const again = new Pool({});\n",
    "db/migrations/0001.sql": (
        "CREATE TABLE products (sku text);\n"
        "CREATE TABLE orders (id uuid);\n"
        "CREATE TABLE order_lines (id uuid);\n"
        "CREATE TABLE reservations (id uuid);\n"
        "CREATE TABLE processed_messages (id text);\n"
        "CREATE TABLE audit (id int);\n"
    ),
    "services/orders/src/repo.ts": (
        'const a = "SELECT sku FROM products WHERE active";\n'
        "const b = `INSERT INTO orders (id) VALUES ($1)`;\n"
        'const c = "INSERT INTO order_lines (id) VALUES ($1)";\n'
    ),
    "services/inventory/src/repo.ts": (
        'const a = "UPDATE products SET reserved = 1";\n'
        'const b = "INSERT INTO reservations (id) VALUES (1)";\n'
        'const c = "INSERT INTO processed_messages (id) VALUES (1)";\n'
        'const d = "SELECT * FROM audit";\n'
    ),
    "services/payments/src/repo.ts": (
        "const a = \"UPDATE orders SET status = 'PAID' WHERE id = $1\";\n"
        'const b = "INSERT INTO audit (id) VALUES (1)";\n'
        'const c = "SELECT * FROM products";\n'
    ),
    "docker-compose.yml": (
        "services:\n"
        "  postgres:\n"
        "    image: postgres:16\n"
        "    environment:\n"
        "      URL: postgres://u:pw@postgres:5432/shop\n"
        "  orders:\n"
        "    build: { context: ., dockerfile: services/orders/Dockerfile }\n"
        "    environment: &env\n"
        "      DATABASE_URL: postgres://shop:hunter2-secret-value@postgres:5432/shop\n"
        "  inventory:\n"
        "    build: { context: ., dockerfile: services/inventory/Dockerfile }\n"
        "    environment: *env\n"
        "  payments:\n"
        "    build: { context: ., dockerfile: services/payments/Dockerfile }\n"
        "    environment:\n"
        "      DATABASE_URL: postgres://shop@postgres:5432/payments\n"
    ),
    "k8s/inventory.yaml": (
        "kind: Deployment\nmetadata:\n  name: inventory\nspec:\n  containers:\n"
        "    - env:\n"
        "        - name: DATABASE_URL\n"
        "          valueFrom:\n"
        "            secretKeyRef: { name: shop-db, key: url }\n"
        "        - name: API_KEY\n"
        "          valueFrom:\n"
        "            secretKeyRef: { name: shop-db, key: api }\n"
    ),
    "k8s/orders.yaml": (
        "kind: Deployment\nmetadata:\n  name: orders\nspec:\n  containers:\n"
        "    - env:\n"
        "        - name: DB_URL\n"
        "          valueFrom:\n"
        "            secretKeyRef:\n"
        "              name: shop-db\n"
        "              key: url\n"
    ),
    ".env.example": "DATABASE_URL=postgres://u@localhost:5432/shop\n",
    "README.md": "postgres://u@postgres:5432/shop\n",
}


def test_services_sharing_one_database(context: Context) -> None:
    result = _run(SERVICES, context)
    cross = _by_rule(result, "DB-CROSS-MODULE-QUERY")
    assert [(f.location.path, f.location.line, f.key) for f in cross if f.location] == [
        ("services/inventory/src/repo.ts", 4, "inventory->payments:audit"),
        ("services/orders/src/repo.ts", 1, "orders->inventory:products"),
        ("services/payments/src/repo.ts", 1, "payments->orders:orders"),
        ("services/payments/src/repo.ts", 3, "payments->inventory:products"),
    ]
    assert {f.severity for f in cross} == {Severity.HIGH}
    assert cross[2].message == (
        "payments writes table orders owned by orders (owner inferred) in another deployment unit."
    )
    shared = _by_rule(result, "DB-SHARED-CONNECTION")
    summary = [(f.location.path, f.location.line, f.key) for f in shared if f.location]
    assert summary == [
        ("common/models/src/db.ts", 1, "shared-client:common/models"),
        ("docker-compose.yml", 9, "postgres:5432/shop"),
        ("k8s/inventory.yaml", 9, "k8s-secret:shop-db/url"),
    ]
    assert "hunter2" not in shared[1].evidence
    assert shared[0].confidence == "medium"
    assert shared[0].message == (
        "Shared library common/models opens the database for inventory, orders."
    )
    assert shared[1].message == (
        "Deployment units inventory, orders all use database postgres:5432/shop."
    )
    assert result.metrics["tables_by_owner"] == {
        "inventory": ["products", "reservations"],
        "orders": ["order_lines", "orders"],
        "payments": ["audit"],
        UNOWNED: ["processed_messages"],
    }
    assert "schema_per_module" not in result.metrics


def test_shared_table_across_units_needs_a_shared_database(context: Context) -> None:
    files = {
        "a/Dockerfile": "FROM x\n",
        "b/Dockerfile": "FROM x\n",
        "a/schema.sql": "CREATE TABLE users (id int);\n",
        "b/schema.sql": "CREATE TABLE users (id int);\n",
    }
    assert _run(files, context).findings == ()
    files["a/.env"] = "DATABASE_URL=postgres://h/app\n"
    files["b/.env"] = "DATABASE_URL=postgres://h/app\n"
    result = _run(files, context)
    assert _ids(result) == [
        ("DB-SHARED-CONNECTION", "a/.env", 1, Severity.HIGH),
        ("DB-SHARED-TABLE", "a/schema.sql", 1, Severity.HIGH),
    ]


def test_schema_affinity_links_raw_sql_to_another_service(context: Context) -> None:
    files = {
        "src/Ordering.API/Ordering.API.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        "src/OrderProcessor/OrderProcessor.csproj": '<Project Sdk="Microsoft.NET.Sdk.Worker"/>',
        "src/Ordering.Infrastructure/OrderingContext.cs": (
            "class OrderingContext : DbContext {\n"
            "  public DbSet<Order> Orders { get; set; }\n"
            '  void M(ModelBuilder b) => b.HasDefaultSchema("ordering");\n}\n'
        ),
        "src/OrderProcessor/Repo.cs": (
            'cmd.CommandText = """\n    SELECT "Id"\n    FROM ordering.orders\n    """;\n'
        ),
    }
    result = _run(files, context)
    assert _ids(result) == [
        ("DB-CROSS-MODULE-QUERY", "src/OrderProcessor/Repo.cs", 3, Severity.HIGH)
    ]
    assert result.findings[0].message == (
        "OrderProcessor reads table ordering.orders owned by Ordering.API (owner inferred) "
        "in another deployment unit."
    )


def test_declared_owner_and_ambiguous_tables(context: Context) -> None:
    files = {
        "src/a/schema.sql": "CREATE TABLE items (id int);\nCREATE TABLE a_only (id int);\n",
        "src/b/schema.sql": "CREATE TABLE items (id int);\n",
        "src/c/repo.py": (
            'x = "SELECT * FROM items"\n'
            'y = "SELECT * FROM a_only"\n'
            'z = "SELECT * FROM unknown_table"\n'
            'w = "SELECT * FROM outbox"\n'
        ),
        "src/a/repo.py": 'x = "SELECT * FROM items"\n',
    }
    result = _run(files, context, {"a": ("src/a/**",), "b": ("src/b/**",), "c": ("src/c/**",)})
    cross = _by_rule(result, "DB-CROSS-MODULE-QUERY")
    assert [(f.location.path, f.location.line, f.message) for f in cross if f.location] == [
        ("src/c/repo.py", 2, "c reads table a_only owned by a.")
    ]


def test_sole_writer_and_affinity_inference(context: Context) -> None:
    files = {
        "db/schema.sql": "CREATE TABLE ledger (id int);\nCREATE TABLE billing_runs (id int);\n",
        "src/payments/repo.py": 'x = "INSERT INTO ledger (id) VALUES (1)"\n',
        "src/reports/repo.py": 'x = "SELECT * FROM ledger"\ny = "SELECT * FROM billing_runs"\n',
        "src/billing/repo.py": 'x = "SELECT 1"\n',
    }
    mods = {
        "payments": ("src/payments/**",),
        "reports": ("src/reports/**",),
        "billing": ("src/billing/**",),
    }
    result = _run(files, context, mods)
    messages = [f.message for f in _by_rule(result, "DB-CROSS-MODULE-QUERY")]
    assert messages == [
        "reports reads table ledger owned by payments (owner inferred).",
        "reports reads table billing_runs owned by billing (owner inferred).",
    ]


def test_deployment_results_are_reused(context: Context) -> None:
    deployment = AnalyzerResult(
        "deployment",
        (),
        {
            "deployables": [
                {"name": "a", "kind": "dockerfile", "path": "a/Dockerfile"},
                {"name": "b", "kind": "dotnet", "path": "b/B.csproj"},
                {"name": "k", "kind": "k8s", "path": "k8s/k.yaml"},
                "junk",
                {"name": 3},
            ]
        },
    )
    ctx = replace(context, results=MappingProxyType({"deployment": deployment}))
    files = {
        "a/.env": "DATABASE_URL=postgres://h/app\n",
        "b/appsettings.json": '{"ConnectionStrings": {"Db": "Host=h;Database=app"}}',
        "c/.env": "DATABASE_URL=postgres://h/app\n",
    }
    result = _run(files, ctx)
    assert [f.message for f in result.findings] == ["Deployment units a, b all use database h/app."]
    empty = AnalyzerResult("deployment", (), {"deployables": []})
    ctx = replace(context, results=MappingProxyType({"deployment": empty}))
    assert _run(files, ctx).findings == ()


def test_deadline_makes_the_result_partial(context: Context) -> None:
    ctx = replace(context, deadline=0.0, clock=lambda: 1.0)
    result = _run({"a.sql": "CREATE TABLE t (id int);\n"}, ctx)
    assert result.metrics["partial"] is True
    assert result.errors == ("stopped at the deadline; results are partial",)

"""Unit tests for the declaration and reference extractors of ``analyzers.database``."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.database import (
    TableDecl,
    extract_declarations,
    extract_references,
    is_test_path,
    name_tokens,
    singular,
    snake_case,
    sql_table_refs,
    string_literals,
)

# --- lexer -------------------------------------------------------------------------------


def test_string_literals_python_keeps_values_and_lines() -> None:
    text = 'x = 1  # "not a string"\ny = "SELECT a FROM t"\nz = """\nmulti\n"""\n'
    found = string_literals(text, "python")
    assert [(lit.value, lit.line) for lit in found] == [
        ("SELECT a FROM t", 2),
        ("\nmulti\n", 3),
    ]


def test_string_literals_clike_skips_comments_and_handles_templates() -> None:
    text = (
        '// "ignored"\n/* "also ignored" */\nconst a = `INSERT INTO t\n VALUES (${x})`;\n'
        'const b = \'it\\\'s\';\nvar c = """\nSELECT 1\n""";\n'
    )
    found = string_literals(text, "typescript")
    assert [lit.value for lit in found] == [
        "INSERT INTO t\n VALUES (${x})",
        "it\\'s",
        "\nSELECT 1\n",
    ]
    assert found[0].line == 3
    assert found[2].line == 6


def test_string_literals_ignores_other_languages() -> None:
    assert string_literals("a: 'b'", "yaml") == ()


# --- helpers -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("orders", "order"),
        ("categories", "category"),
        ("boxes", "box"),
        ("classes", "class"),
        ("status", "status"),
        ("glass", "glass"),
        ("s", "s"),
        ("data", "data"),
    ],
)
def test_singular(word: str, expected: str) -> None:
    assert singular(word) == expected


def test_name_tokens_and_snake_case() -> None:
    assert name_tokens("Ordering.API") == ("ordering", "api")
    assert name_tokens("order_lines") == ("order", "line")
    assert snake_case("OrderLine") == "order_line"
    assert snake_case("HTTPRequestLog") == "http_request_log"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/test_a.py", True),
        ("src/app/test_models.py", True),
        ("src/app/models_test.go", True),
        ("src/web/order.spec.ts", True),
        ("src/web/order.test.js", True),
        ("src/Ordering.UnitTests/Foo.cs", True),
        ("src/main/java/OrderTest.java", True),
        ("src/app/fixtures/data.sql", True),
        ("src/app/models.py", False),
        ("src/contest/models.py", False),
    ],
)
def test_is_test_path(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected


# --- SQL references ----------------------------------------------------------------------


def test_sql_table_refs_reads_and_writes() -> None:
    sql = (
        "SELECT * FROM orders o JOIN catalog.tools t ON t.id = o.tool; "
        'INSERT INTO "billing"."invoices" (a) VALUES (1); '
        "UPDATE [dbo].[Stock] SET n = 1; DELETE FROM reservations WHERE id = 1; "
        "ALTER TABLE x ADD y INT REFERENCES members(id)"
    )
    refs = [(r.schema, r.name, r.write) for r in sql_table_refs(sql)]
    assert refs == [
        (None, "orders", False),
        ("catalog", "tools", False),
        ("billing", "invoices", True),
        ("dbo", "stock", True),
        (None, "reservations", True),
        (None, "members", False),
    ]


def test_sql_table_refs_ignores_keywords_functions_and_placeholders() -> None:
    sql = (
        "SELECT EXTRACT(EPOCH FROM orders.created_at) FROM (SELECT 1) s "
        "WHERE x IN (SELECT id FROM lateral_t) FOR UPDATE; "
        "INSERT INTO t (a) VALUES (1) ON CONFLICT (a) DO UPDATE SET a = 1; "
        "SELECT * FROM ${table}; SELECT * FROM a.b.c"
    )
    refs = [(r.schema, r.name) for r in sql_table_refs(sql)]
    assert refs == [(None, "lateral_t"), (None, "t"), ("b", "c")]


# --- declarations ------------------------------------------------------------------------


def _decls(path: str, text: str, language: str) -> list[tuple[str | None, str, str]]:
    tables, _ = extract_declarations(path, text, language)
    return [(t.schema, t.name, t.strategy) for t in tables]


def test_sql_create_table_and_schema() -> None:
    text = (
        "-- CREATE TABLE commented (a int);\n"
        "CREATE SCHEMA IF NOT EXISTS billing;\n"
        "CREATE TABLE billing.invoices (id int);\n"
        'create table if not exists "Customers" (id int);\n'
        "CREATE TEMPORARY TABLE scratch (id int);\n"
        "CREATE OR REPLACE TABLE dw.sales.facts (id int);\n"
    )
    tables, schemas = extract_declarations("db/001.sql", text, "sql")
    assert [(t.schema, t.name, t.line) for t in tables] == [
        ("billing", "invoices", 3),
        (None, "customers", 4),
        ("sales", "facts", 6),
    ]
    assert [(s.name, s.line) for s in schemas] == [("billing", 2)]
    assert tables[0].evidence == "CREATE TABLE billing.invoices (id int);"


def test_sql_in_code_literals_declares_tables() -> None:
    text = 'conn.execute("CREATE TABLE IF NOT EXISTS loans.loans (id INTEGER)")\n'
    text += 'conn.execute(f"CREATE TABLE IF NOT EXISTS {schema}.migrations (v TEXT)")\n'
    assert _decls("app/db.py", text, "python") == [("loans", "loans", "sql")]


def test_sqlalchemy_declarative_table_and_alembic() -> None:
    text = (
        "from sqlalchemy import Table, MetaData\n"
        "class Invoice(Base):\n"
        '    __tablename__ = "invoices"\n'
        '    __table_args__ = {"schema": "billing"}\n'
        "class Line(Base):\n"
        "    __tablename__: str = 'lines'\n"
        "class Other(SQLModel, table=True):\n"
        "    id: int\n"
        'tools = Table("tools", metadata, Column("id"), schema="catalog")\n'
        'op.create_table("members", sa.Column("id"))\n'
    )
    assert _decls("billing/models.py", text, "python") == [
        ("billing", "invoices", "sqlalchemy"),
        (None, "lines", "sqlalchemy"),
        (None, "other", "sqlalchemy"),
        ("catalog", "tools", "sqlalchemy"),
        (None, "members", "sqlalchemy"),
    ]


def test_sqlalchemy_metadata_default_schema() -> None:
    text = 'metadata = MetaData(schema="loans")\nclass Loan(Base):\n    __tablename__ = "loans"\n'
    assert _decls("loans/models.py", text, "python") == [("loans", "loans", "sqlalchemy")]


def test_django_models() -> None:
    text = (
        "from django.db import models\n"
        "class Invoice(models.Model):\n"
        "    total = models.IntegerField()\n"
        "class Base(models.Model):\n"
        "    class Meta:\n"
        "        abstract = True\n"
        "class Payment(models.Model):\n"
        "    class Meta:\n"
        "        db_table = 'billing_payment_log'\n"
        "class Quoted(models.Model):\n"
        "    class Meta:\n"
        '        db_table = \'"billing"."quoted"\'\n'
    )
    assert _decls("shop/billing/models.py", text, "python") == [
        (None, "billing_invoice", "django"),
        (None, "billing_payment_log", "django"),
        ("billing", "quoted", "django"),
    ]
    assert _decls("shop/billing/models/invoice.py", text, "python")[0] == (
        None,
        "billing_invoice",
        "django",
    )


def test_jpa_entities() -> None:
    text = (
        "@Entity\n"
        '@Table(name = "invoices", schema = "billing")\n'
        "public class Invoice {}\n"
        '@Table(schema = "loans")\n@Entity\nclass LoanRecord {}\n'
        '@Entity(name = "members")\npublic class Member {}\n'
        "@Entity\nclass Tool(val id: Long)\n"
    )
    assert _decls("src/main/java/Invoice.java", text, "java") == [
        ("billing", "invoices", "jpa"),
        ("loans", "loan_record", "jpa"),
        (None, "members", "jpa"),
        (None, "tool", "jpa"),
    ]


def test_ef_core_mappings_and_default_schema() -> None:
    text = (
        "public class OrderingContext : DbContext {\n"
        "  public DbSet<Order> Orders { get; set; }\n"
        "  protected override void OnModelCreating(ModelBuilder b)\n"
        '  { b.HasDefaultSchema("ordering"); }\n'
        "}\n"
        'builder.ToTable("buyers");\n'
        'b.ToTable("cardtypes", "ordering");\n'
        'b.ToTable("audit", schema: "logs");\n'
        '[Table("legacy", Schema = "old")]\n'
        'migrationBuilder.EnsureSchema(name: "ordering");\n'
        'migrationBuilder.CreateTable(name: "requests", schema: "ordering", columns: x);\n'
    )
    tables, schemas = extract_declarations("src/Ordering/OrderingContext.cs", text, "csharp")
    assert [(t.schema, t.name) for t in tables] == [
        ("ordering", "orders"),
        ("ordering", "buyers"),
        ("ordering", "cardtypes"),
        ("logs", "audit"),
        ("old", "legacy"),
        ("ordering", "requests"),
    ]
    assert sorted({s.name for s in schemas}) == ["ordering"]


def test_typeorm_and_js_orms() -> None:
    text = (
        '@Entity("orders")\nexport class Order {}\n'
        '@Entity({ name: "lines", schema: "sales" })\nexport class Line {}\n'
        "@Entity()\nexport class StockItem {}\n"
        "@Entity\nclass Bare {}\n"
        'sequelize.define("users", {});\n'
        "Model.init({}, { sequelize, tableName: 'carts' });\n"
        "knex.schema.withSchema('crm').createTable('leads', (t) => {});\n"
        'export const tools = pgTable("tools", {});\n'
    )
    assert _decls("src/entities.ts", text, "typescript") == [
        (None, "orders", "js-orm"),
        ("sales", "lines", "js-orm"),
        (None, "stock_item", "js-orm"),
        (None, "bare", "js-orm"),
        (None, "users", "js-orm"),
        (None, "carts", "js-orm"),
        ("crm", "leads", "js-orm"),
        (None, "tools", "js-orm"),
    ]


def test_prisma_models() -> None:
    text = (
        'model Order {\n  id Int @id\n  @@map("orders")\n  @@schema("sales")\n}\n'
        "model Customer {\n  id Int @id\n}\n"
    )
    assert _decls("prisma/schema.prisma", text, "other") == [
        ("sales", "orders", "prisma"),
        (None, "Customer".lower(), "prisma"),
    ]


def test_gorm_table_name() -> None:
    text = 'func (Order) TableName() string {\n\treturn "shop_orders"\n}\n'
    assert _decls("internal/order.go", text, "go") == [(None, "shop_orders", "gorm")]


def test_unrelated_files_declare_nothing() -> None:
    assert extract_declarations("README.md", "CREATE TABLE x", "markdown") == ((), ())
    assert extract_declarations("a.py", "x = 1\n", "python") == ((), ())


# --- references ----------------------------------------------------------------------------


def test_extract_references_from_code_literals() -> None:
    text = (
        "def overdue(conn):\n"
        "    return conn.execute(\n"
        '        "SELECT l.id, t.name"\n'
        '        " FROM loans.loans AS l"\n'
        '        " JOIN catalog.tools AS t ON t.id = l.tool_id"\n'
        "    )\n"
        'MSG = "Removed from cart"\n'
        "def lower(c):\n"
        "    c.execute('update stock set n = 1')\n"
    )
    refs = extract_references("loans/repo.py", text, "python")
    assert [(r.schema, r.name, r.line, r.write) for r in refs] == [
        ("loans", "loans", 4, False),
        ("catalog", "tools", 5, False),
        (None, "stock", 9, True),
    ]
    assert refs[1].evidence == '" JOIN catalog.tools AS t ON t.id = l.tool_id"'


def test_extract_references_from_sql_files_and_orm_foreign_keys() -> None:
    sql = "-- FROM ignored\nCREATE TABLE a (b_id INT REFERENCES billing.invoices(id));\n"
    refs = extract_references("loans/001.sql", sql, "sql")
    assert [(r.schema, r.name, r.line) for r in refs] == [("billing", "invoices", 2)]
    py = 'tool_id = Column(ForeignKey("catalog.tools.id"))\nm = ForeignKey("members.id")\n'
    refs = extract_references("loans/models.py", py, "python")
    assert [(r.schema, r.name) for r in refs] == [("catalog", "tools"), (None, "members")]


def test_extract_references_skips_non_code() -> None:
    assert extract_references("docs/a.md", "SELECT * FROM t", "markdown") == ()
    assert extract_references("a.py", "x = 'nothing here'\n", "python") == ()


def test_table_decl_key() -> None:
    decl = TableDecl("t", "s", "a.sql", 1, "sql", "")
    assert decl.key == "s.t"
    assert TableDecl("t", None, "a.sql", 1, "sql", "").key == "t"

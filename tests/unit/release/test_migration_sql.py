"""Unit tests for the release analyzer's migration paths and raw-SQL migration lint."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.release import (
    BREAKING_MIGRATION,
    is_migration_path,
    is_test_path,
    lint_migration,
    migration_ops,
    split_actions,
)
from pragmatic_arch.core.model import Severity


def kinds(path: str, text: str) -> list[tuple[str, str]]:
    return [(op.kind, op.target) for op in migration_ops(path, text)]


@pytest.mark.parametrize(
    "path",
    [
        "migrations/004_rename.sql",
        "db/migrations/0003_price.sql",
        "src/main/resources/db/migration/V2__drop.sql",
        "V3_1__rename_things.sql",
        "db/migrate/20240101_remove_email.rb",
        "backend/app/alembic/versions/abc_add.py",
        "app/migrations/0002_auto.py",
        "src/Ordering/Migrations/20240106_UseEnum.cs",
        "prisma/migrations/20240101_init/migration.sql",
        "db/changelog/db.changelog-master.xml",
        "liquibase/changelog-1.0.yaml",
        "database/migrations/2024_01_01_drop.php",
        "src/migration/1700000-Drop.ts",
        "migrations/20240101.up.sql",
    ],
)
def test_migration_paths_are_recognised(path: str) -> None:
    assert is_migration_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "app.py",
        "docs/migrations/notes.md",
        "src/Migrations/20240106_UseEnum.Designer.cs",
        "src/Migrations/OrderingContextModelSnapshot.cs",
        "alembic/env.py",
        "app/migrations/__init__.py",
        "migrations/20240101.down.sql",
        "migrations/0001/down.sql",
        "db/migration/U2__undo.sql",
        "tests/fixtures/migrations/001.sql",
        "src/App.Tests/Migrations/001.sql",
        "CHANGELOG.md",
        "config/settings.yaml",
        "Makefile",
    ],
)
def test_non_migration_paths_are_rejected(path: str) -> None:
    assert not is_migration_path(path)
    assert lint_migration(path, "ALTER TABLE t DROP COLUMN c;") == ()


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/unit/test_a.py", True),
        ("src/Shop.UnitTests/Foo.cs", True),
        ("pkg/a_test.go", True),
        ("web/app.spec.ts", True),
        ("src/OrderTests.cs", True),
        ("spec/models/user_spec.rb", True),
        ("src/app.py", False),
        ("src/latest.py", False),
    ],
)
def test_is_test_path(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected


def test_split_actions_respects_parentheses_and_quotes() -> None:
    body = " ADD a NUMERIC(8, 2) DEFAULT ',', DROP COLUMN b"
    parts = split_actions(body)
    assert [p.strip() for _, p in parts] == ["ADD a NUMERIC(8, 2) DEFAULT ','", "DROP COLUMN b"]
    assert all(body[o : o + len(t)] == t for o, t in parts)
    assert split_actions(")") == [(0, ")")]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (
            "ALTER TABLE owners RENAME COLUMN phone TO mobile_phone;",
            [("rename-column", "owners.phone")],
        ),
        ("ALTER TABLE t RENAME c TO d;", [("rename-column", "t.c")]),
        ("ALTER TABLE t RENAME TO u;", [("rename-table", "t")]),
        ("ALTER TABLE t DROP COLUMN IF EXISTS c;", [("drop-column", "t.c")]),
        ('ALTER TABLE "User" DROP COLUMN "name";', [("drop-column", "User.name")]),
        ("ALTER TABLE t DROP c;", [("drop-column", "t.c")]),
        ("ALTER TABLE t DROP CONSTRAINT fk;", []),
        (
            "ALTER TABLE t ALTER COLUMN c TYPE INTEGER USING (c * 100)::INTEGER;",
            [("change-type", "t.c")],
        ),
        ("ALTER TABLE t ALTER c SET DATA TYPE text;", [("change-type", "t.c")]),
        ("ALTER TABLE t ALTER COLUMN c SET NOT NULL;", [("set-not-null", "t.c")]),
        ("ALTER TABLE t ALTER COLUMN c SET DEFAULT 1;", []),
        ("ALTER TABLE t ALTER COLUMN c DROP NOT NULL;", []),
        ("ALTER TABLE t ALTER c TYPE;", [("change-type", "t.c")]),
        ("ALTER TABLE t ALTER c whatever;", []),
        (
            "ALTER TABLE [m].[C]\nALTER COLUMN [EditDate] DATETIME\n",
            [("change-type", "m.C.EditDate")],
        ),
        ("ALTER TABLE t MODIFY COLUMN c VARCHAR(10);", [("change-type", "t.c")]),
        ("ALTER TABLE t CHANGE COLUMN a b INT;", [("rename-column", "t.a")]),
        ("ALTER TABLE t CHANGE a a BIGINT;", [("change-type", "t.a")]),
        ("ALTER TABLE t ADD COLUMN c INT NOT NULL;", [("add-not-null", "t.c")]),
        (
            "ALTER TABLE s.T ADD [PayerId] UNIQUEIDENTIFIER NOT NULL",
            [("add-not-null", "s.T.PayerId")],
        ),
        ("ALTER TABLE t ADD COLUMN c BOOLEAN NOT NULL DEFAULT FALSE;", []),
        ("ALTER TABLE t ADD COLUMN c TEXT;", []),
        ("ALTER TABLE t ADD CONSTRAINT c CHECK (x IS NOT NULL);", []),
        ("ALTER TABLE t ADD COLUMN id BIGSERIAL NOT NULL;", []),
        ("CREATE TABLE t (a int);\nALTER TABLE t ADD COLUMN c INT NOT NULL;", []),
        (
            "ALTER TABLE products\n    DROP COLUMN a,\n    ADD COLUMN b NUMERIC(8, 2) NOT NULL;",
            [("drop-column", "products.a"), ("add-not-null", "products.b")],
        ),
        ("DROP TABLE IF EXISTS legacy_orders;", [("drop-table", "legacy_orders")]),
        ("DROP TABLE x;\nCREATE TABLE x (a int);", []),
        ("RENAME TABLE a TO b;", [("rename-table", "a")]),
        ("EXEC sp_rename 'dbo.T.old', 'new', 'COLUMN';", [("rename-column", "dbo.T.old")]),
        ("EXEC sp_rename 'dbo.T', 'U';", [("rename-table", "dbo.T")]),
        ("EXEC sp_rename @objname;", [("rename-table", "?")]),
        ("ALTER TABLE t DROP COLUMN a\nGO\nALTER TABLE u ADD b INT NULL", [("drop-column", "t.a")]),
        ("ALTER TABLE t DROP COLUMN a\n\nINSERT INTO x VALUES (1)", [("drop-column", "t.a")]),
        ("ALTER TABLE t DROP COLUMN a", [("drop-column", "t.a")]),
    ],
)
def test_sql_operations(sql: str, expected: list[tuple[str, str]]) -> None:
    assert kinds("migrations/001.sql", sql) == expected


def test_compatible_expand_steps_are_not_flagged() -> None:
    expand = (
        "-- Nullable so that the previous release keeps working.\n"
        "ALTER TABLE loans.loans ADD COLUMN returned_condition TEXT;\n"
        "CREATE TABLE billing.invoices (id INTEGER NOT NULL);\n"
        "ALTER TABLE appointments ADD COLUMN booked_online BOOLEAN NOT NULL DEFAULT FALSE;\n"
    )
    assert lint_migration("migrations/loans/0002_add.sql", expand) == ()


def test_comments_and_down_sections_are_ignored() -> None:
    sql = (
        "-- ALTER TABLE t DROP COLUMN in_comment;\n"
        "/* ALTER TABLE t DROP COLUMN in_block; */\n"
        "-- +goose Up\n"
        "ALTER TABLE t ADD COLUMN c TEXT;\n"
        "-- +goose Down\n"
        "ALTER TABLE t DROP COLUMN c;\n"
    )
    assert kinds("migrations/0001_x.sql", sql) == []
    assert kinds("migrations/2.sql", "-- migrate:down\nDROP TABLE t;") == []


def test_lint_migration_builds_book_grounded_findings() -> None:
    text = (
        "-- note\nALTER TABLE products ALTER COLUMN unit_price TYPE INTEGER;\n"
        "ALTER TABLE products RENAME COLUMN unit_price TO price_cents;\n"
    )
    found = lint_migration("db\\migrations\\0003_price.sql", text)
    assert [(f.location.line, f.severity) for f in found if f.location] == [
        (2, Severity.MEDIUM),
        (3, Severity.HIGH),
    ]
    rename = found[1]
    assert rename.rule_id == BREAKING_MIGRATION.id
    assert rename.category == "breaking-migration"
    assert rename.location is not None
    assert rename.location.path == "db/migrations/0003_price.sql"
    assert rename.key == "rename-column:products.unit_price"
    assert rename.evidence.startswith("ALTER TABLE products RENAME COLUMN")
    assert "parallel change" in rename.remedy
    assert "expand/contract" in rename.remedy
    assert "renames column products.unit_price" in rename.message
    assert "three releases" in found[0].remedy


def test_every_kind_has_its_own_remedy() -> None:
    sql = (
        "ALTER TABLE a DROP COLUMN b;\nDROP TABLE c;\nALTER TABLE d RENAME COLUMN e TO f;\n"
        "ALTER TABLE g RENAME TO h;\nALTER TABLE i ALTER COLUMN j TYPE int;\n"
        "ALTER TABLE k ALTER COLUMN l SET NOT NULL;\nALTER TABLE m ADD n INT NOT NULL;\n"
    )
    found = lint_migration("migrations/9.sql", sql)
    assert len(found) == 7
    assert len({f.remedy for f in found}) == 7
    assert {f.severity for f in found} == {Severity.HIGH, Severity.MEDIUM}

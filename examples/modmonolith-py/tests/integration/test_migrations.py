import pytest

from toolshed.shared import db

pytestmark = pytest.mark.integration


def test_every_module_schema_gets_its_tables():
    conn = db.connect()
    applied = db.migrate(conn)
    assert "loans/0002_add_returned_condition.sql" in applied
    for schema, table in [
        ("catalog", "tools"),
        ("loans", "loans"),
        ("billing", "invoices"),
        ("notifications", "outbox"),
    ]:
        names = {r[0] for r in conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table'")}
        assert table in names


def test_migrate_is_idempotent(conn):
    assert db.migrate(conn) == []

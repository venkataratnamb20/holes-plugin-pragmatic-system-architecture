"""SQLite connection factory and per-module migration runner.

Each business module owns a schema (ADR-0003). SQLite has no schemas, so every module schema is an
attached database. Tables are therefore always addressed as ``<schema>.<table>``, exactly as they
would be on PostgreSQL.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MODULE_SCHEMAS: tuple[str, ...] = ("catalog", "loans", "billing", "notifications")
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def connect(data_dir: Path | None = None) -> sqlite3.Connection:
    """Open a connection with one attached database per module schema.

    With ``data_dir=None`` every schema lives in memory, which is what the tests use.
    """
    conn = sqlite3.connect(":memory:" if data_dir is None else str(data_dir / "main.db"))
    conn.row_factory = sqlite3.Row
    for schema in MODULE_SCHEMAS:
        target = ":memory:" if data_dir is None else str(data_dir / f"{schema}.db")
        conn.execute("ATTACH DATABASE ? AS " + schema, (target,))
    return conn


def migrate(conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations schema by schema; return the ones applied in this run."""
    applied: list[str] = []
    for schema in MODULE_SCHEMAS:
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {schema}.schema_migrations (version TEXT PRIMARY KEY)"
        )
        done = {row[0] for row in conn.execute(f"SELECT version FROM {schema}.schema_migrations")}
        for sql_file in sorted((migrations_dir / schema).glob("*.sql")):
            if sql_file.stem in done:
                continue
            conn.executescript(sql_file.read_text(encoding="utf-8"))
            conn.execute(
                f"INSERT INTO {schema}.schema_migrations (version) VALUES (?)", (sql_file.stem,)
            )
            applied.append(f"{schema}/{sql_file.name}")
    conn.commit()
    return applied

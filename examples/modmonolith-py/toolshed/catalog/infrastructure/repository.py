"""SQLite persistence for catalog tools. Only touches the ``catalog`` schema."""

from __future__ import annotations

import sqlite3

from toolshed.catalog.domain.model import Tool, ToolCondition


class ToolNotFound(LookupError):
    pass


class SqliteToolRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, tool: Tool) -> Tool:
        cur = self._conn.execute(
            "INSERT INTO catalog.tools (name, category, daily_fee_cents, deposit_cents, condition)"
            " VALUES (?, ?, ?, ?, ?)",
            (tool.name, tool.category, tool.daily_fee_cents, tool.deposit_cents, tool.condition.value),
        )
        tool.id = cur.lastrowid
        return tool

    def get(self, tool_id: int) -> Tool:
        row = self._conn.execute(
            "SELECT id, name, category, daily_fee_cents, deposit_cents, condition"
            " FROM catalog.tools WHERE id = ?",
            (tool_id,),
        ).fetchone()
        if row is None:
            raise ToolNotFound(tool_id)
        return _to_tool(row)

    def save(self, tool: Tool) -> None:
        self._conn.execute(
            "UPDATE catalog.tools SET name = ?, category = ?, daily_fee_cents = ?,"
            " deposit_cents = ?, condition = ? WHERE id = ?",
            (tool.name, tool.category, tool.daily_fee_cents, tool.deposit_cents,
             tool.condition.value, tool.id),
        )

    def list_by_condition(self, condition: ToolCondition, category: str | None = None) -> list[Tool]:
        sql = (
            "SELECT id, name, category, daily_fee_cents, deposit_cents, condition"
            " FROM catalog.tools WHERE condition = ?"
        )
        params: list[object] = [condition.value]
        if category is not None:
            sql += " AND category = ?"
            params.append(category)
        sql += " ORDER BY name"
        return [_to_tool(row) for row in self._conn.execute(sql, params)]


def _to_tool(row: sqlite3.Row) -> Tool:
    return Tool(
        id=row["id"],
        name=row["name"],
        category=row["category"],
        daily_fee_cents=row["daily_fee_cents"],
        deposit_cents=row["deposit_cents"],
        condition=ToolCondition(row["condition"]),
    )

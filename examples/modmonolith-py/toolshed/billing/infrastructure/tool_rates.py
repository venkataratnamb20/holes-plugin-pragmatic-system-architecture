"""Adapter that answers billing's ToolRates port from the catalog.

Kept in infrastructure so that billing's domain does not know where prices come from.
"""

from __future__ import annotations

import sqlite3

from toolshed.catalog.infrastructure.repository import SqliteToolRepository


class CatalogToolRates:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._tools = SqliteToolRepository(conn)

    def daily_fee_cents(self, tool_id: int) -> int:
        return self._tools.get(tool_id).daily_fee_cents

"""Public facade of the catalog module."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from toolshed.catalog.domain.model import CatalogRuleViolation, Tool, ToolCondition
from toolshed.catalog.events import ToolRetired, ToolSentToService
from toolshed.catalog.infrastructure.repository import SqliteToolRepository, ToolNotFound
from toolshed.shared.events import EventBus

__all__ = ["CatalogApi", "CatalogRuleViolation", "ToolNotFound", "ToolNotLendable", "ToolView"]


class ToolNotLendable(Exception):
    pass


@dataclass(frozen=True)
class ToolView:
    id: int
    name: str
    category: str
    daily_fee_cents: int
    deposit_cents: int
    condition: str


class CatalogApi:
    def __init__(self, conn: sqlite3.Connection, bus: EventBus) -> None:
        self._conn = conn
        self._bus = bus
        self._tools = SqliteToolRepository(conn)

    def add_tool(self, name: str, category: str, daily_fee_cents: int, deposit_cents: int = 0) -> ToolView:
        tool = self._tools.add(Tool(None, name, category, daily_fee_cents, deposit_cents))
        self._conn.commit()
        return _view(tool)

    def get_tool(self, tool_id: int) -> ToolView:
        return _view(self._tools.get(tool_id))

    def lendable_tools(self, category: str | None = None) -> list[ToolView]:
        return [_view(t) for t in self._tools.list_by_condition(ToolCondition.GOOD, category)]

    def ensure_lendable(self, tool_id: int) -> ToolView:
        tool = self._tools.get(tool_id)
        if not tool.is_lendable:
            raise ToolNotLendable(f"{tool.name} is {tool.condition.value}")
        return _view(tool)

    def change_fee(self, tool_id: int, daily_fee_cents: int) -> ToolView:
        tool = self._tools.get(tool_id)
        tool.change_fee(daily_fee_cents)
        self._tools.save(tool)
        self._conn.commit()
        return _view(tool)

    def send_to_service(self, tool_id: int) -> ToolView:
        tool = self._tools.get(tool_id)
        tool.send_to_service()
        self._tools.save(tool)
        self._conn.commit()
        self._bus.publish(ToolSentToService(tool_id=tool_id, name=tool.name))
        return _view(tool)

    def back_from_service(self, tool_id: int) -> ToolView:
        tool = self._tools.get(tool_id)
        tool.back_from_service()
        self._tools.save(tool)
        self._conn.commit()
        return _view(tool)

    def retire(self, tool_id: int) -> ToolView:
        tool = self._tools.get(tool_id)
        tool.retire()
        self._tools.save(tool)
        self._conn.commit()
        self._bus.publish(ToolRetired(tool_id=tool_id, name=tool.name))
        return _view(tool)


def _view(tool: Tool) -> ToolView:
    assert tool.id is not None
    return ToolView(
        id=tool.id,
        name=tool.name,
        category=tool.category,
        daily_fee_cents=tool.daily_fee_cents,
        deposit_cents=tool.deposit_cents,
        condition=tool.condition.value,
    )

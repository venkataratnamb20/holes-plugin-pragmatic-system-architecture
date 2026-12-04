"""Events published by the catalog module (public contract)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolRetired:
    tool_id: int
    name: str


@dataclass(frozen=True)
class ToolSentToService:
    tool_id: int
    name: str

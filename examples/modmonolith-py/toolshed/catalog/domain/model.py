"""Catalog domain model."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CatalogRuleViolation(Exception):
    """A change that the catalog's rules do not allow."""


class ToolCondition(StrEnum):
    GOOD = "good"
    IN_SERVICE = "in_service"
    RETIRED = "retired"


@dataclass
class Tool:
    id: int | None
    name: str
    category: str
    daily_fee_cents: int
    deposit_cents: int = 0
    condition: ToolCondition = ToolCondition.GOOD

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise CatalogRuleViolation("a tool needs a name")
        if self.daily_fee_cents < 0 or self.deposit_cents < 0:
            raise CatalogRuleViolation("fees and deposits cannot be negative")

    @property
    def is_lendable(self) -> bool:
        return self.condition is ToolCondition.GOOD

    def send_to_service(self) -> None:
        if self.condition is ToolCondition.RETIRED:
            raise CatalogRuleViolation(f"{self.name} is retired and cannot be serviced")
        self.condition = ToolCondition.IN_SERVICE

    def back_from_service(self) -> None:
        if self.condition is not ToolCondition.IN_SERVICE:
            raise CatalogRuleViolation(f"{self.name} is not in service")
        self.condition = ToolCondition.GOOD

    def retire(self) -> None:
        if self.condition is ToolCondition.RETIRED:
            raise CatalogRuleViolation(f"{self.name} is already retired")
        self.condition = ToolCondition.RETIRED

    def change_fee(self, daily_fee_cents: int) -> None:
        if daily_fee_cents < 0:
            raise CatalogRuleViolation("fees cannot be negative")
        self.daily_fee_cents = daily_fee_cents

"""Pricing rules for loans. Pure functions, no I/O."""

from __future__ import annotations

from typing import Protocol

LATE_FEE_PER_DAY_CENTS = 150
LATE_FEE_CAP_CENTS = 3_000
CLEANING_FEE_CENTS = 500


class ToolRates(Protocol):
    """What billing needs to know about a tool's price (a port, implemented in infrastructure)."""

    def daily_fee_cents(self, tool_id: int) -> int: ...


def rental_charge_cents(daily_fee_cents: int, days: int) -> int:
    """Every seventh day is free: a 14-day loan costs 12 days."""
    if days < 1:
        raise ValueError("days must be at least 1")
    free_days = days // 7
    return daily_fee_cents * (days - free_days)


def late_fee_cents(days_late: int) -> int:
    if days_late <= 0:
        return 0
    return min(days_late * LATE_FEE_PER_DAY_CENTS, LATE_FEE_CAP_CENTS)


def condition_fee_cents(condition: str) -> int:
    """Dirty tools pay a cleaning fee; damage is handled by staff and the deposit, not here."""
    return CLEANING_FEE_CENTS if condition == "dirty" else 0

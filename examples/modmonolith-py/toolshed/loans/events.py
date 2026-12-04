"""Events published by the loans module (public contract)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class LoanStarted:
    loan_id: int
    member_id: int
    tool_id: int
    started_on: date
    due_on: date


@dataclass(frozen=True)
class LoanReturned:
    loan_id: int
    member_id: int
    tool_id: int
    started_on: date
    due_on: date
    returned_on: date
    condition: str

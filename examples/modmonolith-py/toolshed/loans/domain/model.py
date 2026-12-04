"""Loans domain model: the Loan aggregate and the borrowing policy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import ClassVar


class LoanRuleViolation(Exception):
    """Raised when a borrowing rule would be broken."""


@dataclass
class Loan:
    id: int | None
    member_id: int
    tool_id: int
    started_on: date
    due_on: date
    returned_on: date | None = None
    returned_condition: str | None = None

    MAX_DAYS: ClassVar[int] = 14
    CONDITIONS: ClassVar[frozenset[str]] = frozenset({"ok", "dirty", "damaged"})

    @classmethod
    def start(cls, member_id: int, tool_id: int, started_on: date, days: int) -> Loan:
        if not 1 <= days <= cls.MAX_DAYS:
            raise LoanRuleViolation(f"loans last between 1 and {cls.MAX_DAYS} days, not {days}")
        return cls(None, member_id, tool_id, started_on, started_on + timedelta(days=days))

    @property
    def is_open(self) -> bool:
        return self.returned_on is None

    def mark_returned(self, on: date, condition: str = "ok") -> None:
        if not self.is_open:
            raise LoanRuleViolation(f"loan {self.id} was already returned")
        if on < self.started_on:
            raise LoanRuleViolation("a tool cannot be returned before it was borrowed")
        if condition not in self.CONDITIONS:
            raise LoanRuleViolation(f"unknown condition {condition!r}")
        self.returned_on = on
        self.returned_condition = condition

    def days_late(self, as_of: date) -> int:
        end = self.returned_on or as_of
        return max(0, (end - self.due_on).days)

    def extend(self, extra_days: int, today: date) -> None:
        if not self.is_open:
            raise LoanRuleViolation("only open loans can be extended")
        if self.days_late(today) > 0:
            raise LoanRuleViolation("overdue loans cannot be extended")
        new_due = self.due_on + timedelta(days=extra_days)
        if (new_due - self.started_on).days > self.MAX_DAYS:
            raise LoanRuleViolation(f"a loan cannot exceed {self.MAX_DAYS} days")
        self.due_on = new_due


@dataclass(frozen=True)
class BorrowingPolicy:
    max_open_loans: int = 3

    def check(self, open_loans: int, has_unpaid_invoices: bool) -> None:
        if has_unpaid_invoices:
            raise LoanRuleViolation("member has unpaid invoices")
        if open_loans >= self.max_open_loans:
            raise LoanRuleViolation(f"member already has {open_loans} tools at home")

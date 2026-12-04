"""Public facade of the loans module."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from toolshed.billing import api as billing_api
from toolshed.catalog import api as catalog_api
from toolshed.loans.domain.model import BorrowingPolicy, Loan, LoanRuleViolation
from toolshed.loans.events import LoanReturned, LoanStarted
from toolshed.loans.infrastructure.repository import LoanNotFound, SqliteLoanRepository
from toolshed.shared.events import EventBus

__all__ = [
    "LoanNotFound",
    "LoanRuleViolation",
    "LoanView",
    "LoansApi",
    "OverdueLoan",
    "chargeable_days",
]


@dataclass(frozen=True)
class LoanView:
    id: int
    member_id: int
    tool_id: int
    started_on: date
    due_on: date
    returned_on: date | None
    returned_condition: str | None


@dataclass(frozen=True)
class OverdueLoan:
    loan_id: int
    member_id: int
    tool_name: str
    due_on: date
    days_late: int


def chargeable_days(started_on: date, returned_on: date) -> int:
    """Days a member pays for: the day of borrowing counts, the day of return does not (minimum 1)."""
    return max(1, (returned_on - started_on).days)


class LoansApi:
    def __init__(
        self,
        conn: sqlite3.Connection,
        bus: EventBus,
        catalog: catalog_api.CatalogApi,
        billing: billing_api.BillingApi,
        policy: BorrowingPolicy | None = None,
    ) -> None:
        self._conn = conn
        self._bus = bus
        self._catalog = catalog
        self._billing = billing
        self._policy = policy or BorrowingPolicy()
        self._loans = SqliteLoanRepository(conn)

    def borrow(self, member_id: int, tool_id: int, days: int, today: date) -> LoanView:
        self._catalog.ensure_lendable(tool_id)
        if self._loans.open_loan_for_tool(tool_id) is not None:
            raise LoanRuleViolation(f"tool {tool_id} is already on loan")
        self._policy.check(
            open_loans=self._loans.count_open_for_member(member_id),
            has_unpaid_invoices=self._billing.has_outstanding_balance(member_id),
        )
        loan = self._loans.add(Loan.start(member_id, tool_id, today, days))
        self._conn.commit()
        assert loan.id is not None
        self._bus.publish(LoanStarted(loan.id, member_id, tool_id, loan.started_on, loan.due_on))
        return _view(loan)

    def extend(self, loan_id: int, extra_days: int, today: date) -> LoanView:
        loan = self._loans.get(loan_id)
        loan.extend(extra_days, today)
        self._loans.save(loan)
        self._conn.commit()
        return _view(loan)

    def return_tool(self, loan_id: int, on: date, condition: str = "ok") -> LoanView:
        loan = self._loans.get(loan_id)
        loan.mark_returned(on, condition)
        self._loans.save(loan)
        self._conn.commit()
        assert loan.id is not None and loan.returned_on is not None
        self._bus.publish(
            LoanReturned(
                loan_id=loan.id,
                member_id=loan.member_id,
                tool_id=loan.tool_id,
                started_on=loan.started_on,
                due_on=loan.due_on,
                returned_on=loan.returned_on,
                condition=condition,
            )
        )
        return _view(loan)

    def get_loan(self, loan_id: int) -> LoanView:
        return _view(self._loans.get(loan_id))

    def overdue(self, today: date) -> list[OverdueLoan]:
        return [
            OverdueLoan(row.loan_id, row.member_id, row.tool_name, row.due_on, (today - row.due_on).days)
            for row in self._loans.overdue(today)
        ]


def _view(loan: Loan) -> LoanView:
    assert loan.id is not None
    return LoanView(
        id=loan.id,
        member_id=loan.member_id,
        tool_id=loan.tool_id,
        started_on=loan.started_on,
        due_on=loan.due_on,
        returned_on=loan.returned_on,
        returned_condition=loan.returned_condition,
    )

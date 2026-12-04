"""Public facade of the billing module."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from toolshed.billing import handlers
from toolshed.billing.domain.model import BillingRuleViolation, Invoice
from toolshed.billing.domain.pricing import (
    ToolRates,
    condition_fee_cents,
    late_fee_cents,
    rental_charge_cents,
)
from toolshed.billing.infrastructure.repository import InvoiceNotFound, SqliteInvoiceRepository
from toolshed.billing.infrastructure.tool_rates import CatalogToolRates
from toolshed.loans import api as loans_api
from toolshed.loans.events import LoanReturned
from toolshed.shared.events import EventBus

__all__ = ["BillingApi", "BillingRuleViolation", "InvoiceLineView", "InvoiceNotFound", "InvoiceView"]


@dataclass(frozen=True)
class InvoiceLineView:
    description: str
    amount_cents: int


@dataclass(frozen=True)
class InvoiceView:
    id: int
    member_id: int
    loan_id: int
    issued_on: date
    lines: tuple[InvoiceLineView, ...]
    total_cents: int
    balance_cents: int
    status: str


class BillingApi:
    def __init__(self, conn: sqlite3.Connection, rates: ToolRates | None = None) -> None:
        self._conn = conn
        self._invoices = SqliteInvoiceRepository(conn)
        self._rates = rates or CatalogToolRates(conn)

    def subscribe(self, bus: EventBus) -> None:
        handlers.register(bus, self)

    def invoice_returned_loan(self, event: LoanReturned) -> InvoiceView:
        existing = self._invoices.for_loan(event.loan_id)
        if existing is not None:  # events can be re-driven; issuing twice would double-charge
            return _view(existing)
        days = loans_api.chargeable_days(event.started_on, event.returned_on)
        invoice = Invoice(None, event.member_id, event.loan_id, issued_on=event.returned_on)
        invoice.add_line(
            f"Tool rental, {days} day(s)",
            rental_charge_cents(self._rates.daily_fee_cents(event.tool_id), days),
        )
        days_late = (event.returned_on - event.due_on).days
        invoice.add_line(f"Late return, {days_late} day(s)", late_fee_cents(days_late))
        invoice.add_line("Cleaning", condition_fee_cents(event.condition))
        self._invoices.add(invoice)
        self._conn.commit()
        return _view(invoice)

    def get_invoice(self, invoice_id: int) -> InvoiceView:
        return _view(self._invoices.get(invoice_id))

    def invoices_for_member(self, member_id: int) -> list[InvoiceView]:
        return [_view(inv) for inv in self._invoices.for_member(member_id)]

    def has_outstanding_balance(self, member_id: int) -> bool:
        return any(inv.balance_cents > 0 for inv in self._invoices.for_member(member_id))

    def record_payment(self, invoice_id: int, amount_cents: int) -> InvoiceView:
        invoice = self._invoices.get(invoice_id)
        invoice.record_payment(amount_cents)
        self._invoices.save_payment(invoice)
        self._conn.commit()
        return _view(invoice)


def _view(invoice: Invoice) -> InvoiceView:
    assert invoice.id is not None
    return InvoiceView(
        id=invoice.id,
        member_id=invoice.member_id,
        loan_id=invoice.loan_id,
        issued_on=invoice.issued_on,
        lines=tuple(InvoiceLineView(l.description, l.amount_cents) for l in invoice.lines),
        total_cents=invoice.total_cents,
        balance_cents=invoice.balance_cents,
        status=invoice.status.value,
    )

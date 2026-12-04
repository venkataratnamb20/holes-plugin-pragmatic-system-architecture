"""Billing domain model: the Invoice aggregate."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum


class BillingRuleViolation(Exception):
    pass


class InvoiceStatus(StrEnum):
    OPEN = "open"
    PAID = "paid"


@dataclass(frozen=True)
class InvoiceLine:
    description: str
    amount_cents: int


@dataclass
class Invoice:
    id: int | None
    member_id: int
    loan_id: int
    issued_on: date
    lines: list[InvoiceLine] = field(default_factory=list)
    paid_cents: int = 0

    @property
    def total_cents(self) -> int:
        return sum(line.amount_cents for line in self.lines)

    @property
    def balance_cents(self) -> int:
        return self.total_cents - self.paid_cents

    @property
    def status(self) -> InvoiceStatus:
        return InvoiceStatus.PAID if self.balance_cents <= 0 else InvoiceStatus.OPEN

    def add_line(self, description: str, amount_cents: int) -> None:
        if self.paid_cents:
            raise BillingRuleViolation("cannot change an invoice that has payments")
        if amount_cents < 0:
            raise BillingRuleViolation("invoice lines cannot be negative; issue a credit note")
        if amount_cents:
            self.lines.append(InvoiceLine(description, amount_cents))

    def record_payment(self, amount_cents: int) -> None:
        if amount_cents <= 0:
            raise BillingRuleViolation("payments must be positive")
        if amount_cents > self.balance_cents:
            raise BillingRuleViolation(
                f"payment of {amount_cents} exceeds the open balance of {self.balance_cents}"
            )
        self.paid_cents += amount_cents

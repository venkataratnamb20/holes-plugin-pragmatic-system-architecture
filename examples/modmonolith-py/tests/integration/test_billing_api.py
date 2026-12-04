from datetime import date

import pytest

from toolshed.billing.api import BillingApi, BillingRuleViolation
from toolshed.loans.events import LoanReturned

pytestmark = pytest.mark.integration


class FixedRates:
    def daily_fee_cents(self, tool_id: int) -> int:
        return 400


def returned(loan_id=11, returned_on=date(2026, 6, 4), condition="ok"):
    return LoanReturned(
        loan_id=loan_id,
        member_id=7,
        tool_id=3,
        started_on=date(2026, 6, 1),
        due_on=date(2026, 6, 4),
        returned_on=returned_on,
        condition=condition,
    )


@pytest.fixture
def billing(conn):
    return BillingApi(conn, rates=FixedRates())


def test_invoice_for_on_time_return(billing):
    invoice = billing.invoice_returned_loan(returned())
    assert invoice.total_cents == 1200
    assert [line.description for line in invoice.lines] == ["Tool rental, 3 day(s)"]


def test_invoice_for_late_dirty_return(billing):
    invoice = billing.invoice_returned_loan(returned(returned_on=date(2026, 6, 6), condition="dirty"))
    assert invoice.total_cents == 5 * 400 + 2 * 150 + 500


def test_invoicing_the_same_loan_twice_is_idempotent(billing):
    first = billing.invoice_returned_loan(returned())
    second = billing.invoice_returned_loan(returned())
    assert first.id == second.id
    assert len(billing.invoices_for_member(7)) == 1


def test_outstanding_balance_until_paid(billing):
    invoice = billing.invoice_returned_loan(returned())
    assert billing.has_outstanding_balance(7)
    billing.record_payment(invoice.id, 1200)
    assert not billing.has_outstanding_balance(7)
    with pytest.raises(BillingRuleViolation):
        billing.record_payment(invoice.id, 1)

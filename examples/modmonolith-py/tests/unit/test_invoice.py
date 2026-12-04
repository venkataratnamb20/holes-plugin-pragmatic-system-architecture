from datetime import date

import pytest

from toolshed.billing.domain.model import BillingRuleViolation, Invoice, InvoiceStatus


def invoice_with(*amounts):
    invoice = Invoice(id=1, member_id=7, loan_id=11, issued_on=date(2026, 6, 8))
    for amount in amounts:
        invoice.add_line("line", amount)
    return invoice


def test_total_and_balance():
    invoice = invoice_with(1200, 300)
    assert invoice.total_cents == 1500
    assert invoice.balance_cents == 1500
    assert invoice.status is InvoiceStatus.OPEN


def test_zero_lines_are_skipped_and_negative_lines_rejected():
    invoice = invoice_with(0, 500)
    assert len(invoice.lines) == 1
    with pytest.raises(BillingRuleViolation):
        invoice.add_line("refund", -100)


def test_partial_then_full_payment():
    invoice = invoice_with(1000)
    invoice.record_payment(400)
    assert invoice.status is InvoiceStatus.OPEN
    invoice.record_payment(600)
    assert invoice.status is InvoiceStatus.PAID


def test_overpayment_and_non_positive_payment_are_rejected():
    invoice = invoice_with(1000)
    with pytest.raises(BillingRuleViolation):
        invoice.record_payment(1001)
    with pytest.raises(BillingRuleViolation):
        invoice.record_payment(0)


def test_invoice_with_payments_is_frozen():
    invoice = invoice_with(1000)
    invoice.record_payment(100)
    with pytest.raises(BillingRuleViolation):
        invoice.add_line("extra", 50)

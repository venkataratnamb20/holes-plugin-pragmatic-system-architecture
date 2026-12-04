"""End-to-end: the whole application wired through the composition root."""

from datetime import date

import pytest

from toolshed.loans.api import LoanRuleViolation

pytestmark = pytest.mark.e2e


def test_borrow_return_invoice_and_notify(app):
    app.notifications.register_recipient(7, "ada@example.org")
    saw = app.catalog.add_tool("Tile saw", "cutting", 900, deposit_cents=5000)

    loan = app.loans.borrow(member_id=7, tool_id=saw.id, days=3, today=date(2026, 6, 1))
    app.loans.return_tool(loan.id, on=date(2026, 6, 6), condition="ok")

    [invoice] = app.billing.invoices_for_member(7)
    assert invoice.loan_id == loan.id
    assert invoice.total_cents == 5 * 900 + 2 * 150
    assert [m.subject for m in app.notifications.pending()] == [
        "You borrowed a tool",
        "Thanks for bringing it back",
    ]
    assert app.bus.dead_letters == []

    with pytest.raises(LoanRuleViolation, match="unpaid"):
        app.loans.borrow(member_id=7, tool_id=saw.id, days=1, today=date(2026, 6, 7))

    app.billing.record_payment(invoice.id, invoice.total_cents)
    again = app.loans.borrow(member_id=7, tool_id=saw.id, days=1, today=date(2026, 6, 7))
    assert again.due_on == date(2026, 6, 8)


def test_daily_overdue_reminders(app):
    app.notifications.register_recipient(7, "ada@example.org")
    ladder = app.catalog.add_tool("Ladder 3m", "access", 200)
    app.loans.borrow(member_id=7, tool_id=ladder.id, days=2, today=date(2026, 6, 1))
    app.notifications.dispatch(type("NullSender", (), {"send": lambda self, m: None})())

    assert app.send_overdue_reminders(today=date(2026, 6, 5)) == 1
    [reminder] = app.notifications.pending()
    assert reminder.subject == "Your loan is overdue"
    assert "Ladder 3m" in reminder.body

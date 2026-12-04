from datetime import date

import pytest

from toolshed.loans.api import chargeable_days
from toolshed.loans.domain.model import BorrowingPolicy, Loan, LoanRuleViolation

MON = date(2026, 6, 1)


def test_start_sets_due_date():
    loan = Loan.start(member_id=7, tool_id=3, started_on=MON, days=5)
    assert loan.due_on == date(2026, 6, 6)
    assert loan.is_open


@pytest.mark.parametrize("days", [0, 15, -2])
def test_loan_length_is_limited(days):
    with pytest.raises(LoanRuleViolation):
        Loan.start(7, 3, MON, days)


def test_return_closes_the_loan_once():
    loan = Loan.start(7, 3, MON, 3)
    loan.mark_returned(date(2026, 6, 3), "dirty")
    assert not loan.is_open
    assert loan.returned_condition == "dirty"
    with pytest.raises(LoanRuleViolation):
        loan.mark_returned(date(2026, 6, 4))


def test_cannot_return_before_borrowing_or_with_unknown_condition():
    loan = Loan.start(7, 3, MON, 3)
    with pytest.raises(LoanRuleViolation):
        loan.mark_returned(date(2026, 5, 31))
    with pytest.raises(LoanRuleViolation):
        loan.mark_returned(date(2026, 6, 2), "on fire")


def test_days_late():
    loan = Loan.start(7, 3, MON, 3)
    assert loan.days_late(date(2026, 6, 4)) == 0
    assert loan.days_late(date(2026, 6, 9)) == 5
    loan.mark_returned(date(2026, 6, 6))
    assert loan.days_late(date(2026, 7, 1)) == 2


def test_extend_within_limit_only_when_not_overdue():
    loan = Loan.start(7, 3, MON, 7)
    loan.extend(5, today=date(2026, 6, 3))
    assert loan.due_on == date(2026, 6, 13)
    with pytest.raises(LoanRuleViolation):
        loan.extend(5, today=date(2026, 6, 3))
    with pytest.raises(LoanRuleViolation):
        loan.extend(1, today=date(2026, 6, 20))


def test_policy_blocks_members_with_unpaid_invoices_or_too_many_tools():
    policy = BorrowingPolicy(max_open_loans=2)
    policy.check(open_loans=1, has_unpaid_invoices=False)
    with pytest.raises(LoanRuleViolation):
        policy.check(open_loans=2, has_unpaid_invoices=False)
    with pytest.raises(LoanRuleViolation):
        policy.check(open_loans=0, has_unpaid_invoices=True)


@pytest.mark.parametrize(
    ("returned_on", "expected"),
    [(date(2026, 6, 1), 1), (date(2026, 6, 2), 1), (date(2026, 6, 8), 7)],
)
def test_chargeable_days(returned_on, expected):
    assert chargeable_days(MON, returned_on) == expected

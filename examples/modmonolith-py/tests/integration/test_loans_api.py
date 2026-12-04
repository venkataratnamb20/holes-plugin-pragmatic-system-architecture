from datetime import date

import pytest

from toolshed.billing.api import BillingApi
from toolshed.catalog.api import CatalogApi, ToolNotLendable
from toolshed.loans.api import LoanRuleViolation, LoansApi
from toolshed.loans.events import LoanReturned, LoanStarted

pytestmark = pytest.mark.integration

MON = date(2026, 6, 1)


@pytest.fixture
def catalog(conn, bus):
    return CatalogApi(conn, bus)


@pytest.fixture
def billing(conn):
    return BillingApi(conn)


@pytest.fixture
def loans(conn, bus, catalog, billing):
    return LoansApi(conn, bus, catalog=catalog, billing=billing)


def test_borrow_and_return_publish_events(loans, catalog, bus):
    seen = []
    bus.subscribe(LoanStarted, seen.append)
    bus.subscribe(LoanReturned, seen.append)
    drill = catalog.add_tool("Hammer drill", "drills", 400)
    loan = loans.borrow(member_id=7, tool_id=drill.id, days=3, today=MON)
    returned = loans.return_tool(loan.id, on=date(2026, 6, 5), condition="dirty")
    assert returned.returned_condition == "dirty"
    assert [type(e).__name__ for e in seen] == ["LoanStarted", "LoanReturned"]
    assert seen[1].due_on == date(2026, 6, 4)


def test_a_tool_cannot_be_lent_twice(loans, catalog):
    drill = catalog.add_tool("Hammer drill", "drills", 400)
    loans.borrow(7, drill.id, 3, MON)
    with pytest.raises(LoanRuleViolation):
        loans.borrow(8, drill.id, 3, MON)


def test_tools_in_service_cannot_be_borrowed(loans, catalog):
    drill = catalog.add_tool("Hammer drill", "drills", 400)
    catalog.send_to_service(drill.id)
    with pytest.raises(ToolNotLendable):
        loans.borrow(7, drill.id, 3, MON)


def test_member_limit(loans, catalog):
    tools = [catalog.add_tool(f"Clamp {i}", "clamps", 50) for i in range(4)]
    for tool in tools[:3]:
        loans.borrow(7, tool.id, 2, MON)
    with pytest.raises(LoanRuleViolation):
        loans.borrow(7, tools[3].id, 2, MON)


def test_overdue_report(loans, catalog):
    saw = catalog.add_tool("Tile saw", "cutting", 900)
    ladder = catalog.add_tool("Ladder 3m", "access", 200)
    late = loans.borrow(7, saw.id, 2, MON)
    loans.borrow(8, ladder.id, 10, MON)
    report = loans.overdue(today=date(2026, 6, 6))
    assert [(r.loan_id, r.tool_name, r.days_late) for r in report] == [(late.id, "Tile saw", 3)]

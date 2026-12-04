"""Event subscriptions of the billing module."""

from __future__ import annotations

from typing import TYPE_CHECKING

from toolshed.loans.events import LoanReturned
from toolshed.shared.events import EventBus

if TYPE_CHECKING:
    from toolshed.billing.api import BillingApi


def register(bus: EventBus, billing: BillingApi) -> None:
    bus.subscribe(LoanReturned, billing.invoice_returned_loan)

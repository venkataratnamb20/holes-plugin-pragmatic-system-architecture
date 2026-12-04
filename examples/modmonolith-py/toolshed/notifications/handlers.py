"""Event subscriptions of the notifications module."""

from __future__ import annotations

from typing import TYPE_CHECKING

from toolshed.loans.events import LoanReturned, LoanStarted
from toolshed.shared.events import EventBus

if TYPE_CHECKING:
    from toolshed.notifications.api import NotificationsApi


def register(bus: EventBus, notifications: NotificationsApi) -> None:
    def on_loan_started(event: LoanStarted) -> None:
        notifications.notify(event.member_id, "loan_started", tool_id=event.tool_id, due_on=event.due_on)

    def on_loan_returned(event: LoanReturned) -> None:
        notifications.notify(
            event.member_id, "loan_returned", tool_id=event.tool_id, returned_on=event.returned_on
        )

    bus.subscribe(LoanStarted, on_loan_started)
    bus.subscribe(LoanReturned, on_loan_returned)

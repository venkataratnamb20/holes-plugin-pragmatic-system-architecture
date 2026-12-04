"""Composition root: builds the modules and wires them together.

This is the only place that knows about every module. It imports module facades only.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from toolshed.billing import api as billing_api
from toolshed.catalog import api as catalog_api
from toolshed.loans import api as loans_api
from toolshed.notifications import api as notifications_api
from toolshed.shared import db
from toolshed.shared.events import EventBus


@dataclass
class Toolshed:
    conn: sqlite3.Connection
    bus: EventBus
    catalog: catalog_api.CatalogApi
    loans: loans_api.LoansApi
    billing: billing_api.BillingApi
    notifications: notifications_api.NotificationsApi

    def send_overdue_reminders(self, today: date) -> int:
        """Daily job: queue a reminder for every overdue loan."""
        queued = 0
        for overdue in self.loans.overdue(today):
            message_id = self.notifications.notify(
                overdue.member_id,
                "loan_overdue",
                tool_name=overdue.tool_name,
                due_on=overdue.due_on,
            )
            queued += message_id is not None
        return queued


def create_app(data_dir: Path | None = None) -> Toolshed:
    conn = db.connect(data_dir)
    db.migrate(conn)
    bus = EventBus()

    catalog = catalog_api.CatalogApi(conn, bus)
    billing = billing_api.BillingApi(conn)
    loans = loans_api.LoansApi(conn, bus, catalog=catalog, billing=billing)
    notifications = notifications_api.NotificationsApi(conn)

    billing.subscribe(bus)
    notifications.subscribe(bus)

    return Toolshed(conn, bus, catalog, loans, billing, notifications)

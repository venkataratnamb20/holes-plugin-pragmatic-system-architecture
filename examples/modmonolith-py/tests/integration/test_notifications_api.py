from datetime import date, datetime, timezone

import pytest

from toolshed.notifications.api import NotificationsApi

pytestmark = pytest.mark.integration

NOW = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)


class RecordingSender:
    def __init__(self, fail_for=()):
        self.sent, self.fail_for = [], set(fail_for)

    def send(self, message):
        if message.member_id in self.fail_for:
            raise ConnectionRefusedError("smtp down")
        self.sent.append(message)


@pytest.fixture
def notifications(conn):
    return NotificationsApi(conn, clock=lambda: NOW)


def test_messages_are_queued_only_for_reachable_members(notifications):
    notifications.register_recipient(7, " Ada@Example.org ")
    notifications.register_recipient(8, "bo@example.org", opted_in=False)
    assert notifications.notify(7, "loan_started", tool_id=3, due_on=date(2026, 6, 4)) is not None
    assert notifications.notify(8, "loan_started", tool_id=3, due_on=date(2026, 6, 4)) is None
    assert notifications.notify(9, "loan_started", tool_id=3, due_on=date(2026, 6, 4)) is None
    assert [m.email for m in notifications.pending()] == ["ada@example.org"]


def test_dispatch_keeps_failed_messages_in_the_outbox(notifications):
    notifications.register_recipient(7, "ada@example.org")
    notifications.register_recipient(8, "bo@example.org")
    notifications.notify(7, "loan_started", tool_id=3, due_on="2026-06-04")
    notifications.notify(8, "loan_started", tool_id=4, due_on="2026-06-04")
    sender = RecordingSender(fail_for={8})
    assert notifications.dispatch(sender) == 1
    assert [m.member_id for m in notifications.pending()] == [8]

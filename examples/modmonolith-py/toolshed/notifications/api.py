"""Public facade of the notifications module."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Protocol

from toolshed.notifications import handlers
from toolshed.notifications.infrastructure.outbox import OutgoingMessage, SqliteOutbox
from toolshed.notifications.templates import UnknownTemplate, render
from toolshed.shared.events import EventBus

__all__ = ["NotificationsApi", "OutgoingMessage", "Sender", "UnknownTemplate"]

log = logging.getLogger(__name__)


class Sender(Protocol):
    def send(self, message: OutgoingMessage) -> None: ...


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class NotificationsApi:
    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], datetime] = _utcnow) -> None:
        self._conn = conn
        self._outbox = SqliteOutbox(conn)
        self._clock = clock

    def subscribe(self, bus: EventBus) -> None:
        handlers.register(bus, self)

    def register_recipient(self, member_id: int, email: str, opted_in: bool = True) -> None:
        if "@" not in email:
            raise ValueError("not an e-mail address")
        self._outbox.upsert_recipient(member_id, email.strip().lower(), opted_in)
        self._conn.commit()

    def notify(self, member_id: int, template: str, **context: object) -> int | None:
        if not self._outbox.is_reachable(member_id):
            log.info("member %s has no reachable address; skipping %s", member_id, template)
            return None
        subject, body = render(template, **context)
        message_id = self._outbox.enqueue(member_id, template, subject, body, self._clock())
        self._conn.commit()
        log.info("queued %s for member %s", template, member_id)
        return message_id

    def pending(self) -> list[OutgoingMessage]:
        return self._outbox.pending()

    def dispatch(self, sender: Sender) -> int:
        sent = 0
        for message in self._outbox.pending():
            try:
                sender.send(message)
            except OSError:
                log.warning("delivery of message %s failed; it stays in the outbox", message.id)
                continue
            self._outbox.mark_sent(message.id, self._clock())
            self._conn.commit()
            sent += 1
        return sent

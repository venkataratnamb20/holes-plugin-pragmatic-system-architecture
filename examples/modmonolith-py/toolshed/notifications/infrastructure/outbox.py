"""SQLite persistence for recipients and the outbox. Only touches the ``notifications`` schema."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class OutgoingMessage:
    id: int
    member_id: int
    email: str
    subject: str
    body: str


class SqliteOutbox:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_recipient(self, member_id: int, email: str, opted_in: bool) -> None:
        self._conn.execute(
            "INSERT INTO notifications.recipients (member_id, email, opted_in) VALUES (?, ?, ?)"
            " ON CONFLICT (member_id) DO UPDATE SET email = excluded.email, opted_in = excluded.opted_in",
            (member_id, email, int(opted_in)),
        )

    def is_reachable(self, member_id: int) -> bool:
        row = self._conn.execute(
            "SELECT opted_in FROM notifications.recipients WHERE member_id = ?", (member_id,)
        ).fetchone()
        return bool(row and row["opted_in"])

    def enqueue(self, member_id: int, template: str, subject: str, body: str, now: datetime) -> int:
        cur = self._conn.execute(
            "INSERT INTO notifications.outbox (member_id, template, subject, body, queued_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (member_id, template, subject, body, now.isoformat(timespec="seconds")),
        )
        return int(cur.lastrowid or 0)

    def pending(self) -> list[OutgoingMessage]:
        rows = self._conn.execute(
            "SELECT o.id, o.member_id, r.email, o.subject, o.body"
            " FROM notifications.outbox AS o"
            " JOIN notifications.recipients AS r ON r.member_id = o.member_id"
            " WHERE o.sent_at IS NULL ORDER BY o.id"
        ).fetchall()
        return [OutgoingMessage(r["id"], r["member_id"], r["email"], r["subject"], r["body"]) for r in rows]

    def mark_sent(self, message_id: int, now: datetime) -> None:
        self._conn.execute(
            "UPDATE notifications.outbox SET sent_at = ? WHERE id = ?",
            (now.isoformat(timespec="seconds"), message_id),
        )

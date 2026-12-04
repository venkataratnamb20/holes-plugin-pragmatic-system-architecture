"""SQLite persistence for invoices. Only touches the ``billing`` schema."""

from __future__ import annotations

import sqlite3
from datetime import date

from toolshed.billing.domain.model import Invoice, InvoiceLine


class InvoiceNotFound(LookupError):
    pass


class SqliteInvoiceRepository:
    _INVOICES = "billing.invoices"
    _LINES = "billing.invoice_lines"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, invoice: Invoice) -> Invoice:
        cur = self._conn.execute(
            f"INSERT INTO {self._INVOICES} (member_id, loan_id, issued_on, paid_cents) VALUES (?, ?, ?, ?)",
            (invoice.member_id, invoice.loan_id, invoice.issued_on.isoformat(), invoice.paid_cents),
        )
        invoice.id = cur.lastrowid
        self._conn.executemany(
            f"INSERT INTO {self._LINES} (invoice_id, description, amount_cents) VALUES (?, ?, ?)",
            [(invoice.id, line.description, line.amount_cents) for line in invoice.lines],
        )
        return invoice

    def get(self, invoice_id: int) -> Invoice:
        row = self._conn.execute(
            f"SELECT id, member_id, loan_id, issued_on, paid_cents FROM {self._INVOICES} WHERE id = ?",
            (invoice_id,),
        ).fetchone()
        if row is None:
            raise InvoiceNotFound(invoice_id)
        return self._hydrate(row)

    def for_loan(self, loan_id: int) -> Invoice | None:
        row = self._conn.execute(
            f"SELECT id, member_id, loan_id, issued_on, paid_cents FROM {self._INVOICES} WHERE loan_id = ?",
            (loan_id,),
        ).fetchone()
        return self._hydrate(row) if row else None

    def for_member(self, member_id: int) -> list[Invoice]:
        rows = self._conn.execute(
            f"SELECT id, member_id, loan_id, issued_on, paid_cents FROM {self._INVOICES}"
            " WHERE member_id = ? ORDER BY issued_on, id",
            (member_id,),
        ).fetchall()
        return [self._hydrate(row) for row in rows]

    def save_payment(self, invoice: Invoice) -> None:
        self._conn.execute(
            f"UPDATE {self._INVOICES} SET paid_cents = ? WHERE id = ?",
            (invoice.paid_cents, invoice.id),
        )

    def _hydrate(self, row: sqlite3.Row) -> Invoice:
        lines = [
            InvoiceLine(r["description"], r["amount_cents"])
            for r in self._conn.execute(
                f"SELECT description, amount_cents FROM {self._LINES} WHERE invoice_id = ? ORDER BY id",
                (row["id"],),
            )
        ]
        return Invoice(
            id=row["id"],
            member_id=row["member_id"],
            loan_id=row["loan_id"],
            issued_on=date.fromisoformat(row["issued_on"]),
            lines=lines,
            paid_cents=row["paid_cents"],
        )

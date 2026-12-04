"""SQLite persistence for loans."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from toolshed.loans.domain.model import Loan


class LoanNotFound(LookupError):
    pass


@dataclass(frozen=True)
class OverdueRow:
    loan_id: int
    member_id: int
    tool_name: str
    due_on: date


class SqliteLoanRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, loan: Loan) -> Loan:
        cur = self._conn.execute(
            "INSERT INTO loans.loans (member_id, tool_id, started_on, due_on) VALUES (?, ?, ?, ?)",
            (loan.member_id, loan.tool_id, loan.started_on.isoformat(), loan.due_on.isoformat()),
        )
        loan.id = cur.lastrowid
        return loan

    def get(self, loan_id: int) -> Loan:
        row = self._conn.execute(
            "SELECT id, member_id, tool_id, started_on, due_on, returned_on, returned_condition"
            " FROM loans.loans WHERE id = ?",
            (loan_id,),
        ).fetchone()
        if row is None:
            raise LoanNotFound(loan_id)
        return _to_loan(row)

    def save(self, loan: Loan) -> None:
        self._conn.execute(
            "UPDATE loans.loans SET due_on = ?, returned_on = ?, returned_condition = ? WHERE id = ?",
            (
                loan.due_on.isoformat(),
                loan.returned_on.isoformat() if loan.returned_on else None,
                loan.returned_condition,
                loan.id,
            ),
        )

    def count_open_for_member(self, member_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM loans.loans WHERE member_id = ? AND returned_on IS NULL",
            (member_id,),
        ).fetchone()
        return int(row[0])

    def open_loan_for_tool(self, tool_id: int) -> Loan | None:
        row = self._conn.execute(
            "SELECT id, member_id, tool_id, started_on, due_on, returned_on, returned_condition"
            " FROM loans.loans WHERE tool_id = ? AND returned_on IS NULL",
            (tool_id,),
        ).fetchone()
        return _to_loan(row) if row else None

    def overdue(self, today: date) -> list[OverdueRow]:
        rows = self._conn.execute(
            """
            SELECT l.id AS loan_id, l.member_id, t.name AS tool_name, l.due_on
            FROM loans.loans AS l
            JOIN catalog.tools AS t ON t.id = l.tool_id
            WHERE l.returned_on IS NULL AND l.due_on < ?
            ORDER BY l.due_on
            """,
            (today.isoformat(),),
        ).fetchall()
        return [
            OverdueRow(r["loan_id"], r["member_id"], r["tool_name"], date.fromisoformat(r["due_on"]))
            for r in rows
        ]


def _to_loan(row: sqlite3.Row) -> Loan:
    return Loan(
        id=row["id"],
        member_id=row["member_id"],
        tool_id=row["tool_id"],
        started_on=date.fromisoformat(row["started_on"]),
        due_on=date.fromisoformat(row["due_on"]),
        returned_on=date.fromisoformat(row["returned_on"]) if row["returned_on"] else None,
        returned_condition=row["returned_condition"],
    )

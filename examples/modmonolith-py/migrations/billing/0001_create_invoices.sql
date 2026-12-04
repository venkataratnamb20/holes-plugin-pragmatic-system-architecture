-- billing schema: one invoice per finished loan.
CREATE TABLE billing.invoices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id  INTEGER NOT NULL,
    loan_id    INTEGER NOT NULL UNIQUE,
    issued_on  TEXT    NOT NULL,
    paid_cents INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE billing.invoice_lines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id   INTEGER NOT NULL REFERENCES invoices (id),
    description  TEXT    NOT NULL,
    amount_cents INTEGER NOT NULL
);

CREATE INDEX billing.idx_invoices_member ON invoices (member_id);

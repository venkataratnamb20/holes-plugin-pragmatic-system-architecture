CREATE TABLE invoices (
    id             SERIAL PRIMARY KEY,
    owner_id       INTEGER   NOT NULL REFERENCES owners (id),
    issued_at      TIMESTAMP NOT NULL,
    subtotal_cents INTEGER   NOT NULL,
    total_cents    INTEGER   NOT NULL,
    status         VARCHAR(20) NOT NULL DEFAULT 'open',
    paid_at        TIMESTAMP
);

CREATE TABLE invoice_items (
    id          SERIAL PRIMARY KEY,
    invoice_id  INTEGER NOT NULL REFERENCES invoices (id),
    description TEXT    NOT NULL,
    price_cents INTEGER NOT NULL,
    qty         INTEGER NOT NULL DEFAULT 1
);

-- Saved cards so returning customers do not have to type the number again.
CREATE TABLE payment_methods (
    owner_id    INTEGER PRIMARY KEY REFERENCES owners (id),
    card_number VARCHAR(19) NOT NULL,
    expiry      VARCHAR(5)  NOT NULL
);

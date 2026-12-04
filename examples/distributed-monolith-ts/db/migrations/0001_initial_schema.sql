-- Fernleaf database. Shared by the orders, inventory and payments services.

CREATE TABLE products (
    sku             VARCHAR(40) PRIMARY KEY,
    name            TEXT        NOT NULL,
    latin_name      TEXT        NOT NULL,
    unit_price      NUMERIC(8, 2) NOT NULL,
    stock           INTEGER     NOT NULL DEFAULT 0,
    reserved        INTEGER     NOT NULL DEFAULT 0,
    care_level      VARCHAR(10) NOT NULL DEFAULT 'easy',
    pot_size_cm     INTEGER,
    ships_in_winter BOOLEAN     NOT NULL DEFAULT TRUE,
    active          BOOLEAN     NOT NULL DEFAULT TRUE
);

CREATE TABLE orders (
    id               UUID PRIMARY KEY,
    customer_id      VARCHAR(64) NOT NULL,
    customer_email   TEXT        NOT NULL,
    shipping_address JSONB       NOT NULL,
    status           VARCHAR(16) NOT NULL,
    total_cents      INTEGER     NOT NULL,
    reservation_id   UUID,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE order_lines (
    order_id         UUID        NOT NULL REFERENCES orders (id),
    sku              VARCHAR(40) NOT NULL REFERENCES products (sku),
    quantity         INTEGER     NOT NULL,
    unit_price_cents INTEGER     NOT NULL
);

CREATE TABLE reservations (
    id         UUID PRIMARY KEY,
    order_id   UUID  NOT NULL,
    lines      JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE payments (
    id                UUID PRIMARY KEY,
    order_id          UUID        NOT NULL,
    amount_cents      INTEGER     NOT NULL,
    status            VARCHAR(16) NOT NULL,
    gateway_reference TEXT        NOT NULL,
    card_last4        CHAR(4)     NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL
);

CREATE TABLE processed_messages (
    message_id   TEXT PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);

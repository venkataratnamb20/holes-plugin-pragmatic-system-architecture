-- catalog schema: the tools the library owns.
CREATE TABLE catalog.tools (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL,
    category        TEXT    NOT NULL,
    daily_fee_cents INTEGER NOT NULL CHECK (daily_fee_cents >= 0),
    deposit_cents   INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
    condition       TEXT    NOT NULL DEFAULT 'good'
);

CREATE INDEX catalog.idx_tools_category ON tools (category);

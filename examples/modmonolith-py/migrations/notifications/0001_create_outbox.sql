-- notifications schema: contact details (owned here) and messages waiting to be sent.
CREATE TABLE notifications.recipients (
    member_id INTEGER PRIMARY KEY,
    email     TEXT    NOT NULL,
    opted_in  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE notifications.outbox (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id INTEGER NOT NULL,
    template  TEXT    NOT NULL,
    subject   TEXT    NOT NULL,
    body      TEXT    NOT NULL,
    queued_at TEXT    NOT NULL,
    sent_at   TEXT
);

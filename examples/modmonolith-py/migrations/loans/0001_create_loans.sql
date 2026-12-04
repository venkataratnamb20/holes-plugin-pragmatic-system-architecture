-- loans schema: who has which tool until when.
-- tool_id and member_id are references owned by other modules; no foreign keys across schemas.
CREATE TABLE loans.loans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id   INTEGER NOT NULL,
    tool_id     INTEGER NOT NULL,
    started_on  TEXT    NOT NULL,
    due_on      TEXT    NOT NULL,
    returned_on TEXT
);

CREATE INDEX loans.idx_loans_member_open ON loans (member_id, returned_on);
CREATE INDEX loans.idx_loans_tool_open ON loans (tool_id, returned_on);

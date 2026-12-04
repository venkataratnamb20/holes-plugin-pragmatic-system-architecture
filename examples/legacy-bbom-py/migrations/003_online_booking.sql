CREATE TABLE vet_schedules (
    id         SERIAL PRIMARY KEY,
    vet_name   VARCHAR(100) NOT NULL,
    weekday    SMALLINT     NOT NULL,
    start_hour SMALLINT     NOT NULL,
    end_hour   SMALLINT     NOT NULL,
    species    TEXT[]       NOT NULL DEFAULT '{dog,cat}'
);

ALTER TABLE appointments ADD COLUMN booked_online BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE appointments ADD COLUMN cancel_fee_cents INTEGER NOT NULL DEFAULT 0;

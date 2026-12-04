CREATE TABLE staff (
    id            SERIAL PRIMARY KEY,
    username      VARCHAR(50) UNIQUE NOT NULL,
    password_hash CHAR(32)    NOT NULL,
    role          VARCHAR(20) NOT NULL DEFAULT 'assistant'
);

CREATE TABLE owners (
    id            SERIAL PRIMARY KEY,
    first_name    VARCHAR(100) NOT NULL,
    last_name     VARCHAR(100) NOT NULL,
    email         VARCHAR(200) UNIQUE,
    phone         VARCHAR(30),
    address       TEXT,
    password_hash CHAR(32)
);

CREATE TABLE pets (
    id         SERIAL PRIMARY KEY,
    owner_id   INTEGER NOT NULL REFERENCES owners (id),
    name       VARCHAR(100) NOT NULL,
    species    VARCHAR(30)  NOT NULL,
    birth_date DATE
);

CREATE TABLE appointments (
    id        SERIAL PRIMARY KEY,
    pet_id    INTEGER NOT NULL REFERENCES pets (id),
    owner_id  INTEGER NOT NULL REFERENCES owners (id),
    vet_name  VARCHAR(100) NOT NULL,
    kind      VARCHAR(30)  NOT NULL DEFAULT 'checkup',
    starts_at TIMESTAMP    NOT NULL,
    status    VARCHAR(20)  NOT NULL DEFAULT 'booked'
);

CREATE TABLE visit_notes (
    id         SERIAL PRIMARY KEY,
    pet_id     INTEGER NOT NULL REFERENCES pets (id),
    vet_name   VARCHAR(100) NOT NULL,
    diagnosis  TEXT,
    treatment  TEXT,
    text       TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE xrays (
    id         SERIAL PRIMARY KEY,
    pet_id     INTEGER NOT NULL REFERENCES pets (id),
    path       TEXT    NOT NULL,
    size_bytes INTEGER NOT NULL
);

CREATE MATERIALIZED VIEW patient_search AS
    SELECT p.id, p.name, p.species, o.last_name FROM pets p JOIN owners o ON o.id = p.owner_id;

# 4. Use a PostgreSQL schema per module

Date: 2026-12-04
Drivers: QA-4, QA-5, QA-8, BC-2

## Problem

Nine modules share one PostgreSQL database (ADR 0002, ADR 0003). Without separation their
tables entangle, joins cross module boundaries, and the later extraction of a module (first
candidate: telematics) becomes a rewrite. The team grows from 5 to about 15 engineers by the
end of year 2 (BC-2). Load does not justify several databases: 22.22 RPS at the year-1 peak,
4.87 GB of booking records after three years (`pa capacity storage`).

## Decision

- One RDS PostgreSQL database with one schema per module (`accounts`, `fleet_catalogue`,
  `telematics`, `booking`, `delivery`, `inspection`, `billing`, `payments`, `notifications`).
- One Django database alias per module, each with `search_path` set to its schema and its own
  database role that can write only that schema; a database router maps each Django app to
  its alias. All aliases point at the same database for now.
- No foreign keys or joins across schemas: modules refer to each other by id and read through
  the other module's `api.py`.
- Telematics raw readings live in a time-partitioned table (one partition per month) with a
  90-day retention job (assumption in `drivers.md`); the latest state per machine lives in a
  small table.
- Boundaries are enforced in CI with import-linter contracts generated from the `modules`
  block of `.pragmatic-arch.json` and with `pa scan modules database`.

## Consequences

### Pros

- A module can move to its own database by changing its alias's connection string.
- Ownership of every table is obvious to newcomers.
- Per-module roles limit what a bug in one module can change.

### Cons

- Migrations and grants per schema; Django's multi-database routing has to be set up once.
- Reports that span modules (the back-office, monthly invoicing) need explicit queries through
  module APIs or a reporting read model, not one SQL join.

## Considered alternatives

- One shared schema (Django's default): rejected, entanglement is cheap to prevent now and
  expensive to undo later.
- A database per module: rejected, nine RDS instances would multiply cost and operations for
  22.22 RPS.
- Table-name prefixes without schemas: rejected, they do not stop cross-module joins or writes.

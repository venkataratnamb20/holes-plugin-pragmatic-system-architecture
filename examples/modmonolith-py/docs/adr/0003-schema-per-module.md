# ADR-0003: One database schema per module

- Status: accepted
- Date: 2026-03-16
- Deciders: Ines, Kofi

## Context

Toolshed runs on one small VM with SQLite and a nightly backup of the data directory. If all modules
used one shared set of tables, any module could read or change any other module's data, which
defeats ADR-0002.

## Decision

- Each module owns a schema named after the module (`catalog`, `loans`, `billing`,
  `notifications`). On SQLite a schema is a separate database file attached to the one application
  connection; table names are always written schema-qualified (`loans.loans`).
- Migrations live in `migrations/<module>/NNNN_description.sql` and are applied per schema by
  `toolshed.shared.db.migrate`. Each schema tracks its own `schema_migrations`.
- A module's SQL only references its own schema. No cross-schema joins, no cross-schema foreign
  keys. Data owned by another module is obtained through that module's facade or kept as a local
  copy fed by events.
- Migrations must be backward compatible with the currently deployed code (add nullable columns,
  backfill, then tighten in a later release).

## Consequences

- Reports that combine data from several modules are assembled in Python from facade calls.
- Splitting a module into its own database later is a configuration change, not a rewrite.

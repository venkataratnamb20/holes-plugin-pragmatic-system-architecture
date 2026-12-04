# ADR-0001: Build Toolshed as a modular monolith

- Status: accepted
- Date: 2026-03-02
- Deciders: Ines (lead), Bart, Kofi

## Context

Toolshed is built by three volunteers in their spare time. The library has around 600 members and
lends 40-60 tools a day; peak load is Saturday morning. We need something that is cheap to host (one
small VM), easy to debug, and easy for new volunteers to understand. At the same time catalog, loans,
billing and notifications change for different reasons and are often worked on by different people.

## Decision

We build one deployable Python application split into business modules (`catalog`, `loans`,
`billing`, `notifications`). Modules are top-level packages under `toolshed/`. The composition root
`toolshed/app.py` wires them together.

## Consequences

- One process, one deployment, one database file to back up.
- Module boundaries are a convention, not a network boundary; they must be protected by review and
  by the rules in ADR-0002 and ADR-0003.
- If a module ever needs to be extracted (for example notifications, to send e-mail in bulk), its
  facade and events are the seam.

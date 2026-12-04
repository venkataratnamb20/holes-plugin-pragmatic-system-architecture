# ADR-0002: Module facades and an in-process event bus

- Status: accepted
- Date: 2026-03-09
- Deciders: Ines, Bart

## Context

Without explicit rules, modules in a monolith end up importing each other's classes and the codebase
turns into a tangle. We want modules to be replaceable and testable on their own.

## Decision

1. The **public surface** of a module is exactly two files: `api.py` (a facade class plus the DTOs and
   exceptions it returns) and `events.py` (immutable event dataclasses). Everything in `domain/` and
   `infrastructure/` is private to the module.
2. Other modules may import a module's `api.py` and `events.py`, and nothing else.
3. Dependencies between modules must form a directed acyclic graph. Intended direction:
   `loans -> catalog`, `billing -> loans, catalog`, `notifications -> loans, catalog`.
   Downstream modules learn about upstream changes through events, not by being called back.
4. Side effects in other modules are triggered through `toolshed.shared.events.EventBus`. The bus
   dispatches synchronously after the publishing module has committed. A failing handler does not
   break the publisher; the failure is recorded in `EventBus.dead_letters` and logged.

## Consequences

- Modules can be unit-tested with fakes for the facades they use.
- A handler failure (for example a broken notification template) is visible in `dead_letters` and
  must be re-driven manually.
- Synchronous dispatch keeps things simple; if we ever need durable delivery we will add an outbox
  table per module.

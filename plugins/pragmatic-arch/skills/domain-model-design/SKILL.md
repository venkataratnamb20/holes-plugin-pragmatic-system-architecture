---
name: domain-model-design
description: "Use when designing or refactoring domain code: aggregates, invariants, value objects, anemic models, design-level Event Storming, or one handler saving several aggregates in a transaction. Python templates included."
user-invocable: false
---

# Domain model design (book Step 7, Stage 4 "Focus on complexity")

When one module's business rules explode — conditionals everywhere, several services
mutating one object, fixes breaking other rules — redesign that module with Design Level
Event Storming and the **Domain Model** pattern. Only that module; the rest stay simple.

## Hard rules

1. **Only for `complex` modules.** A Domain Model is the Stage-4 answer for one module
   whose rules, state transitions and invariants multiply. CRUD-like modules keep
   **Transaction Script** (rejecting it there is dogma); logic-heavy but manageable
   modules try **CQRS on one database** first. Never call a CRUD module "anemic".
2. Design Level Event Storming happens on a **new board**; never draw over the Big Picture
   or Process Level boards.
3. An **aggregate** is the consistency and transaction boundary: everything inside commits
   together or not at all. **One use case changes one aggregate.** A use case that must
   change two signals wrong boundaries — redraw them, do not wrap both in one transaction.
4. The **aggregate root** is the only public entry. Inner entities change only through root
   methods; no direct updates of child rows.
5. Root methods are intention-revealing and **guarded**: check every invariant, then change
   state. No public setters, no state set from outside.
6. **Value objects** are immutable, equal by value and validate themselves on creation (no
   external services inside). **Entities** have an identity that persists through change.
   Replace primitives that carry format rules (email, social security number, money).
7. **Domain events** are past-tense facts raised inside root methods; they mirror the
   business events from the workshops.
8. Do not spread one object's rules over per-operation services (prepare-, modify-,
   cancel-service each mutating the same object) — that is the anemic smell to remove.
9. Steps that change no state (browsing, selecting) are not aggregates: keep them on the
   read side or in the frontend.
10. **One test per invariant**, written before or with the method.
11. Redesign incrementally, one use case at a time, and record the pattern choice as an
    ADR. Keep the module's public API and events stable for other modules.

## Procedure

1. **Confirm the need.** Check the module's `complexity` in `.pragmatic-arch.json` and in
   `docs/architecture/domain/context-map.json`; look for Stage-4 signals (rules piling up
   from regulation, ifology, regressions, a worried team). Measure:
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan domain_model --path .
   ```
   `DOM-COMPLEX-METHOD`, `DOM-MULTI-AGGREGATE-TX`, `DOM-ANEMIC` (complex modules only) and
   `DOM-PRIMITIVE-SENSITIVE` are evidence, not verdicts. If the module is not `complex`,
   stop and recommend the lighter pattern (see `references/when-to-use-domain-model.md`).
2. **Design Level Event Storming** with the developers (and an expert for the rules):
   restate the process with all its rules; timeline left to right; each column reads actor
   → command → rules → event; group commands, rules and events that guard the same state
   and place an aggregate between rules and events; separate stateless steps. Write it as
   `docs/architecture/domain/<module>-design.board.md` (`Level: design`) and lint it:
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/drug-prescription-design.board.md
   ```
3. **Aggregate cards.** Per aggregate: root and identity, inner entities, value objects,
   methods with guards and resulting state, events raised, transaction boundary,
   repository, one test per invariant. Challenge every use case touching two aggregates.
4. **Implement** with the templates in `references/python-templates.md` (or the same shapes
   in the project's language): value objects → entities → root with guarded methods and
   pending events → repository → application service (load, 404 if missing, call one
   method, save, publish events).
5. **Migrate** per `references/redesign-procedure.md`: tests first, one use case at a
   time, old services retired as their logic moves into the root.
6. **Record and re-check.** Write the ADR, set the module's `complexity` to `complex` in
   both files, and re-run the scan.
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Use domain model in drug prescription"
   ```

## Artifacts

- `docs/architecture/domain/<module>-design.board.md` — Design Level board.
- `docs/architecture/domain/<module>-aggregates.md` — aggregate cards and the domain event
  catalogue (name, raising method, payload, consumers, persisted or not).
- The `domain` block in `docs/architecture/domain/context-map.json` keeps the context's
  complexity in sync (other analyzers and the stage detector read it):

```json
{"contexts": [{"name": "Drug Prescription", "subdomain": "Drug Prescription", "complexity": "complex"}]}
```
  (only the changed entry is shown; keep the other keys and lists).
- ADR in the decision log; module `complexity` in `.pragmatic-arch.json`.

## Read when…

| Reference | Read when |
|---|---|
| `references/when-to-use-domain-model.md` | deciding between Transaction Script, CQRS and Domain Model; judging Stage-4 signals |
| `references/design-level-event-storming.md` | running or writing a Design Level board; finding aggregates from invariants |
| `references/tactical-building-blocks.md` | defining value objects, entities, aggregates, events, repositories; aggregate card |
| `references/python-templates.md` | writing value objects, the aggregate root, repository and application service |
| `references/invariant-tests.md` | writing one unit test per invariant |
| `references/redesign-procedure.md` | moving an existing anemic or script-based module to the Domain Model safely |

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

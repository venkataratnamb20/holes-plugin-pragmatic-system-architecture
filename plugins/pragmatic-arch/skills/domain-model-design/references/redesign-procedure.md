# Redesign procedure: from scripts and services to a Domain Model

The book's Stage-4 story: a year after extraction, new regulations bloat the Drug
Prescription module. Conditionals spread, changes break other areas, the team is worried.
A Design Level session reveals four services all mutating Prescription; they are replaced
by one Prescription aggregate. Result: complexity down, maintainability up, performance
unchanged. This file turns that story into a safe, incremental procedure.

## 0. Preconditions

- The module is marked (or proven) `complex`; lighter patterns were considered
  (`when-to-use-domain-model.md`).
- The module talks to others only through its public API and integration events
  (`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path .` shows no
  `MOD-INTERNAL-IMPORT` into it). If not, fix the boundary first; otherwise the redesign
  leaks into neighbours.
- A characterisation test suite exists for the module's endpoints or handlers (write it now
  if missing: current behaviour, including today's error codes).

## 1. Map the current behaviour

1. List the use cases (commands) the module handles and, per use case, every check and
   side effect in the current code (endpoint, transaction script, service, validator).
2. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan domain_model --path .` and attach
   the evidence: complex methods, classes mutated from several services, handlers saving
   several repositories, primitive sensitive fields.
3. Mark rules that are really the same rule implemented twice — they will collapse.

## 2. Design

1. Run Design Level Event Storming on a new board (`design-level-event-storming.md`).
2. Draw the aggregate boundaries from the invariants; write an aggregate card per
   aggregate (`tactical-building-blocks.md`).
3. Check every use case changes exactly one aggregate. For any use case that needs two,
   choose: move the rule, merge the aggregates, or make the second change eventual (a
   domain event handled in its own transaction).
4. Decide where stateless steps go (read side, frontend).
5. Write the ADR ("Use domain model in drug prescription") with the problems, the
   rejected alternatives (keep scripts, CQRS only, split the context) and the cost: more
   concepts, higher entry threshold for newcomers.

## 3. Build the model beside the old code

1. Value objects first, each with tests for valid and malformed input. Replace primitive
   fields at the module boundary (parse once, at the edge).
2. The aggregate root with its guarded methods; one invariant test per guard
   (`invariant-tests.md`), written before the guard.
3. A repository that loads and saves the whole aggregate. Keep the existing tables where
   possible; the model is a code change, not necessarily a schema change. When the schema
   must change, use expand/contract steps (release-strategy skill) so old and new code can
   run side by side.

## 4. Move one use case at a time

For each use case, smallest and most painful first:
1. Point its handler at the aggregate: load → not found → call one method → save → publish
   events.
2. Delete the corresponding service method, validator and duplicated checks.
3. Run the characterisation tests; keep the public API and the integration events
   unchanged, so other modules notice nothing.
4. Commit and release. Never switch every use case in one big-bang change.

Repeat until no service mutates the aggregate's state directly. Then remove public setters
and make inner collections read-only.

## 5. Events and consistency

- Raise past-tense domain events inside root methods; persist them with the aggregate in
  the same transaction (outbox rows when other deployment units consume them).
- Other modules keep receiving the same integration events; map domain events to them at
  the module edge.
- Cross-aggregate effects become event handlers with their own transactions; make them
  idempotent.

## 6. Close the loop

1. Set `complexity: "complex"` for the module in `.pragmatic-arch.json` and for the context
   in `docs/architecture/domain/context-map.json`.
2. Re-run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan domain_model --path .`: the complex
   methods and multi-aggregate transactions should be gone; any remaining `DOM-ANEMIC`
   finding points at a class still mutated from outside.
3. Update the module's test shape: invariant unit tests form the base; keep integration
   tests on the real database for the repository.
4. Record the stage outcome (what changed, drivers re-plotted, Area → Decision row "Code
   structure: Domain Model in Drug Prescription") via the evolutionary-architecture skill.

## Pitfalls during the redesign

- Rewriting the whole module at once instead of strangling it use case by use case.
- Introducing layers, repositories and an aggregate into the CRUD modules "for
  consistency" — patterns stay per module.
- One aggregate per table, mirroring the database instead of the invariants.
- Keeping the old services "for convenience" so state changes have two paths.
- Letting domain events cross module boundaries as-is, exposing internals to other teams.

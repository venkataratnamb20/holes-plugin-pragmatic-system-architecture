---
name: modular-monolith
description: "Use when working inside one deployable: module boundaries, public module APIs, schema per module, allowed dependencies, fixing cross-module imports or cycles, or enforcing them (import-linter, dependency-cruiser, ArchUnit, Spring Modulith). Not for choosing monolith vs microservices."
user-invocable: false
---

# Modular monolith (book Steps 4 and 7)

One deployment unit, code split into highly cohesive modules with hidden internals. The
book's pragmatic default for most systems — as long as the boundaries are real and enforced.

## Hard rules

1. **One module per bounded context** by default (from `context-map.json`); merge close
   contexts or split big ones only for cohesion, team or technical reasons. Modules are
   **business capabilities**, never top-level technical layers (`controllers/`,
   `services/`, `repositories/`).
2. Each module exposes a **public API** (an in-process facade and/or a contracts package
   with integration events). Everything else is internal; other modules import only the
   public part.
3. Modules in one process **never call each other over HTTP**.
4. Sync facade call when the caller needs an answer now; **events** when reacting to a
   fact. Start with an **in-memory queue**; move to a broker only when volume or
   operational pain demands it. Outbox/inbox by the business cost of a lost event first,
   then frequency: when losses become frequent (dozens a day), and from the start for work
   that must not be lost (e.g. external provider calls moved off the request path).
5. **Schema per module from day one** (and a connection-string key per module). No table
   owned by two modules, no cross-schema joins or foreign keys. Separate databases only
   when really needed, busiest module first.
6. **Building Blocks hold technical plumbing only** (error handling, validation mechanism,
   endpoint filters). No domain nouns, no business rules.
7. **No cycles.** Allowed dependencies follow the context map: a downstream module may
   depend on its upstream's public API.
8. **Patterns per module**: Transaction Script for `crud`, CQRS on one database for
   logic-heavy modules, Domain Model only for `complex` ones (Stage 4). Never force four
   layers on every module; do not pre-select patterns before the first release.
9. **Enforce** with architecture tests in CI plus `pa scan modules database`; boundaries
   that are not tested erode.
10. Instances stay **stateless** so the single unit can scale out behind a load balancer.
11. Evolve incrementally: extract one module into its own project at a time; legacy code is
    modularised process by process, never rewritten big-bang.

## Procedure

1. **Inputs.** Read `docs/architecture/domain/context-map.json` (contexts, complexity,
   relations) and any canvases. Brownfield: discover what exists first:
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database --path .
   ```
2. **Module map.** Per module: source context, responsibilities, public API operations,
   integration events published and consumed, private events, schema, allowed
   dependencies and their style (facade, gateway, events), owner team, complexity.
3. **Layout.** Choose the folder layout for the stack and stage
   (`references/folder-layouts.md`): Stage 1 = one project, module folders with process
   slices, a Building Blocks folder.
4. **Data.** One schema and one connection-string key per module; check ORM mappings.
5. **Communication.** Classify each interaction as command, query or event, sync or async;
   no HTTP between modules. Add rows to the deployment step's communication matrix.
6. **Config.** Write the `modules` list in `.pragmatic-arch.json` (below) — context name,
   paths, public globs, `allowed_deps` from the map's relations, `complexity` from the map.
7. **Enforce.** Add the stack's architecture tests (`references/enforcement-recipes.md`)
   and run the scan; fix `MOD-*` and `DB-*` findings or record a justified suppression.
8. **Record** (once the user agrees). ADRs for module boundaries, schema per module and
   communication style:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Use db schema per module"`.

## `.pragmatic-arch.json` modules block

```json
{
  "modules": [
    {"name": "medical-records", "paths": ["src/modules/medical_records/**"],
     "public": ["api.py", "contracts/**"], "allowed_deps": [], "complexity": "crud"},
    {"name": "patient-treatment", "paths": ["src/modules/patient_treatment/**"],
     "public": ["api.py", "contracts/**"], "allowed_deps": ["medical-records"],
     "complexity": "complex"}
  ]
}
```

`public` globs are relative to the module root; `allowed_deps` absent = not enforced, `[]`
= no dependencies allowed. Full field reference: `references/modules-config.md`.

## Artifacts

- `.pragmatic-arch.json` `modules` (the hooks warn on boundary breaks only when declared).
- `docs/architecture/modules.md` — module map table plus the dependency diagram.
- Communication rows go into the `deployment` block of `docs/architecture/deployment.md`
  (owned by the deployment step; add rows, never a second block):

```json
{"communication": [
  {"from": "invoicing", "to": "drug-prescription", "style": "query", "sync": true},
  {"from": "patient-treatment", "to": "invoicing", "style": "event", "sync": false}
]}
```
  (only the changed key is shown; the block also holds verdict, instances, revisit_triggers).

## CLI

- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database --path .` — boundary, cycle,
  dependency, layering and data-ownership findings.
- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path . --format json` — metrics:
  module list, LOC, module graph, cycles.
- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map validate` — before deriving modules.

## Read when…

| Reference | Read when |
|---|---|
| `references/module-boundaries-and-apis.md` | drawing modules from contexts, designing a facade or contracts, legacy modularisation |
| `references/data-separation.md` | schemas, connection strings, shared tables, cross-module queries, reporting |
| `references/module-communication.md` | sync vs events, in-memory queue vs broker, outbox/inbox, the never-HTTP rule |
| `references/per-module-patterns.md` | Transaction Script vs CQRS vs Domain Model, layers vs slices, Building Blocks rules |
| `references/folder-layouts.md` | laying out folders and projects per stage for Python, TypeScript, Java or .NET |
| `references/enforcement-recipes.md` | writing import-linter, dependency-cruiser/Nx, ArchUnit/Spring Modulith or NetArchTest rules |
| `references/modules-config.md` | editing the modules block and reading `pa scan modules database` findings |

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

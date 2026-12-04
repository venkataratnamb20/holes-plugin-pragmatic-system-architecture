# Per-module patterns and Building Blocks

## 1. Choose the pattern per module, not per system

Stage 1 (first release): one simple pattern everywhere is fine — behavioural entities
whose methods check rules before changing state, endpoints orchestrating directly, process
folders (vertical slices) inside module folders. Do **not** pre-select CQRS, DDD or
layers per module before production traffic shows which modules grow.

Stage 2 onwards: you have domain knowledge and usage data, so pick per module:

| Module `complexity` | Pattern | Shape |
|---|---|---|
| `crud` — mostly create/read/update/delete, at most a trivial check | **Transaction Script** | one procedure per business transaction, SQL or a thin ORM, even straight from the endpoint; no layers |
| `complicated` — endpoints with heavy logic, writes guarded by many rules, reads worth optimising | **CQRS on one database** | command + command handler (load → checks → domain call → save); query + query handler (plain SQL fine); endpoints map the request and hand it to an executor |
| `complex` — rules, transitions and invariants multiply (Stage 4) | **Domain Model** | aggregates, entities, value objects, domain events; see the `domain-model-design` skill |

Book case, Stage 2: Patient Treatment (logic-heavy) moved to CQRS on the same database;
the new Reporting module uses Transaction Script with parameterised SQL. Stage 4: Drug
Prescription moved to a Domain Model after regulation bloated it.

The module's `complexity` in `.pragmatic-arch.json` records this choice; the test-shape
and domain-model analyzers read it (for example `DOM-ANEMIC` fires only for `complex`).

## 2. Transaction Script — when yes, when no

- **Yes**: CRUD, almost no logic, one trivial validation.
- **Migrate away** when the script piles up guards and side actions (the book's sketch: not
  found, date in the past, already scheduled, five more checks, an insurance check, three
  extra actions). It becomes hard to read and especially to test.
- Rejecting Transaction Script everywhere is dogma: a reporting module wrapping one SELECT
  in handlers, a domain layer and repositories is the opposite mistake.

## 3. CQRS — on one database

- Split the read+write model into commands (change state, carry validation) and queries
  (return data, no state change).
- Storage-agnostic: one database is fine; a separate read store is an optional later step
  when reads are measured to need it. "CQRS needs two databases" is a myth.
- Fat-endpoint refactoring: move load → checks → domain call → save unchanged into a
  command handler; the endpoint depends only on the executor and returns 204; reads become
  query handlers returning 200, optimised independently (raw SQL) on the same database.

## 4. Vertical slices vs layers

- Default inside a module, also after extraction into its own project: **vertical slices**
  — everything for one business process (endpoint, request/DTO, validator, rules, data
  access) in one folder. Deleting a process deletes its folder.
- Optional per-module layers — API (endpoints, requests, validators), Application
  (commands, queries, handlers, repository interfaces), Infrastructure (bus, repositories),
  Core/Domain (rules, aggregates, value objects, domain events) — only for modules complex
  enough to benefit.
- Forcing the four-layer template on every module, especially CRUD ones, is flagged as
  often the wrong decision: tiny Domain projects and pass-through classes are the signal.

## 5. Building Blocks

- A root folder (Stage 1) or project (Stage 2) or versioned package (Stage 3, after the
  first extraction) for **cross-module technical reuse**: error handling, the business-rule
  validation mechanism, endpoint filters, middleware.
- **No module business logic, no domain nouns** (Appointment, Invoice, Treatment). Domain
  logic found there moves to its owning module. Plugin rule:
  `MOD-DOMAIN-IN-BUILDING-BLOCKS`.
- Building Blocks depend on no module; modules depend on Building Blocks.
- After extracting a module into its own project, Building Blocks left inside the Main
  project create a cycle (Main → module → Main): move them into their own project.
- At Stage 3 (separate deployment units), duplicate or — the book's choice — publish them
  as a versioned package; pin versions (semantic versioning), never path or git-HEAD
  dependencies.
- Shared-kernel code agreed between two contexts is not Building Blocks; keep it in a
  jointly owned package.

## 6. Code shared inside a module

Code used by several processes of one module (the entity, the module persistence) lives
in the module root, not in Building Blocks.

## 7. Pitfalls checklist

| Pitfall | Signal | Remedy |
|---|---|---|
| Same pattern everywhere | identical skeleton in every module despite large size differences | choose per module |
| Fat endpoints | endpoints injecting DbContext/session/repositories; several early 4xx returns; load → mutate → save inside | commands/queries + handlers |
| Forced four layers | `<Module>.Api/.Application/.Infrastructure/.Domain` for CRUD modules | slices unless complexity warrants |
| Overgrown Transaction Script | long procedural handlers with many sequential guards | CQRS and/or a richer model |
| Dogmatic rejection of Transaction Script | handlers + domain layer + repository around one SELECT | Transaction Script with parameterised SQL |
| CQRS needs two databases | read store and sync job introduced with the first handlers | one store first |
| Business logic in Building Blocks | domain nouns in the shared folder | move to the owning module |
| Premature pattern selection | CQRS/DDD/layers chosen per module before the first release | observe first, decide in Stage 2 |

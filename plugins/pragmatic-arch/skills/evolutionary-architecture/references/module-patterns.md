# Code structure and per-module patterns across the stages

## Stage 1 layout (one production project)

```
App/                                  # single production project, single deployable
  AppointmentScheduling/              # module = bounded context; own DB schema
    ScheduleAppointment/              # process = vertical slice: endpoint, request,
      ScheduleAppointmentEndpoint     #   validator, rules, data access, entities
      ScheduleAppointmentRequest
      CannotBeScheduledWithoutValidInsurance   # business rule
    ConfirmAppointment/
    Appointment                       # shared inside the module: behavioral entity
    AppointmentSchedulingPersistence
  Invoicing/  PatientTreatment/  ...
  BuildingBlocks/                     # technical plumbing only, referenced directly
    ErrorHandling/  EndpointFiltering/  Validation/
```

Rules:
- Deleting a process means deleting its folder.
- BuildingBlocks holds error handling, the rule-validation mechanism, endpoint filters —
  never module business logic or domain nouns.
- One connection-string key per module, all pointing at the same database at first; one
  schema per module. Moving a module to its own database later is a config change.
- Architecture tests (the book prefers "solution structure tests") in CI: one test per
  rule, e.g. module A must not depend on module B's internals; implementations of an
  interface are sealed. Use ArchUnit-style libraries where they exist (see the
  `modular-monolith` skill for import-linter, dependency-cruiser, NetArchTest recipes).

Product vertical slices (Extra 1, small releasable features) are a different idea from
this code-structure vertical slice; don't mix them up in records.

## Business logic placement

| Stage | Default | Switch away when |
|---|---|---|
| 1 | Behavioral entity: methods check rules, then change state; endpoint orchestrates | the entity keeps gaining properties and rule checks (God class) |
| 2, CRUD module | Transaction Script: one procedure per transaction, parameterised SQL or thin ORM, even inside the endpoint | the script accumulates guards and side actions |
| 2, logic-heavy module | CQRS on the **same** database: commands + handlers own loading, checks, domain call, save; queries + handlers optimise reads (raw SQL is fine); endpoints only map and dispatch | rules, state transitions and invariants multiply |
| 4 | Domain Model: value objects, entities, aggregate root with guarded methods, past-tense domain events | a use case needs two aggregates → redraw boundaries |

Transaction Script tipping point (book illustration, not a hard threshold): one lookup, one
guard and one write is fine; around eight guards plus an insurance check plus three extra
actions means switch patterns. Rejecting Transaction Script for CRUD modules is as wrong as
keeping it for a complex one.

Do not pre-select patterns per module before the first release: observe numbers, user
behaviour and evolution first, then decide in Stage 2.

## Stage 2: extracting a module into its own project (same process)

1. Pick the most problematic module (most complex, most used, most conflicts).
2. Create a project; move the module folder unchanged (keep its vertical slices).
3. Reference it from Main, which still registers and starts every module.
4. Rebuild; expect a cycle if the module uses shared code still inside Main.
5. Move BuildingBlocks into its own project; reference it from Main and every module.
6. Verify everything runs in one process; then repeat with the next module.
7. Create every new module directly as its own project.

Python, Java, TypeScript and .NET equivalents of a "production project": a package with its
own build manifest, a Gradle/Maven module, an npm workspace, a .NET project.

Optional per-module layers, only for modules complex enough to pay for them: API
(endpoints, requests, validators), Application (commands, queries, handlers, repository
interfaces), Infrastructure (repositories, bus implementation), Core/Domain (rules,
aggregates, value objects, domain events).

## Stage 2: reporting across modules

Few reports → a dedicated Reporting module (its own project) with Transaction Script and
parameterised SQL, one endpoint per report with a role check. Many reports → a third-party
tool becomes worth its price. A failed role check should return 403 (the book's sketch shows
400; don't copy sketches literally).

## Stage 2: splitting a team

Communication lines in one team: L(n) = n(n−1)/2 → 4 people = 6 lines, 10 = 45,
14 = 91 (nobody stays equally informed).

1. Compute L(n) for the current team and for candidate splits (groups of 3–4 on
   communication grounds alone).
2. Map teams to bounded contexts (modules are 1:1 with contexts): keep chatty contexts in
   one team, pair small unrelated modules, give each team its area's future features.
3. Balance with the competency matrix; missing skills reduce the number of viable teams
   (case: maths said 3/3/4/4, competencies forced 5/5/4).
4. Coordinate through the context map; reshuffle when problems appear.

## Messaging thresholds

| Situation | Book guidance |
|---|---|
| About one lost event every two weeks | fix by hand; no outbox yet |
| Dozens of failures a day | outbox (producer) + inbox (consumer, idempotent) + cleanup job |
| In-memory queue struggles with volume, or managing it causes many complaints | move to an external broker |
| Modules run in **separate processes** (after a Stage 3 extraction) | external broker is required; keep outbox/inbox |
| Sync call between deployment units | avoid; allowed only for a critical operation that needs an immediate answer |

Details and per-stack templates: the `messaging-reliability` skill.

## API versioning and breaking changes

- Introduce versioning **before** the first breaking change.
- Path versioning (`api/v1/...`): obvious, cache-friendly; clients must change URLs; messy
  beyond two live versions.
- Header versioning: clean URLs; less visible; the backend must route on headers.
- SemVer: patch = compatible fix, minor = compatible feature, major = breaking change.
- Shipping a breaking change: add v2 next to v1 → announce a deadline (example: 90 days;
  large or slow organisations may need over a year) → keep v1 until clients migrate →
  retire v1 → bump the major version → record an ADR.

## Stage 3: extraction checklist (summary)

- Triggers present (traffic share, redeploy frequency, second team) and a positive P&L.
- The module already talks to others only through public APIs and messages; otherwise
  price the refactor into the P&L.
- Separate repo recommended, monorepo acceptable.
- Building blocks become a versioned package referenced by both units (pin versions).
- Producer outbox → relay → broker → consumer inbox; no HTTP between units unless critical.
- Scale the extracted service independently (instances, read replicas); leave room for
  further extractions; write the ADRs.

Full ladder and worksheets: the `scaling-ladder` skill.

## Stage 4: pointers

Design-Level Event Storming legend: actor, command, rule, event (past tense), aggregate
between rules and events. Aggregate card: root and identity, inner entities, value objects,
methods with invariants, events raised, transaction boundary, repository, one test per
invariant. Templates: the `domain-model-design` skill.

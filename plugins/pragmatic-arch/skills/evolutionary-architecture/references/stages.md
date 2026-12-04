# The four evolution stages: triggers, defaults, results

Every stage runs the same loop:

1. Write down **what changed**, with numbers (customers, users, traffic, features, team,
   requirements, observed module behaviour).
2. **Recompute** RPS (average and peak) and each module's share of traffic and changes.
3. **Re-plot** Performance, Complexity, Maintainability (low/medium/high plus an arrow).
4. Pick the **one focus driver** that blocks delivery most.
5. Fill the **problems table** (Performance / Deployment strategy / Code structure / Team
   structure / Communication / Functional requirements).
6. **Decide**, limiting damage to the other drivers.
7. Re-plot, write the **Area → Decision** table, update the current-state diagram and the
   decision log.

The order Simplicity → Maintainability → Growth → Complexity is the book's running case,
not a law. The only rule: later stages bring harder decisions.

---

## Stage 1 — Focus on simplicity

**When.** Greenfield or MVP; domain knowledge low, so early decisions are likely wrong;
forecast load small; one small team; time to market matters.

**Case numbers.** 3–5 clinics, 1,000–1,500 patients, ~100 staff → about 2.15 M requests a
month over 20 days × 12 active hours → **≈ 2.5 RPS** average. A 99.5% cloud SLA was enough.
The hosting choice still had to cope at 5× that load. Plugin note: always compute a peak
too; if 80% of traffic lands in one hour the peak is roughly 10× the average.

**Questions.** Which decisions must be made now and which can wait? Which market and load
assumptions are we betting on? Does each component solve a problem we have today? How
long until a new hire is productive? What do tenants, opening hours, time zones and
devices look like? What does the competency matrix say?

**Defaults.**
- Hosting: the simplest PaaS while load is low and nobody has ops skills; move to IaaS only
  when PaaS gets too costly *and* the team can run VMs. Hybrid is valid.
- Backend: a modular monolith (Step 4); stack from the team's competency matrix.
- Frontend: a PWA when requirements allow; outsource if skills are missing.
- Code: one production project; one folder per module named after its bounded context;
  inside it one folder per business process (vertical slice); module-wide code in the
  module root; cross-module technical plumbing in a root `BuildingBlocks` folder.
- Logic: behavioral entities whose methods check rules then change state; endpoints run
  the workflow directly (load → 404 if missing → call behaviour → save → 204).
- Data: one relational DB, one schema per module, one connection-string key per module
  (all identical at first, so a later split is a config change).
- Communication: synchronous calls through a module's public facade (no HTTP) and events
  over an in-memory queue. Outbox/inbox only once failures reach dozens a day.
- Architecture (structure) tests in CI: module A must not reference module B's internals.
- API: plural resources with sub-resources; versioning in place before the first breaking
  change.
- Decision log started on day one (`0001-record-architecture-decisions`).

**Driver snapshot.** Performance high, Complexity low, Maintainability high.

**Result table (case).**

| Concern | Choice in the case |
|---|---|
| How it ships | One deployable: a modular monolith |
| Projects holding production code | One |
| Layout of the code | Vertical slices inside module folders |
| Communication | Sync via public facade (no HTTP) + async via in-memory queue |
| Database | Single DB, schema per module |

**Watch for.** Entities growing into God classes; modules growing unevenly; MVP shortcuts
that need a repayment date (register them in the tech-debt register).

---

## Stage 2 — Focus on maintainability

**When.** Only after real production traffic has validated (or broken) the MVP
assumptions. Book triggers, any of:
- some modules explode with features while others are untouched since the MVP;
- a few modules carry most of the usage; a "simple" module turned complex;
- many features shipped plus new cross-module needs (reporting);
- the team grew (case: 4 → 14) and everyone commits to one project: merge conflicts,
  all-hands agreement for package upgrades, information that stops flowing;
- lost events are too frequent to repair by hand;
- endpoint classes keep growing and become hard to follow.

**Case numbers.** 20 clinics (+3 a month), 500 staff, 10,000 patients → about 13 M
requests a month → **≈ 15 RPS**. At ~50 ms per request one instance still copes, so
performance is not the focus yet.

**Driver snapshot.** Start: P down, C up, M down and blocking → focus on M.
End: P unchanged, C up, M up.

**Defaults.**
- Split code into several production projects **inside the same deployable**, one module at
  a time, most painful first (most complex, most used, most conflicted). New modules start
  as projects. Extraction of a well-modularised module takes about a few days for two
  people.
- Move BuildingBlocks into its own project to break the Main ↔ module cycle. Allowed
  references: Main → modules; Main and modules → BuildingBlocks; BuildingBlocks → nothing
  module-specific.
- Keep vertical slices inside extracted projects; add layers only to modules complex
  enough to pay for the indirection.
- Choose a pattern **per module**: Transaction Script for CRUD-like modules (reporting with
  one role check and parameterised SQL), CQRS on the **same** database for logic-heavy
  modules (commands, queries, handlers, endpoints that only dispatch).
- Split the team by bounded context, balanced by the competency matrix, coordinated via
  the context map. Revisit when problems appear.
- Harden async messaging with outbox + inbox and a cleanup job; keep the in-memory queue
  unless message volume or operational pain call for a broker.

**Result table (case).**

| Area | Decision |
|---|---|
| Deployment strategy | Single unit (unchanged) |
| Production code projects | 5 (Main, two extracted modules, BuildingBlocks, Reporting) |
| Code structure | CQRS in the complex module; Transaction Script in Reporting |
| Team structure | 3 teams (5/5/4) owning bounded contexts |
| Communication | Sync via public API; async via in-memory queue with outbox/inbox |
| Database | Single DB, schema per module (unchanged) |

**Accepted cost.** More moving parts and a higher entry threshold for newcomers; ease it
with a project map, per-module pattern notes and ADRs.

---

## Stage 3 — Focus on growth

**When.** Performance is the falling driver: customers complain about speed; infra spend
is high and rising (case: more than 15% of revenue); scaling is slow or expensive; one
module dominates traffic (case: 40%) and changes several times a day, forcing whole-app
redeploys; that module needs a second team.

**Case numbers.** 300 clinics (+30–35 a month), 30k staff, 100k patients → about 630 M
requests a month → **≈ 730 RPS** (≈ 50× Stage 2). At 100 ms per request that needs 73
concurrent threads: 19 instances at 4 threads each.

**Driver snapshot.** Start: P low and falling, C high, M medium and falling.
End: P restored, C up, M down.

**Defaults (in order; stop at the first rung that solves it).**
1. Confirm the pain and **measure per component** (percentiles, not averages). The
   bottleneck is often the database, not the API.
2. Size the API: threads = RPS × latency; prefer async I/O for I/O-bound work. Vertical
   scaling is a quick fix far from the ceiling; horizontal needs a multi-instance-ready app.
3. Walk the DB ladder: indexes → query review → read replicas (reads dominate) →
   partitioning by hash (one huge table) → sharding (one node cannot cope).
4. Cache **last**, only for data read often and changed rarely, with TTL, invalidation and
   a rebuild path.
5. Run the P&L: payback = migration cost ÷ (monthly savings − added distribution cost).
   Reject when savings do not exceed the added cost or payback is too long. The book's own
   example (~33 months before distribution costs) is a cautionary one.
6. Only then **extract the hot module** into its own deployment unit: shared plumbing
   becomes a versioned package, cross-unit async goes through an external broker with
   outbox/inbox kept, and no direct HTTP between units except critical calls that need an
   immediate answer.

Details and worksheets: apply the `scaling-ladder` skill.

**Result table (case).**

| Area | Decision |
|---|---|
| Deployment strategy | 3 units: monolith, extracted hot service, building-blocks package |
| Database | Read replicas for the hot service |
| Communication | In-process calls inside the monolith; external broker with outbox/inbox between units; no HTTP between units |
| Code structure | Building blocks published as a versioned package |

---

## Stage 4 — Focus on complexity

**When.** Performance and costs are fine and growth is slowing, but new external rules
(case: regulation) land in one module; behavioral entities or transaction scripts fill with
conditionals and cross-checks; several services mutate the same object; one change breaks
another; the owning team raises maintainability concerns.

**Driver snapshot.** Start: P flat, C up, M very low. End: P flat, C down, M up.

**Defaults.**
- Do not keep growing the entity or script, and do not split logic into per-operation
  services that each change shared state.
- Run Design-Level Event Storming on the troubled process: actor → command → rules →
  event; group what guards the same state into an aggregate.
- Rebuild the module with the Domain Model: value objects, entities, an aggregate root
  with guarded, intention-revealing methods, past-tense domain events.
- One use case changes one aggregate; if it needs two, redraw the boundaries.
- Steps that do not change state may move to the frontend.

Details and templates: apply the `domain-model-design` skill.

**Result table (case).**

| Area | Decision |
|---|---|
| Code structure | Domain Model with an aggregate in the regulated module |
| Other areas | Unchanged |

---

## Exit and revisit triggers (write them into every record)

- Back to Stage 2 work: team growth or new conflict patterns in a module that was quiet.
- Into Stage 3: performance complaints, infra cost share rising toward the business's pain
  point, one module's traffic or redeploy share standing out.
- Into Stage 4 for one module: rules, conditionals or cross-checks multiplying there.
- Revisit Stage 1 choices whenever a deployment-strategy ADR names a revisit trigger.

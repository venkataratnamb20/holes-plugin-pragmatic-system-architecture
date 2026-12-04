# Microservices: boundaries, operations, smells, extraction

Read this when the verdict is distributed (`extract-triggering-modules` or `microservices`),
or when an existing set of services needs review. A microservice here means an independently
deployable unit in its own process; two of them are already a distributed system, one is
still a monolith. There is no right number of services.

What distribution buys: change isolation (redeploy and roll back only what changed — the
main benefit), ownership per team, failure isolation (only if the others can work without
the failed one) and independent scaling. What it costs: more moving parts, mandatory
observability, network errors and latency, a larger attack surface, harder testing and
operations, and boundaries that move a lot in the first weeks and months.

## 1. Boundaries

1. Start with one service per bounded context (Step 2), especially in greenfield work with
   unknown numbers.
2. Estimate calls between each pair of contexts per business operation. **Merge** close,
   chatty pairs, above all when one side is small (book example: drug prescription checks
   drug availability on every prescription, so they belong together).
3. **Red flag:** one operation needs 5 other services. Redraw that boundary.
4. **Split** a feature that becomes a bottleneck into its own unit (book example: reminders
   inside appointment scheduling hit their limit at 100,000 patients and became a separate
   service that scales on its own).
5. Inside a merged service, keep a database or schema per module.
6. Boundaries drift; a part of a service may become its own service later. Record each move
   as an ADR.

## 2. Deploying changes

- One pipeline per service, triggered by path filters, deploying only that service. A single
  workflow that ships every service on every commit cancels the main benefit.
- Version each service on its own; no shared VERSION file, no umbrella chart bump.
- Many units multiply the version combinations to test (n units × v versions → vⁿ
  combinations): prefer per-service integration tests plus contract tests over cross-service
  E2E (see the `testing-strategy` skill).
- Services that always change together are one service: merge them.
- Release strategy per unit: apply the `release-strategy` skill to each.

## 3. Scaling

- Scale only where needed: each service gets its own instance count; put a load balancer in
  front of any service with 2 or more instances. Instances must be stateless.
- Total instances = Σ (services × instances each). Book example: 10 services × 1 + 4 × 3 +
  2 × 10 = 42.
- A single heavily used feature can move further out into a nanoservice or serverless
  function to cut instance cost.
- Size each service from its own RPS and latency:
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4`.

## 4. Database per service

Options, in increasing isolation and cost:

| Option | Shape | Risk |
|---|---|---|
| 1 | separate schemas on one instance | one instance outage stops every service |
| 2 | separate databases on one instance | same single point of failure |
| 3 | separate databases on several instances (one per service, groups per instance, or one replicated instance) | more to run and pay for |

Guidance: a small system runs one instance plus a replica as a backup; when one instance is
too small, spread across several, each with an optional replica. Whatever the option:

- one owner per table; no service reads or writes another service's tables or schema;
- when A needs B's data: call B, or keep a local copy updated by B's events (a cache that B
  keeps current);
- (plugin addition) separate database credentials per service so ownership is enforced.

## 5. Entry point: API gateway

- Without one, every service repeats auth and rate limiting, exposes its own public entry
  point and needs a per-stack solution.
- With one: a single component for authorization, rate limiting (also the Step 8 defence
  against DoS) and routing; adding a service needs no new public setup. Cost: one more
  component to deploy, host and pay for.
- Run more than one gateway instance, or it becomes a single point of failure. Only the
  gateway is public (plugin addition implied by the book's point about fewer entry points).
- Backend-for-frontend is not in the book (plugin note): consider one only when web, mobile
  and partner clients need very different shapes and aggregation logic piles up in the gateway.

## 6. Communication between services

- **Synchronous** (REST or gRPC, direct or through an intermediary): immediate result,
  simple, but temporary tight coupling. If B is down, A waits, retries and must handle total
  failure; B's latency becomes A's latency; reading B's data means calling B every time;
  fan-out grows into chains.
- **Asynchronous** (events through a broker, AMQP or MQTT most often): non-blocking, the
  services do not know each other, but data becomes eventually consistent and the broker is a
  single point of failure until replicated.
- **Default for microservices: events.** Keep sync calls for real needs only: an immediate
  answer or strong consistency (payment, stock checks). Mix styles per process.
- With events: outbox on the producer, inbox on the consumer, DLQ, and 3 broker instances
  (2 drops back to a single point of failure after one failure; 3 allows maintenance with
  full redundancy). Details and per-stack templates: the `messaging-reliability` skill.
- Never assume the network is reliable; write down how each flow recovers after a network
  partition.
- Number for a synchronous chain (plugin arithmetic): availability multiplies.
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla composite --expr "serial(99.5, 99.5, 99.5, 99.5, 99.5)"`
  gives about 97.5% for five services at 99.5% each.

## 7. Distributed-monolith smells and how the scanner reports them

The book never uses the term "distributed monolith"; the plugin groups under it the
conditions the book warns about or that cancel the benefits of distribution. Run:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan deployment database --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan messaging modules
```

Each finding carries a rule id, severity, file:line evidence and a remedy. The JSON envelope
is `{"tool", "version", "schema_version", "command", "result"}`; exit code 1 means findings at or
above `--fail-on`.

| Smell (source) | Rule / metric | What it detects | Remedy |
|---|---|---|---|
| Shared tables across services (plugin, inferred from the book's data rules) | `DB-SHARED-TABLE` | same table created or mapped by more than one service/module (SQL, SQLAlchemy, Django, JPA, EF Core, TypeORM, Prisma) | one owner; others use the owner's API or events |
| Reading another service's tables | `DB-CROSS-MODULE-QUERY` | raw SQL in A naming B's tables or schema | API call or local read model |
| One database behind every service | `DB-SHARED-CONNECTION` | the same connection string or DB name in 2+ deployables | per-service DB or schema plus a replica |
| No schema boundaries | `DB-NO-SCHEMA-PER-MODULE` (info) | everything in the default schema | schema per module/service |
| Coupled deployables | `DEP-DISTRIBUTED-MONOLITH` | 2+ deployables plus shared DB, cross-service imports or a shared domain library | merge, or separate data and contracts |
| Sync call chains / fan-out (book) | `DEP-SYNC-CHAIN` | service→service HTTP from `*_URL` settings and k8s DNS names; the book's red flag is one operation reaching 5 services; depth ≥ 3 is a plugin default | events with outbox/inbox; merge chatty pairs |
| Lock-step releases (plugin framing of change isolation) | `DEP-LOCKSTEP-CI` | one workflow deploys all services, no path filters | one pipeline per service |
| Distribution without need | `DEP-OVERENGINEERING` | more deployables than active contributors, or k8s/broker/cache at tiny scale (thresholds plugin default) | fold back into a modular monolith |
| Single gateway, broker or DB instance (book) | `DEP-SINGLE-REPLICA` | `replicas: 1` on gateway, broker or DB; severity grows with the SLA | gateway > 1, broker × 3, DB + replica |
| Events without reliability (book) | `MSG-DUAL-WRITE`, `MSG-NO-DLQ`, `MSG-NO-IDEMPOTENCY` | publish after commit without outbox, no DLQ or retry cap, consumers without dedupe; high only across deployment units | outbox, inbox, DLQ |
| Cross-service code references | `MOD-INTERNAL-IMPORT`, `MOD-UNDECLARED-DEP` | imports of another service's internals | contracts package or messages |

Useful metrics in the JSON: `deployables`, `deployable_count`, `infra_components`,
`service_call_graph` (deployment); `tables_by_owner`, `schema_per_module` (database);
`brokers`, `outbox_present`, `inbox_present` (messaging).

Smells the scanner cannot see — check by hand: no tracing or correlation ids across services;
eventual consistency on flows that need strong consistency (payment, stock); whole-service
scaling for one hot endpoint; an ADR choosing microservices with no user, RPS, team or cost
numbers; microservices from day one with one team and low traffic (fold back).

## 8. Extraction procedure (one module at a time)

Preconditions: at least two factors present for this module or the system, a positive P&L,
and a module that already talks to others only through public APIs or messages (otherwise
price the refactor into the P&L first).

1. **Verify triggers and P&L.**
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000`.
   Reject when the saving does not exceed the added running cost or the payback is too long
   (the book's own example, about 33 months before distributed-ops costs, is a warning).
2. **Make observability ready** (logs, metrics, traces) before or with the first extraction.
3. **Move the code out.** The monolith must lose all knowledge of the module; a separate
   repository is recommended, a monorepo is acceptable.
4. **Shared plumbing becomes a versioned package** (technical building blocks only, no domain
   code), referenced by both units with pinned versions. You now run three units: monolith,
   service, package.
5. **Messages cross processes through an external broker**: producer writes its outbox, a
   relay publishes, the consumer stores to its inbox and processes from there.
6. **No direct HTTP between the units**, except a critical operation that needs an immediate
   answer; in-process public-API calls inside the monolith stay as they are.
7. **Give the service its own data** (database or schema plus replica) and its own pipeline.
8. **Scale it independently**; leave room for later extractions.
9. **Record** a superseding ADR, update the `deployment` block (`verdict`,
   `communication`, `revisit_triggers`) and the stage record (`evolutionary-architecture`).

## 9. When not to distribute (quick check)

- Many unknowns, average numbers, one team, no distributed experience, full infra ownership.
- No observability, no broker skills, no one to run a gateway.
- A rewrite proposal: legacy systems are modularised step by step (behavioural
  decomposition, tactical forking, strangler fig), never rewritten in one go.

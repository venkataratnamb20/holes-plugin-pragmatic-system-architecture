---
name: scaling-ladder
description: "Use when a running system is slow (latency, p95/p99, a slow endpoint) or near capacity and someone proposes a cache, read replicas, sharding, a bigger database or extracting a hot module. Walks the ladder: measure, fix the API, tune the DB, cache last, check P&L."
user-invocable: false
---

# Scaling ladder (book Step 7, Stage 3 "growth")

Goal: restore performance at the lowest cost by scaling what already exists to its economic
limit, fixing the measured bottleneck rung by rung, and extracting a hot module only when the
profit-and-loss calculation pays it back.

## Hard rules

1. **Measure before acting.** Find the bottleneck per component (API, database, broker,
   third parties) from latency distributions: p50, p95, p99 — never averages (10 ms and
   100 ms requests average to 55 ms, which describes neither). Never assume the API is the
   bottleneck (the book's example: 3 ms in the API vs 97 ms in the database).
2. **Climb in order; do not skip rungs:**
   1. API sizing and async I/O;
   2. database: indexes → queries → vertical scaling → read replicas → partitioning (hash
      key) → sharding;
   3. cache, last;
   4. P&L;
   5. extract the hot module.
3. **Scale what exists to its limit first.** Limits are cost that becomes too high, scaling
   that becomes too slow, or too many instances to operate. One fixed component often removes
   the need for a migration.
4. **Cache last**: only after the database rungs are exhausted AND scaling cost starts to
   threaten the business; only for data read often and changed rarely; with expiry,
   consistency and rebuild-after-restart decided up front.
5. **No extraction without a positive P&L.** Payback = migration cost ÷ (monthly saving −
   added monthly running cost). Reject when the saving does not exceed the added cost or the
   payback is too long (the book's own example, about 33 months before distributed-ops costs,
   is a warning, not a target). Rule of thumb: extraction that costs more than a year of
   whole-app scaling rarely makes sense.
6. **Extract only the hot module**, and as a move, not a refactor: shared plumbing becomes a
   versioned package, cross-unit messages go through an external broker with outbox and
   inbox, and there is no direct HTTP between the units except for a critical operation that
   needs an immediate answer.
7. **Every new component or extraction gets an ADR** naming the rungs already exhausted, the
   numbers and its cost as a share of the running cost.
8. **All numbers come from `pa`**, never mental arithmetic.

## Procedure (growth triage)

1. **Confirm the pain with numbers**: what changed (users, tenants, requests, infra cost as a
   share of revenue, complaints) and recomputed RPS:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 30000 --requests-per-user 1000 --per day --active-days 20 --active-hours 12`
   (run once per actor group and add the averages; replace the figures).
2. **Per-component latency** (traces, APM, slow-query log): which tier dominates at p95/p99?
   Is the work I/O-bound or CPU-bound?
3. **API rung**: threads = RPS × latency ÷ 1 s; instances from threads per instance:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4`
   (book vector → 19). Use async/await for I/O-bound work; instances must be stateless
   behind a load balancer. Details: [references/measure-and-size.md](references/measure-and-size.md).
4. **Database rungs** with the checklist in
   [references/database-ladder.md](references/database-ladder.md): classify the load, index,
   review queries, scale up, add read replicas for read-heavy paths that tolerate staleness,
   partition one huge table by a hash key, shard only when one node cannot cope.
5. **Cache rung** only per rule 4; size it and price it:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 400 --running-monthly 30000`
   ([references/cache.md](references/cache.md)).
6. **If one module still drives scaling or redeploys** (book case: about 40% of traffic,
   redeployed several times a day, a second team on it): gather evidence with
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history` (module churn) and
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules messaging` (coupling, outbox/inbox),
   then compute the P&L:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000`.
7. **Extract** per [references/pnl-and-extraction.md](references/pnl-and-extraction.md) and
   the `deployment-strategy` skill's microservices reference.
8. **Record**, once the user agrees: `docs/architecture/scaling.md`
   ([references/scaling-template.md](references/scaling-template.md)), an ADR per decision
   via `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Add PostgreSQL read replicas for reporting reads"`,
   the updated `deployment` block when a unit is extracted, and the Stage 3 record through the
   `evolutionary-architecture` skill (`stage` block in `evolution.md`).

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 30000 --requests-per-user 1000 --per day --active-days 20 --active-hours 12
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 100000 --requests-per-user 300 --per month --active-days 20 --active-hours 12
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 400 --running-monthly 30000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules messaging deployment --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" stage
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Add PostgreSQL read replicas for reporting reads"
```

The two `rps` lines reproduce the book's Stage 3 load (staff per day plus patients per month,
20 working days × 12 h): about 694 + 35 ≈ 730 RPS.

## Artifact: `docs/architecture/scaling.md`

Capacity worksheet, database checklist, cache card (if any), P&L sheet and the extraction
plan (if any). When a module is extracted, update the existing `deployment` block in
`deployment.md` (one block per repository) through a superseding ADR:

```pragmatic-arch deployment
{"verdict": "extract-triggering-modules", "instances": 6,
 "communication": [{"from": "patient-treatment", "to": "invoicing", "style": "event", "sync": false}],
 "revisit_triggers": ["another module above 40% of traffic", "infra cost above 15% of revenue"]}
```

## Read when…

- `${CLAUDE_PLUGIN_ROOT}/skills/architecture-journey/references/principles.md`: before
  proposing a cache, a new database or an extraction (the 12 guardrails).
- [references/measure-and-size.md](references/measure-and-size.md): percentiles, per-component
  bottlenecks, threads and instances, vertical vs horizontal, statelessness, known spikes.
- [references/database-ladder.md](references/database-ladder.md): indexes, queries, replicas
  and consistency, partitioning and sharding with hash keys, the checklist.
- [references/cache.md](references/cache.md): when a cache is justified, what to cache,
  sizing, the cache card.
- [references/pnl-and-extraction.md](references/pnl-and-extraction.md): the P&L formulas and
  worked numbers, extraction triggers and readiness, the extraction steps.
- [references/scaling-template.md](references/scaling-template.md): `scaling.md` sections.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

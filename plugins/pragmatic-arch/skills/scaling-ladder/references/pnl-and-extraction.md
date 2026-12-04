# P&L before extraction, then extract the hot module

## Two P&L views (both from the book)

**Scale the whole app vs extract the hot module (Step 4).**

- monthly saving = N × (C_whole − C_module), where N is the instance count needed at peak,
  C_whole the monthly cost of a whole-app instance and C_module of a module-only instance.
- year-one net = 12 × monthly saving − extraction cost (plugin addition: minus the new running
  costs).
- Book example: N = 200, C_whole = $50, C_module = $5 → $9,000 a month, $108,000 a year;
  minus $10,000 of extraction → about $98,000 in year one.
- Rule: if extraction costs more than about a year of whole-app scaling, it rarely makes sense.
  The bigger the app, the less sense whole-app scaling makes.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 10000 --new-monthly 1000 --migration-cost 10000
```

**Migration payback (Step 7).**

- S = current monthly cost C0 − monthly cost after the change C1.
- M = migration cost, INCLUDING refactoring into cohesive modules first when needed.
- A = added monthly cost of distribution (operations, observability, broker, on-call); the
  book names this cost without quantifying it.
- Payback months = M ÷ (S − A). Reject when S ≤ A or the payback is too long for the business.
- Book example: $30k → $15k a month saves $15k; migration $500k → about 33 months (close to
  three years) BEFORE any distributed-ops cost — treat it as a cautionary result.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000
```

## P&L sheet (for `scaling.md` and the ADR)

| C0 | C1 | S | M | A | Payback (months) | Year-one net | Decision |
|---|---|---|---|---|---|---|---|

## Extraction triggers (book case) and evidence

| Trigger | Evidence |
|---|---|
| One module carries a large share of traffic (case: about 40%), so the whole app scales for it | per-route or per-module traffic from APM or access logs |
| It changes several times a day, forcing whole-app redeploys | `scan history` module churn and deploy history |
| It needs its own team | team plan, CODEOWNERS |
| Infra cost high and rising (case: above 15% of revenue) | finance numbers |

These map to the deployment-strategy factors (MS4 high usage, MS3 change frequency, MS6
teams, MS2 going off the scale): at least two present, plus a positive P&L.

## Readiness: a move, not a refactor

Check before extracting (scan: `scan modules messaging`):

- The module talks to others only through public APIs and messages (no reaching into other
  modules' internals, no shared tables).
- Which building blocks it uses, and who will version them.
- Which calls truly need a synchronous answer.
- Outbox and inbox in place (or planned as part of the move).
- Separate repository or monorepo (separate recommended, monorepo acceptable).

If the module is not cohesive yet, price the refactor into M — or modularise first and
revisit the P&L.

## Extraction steps

1. Verify the triggers and the P&L (above).
2. Move the code out; the monolith must lose all knowledge of the module.
3. Create the new repository (recommended) or a monorepo folder with its own pipeline.
4. Turn the shared building blocks into a versioned package (NPM/NuGet-style) referenced by
   both units with pinned versions; technical plumbing only, no domain rules. You now run
   three units: the monolith, the service and the package.
5. Route cross-unit async messages through an external broker: the producer writes its
   outbox, a relay publishes, the consumer stores to its inbox and processes from there
   (`messaging-reliability` skill for templates).
6. Keep in-process public-API calls inside the monolith; forbid HTTP between the units unless
   a critical operation needs an immediate answer.
7. Give the service its own data and scale it on its own (the book's figure: several service
   instances, a primary database plus three read replicas). Leave room for later extractions.
8. Record the ADRs (extraction, package, broker), update the `deployment` block and the stage
   record.

Accepted costs to write down: network errors and partitions, latency, one more component (the
broker), package versioning work, complexity up and maintainability down while performance
recovers.

## Pitfalls

| Pitfall | Signal | Remedy |
|---|---|---|
| Migration without P&L | extraction ADR or PR with no cost, payback or traffic numbers | P&L first; scale to limits |
| Whole-app scaling for one module | one module ≫ others in endpoint hits; many monolith replicas | extract if the P&L allows |
| Redeploy-everything churn | one module dominates commits; several deploys a day | separate unit |
| Duplicated building blocks | near-identical `common/` trees across units | versioned package |
| Unpinned shared package | path or git-HEAD dependencies | semantic versioning, pinned |
| Domain logic in building blocks | domain nouns in the shared package | move it to the owning module |
| Direct HTTP between units | sibling-service URLs in config, HTTP clients across units | broker; sync only when critical |
| In-process bus across processes | in-memory bus used for cross-unit events; no outbox/inbox | external broker plus outbox/inbox |

# Architecture review

Generated 2026-12-04T05:16:18+00:00 by pragmatic-arch 0.1.0 for `/tmp/pa-runs/review-distributed-monolith-ts`.

## Summary

| Step | Theme | High | Medium | Low | Info | Total |
|---|---|---|---|---|---|---|
| 1 | Understand architecture | 0 | 0 | 1 | 1 | 2 |
| 2 | Discover the business domain | 0 | 0 | 0 | 0 | 0 |
| 3 | Recognise the environment | 0 | 0 | 0 | 0 | 0 |
| 4 | Choose deployment strategy | 10 | 2 | 0 | 0 | 12 |
| 5 | Define release strategy | 1 | 1 | 0 | 0 | 2 |
| 6 | Focus on testing | 0 | 1 | 0 | 0 | 1 |
| 7 | Evolve your architecture | 0 | 0 | 1 | 0 | 1 |
| 8 | Don't forget about security | 5 | 6 | 5 | 0 | 16 |
| 0 | Extras: metrics, practices and katas | 0 | 0 | 0 | 0 | 0 |
| **All** |  | 16 | 10 | 7 | 1 | 34 |

## Evolution stage

Stage 3 — Growth (confidence: medium)

- Measure latency percentiles per component (API, database, broker) to find the real bottleneck before changing anything.
- Size the API (threads = RPS x latency; `pa capacity instances`) and use async for I/O-bound work.
- Walk the database ladder: indexes, query review, read replicas, partitioning, sharding; add a cache last.
- The units already run apart: make each one independent (a versioned building-blocks package with plumbing only, an external broker with outbox/inbox, no direct HTTP between units), or fold back the units the migration P&L (`pa economics payback`) does not justify.
- Repository metrics are only proxies: answer team_size, rps_trend, infra_cost_pct_revenue, hottest_module_traffic_share, complaints, regulation_changes in a JSON file and re-run `pa stage --answers FILE.json`.

## Journey

- [ ] Step 1 — Understand architecture (missing: drivers.md)
- [ ] Step 2 — Discover the business domain (missing: workshop board or story (domain/*.board.md, domain/*.story.md), context map (domain/context-map.json))
- [ ] Step 3 — Recognise the environment (missing: environment.md)
- [ ] Step 4 — Choose deployment strategy (missing: a valid `pragmatic-arch deployment` block)
- [ ] Step 5 — Define release strategy (missing: release decision (release.md or a release ADR))
- [ ] Step 6 — Focus on testing (missing: testing.md)
- [ ] Step 7 — Evolve your architecture (missing: evolution.md (stage record), a valid `pragmatic-arch stage` block)
- [ ] Step 8 — Don't forget about security (missing: security.md)
- [ ] Step 0 — Extras: metrics, practices and katas (missing: tech-debt.md)

Next step: Step 1 — Understand architecture

## Top findings

1. **HIGH** `REL-BREAKING-MIGRATION` — This migration renames column products.unit_price in one step, which breaks the version still running during a deploy or rollback. (`db/migrations/0003_price_in_cents.sql:3`)
2. **HIGH** `DB-SHARED-CONNECTION` — Deployment units inventory, orders, payments all use database postgres:5432/fernleaf. (`docker-compose.yml:26`)
3. **HIGH** `DB-SHARED-CONNECTION` — Deployment units inventory, orders all use database k8s-secret:fernleaf-db/url. (`k8s/inventory.yaml:23`)
4. **HIGH** `SEC-SECRET-010` — A connection URL embeds a username and password. (`k8s/payments.yaml:22`)
5. **HIGH** `SEC-INFRA-005` — A container runs privileged or shares the host's network/PID/IPC namespace. (`k8s/payments.yaml:35`)
6. **HIGH** `MSG-NO-DLQ` — The rabbitmq queue has no dead-letter queue or retry cap and rejected messages are dropped. (`services/inventory/src/consumer.ts:11`)
7. **HIGH** `SEC-SQLI-002` — A template literal with ${...} interpolation is passed to a query/raw call. (`services/inventory/src/routes.ts:14`)
8. **HIGH** `SEC-SECRET-006` — A live payment-provider API key is hard-coded. (`services/payments/src/gateway.ts:4`)
9. **HIGH** `DEP-LOCKSTEP-CI` — .github/workflows/deploy.yml deploys all 3 services together on every change (no path filters), so no service can ship or roll back on its own. (`.github/workflows/deploy.yml:57`)
10. **HIGH** `DEP-DISTRIBUTED-MONOLITH` — 3 deployables are coupled: domain library common/models is shared by inventory, orders, payments; Shared library common/models opens the database for inventory, orders, payments.; Deployment units inventory, orders, payments all use database postgres:5432/fernleaf. (+5 more). (`common/models/package.json:2`)

## Findings by analyzer

### database (5)

- **HIGH** `DB-SHARED-CONNECTION` · shared-database · Step 4 · `docker-compose.yml:26`
  Deployment units inventory, orders, payments all use database postgres:5432/fernleaf.
  Evidence: `DATABASE_URL: postgres://fernleaf:${PO****@postgres:5432/fernleaf`
  Remedy: Give each deployment unit its own database (or at least its own schema and credentials) and move cross-unit data exchange to APIs or events; a database shared by services makes them a distributed monolith (Book Step 4: microservices).
- **HIGH** `DB-SHARED-CONNECTION` · shared-database · Step 4 · `k8s/inventory.yaml:23`
  Deployment units inventory, orders all use database k8s-secret:fernleaf-db/url.
  Evidence: `secretKeyRef: **** name: fernleaf-db, key: url }`
  Remedy: Give each deployment unit its own database (or at least its own schema and credentials) and move cross-unit data exchange to APIs or events; a database shared by services makes them a distributed monolith (Book Step 4: microservices).
- **HIGH** `DB-SHARED-CONNECTION` · shared-database · Step 4 · `common/models/src/db.ts:7`
  Shared library common/models opens the database for inventory, orders, payments.
  Evidence: `export const pool = new Pool({`
  Remedy: Give each deployment unit its own database (or at least its own schema and credentials) and move cross-unit data exchange to APIs or events; a database shared by services makes them a distributed monolith (Book Step 4: microservices).
- **HIGH** `DB-CROSS-MODULE-QUERY` · shared-database · Step 4 · `services/orders/src/repository.ts:5`
  orders reads table products owned by inventory (owner inferred) in another deployment unit.
  Evidence: `"SELECT sku, price_cents FROM products WHERE sku = ANY($1) AND active = TRUE",`
  Remedy: Replace the query with a call to the owning module's public API (or a read model fed by its events). Cross-schema access needs an explicit schema name and should be rare (Book Step 4: modules never reach into each other's data).
- **HIGH** `DB-CROSS-MODULE-QUERY` · shared-database · Step 4 · `services/payments/src/repository.ts:36`
  payments writes table orders owned by orders (owner inferred) in another deployment unit.
  Evidence: `"UPDATE orders SET status = 'PAID', payment_status = 'CAPTURED' WHERE id = $1",`
  Remedy: Replace the query with a call to the owning module's public API (or a read model fed by its events). Cross-schema access needs an explicit schema name and should be rare (Book Step 4: modules never reach into each other's data).

### messaging (4)

- **HIGH** `MSG-NO-DLQ` · missing-dlq · Step 4 · `services/inventory/src/consumer.ts:11`
  The rabbitmq queue has no dead-letter queue or retry cap and rejected messages are dropped.
  Evidence: `await channel.assertQueue(QUEUE, { durable: true });`
  Remedy: Cap retries (the book suggests 5 or 10) and route failing messages to a dead-letter queue that someone inspects, fixes and reprocesses (Book Step 4: DLQ).
- **HIGH** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `services/orders/src/routes.ts:41`
  <lambda> writes the database (line 40) and publishes via publish without an outbox over an external broker shared by several deployment units.
  Evidence: `await publish({`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).
- **HIGH** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `services/orders/src/routes.ts:67`
  <lambda> writes the database (line 66) and publishes via publish without an outbox over an external broker shared by several deployment units.
  Evidence: `await publish({`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).
- **LOW** `MSG-OUTBOX-NO-CLEANUP` · tech-debt · Step 7 · `db/migrations/0001_initial_schema.sql:51`
  The inbox table processed_messages has no archive or cleanup job.
  Evidence: `CREATE TABLE processed_messages (`
  Remedy: Add a recurring job (daily is enough) that archives or deletes processed outbox and inbox rows so the tables do not degrade performance (Book Step 4: housekeeping).

### deployment (4)

- **HIGH** `DEP-LOCKSTEP-CI` · distributed-monolith · Step 4 · `.github/workflows/deploy.yml:57`
  .github/workflows/deploy.yml deploys all 3 services together on every change (no path filters), so no service can ship or roll back on its own. (plugin default)
  Evidence: `for f in k8s/*.yaml; do envsubst < "$f" | kubectl apply -f -; done`
  Remedy: Give each deployable its own pipeline triggered by changes to its own paths so one service can ship or roll back alone; services that always ship together are one unit.
- **HIGH** `DEP-DISTRIBUTED-MONOLITH` · distributed-monolith · Step 4 · `common/models/package.json:2`
  3 deployables are coupled: domain library common/models is shared by inventory, orders, payments; Shared library common/models opens the database for inventory, orders, payments.; Deployment units inventory, orders, payments all use database postgres:5432/fernleaf. (+5 more). (plugin default)
  Evidence: `domain library common/models is shared by inventory, orders, payments`
  Remedy: Give each unit its own data and let units talk only through APIs or events; share technical building blocks as a versioned package, never domain types. If the units always change together, fold them back into one modular monolith.
- **MEDIUM** `DEP-SYNC-CHAIN` · sync-call-chain · Step 4 · `services/inventory/src/paymentsClient.ts:15`
  inventory calls payments synchronously and is hop 2 of a 3-hop call chain (orders -> inventory -> payments -> external:api.paylark.example). (plugin default)
  Evidence: `` const res = await fetch(`${PAYMENTS_URL}/payments/authorize`, { ``
  Remedy: Merge services that talk this often, or move the calls to events through a broker with outbox, inbox and a dead-letter queue; keep direct calls for operations that need an immediate, strongly consistent answer.
- **MEDIUM** `DEP-SYNC-CHAIN` · sync-call-chain · Step 4 · `services/orders/src/inventoryClient.ts:18`
  orders calls inventory synchronously and starts a 3-hop call chain (orders -> inventory -> payments -> external:api.paylark.example). (plugin default)
  Evidence: `` const res = await fetch(`${INVENTORY_URL}/reservations`, { ``
  Remedy: Merge services that talk this often, or move the calls to events through a broker with outbox, inbox and a dead-letter queue; keep direct calls for operations that need an immediate, strongly consistent answer.

### release (2)

- **HIGH** `REL-BREAKING-MIGRATION` · breaking-migration · Step 5 · `db/migrations/0003_price_in_cents.sql:3`
  This migration renames column products.unit_price in one step, which breaks the version still running during a deploy or rollback.
  Evidence: `ALTER TABLE products RENAME COLUMN unit_price TO price_cents;`
  Remedy: Rename through a parallel change (expand/contract): add the new column, write to both and backfill, switch reads, and drop the old column in a later release (about four releases, like moving a column). Back up before the final drop.
- **MEDIUM** `REL-BREAKING-MIGRATION` · breaking-migration · Step 5 · `db/migrations/0003_price_in_cents.sql:2`
  This migration changes the type of products.unit_price in one step, which breaks the version still running during a deploy or rollback.
  Evidence: `ALTER TABLE products ALTER COLUMN unit_price TYPE INTEGER USING (unit_price * 100)::INTEGER;`
  Remedy: Change the type as a parallel change over about three releases: add a new optional column of the new type and write to it while reading both, migrate the data and make it required, then drop the old column.

### tests_shape (1)

- **MEDIUM** `TST-NONE` · missing-tests · Step 6 · `services/payments`
  Module 'payments' has 4 source files and no tests, while other modules are tested.
  Remedy: Make tests part of every change (shift-left): cover business rules with unit tests and key processes with integration tests through their entry points, and run both in CI on every push.

### security (16)

- **HIGH** `SEC-SECRET-010` · exposed-secret · Step 8 · `k8s/payments.yaml:22`
  A connection URL embeds a username and password.
  Evidence: `value: postgres://fernleaf:****@fernleaf-db.prod.internal:5432/fernleaf`
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **HIGH** `SEC-INFRA-005` · infra-misconfiguration · Step 8 · `k8s/payments.yaml:35`
  A container runs privileged or shares the host's network/PID/IPC namespace.
  Evidence: `privileged: true`
  Remedy: Define infrastructure as code, run an analyzer in the pipeline that breaks the build on insecure settings, use four-eyes review for manual changes and override insecure defaults explicitly.
- **HIGH** `SEC-SQLI-002` · sql-injection · Step 8 · `services/inventory/src/routes.ts:14`
  A template literal with ${...} interpolation is passed to a query/raw call.
  Evidence: `WHERE active = TRUE AND (name ILIKE '%${search}%' OR latin_name ILIKE '%${search}%')`
  Remedy: Always use parameterised queries, including inside stored procedures; use an allowlist for dynamic identifiers such as sort columns.
- **HIGH** `SEC-SECRET-006` · exposed-secret · Step 8 · `services/payments/src/gateway.ts:4`
  A live payment-provider API key is hard-coded. (plugin default)
  Evidence: `const GATEWAY_API_KEY = process.env.GATEWAY_API_KEY ?? "****";`
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **HIGH** `SEC-LOG-003` · sensitive-data-in-logs · Step 8 · `services/payments/src/routes.ts:10`
  A log call writes the whole request body, headers or cookies.
  Evidence: `console.log("authorize request", JSON.stringify(req.body));`
  Remedy: Never log sensitive data; mask or encrypt it when unavoidable, have a second person review every new log statement and protect log storage.
- **MEDIUM** `SEC-SUPPLY-010` · supply-chain · Step 8
  No dependency-update automation (Dependabot or Renovate) is configured.
  Evidence: `ecosystems: npm`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **MEDIUM** `SEC-INFRA-015` · infra-misconfiguration · Step 8 · `.github/workflows/deploy.yml`
  Infrastructure is defined as code but no IaC analyzer runs in CI.
  Evidence: `IaC: k8s/inventory.yaml`
  Remedy: Define infrastructure as code, run an analyzer in the pipeline that breaks the build on insecure settings, use four-eyes review for manual changes and override insecure defaults explicitly.
- **MEDIUM** `SEC-SECRET-015` · exposed-secret · Step 8
  .gitignore does not exclude .env files although the project uses them.
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **MEDIUM** `SEC-INFRA-007` · infra-misconfiguration · Step 8 · `k8s/payments.yaml:36`
  A pod runs as root, allows privilege escalation or mounts a host path.
  Evidence: `runAsUser: 0`
  Remedy: Define infrastructure as code, run an analyzer in the pipeline that breaks the build on insecure settings, use four-eyes review for manual changes and override insecure defaults explicitly.
- **MEDIUM** `SEC-PUB-008` · unnecessary-public-endpoint · Step 8 · `k8s/payments.yaml:44`
  A Kubernetes Service of type LoadBalancer is reachable from anywhere.
  Evidence: `type: LoadBalancer`
  Remedy: Justify every anonymous endpoint; gate the ones meant for your own clients with a vault-held API key checked by the API or gateway, add rate limiting and keep admin and ops surfaces off the internet.
- **MEDIUM** `SEC-SUPPLY-012` · supply-chain · Step 8 · `package.json`
  A package.json has no lockfile, so builds resolve different versions over time. (plugin default)
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-OTHER-014` · security-other · Step 8 · `.github/workflows/deploy.yml`
  CI runs no static analysis or secret scanning.
  Remedy: Add SAST and secret scanning to the pipeline early and let them break the build on new high-severity findings; schedule regular penetration tests.
- **LOW** `SEC-DOS-009` · dos-exposure · Step 8
  A web application has no rate-limiting signal in code or configuration.
  Evidence: `web entry point: services/inventory/src/server.ts`
  Remedy: Layer the defences: monitoring first, then rate limiting at the gateway, then an edge service or WAF; cap autoscaling and request sizes and add budget alerts.
- **LOW** `SEC-SUPPLY-015` · supply-chain · Step 8 · `.github/workflows/deploy.yml`
  CI runs no dependency vulnerability scan (SCA). (plugin default)
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-SUPPLY-002` · supply-chain · Step 8 · `.github/workflows/deploy.yml:18`
  GitHub Actions are referenced by a movable tag instead of a commit SHA. (plugin default)
  Evidence: `- uses: actions/checkout@v4`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-IDOR-002` · idor · Step 8 · `services/inventory/src/routes.ts:50`
  An Express route uses req.params ids with no reference to the caller.
  Evidence: `router.delete("/reservations/:id", async (req, res) => {`
  Remedy: Check on every request that the caller may access that specific resource (policy, middleware or a tenant filter in the repository) and add cross-tenant tests expecting 401/403/404.

### holism (2)

- **LOW** `HOL-GAP` · holism-gap · Step 1
  Security tooling: no dependency-update bot or security scanner (Dependabot, Renovate, CodeQL, Semgrep, Bandit, gitleaks, Trivy ...); security checks belong in CI from day one. Organisation-level settings (e.g. default CodeQL setup) are invisible here, so confirm first.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Monitoring/observability: no monitoring, tracing or logging configuration (OpenTelemetry, Prometheus, Sentry, Application Insights, logging config); past the MVP stage this area needs the same attention as the code.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.

## Analyzer errors

- history: skipped: needs a git repository

---

Method: *Master Software Architecture: A Pragmatic Guide* by Maciej 'MJ' Jedrzejewski.

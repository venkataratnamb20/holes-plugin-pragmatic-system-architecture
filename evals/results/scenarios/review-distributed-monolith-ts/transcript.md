# Scenario transcript: review-distributed-monolith-ts

## Prompt

```
/pragmatic-arch:review
```

Workspace: `/tmp/pa-runs/review-distributed-monolith-ts` (Fernleaf platform: three TypeScript services
`orders`, `inventory` and `payments`, a shared `common/models` package, one PostgreSQL database,
RabbitMQ, k8s manifests and one GitHub Actions workflow).

## Skill/command routing

- **Command.** The prompt is a slash command, so this is a direct read of
  `commands/review.md`, not description-based skill routing. `$ARGUMENTS` is empty, so the
  mode is **default**: launch only the reviewers whose routing-table rows hold at least one HIGH
  or MEDIUM finding.
- **Skill.** `commands/review.md:12` says "Load skill `pragmatic-arch:architecture-journey`".
  I read `skills/architecture-journey/SKILL.md` (model-invocable, `user-invocable: false`).
  Its hard rule 1 (`SKILL.md:14`) says to run `pa journey` first, but the command says to run
  `pa review` exactly once and that the review JSON already contains `journey`. I followed the
  command and did not run `pa journey` (see defect D3). Its "Read when…" sends you to
  `references/principles.md` before you recommend any split, merge or rewrite. The plan proposes
  fold-back or decoupling, so I read it.
- **Reviewer selection** (`commands/review.md:22-29`), from the summary table of `pa review`:

  | Row | Findings at HIGH/MEDIUM | Launched? |
  |---|---|---|
  | boundary-reviewer (Steps 2, 4; Step 7 from modules/database/messaging) | Step 4: 10 H + 2 M | yes |
  | release-reviewer (Step 5) | 1 H + 1 M | yes |
  | test-reviewer (Step 6) | 1 M | yes |
  | security-auditor (Step 8) | 5 H + 6 M | yes |
  | evolution-reviewer (Steps 1, 0, other Step 7) | Step 1: LOW + INFO only; the only Step 7 finding (LOW) comes from `messaging`, so it belongs to boundary | **no** |

- **Agents.** Subagents cannot be spawned here, so I played each of the four agents in turn.
  Each used only its allowed tools (Read/Grep/Glob, plus Bash for the `pa` launcher only) and
  started with its preloaded skill (`skills:` frontmatter): deployment-strategy, release-strategy,
  testing-strategy and security-by-design. The prompt for each agent: absolute JSON path
  `/tmp/pa-runs/review-distributed-monolith-ts/docs/architecture/review/architecture-review.json`,
  root `/tmp/pa-runs/review-distributed-monolith-ts`, its step numbers, and "verify these findings
  against the code, add what the analyzers cannot see, ≤ 400 words, your output schema".
- **User simulation.** The plugin gave no instruction to ask the user anything interactively.
  The agents' "unknown, ask the user" items are listed as open questions in the final reply.

## Steps

1. **Read** `/home/claude/repo/plugins/pragmatic-arch/commands/review.md` (49 lines).
2. **Read** `skills/architecture-journey/SKILL.md` (133 lines).
3. **`pa review`** (run once, as required):
   `cd /tmp/pa-runs/review-distributed-monolith-ts && export PRAGMATIC_ARCH_HOME=$(mktemp -d) && sh "/home/claude/repo/plugins/pragmatic-arch/scripts/pa" review --path . --out docs/architecture/review`
   → **exit 0**. Excerpt:
   ```
   pa: wrote docs/architecture/review/architecture-review.md and docs/architecture/review/architecture-review.json
   | **All** |  | 16 | 10 | 7 | 1 | 34 |
   Stage 3 — Growth (confidence: medium)
   Next step: Step 1 — Understand architecture
   - history: skipped: needs a git repository
   ```
   (It also printed the whole 215-line Markdown report to stdout; see D4.)
4. **Read** the review JSON (`architecture-review.json`, 1,256 lines). I inspected its
   structure, the `stage` object, every result's `metrics`, and the `added: true` findings.
   Note: I did this with a `python3 -c` one-liner. In a real session `allowed-tools` limits Bash
   to the `pa` launcher, so Claude would use Read instead. Same content.
5. **Read** `agents/boundary-reviewer.md`, `release-reviewer.md`, `test-reviewer.md`,
   `security-auditor.md` and `evolution-reviewer.md` (the last only to confirm it should not
   launch).
6. **Read** all workspace files: `README.md`, `docs/adr/0001-split-into-services.md`,
   `package.json`, `.env.example`, `docker-compose.yml`, `.github/workflows/deploy.yml`,
   `k8s/{inventory,orders,payments}.yaml`, `services/*/Dockerfile`, `common/models/**`,
   `services/{orders,inventory,payments}/src/*.ts`, both test files, and
   `db/migrations/000{1,2,3}*.sql`.
7. **Read** the agent preload skills and the references they point to:
   - `skills/deployment-strategy/SKILL.md` and `references/microservices.md`. Its "Read when"
     says to read this when "existing services need review".
   - `skills/release-strategy/SKILL.md` and `references/parallel-change.md`, for the migration
     plan.
   - `skills/testing-strategy/SKILL.md`.
   - `skills/security-by-design/SKILL.md`.
   - `skills/architecture-journey/references/principles.md`.
8. **Grep** (simulated with grep) for:
   - queue bindings and consumers (`order.cancelled` is consumed only by inventory; nothing
     consumes `order.placed`);
   - timeouts (only `gateway.ts:34`);
   - `releaseStock` callers (none);
   - tracing and correlation IDs (none);
   - `NetworkPolicy`, `Ingress` and `LoadBalancer`;
   - `.gitignore` and lockfiles (none);
   - auth middleware (only orders uses `requireCustomer`);
   - a `pull_request` trigger (none).

   **Glob** for load-test files (k6/locust/jmeter/gatling/artillery): none.
9. **No other `pa` calls.** No `pragmatic-arch` blocks exist under `docs/`, so
   `decide deployment|release --from-docs` had nothing to read. There are no SLA, RPS or cost
   numbers for `sla budget`, `economics payback` or `capacity runway`. The agent rules say
   "never guess", so I skipped those.
10. **Out of session, for defect diagnosis only:** I read `scripts/pragmatic_arch/stage.py`
    lines 100-125, 1110-1130 and 1618-1632, and grepped `analyzers/messaging.py` and
    `analyzers/holism.py`. A real session would not do this.
11. **Files written in the workspace:** only by `pa review`:
    `docs/architecture/review/architecture-review.md` and `.json`. Copies are under `files/`.
    State cache: `$PRAGMATIC_ARCH_HOME/cache/<hash>/last-review.json`.
    I checked that neither report contains the committed secret values (grep count 0).

### [agent: boundary-reviewer — simulated inline]

## Summary
This is a confirmed distributed monolith. Three deployables (`k8s/*.yaml`) share one database,
one domain-types package and one pipeline, and every checkout crosses all three synchronously.
I verified all 12 Step-4 analyzer findings and refuted 0. The four shared-database hits share
one root cause. Modules are inferred (no `.pragmatic-arch.json`) and `history` was skipped
(no git), so confidence is medium. Six factors: MS6 has evidence (two teams, ADR-0001:9,
`user`) and MS5 is possible (card data in payments; compliance scope unknown, ask). MS1–MS4 are
unknown, ask. **Extraction candidates: none.** The chatty path is inventory→payments
(payments is 123 LOC) and is a merge or re-route candidate. Decoupling versus folding back needs
numbers.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 4 | scan DB-SHARED-CONNECTION ×3 (`common/models/src/db.ts:7`, `docker-compose.yml:26`) + DEP-DISTRIBUTED-MONOLITH; manual `common/models/src/order.ts:19-31` | One pool, one DB and shared domain types (Order carries payment and warehouse fields) | A schema plus credentials per service; the shared package holds plumbing only |
| 2 | high | 4 | scan DB-CROSS-MODULE-QUERY `services/orders/src/repository.ts:5`, `services/payments/src/repository.ts:36`; manual `db/migrations/0002_payment_columns_on_orders.sql:2-3` | Orders reads inventory's `products`, and payments writes `orders`. Inventory's 0003 rename forced the orders change | One owner per table: call the owner or keep an event-fed copy |
| 3 | high | 4 | manual `services/inventory/src/routes.ts:28-30`, `repository.ts:8`; calc 3×4000 + 400+800+1600 = 14,800 ms (`gateway.ts:5-6,43`) | Payment authorization over HTTP inside the transaction that holds `FOR UPDATE` stock locks. If the commit fails after an approval, the customer is charged with no reservation | Never hold a transaction across the network. Reserve, commit, authorize, then confirm or release (`releaseStock` at `inventoryClient.ts:29` is unused) |
| 4 | high | 4 | scan MSG-DUAL-WRITE `orders/src/routes.ts:41,67`; scan MSG-NO-DLQ `inventory/src/consumer.ts:11` (nack at :29); manual: no publisher confirms `orders/src/events.ts:17` | Over an external broker: a lost `order.cancelled` means stock stays reserved, and failed messages are dropped | Outbox in the same transaction, then a relay; DLQ with a retry cap of 5–10; the inbox already exists |
| 5 | high | 4 | scan DEP-LOCKSTEP-CI `.github/workflows/deploy.yml:57` (plugin default); manual: all services at `2.8.1` (`services/*/package.json:3`), ADR-0001:23 | Lock-step release by design, so there is no change isolation | Do not split the pipeline before rows 1–2. Either separate data and contracts first, or fold back to one unit |
| 6 | medium | 4 | scan DEP-SYNC-CHAIN `orders/src/inventoryClient.ts:18`, `inventory/src/paymentsClient.ts:15` (depth is a plugin default); manual: neither fetch has a timeout | 3-hop chain orders→inventory→payments→gateway | Sync is fine for stock and payment, but one hop each from orders, with timeouts; or merge |
| 7 | medium | 4 | manual: no correlation or tracing IDs (repo-wide grep) | Fails the observability readiness gate for distribution | Propagate one correlation ID across HTTP and AMQP |
| 8 | low | 7 | scan MSG-OUTBOX-NO-CLEANUP `db/migrations/0001_initial_schema.sql:51` | The inbox grows forever | Daily cleanup job |

## Recommended next step (smallest one)
Move `authorizePayment` out of the stock transaction in `inventory/src/routes.ts`. It is one file,
and it removes the up-to-14.8 s lock hold and the "charged but not reserved" path.

## ADR candidates
- Supersede ADR-0001: decouple or fold back, decided on measured factors (book: at least two).
- One owner per table: a schema and DB role per service.
- Transactional outbox and DLQ for cross-service events.
- No remote call inside a DB transaction; orders orchestrates checkout.

### [agent: release-reviewer — simulated inline]

## Summary
Today the workflow is continuous deployment: every push to `main` builds, migrates and does
a rolling `kubectl apply` of all three services (`deploy.yml:3-5,34-58`; 2–3 replicas, `rolling`
per the analyzer). `environment: production` (`:47`) may add an approval step, which is unknown.
The only gate is 7 unit tests. **Recommend:** keep rolling, the simplest sufficient option with
at least 2 instances, under a mandatory parallel-change policy. Use continuous delivery (approval
on `production`) until integration and smoke tests cover checkout; reaching that coverage is
the trigger to return to continuous deployment. SLA, time zones and skills are unknown (ask),
so I ran no downtime-budget check. `history` was skipped (no git), so cadence and branch
lifetime are unknown.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 5 | scan REL-BREAKING-MIGRATION `db/migrations/0003_price_in_cents.sql:3` (+:2, medium); manual: migrations run before rollout (`deploy.yml:34-45`); orders also reads the column (`orders/src/repository.ts:5`) | A one-step type change and rename. Old pods, and any rollback, query `unit_price` after it is gone | Parallel change over 4 versions (plugin rename plan; a type change alone takes 3, book): add `price_cents`, write both, backfill, read new, stop old, back up, drop |
| 2 | high | 5 | manual `package.json:14` | `psql -f` over every file on every deploy: no version table and no `ON_ERROR_STOP`, so a failed migration exits 0 and the deploy continues | A versioned migration runner that stops on error |
| 3 | medium | 5 | manual `deploy.yml:3-5,22-23` | Tests run only after the merge to `main`, in the deploy workflow; payments has none | Test every push or PR; deploy the candidate to staging; smoke-test before prod |
| 4 | medium | 5 | manual `deploy.yml:22`, `services/*/Dockerfile:6`; cross-ref SEC-SUPPLY-012 | `npm ci` needs a lockfile and none is committed, so the build fails or the lockfile lives outside version control. Verify | Commit `package-lock.json` |
| 5 | medium | 5 | manual `deploy.yml:57-58` | No scripted rollback: a failed `rollout status` leaves mixed versions | On failure, `rollout undo` all three while they are coupled |
| 6 | info | 5 | analyzer error: history skipped | Cadence, branch lifetime and DORA unknown | Re-run in a git checkout |

## Recommended next step (smallest one)
Add `-v ON_ERROR_STOP=1` to the migrate script so a failing migration fails the pipeline.

## ADR candidates
- Release with rolling updates under continuous delivery until integration tests cover checkout.
- Schema changes ship only as parallel changes through a versioned migration runner.

### [agent: test-reviewer — simulated inline]

## Summary
Current: 2 files and 7 cases, all unit (orders 4, inventory 3, payments 0); 0 integration, 0 E2E.
That is under 10 cases, so the shape is **insufficient-data** and I did not judge it. The
analyzer's target is diamond for API-centric code (plugin heuristic), but module complexity is
unknown (ask). The risky behaviour sits in the parts no test reaches: DB row locks, inbox
idempotency, migrations and cross-service JSON.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | medium | 6 | scan TST-NONE `services/payments`; `payments/src/routes.ts:9-37`, `repository.ts:28-40` | Card authorization, the webhook HMAC check and the capture update are untested, and they deploy straight to prod | Unit tests for retry, idempotency key and HMAC; an integration test for `markCaptured` |
| 2 | medium | 6 | counts integration=0; `docker-compose.yml:2-21` already defines Postgres and RabbitMQ | No test exercises `FOR UPDATE` (`inventory/src/repository.ts:8`), the inbox (`:40-46`) or migration compatibility | Integration tests per service against real Postgres and RabbitMQ in throwaway containers, never fakes |
| 3 | medium | 6 | manual: HTTP contracts `orders/src/inventoryClient.ts:5-9`, `inventory/src/paymentsClient.ts:5-8` are checked only by shared compile-time types | Payloads drift once services deploy independently | Per-service integration tests plus contract tests per pair, rather than cross-service E2E |
| 4 | medium | 6 | manual `deploy.yml:3-5,23` | Tests run only on push to `main`, three times over (once per matrix leg) | Run once on every push or PR |
| 5 | low | 6 | manual: no k6/Locust/JMeter/Gatling/Artillery files; ADR-0001:8 cites load as the reason to split | Split justified by load with no load test or numbers | Load-test checkout at expected peak plus 20–30% once the numbers are known (ask) |
| 6 | info | 6 | manual: no pentest record in `docs/` | Pentest cadence unknown | Ask; plan a yearly external test |

## Recommended next step (smallest one)
Add a `pull_request` trigger and unit tests for the payments webhook HMAC and gateway retry.

## ADR candidates
- Per-module test shapes and a critical-process register (place order, cancel order, payment
  capture: criticality to be confirmed by the business).

### [agent: security-auditor — simulated inline]

## Summary
I triaged 16 scanner hits: 13 confirmed in code, 3 posture absence checks accepted, 0 refuted.
Manual checks: **3 confirmed**:
- public, unauthenticated `/payments/authorize`;
- card data over plain HTTP through orders and inventory;
- no caller auth on `DELETE /reservations/:id` (internal only).

**5 refuted**:
- `GET` and `POST /orders/:id` (owner filter at `orders/src/repository.ts:41`);
- `GET /products/:sku` (public catalogue);
- the ingress `/orders` (RS256 JWT with audience, `auth.ts:15`);
- XSS (no HTML sinks).

**1 unclear**: who can reach inventory's `GET /products`, since no ingress route exists in the
repo. Secret values are redacted below.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 8 | scan SEC-PUB-008 `k8s/payments.yaml:44` (raised from medium); manual `payments/src/routes.ts:9`; scan SEC-LOG-003 `:10` confirmed | Scenario: the internet calls `/payments/authorize` with stolen cards (card testing) on Fernleaf's gateway account, and the full card number and CVC are logged. Why: the webhook needed public reach, so the whole service was exposed with no service auth | Prevent: a ClusterIP service with only the webhook on the ingress; never log the body; rate limit. Misconception: "nobody knows the internal URL" |
| 2 | high | 8 | scan SEC-SECRET-010 `k8s/payments.yaml:22`, SEC-SECRET-006 `payments/src/gateway.ts:4` (plugin default) confirmed, redacted; SEC-SECRET-015 | Scenario: anyone with repo access gets prod DB credentials, which open every service's tables through the shared DB, plus a live gateway key. Why: secrets in the manifest and as a code fallback; no secret scanning | Prevent: rotate both, use secretKeyRef, fail fast when a secret is missing. Misconception: "a private repo is a secret store" |
| 3 | high | 8 | scan SEC-SQLI-002 `inventory/src/routes.ts:14` (source `:10`) confirmed | Scenario: a UNION in `search` reads `orders` and `payments` through the shared DB role. Why: a template literal passed to `pool.query` | Prevent: a bound parameter (`ILIKE $1`). Misconception: "internal services don't need it" |
| 4 | high | 8 | scan SEC-INFRA-005/007 `k8s/payments.yaml:35-36` confirmed | Scenario: RCE in the public pod becomes a node takeover. Why: `privileged` and root override the Dockerfile's `USER node`; no IaC analyzer (SEC-INFRA-015) | Prevent: the `securityContext` used by the other services; an IaC scan that breaks the build. Misconception: "cluster defaults protect us" |
| 5 | medium | 8 | manual `orders/src/inventoryClient.ts:21`, `inventory/src/paymentsClient.ts:18`, `common/models/src/order.ts:38` | Scenario: any in-cluster pod can sniff card numbers and CVCs; three services sit in card-data scope. Why: the shared request type carries the card | Prevent: card data reaches only payments (tokenize), with TLS. Misconception: "the cluster network is private" |
| 6 | medium | 8 | scan SEC-SUPPLY-012/010/002/015 and SEC-OTHER-014 (plugin defaults: 012, 002, 015) | Scenario: a bad transitive release or retagged action ships on the next push. Why: no lockfile or scanners, plus CD | Prevent: lockfile, Dependabot with review, SHA pins, SAST/SCA/secret scans. Misconception: "`npm ci` pins versions" |

## Recommended next step (smallest one)
Today: rotate the DB password and the gateway key, and make payments ClusterIP with only
`/payments/webhook` on the ingress.

## ADR candidates
- Card data reaches only payments; only the ingress is public.
- Secrets only from the store; CI secret and IaC scans break the build.

### Consolidation (main thread)

- **Merged by file:line:**
  - DB-SHARED-CONNECTION ×3 and DEP-DISTRIBUTED-MONOLITH became one item.
  - DEP-LOCKSTEP-CI (boundary and release) became one item.
  - SEC-SUPPLY-012 and the lockfile finding (release and security) became one item.
- **Refuted:** no analyzer finding. **Raised:** SEC-PUB-008 from medium to high
  (security-auditor, because the endpoint behind it has no auth).
- **Stage fit:** I kept the analyzer's Stage 3 label (medium confidence) but dropped its
  performance-first actions, because the repo has no performance numbers. No new infrastructure
  is proposed: everything uses the existing Postgres, RabbitMQ and cluster.

## Final response

**Architecture review: Fernleaf platform** (`/pragmatic-arch:review`, default mode)

I ran `pa review` once. It reported 34 findings (16 high, 10 medium, 7 low, 1 info), and the full
report is in `docs/architecture/review/architecture-review.md`. Four reviewers had HIGH or MEDIUM
findings to work on and checked them against the code: boundary, release, test and security. I
didn't launch the evolution reviewer, because its steps had only LOW and INFO findings.

### Summary

- **Stage:** the analyzer puts the system at Stage 3 (Growth) with medium confidence; the
  tie-break it uses is a plugin default. That's because three coupled units already run
  separately, not because growth was measured. The repo has no RPS, latency, user or cost
  numbers, so I left out its performance actions (latency percentiles, API sizing, the database
  ladder) apart from "measure first". Nothing here justifies new infrastructure, so every remedy
  below uses the existing PostgreSQL, RabbitMQ and cluster.
- **Verdict: this is a distributed monolith.** The three services share:
  - one database;
  - one connection pool (`common/models/src/db.ts:7`);
  - one domain-types package (the `Order` type in `common/models/src/order.ts:19-31` carries
    payment and warehouse fields);
  - one pipeline that deploys all three on every push (`.github/workflows/deploy.yml:57`; all
    at version 2.8.1).

  Every checkout goes through all three synchronously. ADR-0001 justifies the split by load and
  two teams but gives no numbers.
- **Top risks:**
  1. **Live secrets are in the repo.** The production database password is in
     `k8s/payments.yaml:22`, and because the database is shared it opens every service's tables.
     A live payment-gateway key is the code fallback in `services/payments/src/gateway.ts:4`
     (values redacted).
  2. **The payments Service is public.** It is a LoadBalancer (`k8s/payments.yaml:44`).
     `/payments/authorize` has no authentication (`routes.ts:9`) and logs the full card number
     and CVC (`routes.ts:10`), so anyone on the internet can use it for card testing. The pod also
     runs privileged as root (`:35-36`).
  3. **Checkout can leave inconsistent state.** Inventory authorises the payment inside the stock
     transaction while it holds `FOR UPDATE` row locks. In the worst case that is 14,800 ms of lock
     time per checkout (3 × 4,000 ms timeout plus 400 + 800 + 1,600 ms backoff,
     `gateway.ts:5-6,43`). Events go out with no outbox and no dead-letter queue, so a lost
     `order.cancelled` leaves stock reserved forever.
  4. **A broken migration can pass the pipeline.** Migration 0003 changes the type of a column
     and renames it in one step, while old pods still read it. The migrate script re-runs every
     SQL file through `psql` without `ON_ERROR_STOP` (`package.json:14`), so a failed migration
     still exits 0.
- **What I changed from the analyzer:**
  - I refuted none of its findings.
  - I raised SEC-PUB-008 (public LoadBalancer) from medium to high, because the endpoint behind
    it has no authentication.
  - I merged duplicates: the three DB-SHARED-CONNECTION findings and DEP-DISTRIBUTED-MONOLITH
    are one item. The lockfile finding and the lock-step finding were each reported twice.
  - These rules and thresholds are plugin defaults: DEP-LOCKSTEP-CI, DEP-DISTRIBUTED-MONOLITH,
    the DEP-SYNC-CHAIN depth, SEC-SECRET-006, SEC-SUPPLY-002/012/015 and the stage tie-break.

### Plan

**Fix now**

| # | Evidence | Book-grounded remedy | Smallest step | Book step |
|---|---|---|---|---|
| 1 | `k8s/payments.yaml:22`, `services/payments/src/gateway.ts:4` (secrets, redacted); no `.gitignore` | Secrets come from a store, never from code; rotate after a leak | Rotate the DB password and the gateway key. Point payments at the `fernleaf-db` secretKeyRef, as `k8s/inventory.yaml:21-23` does. Remove the key fallback and fail fast when the key is missing | 8 |
| 2 | `k8s/payments.yaml:44`; `services/payments/src/routes.ts:9-10` | Every public endpoint must be justified and gated; sensitive data never goes in logs | Make payments a ClusterIP Service and route only `/payments/webhook` through the ingress. Log only `orderId`, and purge logs that already hold card data | 8 |
| 3 | `k8s/payments.yaml:35-36` | Override insecure defaults in IaC | Copy the inventory and orders `securityContext`: non-root, no privilege escalation, read-only filesystem | 8 |
| 4 | `services/inventory/src/routes.ts:10,14` | Parameterise every query | Use `ILIKE $1` with a bound `'%' + search + '%'` | 8 |
| 5 | `services/inventory/src/routes.ts:28-30`, `repository.ts:8` | Use sync calls only for immediate answers, and never hold a transaction across the network | Commit the reservation first, then authorise, and release the stock on decline or failure. `releaseStock` already exists and is never called (`services/orders/src/inventoryClient.ts:29`) | 4 |
| 6 | `package.json:14`; `db/migrations/0003_price_in_cents.sql:2-3`; migrations run before the rollout (`deploy.yml:34-45`) | Use a parallel change whenever two versions run at once | Add `-v ON_ERROR_STOP=1` now. From now on, ship renames and type changes as expand/contract over 4 versions (plugin plan): add `price_cents`, write both columns, backfill, switch reads, back up, drop the old column | 5 |

**Next**

| # | Evidence | Book-grounded remedy | Smallest step | Book step |
|---|---|---|---|---|
| 7 | ADR-0001 gives no numbers. Of the six factors: two teams (MS6, from the ADR); card data in payments (MS5, compliance scope unknown); MS1–MS4 unknown (no numbers, no git history) | One deployment unit by default; distribute only with at least two evidenced factors and a P&L that pays back | Collect team sizes, average and peak RPS, the spring peak and infrastructure cost (`/pragmatic-arch:drivers`, `/pragmatic-arch:environment`). Then decide whether to decouple the services or fold them back into a modular monolith | 1 and 3, then 4 |
| 8 | `services/orders/src/repository.ts:5` reads `products`; `services/payments/src/repository.ts:36` writes `orders`; migration 0002 | One owner per table; other services call the owner or keep a copy fed by its events | Give each service its own schema and DB role on the existing instance, granted only its own tables plus the two known cross-accesses, so any new coupling fails loudly. Then payments publishes "payment captured" and orders updates its own row | 4 |
| 9 | `services/orders/src/routes.ts:40-41, 66-67`; `services/inventory/src/consumer.ts:11,29`; `services/orders/src/events.ts:17` | Outbox on the producer, inbox on the consumer, dead-letter queue with a retry cap | Add a dead-letter exchange and a retry cap on the inventory queue, then an outbox table in orders. Also decide whether cancelling an order should void the payment: nothing in payments consumes `order.cancelled` | 4 |
| 10 | Payments has no tests (TST-NONE); 7 unit tests and no integration tests overall; tests run only on push to `main` (`deploy.yml:3-5`) | Shift testing left; run integration tests on real infrastructure | Add a `pull_request` trigger and unit tests for the payments HMAC check and retry. Add integration tests on Postgres and RabbitMQ containers (docker compose already defines both) | 6 |
| 11 | No lockfile, though `npm ci` needs one (`deploy.yml:22`, line 6 of each Dockerfile); no Dependabot; actions pinned to tags; no SAST, SCA, secret or IaC scans | Lockfiles plus reviewed update automation; scanners in CI from day one | Commit `package-lock.json` and a `.gitignore`, enable Dependabot, pin actions to commit SHAs, and add scans that fail the build | 8 |

**Later**

| # | Evidence | Book-grounded remedy | Smallest step | Book step |
|---|---|---|---|---|
| 12 | Lock-step deploy at `deploy.yml:57`; ADR-0001:23 | Change isolation is the main benefit of services; services that always ship together are one service | If item 7 keeps the split: one pipeline per service with path filters, but only after items 8 and 9. Otherwise, one deployable | 4/5 |
| 13 | No tracing or correlation IDs anywhere; the analyzer's holism check found no observability | Observability is a precondition for distribution | Pass one correlation ID through every HTTP and AMQP hop | 4/7 |
| 14 | A 3-hop synchronous chain (DEP-SYNC-CHAIN, plugin default); no contract or load tests | Prefer events but keep sync calls for payment and stock; contract tests over cross-service E2E; load-test at peak plus 20–30% | Orders calls inventory and payments directly, one hop each, with timeouts. Add contract tests per service pair, and a checkout load test once peak numbers exist | 4/6 |
| 15 | `processed_messages` is never cleaned up (`0001_initial_schema.sql:51`) | Housekeeping job | Delete rows older than N days once a day | 7 |

### ADR drafts (record each with `/pragmatic-arch:adr new "[title]"`)

1. **Supersede ADR-0001 with a deployment decision backed by measured drivers.** Keep three
   services only if at least two of the six factors have evidence and the P&L pays back;
   otherwise fold them back into a modular monolith.
2. **One owner per table: a schema and database role per service.** No service reads or writes
   another service's tables.
3. **Reliable cross-service events.** A transactional outbox in producers, an inbox in
   consumers, and a dead-letter queue with a retry cap.
4. **No remote call inside a database transaction.** Orders orchestrates checkout: reserve,
   authorise, then confirm or release.
5. **Schema changes ship as parallel changes** through a versioned migration runner that stops
   on error.
6. **Card data reaches only payments, and only the ingress is public.**
7. **Release with rolling updates under continuous delivery** (approval on the `production`
   environment) until integration and smoke tests cover checkout.

**Open questions for you:**
- How big are the two teams?
- What are average and peak RPS, and how big is the spring peak?
- What SLA do you need, and what does the infrastructure cost?
- Does PCI-DSS scope apply?
- Who calls inventory's `GET /products`? No ingress route in the repo exposes it.
- Does the `production` environment already require an approval?
- Should cancelling an order void the card authorisation?

The folder isn't a git repository, so I couldn't measure churn, release cadence or branch
lifetime.

**Single next step:** today, rotate the committed production database password and the live
payment-gateway key, and switch the payments Service to ClusterIP with only `/payments/webhook`
behind the ingress. Then record ADR 1 with
`/pragmatic-arch:adr new "Supersede ADR-0001: deployment decision backed by measured drivers"`.

## Plugin defects observed

Ordered by impact.

1. **D1. The stage verdict calls the deployment shape performance pressure, so the advice is
   misleading.**
   - **Where:** `scripts/pragmatic_arch/stage.py:1128` emits the `distributed` signal ("3 coupled
     deployment units already run apart") with `points_to_stage=3, weight=1.0`.
     `stage.py:105` maps stage 3 to the `performance` focus driver.
   - **Effect:** `pressure.performance = 1.0` and `focus_driver: performance`, so the report's
     "Evolution stage" section opens with three performance actions: "Measure latency
     percentiles…", "Size the API…" and "Walk the database ladder…". Yet `rps_avg`, `rps_peak` and
     every number are null and nothing in the repo shows a performance problem. The tie-break
     text ("performance → stage 3") then explains a stage that a deployment-shape signal actually
     chose. I had to override this by hand. A reader who takes the report as given would start
     tuning queries in a distributed monolith.
   - **Fix:** when the only stage-3 signal is `distributed`, set the focus to coupling or
     deployment and lead with "decouple or fold back". Emit the performance actions only when
     there is performance evidence (RPS, latency, complaints).
2. **D2. In default mode the stage verdict is never verified.**
   - **Where:** `commands/review.md:22-29` launches `evolution-reviewer` only for HIGH or MEDIUM
     findings in Steps 1, 0 or other Step 7. Here that was LOW and INFO only, so the most
     debatable output (D1) went unchecked.
   - **Effect:** `README.md:66` itself recommends `--deep` for this exact example. A user who
     types plain `/pragmatic-arch:review` misses it.
   - **Fix:** also launch the evolution-reviewer when `deployment.deployable_count >= 2` or
     `stage.confidence != "high"`, or have the main thread validate the stage explicitly.
3. **D3. The command and the skill disagree about `pa journey`.**
   - **Where:** `commands/review.md:12` loads `architecture-journey`, whose hard rule 1
     (`SKILL.md:14`) and procedure step 1 (`SKILL.md:54`) say "Run `pa journey` first".
     `commands/review.md:16-19` says to run `pa review` exactly once and never re-run, and does
     not say whether `pa journey` is still expected.
   - **Fix:** add to `review.md` §1: "The review JSON already contains `journey`; do not run
     `pa journey` separately."
4. **D4. `pa review` prints the whole report to stdout as well as writing it with `--out`.**
   The 215-line Markdown (~20 KB) lands in the model context right after it was written to
   disk, and the agents are told to read the JSON anyway. **Fix:** when `--out` is given, print
   only the summary table, the stage line and the file paths (or add `--quiet`).
5. **D5. One root cause inflates the HIGH count.**
   - **Where:** DB-SHARED-CONNECTION fires 3 times (`docker-compose.yml:26`,
     `k8s/inventory.yaml:23`, `common/models/src/db.ts:7`), and DEP-DISTRIBUTED-MONOLITH repeats
     the same facts.
   - **Effect:** 4 of the 10 Step-4 HIGHs are one problem. That skews prioritisation and the
     "10 H" that drives reviewer routing.
   - **Fix:** group findings by `key` or root cause into one finding with a list of locations.
6. **D6. The k8s shared-DB finding misses payments.** It lists "inventory, orders" only,
   because payments uses a literal URL (`k8s/payments.yaml:22`) to the same database name
   `fernleaf`, not the `fernleaf-db` secretKeyRef. **Fix:** normalise host and DB name across
   literals and secret refs, or at least compare DB names.
7. **D7. Analyzers miss several issues I found by reading the code.** Candidates for new rules:
   - **No migration-runner rule:** `package.json:14` re-runs every `.sql` file on each deploy
     with `psql` and no `ON_ERROR_STOP`, so errors are swallowed. Suggest a
     `REL-MIGRATE-NO-TRACKING` rule.
   - **No rule for a remote call inside a DB transaction:** `inventory/src/routes.ts:28-30`
     holds `FOR UPDATE` locks across HTTP. Suggest a DEP or MSG rule for
     `fetch`/HTTP inside `withTransaction`/`BEGIN`.
   - **SEC-PUB-008 doesn't look at the routes behind it:** it flags the LoadBalancer but doesn't
     check whether those routes are unauthenticated (`/payments/authorize`). That pairing is what
     makes it HIGH.
   - **SEC-SUPPLY-012 understates the lockfile issue:** it frames it as version drift, but with
     `npm ci` in CI and in the Dockerfiles a missing lockfile breaks the build.
   - **No rule for card data spreading** through non-payment services
     (`common/models/src/order.ts:38` puts `card` in `PlaceOrderRequest`).
8. **D8. Observability is under-weighted for distributed systems.** `HOL-GAP` for monitoring is
   INFO (`analyzers/holism.py:8-9`, "stage-aware" for MVPs) even with 3 deployables. The
   plugin's own `microservices.md` §2/§8 and the deployment-strategy readiness gates make
   observability a precondition for distribution. **Fix:** escalate to MEDIUM when
   `deployable_count >= 2`.
9. **D9. The over-engineering score is silently low without git.** `stage.over_engineering` is
   `low` (0.3) for 3 deployables plus Kubernetes plus RabbitMQ with no numbers.
   DEP-OVERENGINEERING ("more deployables than active contributors") cannot be evaluated
   without git, but the report never says "not evaluated". **Fix:** report `unknown (needs git)`
   instead of `low`.
10. **D10. `MSG-DUAL-WRITE` messages use a Python-ism.** They read "`<lambda>` writes the
    database (line 40)…" for a TypeScript Express arrow handler
    (`analyzers/messaging.py:457-465`). **Fix:** "the handler at line N" or
    "POST /orders handler".
11. **D11. The DEP-DISTRIBUTED-MONOLITH message is truncated.** It ends in "(+5 more)", and the
    remaining evidence appears nowhere in the Markdown. **Fix:** list all coupling facts as
    sub-bullets.
12. **D12. Release automation is stated with false certainty.** It is reported as
    `continuous-deployment`, but the deploy job uses `environment: production`
    (`deploy.yml:47`), which may have required reviewers that the repo can't show. **Fix:** add
    the caveat "(unless the production environment requires approval)".
13. **D13. The agents' guardrail heading is wrong.** It says "the plugin's 12 principles,
    condensed" but lists 10 items (`agents/boundary-reviewer.md:100-111`, and the same in the
    other four agents). `skills/architecture-journey/references/principles.md:7-20` has a
    12-line condensed version. **Fix:** sync the lists or rename the heading.
14. **D14. The security-auditor output budget is very tight.**
    `agents/security-auditor.md:32-45` asks for six four-part rows, manual-check counts, a next
    step and ADRs in ≤ 400 words. Keeping each row's scenario, root cause, prevention and
    misconception meaningful took close to the whole budget. **Fix:** allow about 500 words, or
    cap at 5 rows.
15. **D15. The consolidated reply has no length budget.** `commands/review.md:39-42` asks for
    bands, evidence, remedy, smallest step and book step per item, plus ADRs. With 34 findings
    and 4 agents the reply is long (15 items here). **Fix:** cap at about 5 items per band and
    point to the report file for the rest.
16. **D16. A review may opt a project in silently (inferred risk).**
    `skills/architecture-journey/SKILL.md:86-87` counts `docs/architecture/` toward `opted_in`,
    and `review.md:16` writes there. So a "read-only" first review can flip a project to
    opted-in, which enables nudging hooks. No effect here, because `docs/adr/` already existed.
    **Fix:** exclude `docs/architecture/review/` from opt-in detection, or say so in the command.
17. **D17. The stage's test-shape label contradicts the test analyzer.**
    `stage.under_evolution.evidence` says "test shape: none", while
    `tests_shape.metrics.shape` is `insufficient-data` with 7 unit tests. **Fix:** reuse the
    tests_shape label.

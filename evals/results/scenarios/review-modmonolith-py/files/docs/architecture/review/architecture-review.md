# Architecture review

Generated 2026-12-04T05:16:19+00:00 by pragmatic-arch 0.1.0 for `/tmp/pa-runs/review-modmonolith-py`.

## Summary

| Step | Theme | High | Medium | Low | Info | Total |
|---|---|---|---|---|---|---|
| 1 | Understand architecture | 0 | 0 | 1 | 3 | 4 |
| 2 | Discover the business domain | 0 | 0 | 0 | 0 | 0 |
| 3 | Recognise the environment | 0 | 0 | 0 | 0 | 0 |
| 4 | Choose deployment strategy | 0 | 2 | 0 | 5 | 7 |
| 5 | Define release strategy | 0 | 0 | 0 | 0 | 0 |
| 6 | Focus on testing | 0 | 0 | 0 | 0 | 0 |
| 7 | Evolve your architecture | 0 | 1 | 1 | 0 | 2 |
| 8 | Don't forget about security | 0 | 1 | 3 | 0 | 4 |
| 0 | Extras: metrics, practices and katas | 0 | 0 | 0 | 0 | 0 |
| **All** |  | 0 | 4 | 5 | 8 | 17 |

## Evolution stage

Stage 1 — Simplicity (confidence: medium)

- Stay minimal: build for today's measured load and add no component without a present, evidenced problem.
- Keep modules as folders with a schema per module; guard boundaries with architecture tests.
- Record each decision in the decision log (`pa adr init` once, then `pa adr new`).
- Watch behavioural entities for God-class growth.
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

1. **MEDIUM** `SEC-SUPPLY-010` — No dependency-update automation (Dependabot or Renovate) is configured.
2. **MEDIUM** `MOD-INTERNAL-IMPORT` — Module billing imports toolshed/catalog/infrastructure/repository.py, an internal file of module catalog, instead of its public API. (`toolshed/billing/infrastructure/tool_rates.py:10`)
3. **MEDIUM** `MOD-CYCLE` — Modules billing, loans depend on each other (billing -> loans -> billing); loans -> billing has the fewest imports (1) and is the cheapest edge to invert. (`toolshed/loans/api.py:9`)
4. **MEDIUM** `DB-CROSS-MODULE-QUERY` — loans reads table catalog.tools owned by catalog. (`toolshed/loans/infrastructure/repository.py:77`)
5. **LOW** `SEC-OTHER-014` — CI runs no static analysis or secret scanning. (`.github/workflows/ci.yml`)
6. **LOW** `SEC-SUPPLY-015` — CI runs no dependency vulnerability scan (SCA). (`.github/workflows/ci.yml`)
7. **LOW** `MSG-OUTBOX-NO-CLEANUP` — The outbox table outbox has no archive or cleanup job. (`migrations/notifications/0001_create_outbox.sql:8`)
8. **LOW** `HOL-GAP` — Security tooling: no dependency-update bot or security scanner (Dependabot, Renovate, CodeQL, Semgrep, Bandit, gitleaks, Trivy ...); security checks belong in CI from day one. Organisation-level settings (e.g. default CodeQL setup) are invisible here, so confirm first.
9. **LOW** `SEC-SUPPLY-002` — GitHub Actions are referenced by a movable tag instead of a commit SHA. (`.github/workflows/ci.yml:12`)
10. **INFO** `HOL-GAP` — Infrastructure as code: no infrastructure as code (Terraform, Bicep, Pulumi, Kubernetes/Helm manifests, compose files). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.

## Findings by analyzer

### database (1)

- **MEDIUM** `DB-CROSS-MODULE-QUERY` · shared-database · Step 4 · `toolshed/loans/infrastructure/repository.py:77`
  loans reads table catalog.tools owned by catalog.
  Evidence: `JOIN catalog.tools AS t ON t.id = l.tool_id`
  Remedy: Replace the query with a call to the owning module's public API (or a read model fed by its events). Cross-schema access needs an explicit schema name and should be rare (Book Step 4: modules never reach into each other's data).

### messaging (6)

- **LOW** `MSG-OUTBOX-NO-CLEANUP` · tech-debt · Step 7 · `migrations/notifications/0001_create_outbox.sql:8`
  The outbox table outbox has no archive or cleanup job.
  Evidence: `CREATE TABLE notifications.outbox (`
  Remedy: Add a recurring job (daily is enough) that archives or deletes processed outbox and inbox rows so the tables do not degrade performance (Book Step 4: housekeeping).
- **INFO** `MSG-NO-IDEMPOTENCY` · missing-idempotency · Step 4 · `toolshed/billing/handlers.py:15`
  2 in-process event handler file(s) have no processed-message check; acceptable while the bus is in-memory (Stage 1).
  Evidence: `bus.subscribe(LoanReturned, billing.invoice_returned_loan)`
  Remedy: Record processed message ids (an inbox keyed by the sender's message id) and make the handler idempotent, so redelivery causes no extra side effects (Book Step 4: inbox).
- **INFO** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `toolshed/catalog/api.py:65`
  send_to_service writes the database (line 63) and publishes via _bus.publish without an outbox on an in-process bus (fine at Stage 1 while lost events are rare).
  Evidence: `self._bus.publish(ToolSentToService(tool_id=tool_id, name=tool.name))`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).
- **INFO** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `toolshed/catalog/api.py:80`
  retire writes the database (line 78) and publishes via _bus.publish without an outbox on an in-process bus (fine at Stage 1 while lost events are rare).
  Evidence: `self._bus.publish(ToolRetired(tool_id=tool_id, name=tool.name))`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).
- **INFO** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `toolshed/loans/api.py:78`
  borrow writes the database (line 76) and publishes via _bus.publish without an outbox on an in-process bus (fine at Stage 1 while lost events are rare).
  Evidence: `self._bus.publish(LoanStarted(loan.id, member_id, tool_id, loan.started_on, loan.due_on))`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).
- **INFO** `MSG-DUAL-WRITE` · missing-outbox · Step 4 · `toolshed/loans/api.py:94`
  return_tool writes the database (line 91) and publishes via _bus.publish without an outbox on an in-process bus (fine at Stage 1 while lost events are rare).
  Evidence: `self._bus.publish(`
  Remedy: Write the message to an outbox table in the same transaction as the business change and let a background processor publish it (at-least-once). With an in-memory queue this can wait until lost events stop being rare (Book Steps 4 and 7).

### modules (2)

- **MEDIUM** `MOD-INTERNAL-IMPORT` · boundary-violation · Step 4 · `toolshed/billing/infrastructure/tool_rates.py:10`
  Module billing imports toolshed/catalog/infrastructure/repository.py, an internal file of module catalog, instead of its public API.
  Evidence: `from toolshed.catalog.infrastructure.repository import SqliteToolRepository`
  Remedy: Book Step 4: modules hide their internals. Call the other module only through its public facade (api.py, index.ts, the base package or a Contracts/IntegrationEvents project) or react to its published events, and guard the rule with an architecture test (import-linter, dependency-cruiser, ArchUnit/Spring Modulith, NetArchTest).
- **MEDIUM** `MOD-CYCLE` · cyclic-dependency · Step 7 · `toolshed/loans/api.py:9`
  Modules billing, loans depend on each other (billing -> loans -> billing); loans -> billing has the fewest imports (1) and is the cheapest edge to invert. (plugin default)
  Evidence: `from toolshed.billing import api as billing_api`
  Remedy: Invert the weakest edge: publish an event the other module subscribes to, move the shared concept behind one module's facade, or merge the two modules if they always change together (Book Steps 4 and 7).

### security (4)

- **MEDIUM** `SEC-SUPPLY-010` · supply-chain · Step 8
  No dependency-update automation (Dependabot or Renovate) is configured.
  Evidence: `ecosystems: pip`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-OTHER-014` · security-other · Step 8 · `.github/workflows/ci.yml`
  CI runs no static analysis or secret scanning.
  Remedy: Add SAST and secret scanning to the pipeline early and let them break the build on new high-severity findings; schedule regular penetration tests.
- **LOW** `SEC-SUPPLY-015` · supply-chain · Step 8 · `.github/workflows/ci.yml`
  CI runs no dependency vulnerability scan (SCA). (plugin default)
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-SUPPLY-002` · supply-chain · Step 8 · `.github/workflows/ci.yml:12`
  GitHub Actions are referenced by a movable tag instead of a commit SHA. (plugin default)
  Evidence: `- uses: actions/checkout@v4`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.

### holism (4)

- **LOW** `HOL-GAP` · holism-gap · Step 1
  Security tooling: no dependency-update bot or security scanner (Dependabot, Renovate, CodeQL, Semgrep, Bandit, gitleaks, Trivy ...); security checks belong in CI from day one. Organisation-level settings (e.g. default CodeQL setup) are invisible here, so confirm first.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Infrastructure as code: no infrastructure as code (Terraform, Bicep, Pulumi, Kubernetes/Helm manifests, compose files). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Monitoring/observability: no monitoring, tracing or logging configuration (OpenTelemetry, Prometheus, Sentry, Application Insights, logging config). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Release configuration: no release configuration (release/deploy workflow, changelog, release tooling). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.

## Analyzer errors

- history: skipped: needs a git repository

---

Method: *Master Software Architecture: A Pragmatic Guide* by Maciej 'MJ' Jedrzejewski.

# Testing strategy: YardLink

Inputs: `domain/context-map.json` (critical processes, context complexity), `deployment.md`
(communication matrix), `release.md` (rolling, continuous delivery), `environment.md` (RPS),
`drivers.md` (QA targets as pass criteria). Greenfield: no tests exist yet, so
`pa scan tests_shape` has nothing to measure; run it in CI from the first sprint.

## Process

Shift left: tests are written with the code by every developer and run on every push; no
separate test phase or budget. Manual testing stays small: exploratory sessions on the
React Native app with the ops team before the fair.

## Target shape per module

Thresholds the plugin adds to shapes are plugin defaults; the book gives none.

| Module | Complexity | API-centric? | Target shape | Why |
|---|---|---|---|---|
| booking | complicated | partly | pyramid | state machine, pricing, credit-limit and blackout rules: unit tests on the rules, integration tests on request/confirm |
| telematics | complicated | no | pyramid | idle detection and stale-reading rules as unit tests; batch ingest as integration test on real PostgreSQL partitions |
| delivery | complicated | partly | pyramid | slot computation and fallback widths as unit tests |
| inspection | complicated | partly | pyramid | evidence completeness (hash, time, GPS, engine hours) and dispute rules |
| billing | complicated | no | pyramid | consolidation across suppliers, commission, credit notes; XRechnung output validated against the official schema and rules in CI |
| accounts | crud | yes | diamond | mostly persistence and permissions |
| fleet-catalogue | crud | yes | diamond | listing CRUD through the API |
| payments | crud | yes | diamond | thin PayRail anticorruption layer: integration tests with recorded responses, nightly contract tests against the PayRail sandbox |
| notifications | crud | yes | diamond | template plus TextPort adapter |

App level: a handful of E2E smoke tests (below) and architecture tests (import-linter
contracts from `.pragmatic-arch.json`, `pa scan modules database`).

## Critical-process register

Draft from `context-map.json`; the CEO owns it and confirms it in week 2.

| Process | Business owner | Impact if broken | Smoke test | Runs on |
|---|---|---|---|---|
| Book equipment | CEO | foremen phone their usual yard; Monday-morning revenue lost | SMK-1: search → request with delivery slot → supplier confirms → contract sent (provider sandboxes) | staging on every candidate, production after each deploy |
| Hand over and return inspection | Ops lead | disputes without evidence; insurer claims fail | SMK-2: driver app in flight mode captures 10 photos, reconnects, all uploaded and hash-verified within 15 min (QA-6) | staging on every candidate (device farm or emulator) |
| Invoice and pay out | Finance (CEO until hired) | tax-law breach, suppliers unpaid | SMK-3: completed rental → monthly invoice with valid XRechnung → payout instructed (sandbox) | staging nightly and before each month-end |

Everything else gets no E2E test.

## Integration tests and infrastructure

- PostgreSQL in a throwaway container per test run (same major version as RDS), with the
  schema-per-module roles from ADR 0004; S3-compatible object storage in a container for the
  upload flow. No in-memory database fakes, no shared test database.
- Every edge in the communication matrix gets an integration test at the module facade or event
  handler; every outbox flow gets a test that kills the worker mid-job and asserts exactly one
  effect after the retry (idempotency, ADR 0005).
- Provider adapters: recorded responses per commit, contract tests against each provider's
  sandbox nightly; a provider outage test per adapter (timeout → job retried → dead after 8).
- A test that every booking state transition appends to `booking_history` (ADR 0009).

## Load plan

Numbers from `environment.md` (`pa capacity rps --requests-per-day 160000 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25`).
k6 with an arrival-rate executor (requests per second, not virtual users).

| Area | Evidence | Journey | Expected | Headroom | Target | Burst profile | Per test | Run budget | Environment | Trigger | Pass criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|
| search and machine detail | brief forecast: 40 views x 5 calls per booking | search by type/area/date → 3 detail views → availability | 22.22 RPS (year-1 spring Monday peak) | 25 % | 27.78 RPS | start-of-shift surge: 2x peak (44.44 RPS) for the first 5 min after 06:00 | 30 s per step | 12 min | staging sized like production | every release candidate that touches search or booking; weekly otherwise | QA-2: p95 <= 500 ms, errors < 1 % |
| booking request | same | request → outbox jobs written | 0.11 booking requests/s, about 6.7 a minute, at the spring Monday peak (`pa capacity rps --requests-per-day 800 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25`) | 25 % | 0.14 requests/s | — | 30 s | in the same run | staging | same | p95 <= 500 ms; 0 lost outbox jobs |
| telematics ingest | 10,000 boxes, 120 reports a day | FleetBridge poll → bulk insert | 33.33 records/s (`pa capacity rps --users 10000 --requests-per-user 120 --per day --active-hours 10`) | 25 % | 41.67 records/s in batches every 5 min (`--headroom 0.25`) | runs in parallel with the search load | — | in the same run | staging | each change to telematics | search p95 unchanged while ingest runs |

## Stress plan

Before the fair (week ~26) and before the first spring: step profile from 27.78 RPS through
66.67 RPS (the 3x check) up to the breaking point; spike of 2x peak. Record the breaking point,
then compute the runway with
`pa capacity runway --breaking-point-users <measured> --current-users <measured> --monthly-growth-users <measured>`
and plan the next step at 77-83 % of the breaking point. One RDS Multi-AZ failover drill and
one point-in-time restore drill before the fair (QA-1, QA-3: restore within 1 h).

## Security testing

- CI from day one: dependency audit (`pip-audit`, `npm audit`), secret scanning, SAST
  (Bandit or Semgrep), container image scan, Terraform scan; critical findings fail the build.
- External penetration test of the API, the app and the AWS account in week ~24 (before the
  fair, findings fixed before go-live), then every 12 months and after any hosting change or
  new market. Scope includes IDOR on bookings, inspections and invoices across companies.

## Accepted risks (deferred tests)

| Deferred test | Consequence if wrong | Repayment point |
|---|---|---|
| Year-3 load (138.89 RPS) | the architecture may need the database ladder earlier than planned | when the measured Monday peak exceeds 50 RPS or before Series A scaling |
| Provider contract tests per commit (only nightly) | a provider API change is noticed up to a day late | when a provider breaks us twice in a quarter |
| Device matrix beyond 3 reference phones (2 Android, 1 iOS) | upload or camera bugs on rare devices | first month of crash reports after launch |

```pragmatic-arch testing
{"critical_processes": ["Book equipment", "Hand over and return inspection", "Invoice and pay out"],
 "target_shape": "per-module",
 "deferred_tests": ["year-3 load test (138.89 RPS) until the measured Monday peak exceeds 50 RPS",
                    "provider contract tests run nightly, not per commit",
                    "device matrix limited to 3 reference phones until the first month of crash reports"],
 "pentest_cadence_months": 12}
```

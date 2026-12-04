# 2. Deploy as a single unit (modular monolith)

Date: 2026-12-04
Drivers: BC-1, BC-2, BC-3, TC-1, TC-3, QA-4, QA-5, QA-8

## Problem

YardLink must take live bookings at the Munich fair in about 30 weeks (BC-1) with five
developers and a freelance DevOps engineer two days a week (BC-2), no infrastructure team and
no Kubernetes experience (TC-3). A CTO friend advised "microservices on Kubernetes from day
one". The provisional context map has 9 bounded contexts (`docs/architecture/domain/context-map.json`).
Numbers (`docs/architecture/environment.md`): 3.17 RPS average and 22.22 RPS at the year-1 spring
Monday peak (`pa capacity rps`), 2 application instances at p95 500 ms; year 3 reaches 138.89 RPS,
13 instances of the same unit (`pa capacity instances`). Availability target 99.9 % in operating
hours (QA-1, T-1). Budget EUR 6,000 per month after credits (BC-3).

| Consideration | Driver | Key? |
|---|---|---|
| 13 functional requirements for the fair across 9 contexts | FR-1..FR-13 | |
| Fixed fair date, 30 weeks | BC-1 | yes |
| Fewest moving parts for 5 developers, no infra team | QA-4 | yes |
| Django, PostgreSQL, Celery known by the CTO; Kubernetes 0/5 | TC-1, TC-3 | |
| Year-3 load without a rewrite | QA-5 | |
| EUR 6,000 per month cap | BC-3, QA-9 | yes |

## Decision

One deployment unit: a Django modular monolith with one module per bounded context
(accounts, fleet-catalogue, telematics, booking, delivery, inspection, billing, payments,
notifications), declared in `.pragmatic-arch.json` and enforced in CI. The same container
image runs as two process types: `web` (HTTP API for the app and the back-office) and
`worker` (background jobs from ADR 0005, FleetBridge polling, monthly invoicing). Modules talk
through in-process public APIs (`api.py`) and published events (`contracts/`), never over HTTP.
The ops back-office is the Django admin plus a few read-only search views over the module
APIs, inside the same unit.

Scorecard from `pa decide deployment --answers docs/architecture/deployment-answers.json`
(verdict `single-unit`; scores and verdict names are plugin defaults):

| Factor (book) | Score | Evidence |
|---|---|---|
| MS1 Known numbers | 0 | forecast only, no legacy load |
| MS2 Going off the scale | 0 | 2 instances in year 1, 13 in year 3 |
| MS3 Change frequency | 0 | greenfield |
| MS4 High usage of one module | 0 | no traffic data per module |
| MS5 Different security needs | 0 | card data stays at PayRail (BC-9) |
| MS6 Number of teams | 0 | one team of 5 |

0 of 6 factors present (book rule: at least 2). Counter-forces at full strength: all seven
(unknown domain, average numbers, one team, no distributed-systems skills, full infrastructure
ownership, fixed short deadline, capped budget). Heavy-operation exception: absent; the only
heavy operation is the 50 MB of photos per booking, which go from the phone straight to S3
(ADR 0006), not through the application. Readiness gates passed: 0 of 8.

## Consequences

### Pros

- One build, one pipeline, one thing to monitor: the DevOps freelancer and the CTO can run it.
- The CTO's Django and PostgreSQL experience applies directly; the prototype's code can be
  moved into modules instead of being rewritten.
- Year-3 traffic is reached by adding instances of a stateless unit (QA-5).
- Module boundaries keep a later extraction cheap (schema per module, ADR 0004).

### Cons

- The whole application scales and deploys as one; a memory leak in one module affects all.
- Telematics ingest and the user-facing API share the database; ingest must be batched
  (one bulk insert per FleetBridge poll) so it cannot starve the Monday peak.
- Boundaries erode unless the CI check is kept green.

Revisit triggers (metric and threshold):
- a second team works in the codebase, or more than 8 engineers commit weekly (MS6);
- one module takes 50 % or more of CPU or requests for a month (MS4); telematics is the likely
  first candidate and already runs in the separate `worker` process type;
- one module is deployed at least twice as often as the median and releases keep shipping
  unchanged modules (MS3);
- scaling the whole unit costs more per year than extracting the busiest module (MS2,
  `pa economics payback`);
- a module enters a stricter compliance tier, for example card data in our systems (MS5).

## Considered alternatives

- Microservices on Kubernetes from day one (advice from a ride-hailing CTO): rejected. 0 of 6
  factors present; a ride-hailing company's numbers are not ours (22.22 RPS peak); Kubernetes
  0/5 in the competency matrix; a broker, gateway, tracing and on-call would consume the
  30 weeks. The year-3 numbers (138.89 RPS) are still met by 13 instances of this unit, so
  nothing has to be thrown away to get there.
- Keep the prototype as an unstructured Django app on the PaaS: rejected. No module
  boundaries means a big ball of mud by year 2 when the team triples, and the PaaS has one
  database instance with no zone failover (QA-1).
- Monolith plus an extracted telematics service: rejected for now. Telematics is batched and
  small (33.33 records/s in year 1); the `worker` process type gives it separate scaling
  without a second codebase.

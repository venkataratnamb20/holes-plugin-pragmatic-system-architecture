# Architecture evolution: YardLink

```pragmatic-arch stage
{"stage": 1, "label": "simplicity", "date": "2026-12-04", "confidence": "medium",
 "what_changed": [],
 "numbers": {"rps_avg": 3.17, "rps_peak": 22.22, "latency_ms_p95": null, "instances": 2,
             "infra_cost_share": null, "team_size": 5},
 "drivers": {"performance": {"level": "high", "trend": "flat"},
             "complexity": {"level": "low", "trend": "flat"},
             "maintainability": {"level": "high", "trend": "flat"}},
 "focus_driver": "complexity",
 "problems": [],
 "decisions": [
  {"area": "Code structure", "decision": "One module per bounded context, public api.py and contracts, schema per module, boundaries checked in CI", "adr": "0004"}
 ],
 "per_module": {"accounts": 1, "fleet-catalogue": 1, "telematics": 1, "booking": 1, "delivery": 1,
                "inspection": 1, "billing": 1, "payments": 1, "notifications": 1},
 "revisit_triggers": [
  "measured Monday peak above 50 RPS or database CPU above 60% at the peak (re-run Step 3, scaling ladder)",
  "team above 8 engineers with weekly merge conflicts in one module (Stage 2)",
  "more than 10 dead outbox jobs a day for a week (communication)",
  "infrastructure cost above EUR 6,000 a month in year 1 or 15% of revenue",
  "one module above 50% of CPU or requests for a month (Stage 3 for that module)",
  "booking rules pile up: more than 5 booking states or frequent rule bugs in one module (Stage 4 for booking)"
 ]}
```

## Stage 1 — Simplicity (2026-12-04)

Verdict from `pa stage --path .`: stage 1, simplicity, confidence **medium** (no production
numbers exist yet; the five business answers `pa stage` asks for — RPS trend, infrastructure
cost as a share of revenue, hottest module's traffic share, complaints, regulation changes —
can only be answered after launch). Signals: team of 5; average load 3.17 RPS (the book's
Stage 1 case is about 2.5 RPS, plugin comparison); one deployment unit. Over-engineering: none.

### What changed

First record; nothing to compare. Baseline: 1,200 customer companies, 7,200 users, 25,000
machines and 800 bookings a day forecast for year 1 (founder's guesses).

### Numbers

- RPS (`pa capacity rps --requests-per-day 160000 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5`):
  average 3.17, spring Monday peak 22.22, 3x check on the peak 66.67.
- Instances (`pa capacity instances --rps 22.22 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7`): 2.

### Drivers (P/C/M)

| Driver | Previous | Now | Trend |
|---|---|---|---|
| Performance | — | high (22.22 RPS peak against a 2-instance unit) | → |
| Complexity | — | low (one deployable, managed services, no broker) | → |
| Maintainability | — | high (module boundaries from day one) | → |

Focus driver: **complexity** (keep it low) because the fair deadline and a five-person team
leave no room for operating extra moving parts. Accepted damage: some hand-written plumbing
(outbox processor, schema routing) that a framework or broker would otherwise give.

### Problems

None measured yet. Watch both pitfalls: **too complex from the start** (the microservices and
Kubernetes advice, event sourcing, our own payouts, AI damage detection were all declined or
deferred: ADRs 0002, 0008, 0009, T-2) and **too trivial for too long** (the prototype has no
module boundaries; the schema-per-module rule and CI checks guard against it).

### Decisions

The block above lists only the code-structure decision: `pa journey` reads a
`Deployment strategy` or `Communication` entry in the current record as a request to revisit
Step 4, and these Stage-1 decisions confirm Step 4 rather than question it. The full table:

| Area | Decision | ADR |
|---|---|---|
| Deployment strategy | one deployable, web and worker process types, ECS Fargate, RDS Multi-AZ | 0002, 0003 |
| Code structure | module per context, schema per module, boundaries in CI | 0004 |
| Communication | facades for queries, PostgreSQL job outbox for provider calls and money/evidence events | 0005 |
| Data and evidence | write-once S3 with Object Lock, lifecycle tiers | 0006 |
| Release | rolling on ECS, continuous delivery, expand/contract | 0007 |
| Payments | PayRail split payouts | 0008 |
| Booking history | append-only history, no event sourcing | 0009 |

### Smallest next step

Week 1-2: confirm T-1 with the CEO, run the kickoff and the first Big Picture Event Storming,
re-rate the competency matrix with the whole team; then build the walking skeleton: one
module (booking) end to end through the pipeline to staging on AWS with the outbox and one
smoke test. Measurable benefit: the release path and the booking path are proven in week 6,
not at the fair.

### Revisit triggers

See the block above: they move the system, or one module, to another stage.

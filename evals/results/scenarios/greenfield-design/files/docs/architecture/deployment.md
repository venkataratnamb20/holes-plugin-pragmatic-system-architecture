# Deployment strategy: YardLink

Decision: **single deployment unit (modular monolith)**, two process types (`web`, `worker`)
from one image on AWS ECS Fargate. ADRs: `architecture-decision-log/0002-deploy-as-a-single-unit-modular-monolith.md`,
0003 (AWS managed services), 0004 (schema per module), 0005 (third-party calls off the booking
path), 0006 (evidence storage). Evidence: `deployment-answers.json`, scored with
`pa decide deployment --answers docs/architecture/deployment-answers.json` (verdict
`single-unit`, plugin default name).

## Drivers and key drivers

- **BC-1 deadline** (30 weeks, fixed fair): no time to learn distribution.
- **QA-4 simplicity**: five developers, 0.4 FTE DevOps, Kubernetes 0/5.
- **QA-1 availability in operating hours**: reached by Multi-AZ managed services and by taking
  providers off the booking path, not by splitting the application.
- **QA-9 / BC-3 cost**: one unit, one database, no broker.

## Scorecard

Factors present: 0 of 6 (book rule: at least 2). Counter-forces scored 2: 7 of 7. Heavy
operations: no (photo uploads bypass the unit). Readiness: 0 of 8 gates (plugin default scale).
The year-3 forecast (138.89 RPS spring Monday peak) still fits 13 instances of this unit
(`pa capacity instances --rps 138.89 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7`),
so the design does not have to be thrown away at year-3 numbers.

## Modules

| Module | Context | Public API (examples) | Events published | Events consumed | Schema | Complexity |
|---|---|---|---|---|---|---|
| accounts | Accounts | `get_company`, `credit_limit` | Company verified, Credit limit granted | — | `accounts` | crud |
| fleet-catalogue | Fleet Catalogue | `get_machine`, `price_for`, `blackouts` | Machine listed, Blackout dates set | — | `fleet_catalogue` | crud |
| telematics | Telematics | `latest_state(machine)`, `engine_hours_at(machine, t)` | Machine idle status changed | — (polls FleetBridge) | `telematics` | complicated |
| booking | Booking | `request_booking`, `confirm`, `decline`, `search` | Booking requested, Booking confirmed, Rental completed | Deposit held, Machine idle status changed, Machine listed | `booking` | complicated |
| delivery | Delivery | `slots_for(area, date)`, `assign_driver` | Delivery job assigned, Machine delivered, Delivery completed | Booking confirmed | `delivery` | complicated |
| inspection | Inspection | `record_inspection`, `open_dispute`, `decide_dispute` | Hand-over inspection recorded, Return inspection recorded, Damage charged | Machine delivered | `inspection` | complicated |
| billing | Billing | `invoices_for(company, month)` | Monthly invoice issued, Credit note issued | Rental completed, Delivery completed, Damage charged, Payment received | `billing` | complicated |
| payments | Payments | `hold_deposit`, `collect`, `pay_out` | Deposit held, Payment received, Supplier paid out | — | `payments` | crud |
| notifications | Notifications | — | — | Booking confirmed, Delivery job assigned | `notifications` | crud |

Layout: `src/yardlink/modules/<module>/` as Django apps, each with `api.py` and `contracts/`
public, everything else internal; `src/yardlink/building_blocks/` for plumbing only (outbox
processor, idempotency, auth helpers). Declared in `.pragmatic-arch.json` (`modules`).

## Communication matrix

| Producer | Consumer | Kind | Sync? | Why sync | Transport | Guarantee | Idempotency key | Retry cap | DLQ |
|---|---|---|---|---|---|---|---|---|---|
| booking | accounts | query: company status, credit limit | yes | needed to accept the request | in-process `api.py` | — | — | — | — |
| booking | fleet-catalogue | query: machine, price, blackouts | yes | price and blackouts must be exact at request | in-process `api.py` | — | — | — | — |
| telematics | booking | event: Machine idle status changed | no | — | in-process dispatch | at-most-once (next poll corrects) | — | — | — |
| fleet-catalogue | booking | event: Machine listed, Blackout dates set | no | — | outbox | at-least-once | event id | 8 | outbox status `dead` |
| booking | payments | command: hold deposit | no | — | outbox → PayRail | at-least-once + idempotent PayRail call | job id | 8 | `dead`, ops view |
| payments | booking | event: Deposit held | no | — | outbox | at-least-once | event id | 8 | `dead` |
| booking | delivery | event: Booking confirmed | no | — | outbox | at-least-once + idempotent handler | booking id | 8 | `dead` |
| delivery | inspection | event: Machine delivered | no | — | outbox | at-least-once | delivery job id | 8 | `dead` |
| inspection | telematics | query: engine hours at hand-over | yes | stored with the inspection | in-process `api.py` | — | — | — | — |
| booking | billing | event: Rental completed | no | — | outbox | at-least-once + inbox (money) | booking id | 8 | `dead` |
| delivery | billing | event: Delivery completed | no | — | outbox | at-least-once + inbox | delivery job id | 8 | `dead` |
| inspection | billing | event: Damage charged | no | — | outbox | at-least-once + inbox | dispute id | 8 | `dead` |
| billing | payments | command: collect, pay out | no | — | outbox → PayRail | exactly-once processing: inbox + PayRail idempotency key | settlement id | 8 | `dead`, finance owner |
| booking, delivery | notifications | event: Booking confirmed, Delivery job assigned | no | — | outbox → TextPort | at-least-once (duplicate SMS tolerated) | event id | 8 | `dead` |

Provider calls (KreditKompass, InkPoint, MapGrid, FleetBridge) are module-internal jobs behind
each module's anticorruption layer; ADR 0005 lists their fallbacks.

## Instances and entry point

`web`: 2 tasks minimum (one per availability zone; 2 also cover the year-1 spring Monday peak:
`pa capacity instances --rps 22.22 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7`),
scheduled to 6 on Mondays 05:30-09:30 and in March-May (the 3x check: `--rps 66.67`).
`worker`: 2 tasks. Entry: Application Load Balancer with TLS; no API gateway (one client API,
one unit).

## Revisit triggers

- A second team works in the codebase, or more than 8 engineers commit weekly (MS6).
- One module takes 50 % or more of CPU or requests for a month (MS4), most likely telematics.
- One module deploys at least twice as often as the median while releases keep shipping
  unchanged modules (MS3).
- Whole-unit scaling costs more per year than extracting the busiest module (MS2).
- A module enters a stricter compliance tier, for example card data on our servers (MS5).
- Measured peak above 139 RPS (the year-3 forecast) for a week, or database CPU above 60 % at
  the Monday peak: re-run Step 3, then the database ladder (skill `scaling-ladder`) before any
  split.
- More than 10 dead jobs a day for a week or outbox lag above 5 minutes at peak (ADR 0005).

```pragmatic-arch deployment
{"verdict": "single-unit", "instances": 2,
 "communication": [
  {"from": "booking", "to": "accounts", "style": "query", "sync": true},
  {"from": "booking", "to": "fleet-catalogue", "style": "query", "sync": true},
  {"from": "telematics", "to": "booking", "style": "event", "sync": false},
  {"from": "fleet-catalogue", "to": "booking", "style": "event", "sync": false},
  {"from": "booking", "to": "payments", "style": "command", "sync": false},
  {"from": "payments", "to": "booking", "style": "event", "sync": false},
  {"from": "booking", "to": "delivery", "style": "event", "sync": false},
  {"from": "delivery", "to": "inspection", "style": "event", "sync": false},
  {"from": "inspection", "to": "telematics", "style": "query", "sync": true},
  {"from": "booking", "to": "billing", "style": "event", "sync": false},
  {"from": "delivery", "to": "billing", "style": "event", "sync": false},
  {"from": "inspection", "to": "billing", "style": "event", "sync": false},
  {"from": "billing", "to": "payments", "style": "command", "sync": false},
  {"from": "booking", "to": "notifications", "style": "event", "sync": false},
  {"from": "delivery", "to": "notifications", "style": "event", "sync": false}
 ],
 "revisit_triggers": [
  "a second team works in the codebase or more than 8 engineers commit weekly (MS6)",
  "one module takes 50% or more of CPU or requests for a month (MS4)",
  "one module deploys at least 2x the median deploy frequency (MS3)",
  "whole-unit scaling costs more per year than extracting the busiest module (MS2)",
  "a module enters a stricter compliance tier, e.g. card data on our servers (MS5)",
  "measured peak above 139 RPS for a week or database CPU above 60% at the Monday peak",
  "more than 10 dead outbox jobs a day for a week or outbox lag above 5 minutes at peak"
 ]}
```

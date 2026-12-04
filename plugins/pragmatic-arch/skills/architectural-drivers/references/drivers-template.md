# `docs/architecture/drivers.md` template

Rules for the file:
- One `pragmatic-arch drivers` block, kept in sync with the tables (the block is what tools
  read; the tables are what people read).
- Ids are stable; retired drivers stay in the file with status `retired`.
- Run `drivers lint` (through the launcher in SKILL.md) after every edit.
- Commit changes to drivers together with any ADR or trade-off record they cause.

## Template

````markdown
# Architectural drivers: GymSlot

Last reviewed: 2026-03-02 · Owner: lead architect · Sources: kickoff notes 2026-02-20,
case profile (docs/architecture/domain/case-profile.md), sales call notes.

## Context

Booking and membership SaaS for independent climbing gyms in one EU country. First release
for 4 gyms (about 6,000 daily active members), growing to 40 gyms within a year.

## Functional requirements

| Id | Capability | Statement (what, not how) | Priority | Source |
|---|---|---|---|---|
| FR-1 | booking | A member books a climbing slot and receives a confirmation. | must | kickoff |
| FR-2 | memberships | Staff sell and renew memberships and day passes. | must | kickoff |
| FR-3 | check-in | Desk staff check a member in by QR code. | should | gym owners |

## Business constraints

| Id | Sub-type | Statement | Measure | Source |
|---|---|---|---|---|
| BC-1 | time | First gyms live before the spring season. | live within 10 weeks | CEO |
| BC-2 | regulation | Member data follows GDPR: consent, access, erasure. | n/a | legal |
| BC-3 | budget | Running costs stay small in year one. | <= 3,000 per month | CFO |

## Technical constraints

| Id | Sub-type | Statement | Source |
|---|---|---|---|
| TC-1 | language | Backend in Python, the stack most of the team rates OK or expert. | competency matrix |
| TC-2 | infra | No infrastructure exists; the team owns all of it. | CTO |

## Quality attributes

| Id | Sub-type | Statement | Measure | Verification | Key |
|---|---|---|---|---|---|
| QA-1 | availability | Booking stays available. | >= 99.5% per year | uptime monitor | yes |
| QA-2 | performance | Slot search is fast at the evening peak. | p95 <= 800 ms at 20 RPS | load test | yes |
| QA-3 | simplicity | Fewest moving parts for six developers and no ops team. | one deployment unit on managed services | architecture review | yes |
| QA-4 | portability | Single cloud accepted (deliberately low priority). | n/a | n/a | no |

## Key drivers

- **Simplicity (QA-3):** six developers, none experienced with distributed systems, no ops
  team (TC-2), ten-week deadline (BC-1).
- **Availability (QA-1):** booking outages lose sales on the busiest evenings; 99.5% is
  reachable with managed services.
- **Performance (QA-2):** members abandon slow searches; the evening peak is the hard case.
- **Cost-efficiency (BC-3):** features first, basic managed infrastructure.

## Couplings

- QA-1 and BC-1: raising availability beyond 99.5% needs failover infrastructure and would
  move the date (see tradeoffs.md).
- BC-1 and FR scope: an earlier date means fewer FRs in the MVP.

## Open questions and assumptions

| Item | Type | Owner | Due | Invalidating signal |
|---|---|---|---|---|
| Peak share of daily traffic in the busiest hour | assumption (30%) | product | week 3 | first month of metrics |
| Will chains with central billing join in year one? | question | sales | week 4 | signed letter of intent |

## Coverage (holism)

Business: attended · Infrastructure: partial · Deployment: open · Solution: open ·
Testing: open · Release: open · Teams: attended · Security: partial

```pragmatic-arch drivers
{"drivers": [
  {"id": "FR-1", "type": "FR", "subtype": "booking", "statement": "A member books a climbing slot and receives a confirmation.", "measure": null, "key": false},
  {"id": "FR-2", "type": "FR", "subtype": "memberships", "statement": "Staff sell and renew memberships and day passes.", "measure": null, "key": false},
  {"id": "FR-3", "type": "FR", "subtype": "check-in", "statement": "Desk staff check a member in by QR code.", "measure": null, "key": false},
  {"id": "BC-1", "type": "BC", "subtype": "time", "statement": "First gyms live before the spring season.", "measure": "live within 10 weeks", "key": false},
  {"id": "BC-2", "type": "BC", "subtype": "regulation", "statement": "Member data follows GDPR: consent, access, erasure.", "measure": null, "key": false},
  {"id": "BC-3", "type": "BC", "subtype": "budget", "statement": "Running costs stay small in year one.", "measure": "<= 3,000 per month", "key": true},
  {"id": "TC-1", "type": "TC", "subtype": "language", "statement": "Backend in Python, the stack most of the team rates OK or expert.", "measure": null, "key": false},
  {"id": "TC-2", "type": "TC", "subtype": "infra", "statement": "No infrastructure exists; the team owns all of it.", "measure": null, "key": false},
  {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Booking stays available.", "measure": ">= 99.5% per year", "key": true},
  {"id": "QA-2", "type": "QA", "subtype": "performance", "statement": "Slot search is fast at the evening peak.", "measure": "p95 <= 800 ms at 20 RPS", "key": true},
  {"id": "QA-3", "type": "QA", "subtype": "simplicity", "statement": "Fewest moving parts for six developers and no ops team.", "measure": "one deployment unit on managed services", "key": true},
  {"id": "QA-4", "type": "QA", "subtype": "portability", "statement": "Single cloud accepted (deliberately low priority).", "measure": null, "key": false}
]}
```
````

## Field notes

- `measure` is `null` for FRs and for constraints without a number; every QA except a
  deliberately deprioritised one should have a measure. `drivers lint` reports such a QA
  (`key: false`, or a status/priority/note saying deprioritised or low) at INFO only.
- `key: true` marks the handful of drivers that will decide Steps 4 and 5; a budget or
  deadline constraint can be key.
- Extra keys (`source`, `priority`, `couples_with`, `status`) are allowed in each entry.

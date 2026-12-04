---
name: architectural-drivers
description: "Use when gathering or classifying requirements, NFRs, quality attributes or constraints (what the system must do and how well), when a goal is vague ('fast', 'scalable', 'highly available'), or when a changed driver must be absorbed by scope, date, infrastructure or quality."
user-invocable: false
---

# Architectural drivers (book Step 1)

Goal: a register of the inputs that must steer every later decision, written so each one is
concrete and checkable, with the key drivers marked and every driver change balanced by
another driver.

## Hard rules

1. **Four groups only.** Functional requirement (FR: what the system does for users),
   business constraint (BC: time, resource, budget, regulation, market, internal rule),
   technical constraint (TC: mandated platform, language, infrastructure, compatibility,
   standard), quality attribute (QA: availability, performance, scalability,
   maintainability, complexity, security, ...). Every entry gets a stable id (`FR-1`,
   `BC-2`, `TC-1`, `QA-3`) that is never reused.
2. **FRs say what, never how.** No database, framework, vendor or pattern names in an FR.
   If a technology is truly mandated it is a TC; otherwise it is a design choice for later.
3. **QAs are measurable:** metric, target, unit and condition (`>= 99.5% per year`,
   `p95 <= 800 ms at 20 RPS`). "Fast", "scalable", "robust", "highly available",
   "user-friendly", "ASAP" are questions to ask, not drivers to record.
4. **Drivers are coupled.** Never accept a change to one driver without naming the bar that
   absorbs it (scope, deadline, infrastructure, quality) and who approved it. Write it to
   `tradeoffs.md`.
5. **Mark the key drivers** that will decide Steps 4-5 and justify each from facts. The book's
   running case chose simplicity, performance, cost-efficiency and availability.
6. **Pragmatism:** a driver justifies only problems that exist now or within days or weeks,
   backed by data. "Others use it" is not a driver.
7. **Holism:** check that business, infrastructure, deployment, solution, testing, release,
   teams and security all have drivers or explicit open questions.
8. Availability and other targets are turned into numbers with the calculators, never by
   mental arithmetic (skill `capacity-and-sla`).

## Procedure

1. **Reuse what exists.** Read `docs/architecture/drivers.md`, the Step 2 case profile and the
   `environment` block if present; ask only for what is missing.
2. **Collect statements** from the user, PRDs, READMEs and stakeholders. Interview one group at
   a time with the elicitation bank; when text is pasted, classify it first, then ask.
3. **Classify** each statement: type plus sub-type. One statement may yield several drivers
   (a sentence about "GDPR-compliant fast checkout" is one BC and one QA).
4. **Rewrite**: FRs as *what*; QAs with the measurable template. Convert availability targets
   with `pa sla downtime` so stakeholders see the yearly and monthly downtime they accept.
5. **Annotate**: source, priority, `couples_with` (drivers that move together), status.
6. **Choose key drivers** and write one justification line each, citing the facts.
7. **Run the pragmatism and holism checks**; record gaps as open questions with an owner.
8. **Write**, once the user agrees, `docs/architecture/drivers.md` with its `drivers` block,
   then run `pa drivers lint`. Fix errors; keep a warning only with a written reason.
9. **When a driver moves later** (earlier date, more nines, extra feature), run the four-bar
   analysis and append a record to `docs/architecture/tradeoffs.md`.
10. **Hand off**: ADRs cite driver ids; Step 3 adds numbers; Steps 4-5 re-classify the facts
   they learn and re-pick key drivers; Step 6 uses QAs as pass criteria.

## Quick classification guide

| Statement heard | Driver | Recorded as |
|---|---|---|
| "Members must be able to book a slot" | FR (booking) | "A member books a slot and gets a confirmation" |
| "It has to be fast" | QA performance, not yet measurable | ask: which operation, which percentile, at what load? |
| "Use MongoDB" | not an FR | TC only if mandated by someone with authority; else an ADR candidate later |
| "Live before the spring season" | BC time | "live within 10 weeks" |
| "We are three developers" | BC resource | "team of 3 for the first release" |
| "Everything runs in our Azure tenant" | TC platform | "deploy into the company's Azure subscription" |
| "Must talk to the existing ERP" | TC compatibility | "exchange invoices with ERP X via its import API" |
| "GDPR" | BC regulation | consent, access and erasure obligations |

## The four-bar trade-off (book Step 1)

Baseline: scope, deadline, infrastructure, quality targets. The book's three cases on a
"ten features, three months, existing infrastructure, 99%" baseline:
- the MVP is needed a month earlier with the same team: **cut scope**;
- availability must rise from 99% to 99.9% (ten times less downtime): current infrastructure
  cannot deliver it, so **add infrastructure**, then **move the date or cut scope**;
- an extra must-have feature appears: **extend the deadline**.

## CLI calls

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" drivers lint
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" drivers lint --file docs/architecture/drivers.md
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey --path .
```

`drivers lint` checks the register: QAs with number, unit and condition; no implementation
terms in FRs; sub-types on constraints; vague adjectives. Exit 1 means errors to fix.

## Artifacts

`docs/architecture/drivers.md`: context, driver table, key drivers with justification,
couplings, open questions, and one block (full template in `drivers-template.md`):

````markdown
```pragmatic-arch drivers
{"drivers": [
  {"id": "FR-1", "type": "FR", "subtype": "booking", "statement": "A member books a slot and receives a confirmation.", "measure": null, "key": false},
  {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Booking stays available.", "measure": ">= 99.5% per year", "key": true}
]}
```
````

`docs/architecture/tradeoffs.md`: one record per driver change (template in `tradeoffs.md`).

## Read when…

- `${CLAUDE_SKILL_DIR}/references/driver-types.md`: classifying a statement, choosing a
  sub-type, or explaining the four groups and their couplings.
- `${CLAUDE_SKILL_DIR}/references/elicitation.md`: interviewing stakeholders or the team;
  framing, per-group, per-area and WHY/WHAT/HOW/WITH questions.
- `${CLAUDE_SKILL_DIR}/references/measurable-qa.md`: turning a vague quality into a
  measurable target; examples per quality attribute.
- `${CLAUDE_SKILL_DIR}/references/tradeoffs.md`: a driver changes; four-bar analysis and the
  `tradeoffs.md` record.
- `${CLAUDE_SKILL_DIR}/references/pragmatism-holism.md`: challenging a proposal, checking
  area coverage, or making the value of architecture work visible.
- `${CLAUDE_SKILL_DIR}/references/drivers-template.md`: writing or restructuring
  `drivers.md` and its block.
- Block schema for all steps: `${CLAUDE_PLUGIN_ROOT}/skills/architecture-journey/references/artifact-contract.md`.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

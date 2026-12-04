---
name: testing-strategy
description: "Use when deciding what to test at which level (unit, integration, E2E, contract), judging test shape (pyramid, diamond, inverted), slow or flaky suites or too many E2E tests, fakes vs real infrastructure, or planning load or stress tests."
user-invocable: false
---

# Testing strategy (book Step 6)

Goal: a test strategy per application and per module — when testing happens, which shape the
automated tests should have, which processes get E2E smoke tests, how performance and
security are tested — with deferred tests recorded as accepted risk.

## Hard rules

1. **Shift left.** Tests are written with (often before) the code, by the whole team, and run
   on every push. Nobody asks permission or a separate budget for them. A defect costs more
   the later it is found (book figure: 1× at requirements, 5× coding, 10× integration
   testing, 15× acceptance testing, 30× after release). Manual testing stays, but small.
2. **Shape per module, by complexity and API-centricity**, never one template for everything:
   complex or complicated logic → pyramid (unit tests at least comparable to integration);
   CRUD or API-centric → diamond (integration dominates, thin unit layer); at app level a few
   E2E smoke tests.
3. **If unit tests outnumber integration tests, it is a pyramid, not a diamond.** Below 10
   test cases there is no shape yet (`insufficient-data`): never call such a suite inverted;
   the advice is to add tests at the target shape, not to rebalance.
4. **An inverted pyramid is legitimate only as a legacy safety net**: E2E on key processes
   before refactoring tangled or untested code. Never a greenfield plan; E2E-first greenfield
   ends in debt.
5. **E2E = smoke tests of business-critical processes only**, chosen with the business (the
   critical-process register), independent of each other, run on the production candidate.
6. **Integration tests use real infrastructure** — the same database and broker technology
   as production, ideally throwaway containers — never in-memory fakes, never shared test
   environments.
7. **Load ≠ stress.** Load: expected concurrent users per hot area plus 20–30% headroom,
   about 30 s per test, the whole run 10–15 min, bursts modelled, cadence tied to the release
   strategy. Stress: spike of 2× or more, or steps up to the breaking point, on triggers only.
8. **Pentest**: an external firm about yearly, plus before entering a new market and after
   changing hosting or cloud provider. CI scanning of code, dependencies and infrastructure
   from day one complements it and never replaces it.
9. **The book gives no percentages for shapes.** Every numeric shape threshold in `pa` output
   is a plugin default: label it.
10. **Deferred tests are explicit**: accepted risk with its consequence and a repayment point
    (e.g. load tests wired into the pipeline after the MVP), logged as technical debt.

## Procedure

1. **Load inputs** from the blocks: `domain` (processes with `criticality`, contexts with
   `complexity`), `release` (`strategy`, `automation` → where load tests and smoke tests
   run), `environment` (`rps_avg`, `rps_peak`, users), `deployment` (`verdict`;
   `communication` → integration and contract tests).
2. **Measure**: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan tests_shape --format json` →
   `shape`, `counts` {unit, integration, e2e, other}, `per_module`, findings `TST-NONE`,
   `TST-INVERTED`, `TST-SHAPE-MISMATCH`, `TST-FAKE-INFRA`, `TST-FLAKY-MARKER`. Classification
   tiers and labels: [references/shapes.md](references/shapes.md).
3. **Per-module target table**: module, complexity, API-centric?, legacy?, target shape,
   current counts, verdict (match / acceptable deviation / mismatch), actions.
4. **Critical-process register** with the business: process, business owner, impact if
   broken, smoke test id, where it runs. Everything else gets no E2E test.
5. **Integration infrastructure**: production technologies listed; containers per run; no
   shared hosts; vertical slices through the entry point.
6. **Load plan** for the hottest areas (journeys, targets with headroom, bursts, time box,
   trigger per release strategy) and a k6 or Locust skeleton
   ([references/load-and-stress.md](references/load-and-stress.md),
   [references/load-test-skeletons.md](references/load-test-skeletons.md)).
7. **Stress plan and runway**: triggers, profiles, breaking point, then
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000`
   (replace with measured numbers) and the planning trigger.
8. **Security testing plan**: CI tools, pentest cadence and triggers
   ([references/security-testing.md](references/security-testing.md)).
9. **Deferred tests** → accepted-risk entries and the tech-debt register.
10. **Write**, once the user agrees, `docs/architecture/testing.md` from
    [references/testing-template.md](references/testing-template.md) with the block below.

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan tests_shape
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan tests_shape --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 1600 --requests-per-user 300 --per month --active-days 20 --active-hours 12
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000
```

`capacity rps` gives average, peak and the 3× check for the request rate behind a load
target; the load test itself is sized in concurrent users per area (+20–30%), not in a 3×
multiplier.

## Artifact: `docs/architecture/testing.md`

Human sections (process, per-module shape table, critical-process register, load and stress
plans, security plan, accepted risks) plus exactly one block, read by `journey` and `stage`:

```pragmatic-arch testing
{"critical_processes": ["schedule appointment", "prepare prescription", "issue invoice"],
 "target_shape": "per-module",
 "deferred_tests": ["load tests until after MVP (low traffic, deadline)"],
 "pentest_cadence_months": 12}
```

`target_shape`: pyramid | diamond | inverted | per-module (then the per-module table holds
each module's target).

## Read when…

- [references/shapes.md](references/shapes.md): choosing or judging pyramid / diamond /
  inverted, the architecture mapping, drift, the author's lessons, how `scan tests_shape`
  classifies and labels.
- [references/load-and-stress.md](references/load-and-stress.md): what, when and how much to
  load-test; burst arithmetic; stress triggers and profiles; runway.
- [references/load-test-skeletons.md](references/load-test-skeletons.md): k6 and Locust
  starting scripts (journeys, headroom, bursts, spikes, steps).
- [references/security-testing.md](references/security-testing.md): pentest cadence and
  scope, CI security tooling, legacy order.
- [references/testing-template.md](references/testing-template.md): `testing.md` with the
  register, tables, plans and risk entries.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

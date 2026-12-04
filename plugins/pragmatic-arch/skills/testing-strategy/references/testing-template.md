# `docs/architecture/testing.md` template

Fill every section; write "not applicable" with a reason rather than deleting one.

```markdown
# Test strategy

Owner: (name)   Review date: 2026-09-01   Related: release.md, deployment.md, ADR 0005

## Process (shift-left)
- Tests are part of every change and of the definition of done; nobody budgets them apart.
- On every push: unit + integration tests, static analysis (code and IaC), dependency and
  secret scanning.
- On green: deploy the production candidate, run smoke tests of the critical processes,
  promote; monitor the rollout and roll back fast.
- Manual testing: (what remains and why it stays small).

## Per-module target shape
Shapes: pyramid (complex/complicated), diamond (CRUD or API-centric), E2E smoke only at app
level. Numeric thresholds from `pa scan tests_shape` are plugin defaults.

| Module | Complexity | API-centric | Legacy | Target | Unit | Integration | E2E | Verdict | Actions |
|---|---|---|---|---|---|---|---|---|---|
| patient-treatment | complex | no | no | pyramid | 120 | 80 | 0 | match | — |
| medical-records | crud | yes | no | diamond | 10 | 45 | 0 | match | — |
| app level | — | — | — | smoke only | — | — | 3 | match | — |

## Critical-process register (agreed with the business)
Only these get E2E/smoke tests. Everything else is covered at lower levels.

| Process | Business owner | Impact if broken | Smoke test id | Runs where |
|---|---|---|---|---|
| Schedule an appointment | (owner) | patients cannot book; revenue loss | smoke-01 | production candidate |
| Prepare a prescription | (owner) | treatment blocked | smoke-02 | production candidate |
| Issue an invoice | (owner) | billing stops | smoke-03 | production candidate |

## Integration-test infrastructure
Production technologies: PostgreSQL 16, RabbitMQ 3.13 (example). Tests start throwaway
containers per run (Testcontainers); no shared hosts; each test sets up its own data.
Integration tests are vertical slices through the entry point.

## Load-test plan
(table from load-and-stress.md: area, evidence, journey, expected, headroom 20–30%, target,
burst profile, ~30 s per test, 10–15 min run, environment, trigger, pass criteria)

## Stress and capacity
(triggers: before MVP, before peak events, after heavy features, periodic; last breaking
point; runway from `pa capacity runway`; planning trigger)

## Security testing
(CI tools; pentest vendor, last date, next due, event triggers — see security-testing.md)

## Accepted risks and deferred tests
| What is deferred | Why | Accepted consequence | Repayment point | Debt entry |
|---|---|---|---|---|
| Load tests | ~1,500 users, 2-month deadline | app may slow down if traffic beats the forecast | wire into pipeline after MVP | TD-007 |
```

End the file with exactly one block (read by `journey` and `stage`):

```pragmatic-arch testing
{"critical_processes": ["schedule appointment", "prepare prescription", "issue invoice"],
 "target_shape": "per-module",
 "deferred_tests": ["load tests until after MVP"],
 "pentest_cadence_months": 12}
```

Keys: `critical_processes` (list of process names, same spelling as the `domain` block's
`processes[].name` where they exist), `target_shape` (pyramid | diamond | inverted |
per-module), `deferred_tests` (list of short strings, each mirrored in the debt register),
`pentest_cadence_months` (integer). Keep it valid JSON.

## Pre-filling from earlier steps

| From | Into |
|---|---|
| `domain.processes[]` with `criticality: "critical"` | candidate rows of the critical-process register (confirm with the business) |
| `domain.contexts[].complexity` | per-module target shape |
| `release.automation` | load-test trigger and smoke gate |
| `environment.rps_avg`, `rps_peak`, users | expected concurrent users per area |
| `deployment.communication[]` | integration and contract tests per interaction |
| `drivers` quality attributes | pass criteria (latency, error rate, throughput) |

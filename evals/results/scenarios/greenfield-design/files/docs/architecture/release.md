# Release strategy: YardLink

Decision: **rolling deployments on ECS with continuous delivery**, expand/contract schema
changes, feature flags. ADR: `architecture-decision-log/0007-release-with-rolling-deployments-and-continuous-delivery.md`.
Evidence: `release-answers.json` scored with
`pa decide release --answers docs/architecture/release-answers.json` (allowed: blue-green rank
1, rolling rank 2; basic, canary and continuous deployment eliminated). We take rolling: on
ECS it is the built-in default and needs no extra routing tooling.

## Cadence and slot

Always deployable. Every merge to `main` reaches staging automatically. Production promotion by
a person, default slot Tuesday-Friday 13:00-16:00 with the author present; about 20 production
deploys a month. No production deploys Monday 05:00-10:00. Freeze for the two weeks around the
fair except for fixes.

## Strategy now and next

| Now | Next | Trigger |
|---|---|---|
| rolling (ECS, 2+ tasks, health checks, circuit breaker with automatic rollback) | blue-green with CodeDeploy | a mixed-version rolling deploy causes a customer-visible incident twice in a quarter |
| continuous delivery | continuous deployment | smoke suite on the critical processes, per-version dashboards and 3 months of green builds; release audit trail automated |
| no canary | canary | the business wants gradual exposure for a risky feature and per-version observability exists |

## Pipeline (GitHub Actions or similar, one image per commit)

1. Lint, type check, unit and integration tests (real PostgreSQL in a container).
2. Architecture checks: import-linter contracts from `.pragmatic-arch.json`;
   `pa scan modules database`; `pa adr lint`; `pa drivers lint`.
3. Security: dependency audit (`pip-audit`, `npm audit` for the app), secret scanning,
   container image scan, Terraform scan. A critical finding fails the build.
4. Build the image once, push it, deploy to staging, run the smoke suite (critical processes in
   `testing.md`).
5. Manual promotion of the same image to production; smoke suite against production.

## Visibility and flags

Feature flags (a small table-backed flag module or a hosted flag service in the EU) with a
register: flag, owner, created, removal date. Fair features are deployed early and switched on
at the fair.

## Compatibility policy

Expand/contract for every breaking schema or API change: add new, write both, migrate readers,
stop writing old, drop old, each in its own release with its own rollback; backup before any
irreversible step. The React Native app is versioned: the API supports the current and the
previous app version; a minimum-version check forces updates when needed.

## Branching, review and incidents

Branches live at most 1-2 days; pull requests reviewed by one other developer (pairing counts).
Rollback is the default when a deploy misbehaves. Every incident inside operating hours gets a
blameless post-mortem with owned actions.

## Budget check

`pa sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 0 --offline-migrations-per-year 2 --downtime-per-migration-min 30`:
5 min planned per month, 11.42 % of the 43.8-minute budget, 38.8 min left for incidents
(24/7 basis; the two offline windows fall on Sundays, outside the operating hours QA-1
measures). Basic deployments would need 20 h a year, 228.3 % of the budget
(`pa decide release`).

```pragmatic-arch release
{"strategy": "rolling", "automation": "continuous-delivery",
 "cadence": "always deployable; staging on every merge; production promoted by a person Tue-Fri 13:00-16:00, about 20 deploys a month; never Mon 05:00-10:00",
 "db_compat_policy": "parallel-change (expand/contract): every migration compatible with the previous release; never stop writing and drop in the same release; snapshot before irreversible steps"}
```

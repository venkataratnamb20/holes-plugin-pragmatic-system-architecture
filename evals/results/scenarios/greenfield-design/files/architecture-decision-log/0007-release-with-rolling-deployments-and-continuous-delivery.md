# 7. Release with rolling deployments and continuous delivery

Date: 2026-12-04
Drivers: QA-1, QA-4, BC-1, BC-2, BC-6, BC-10

## Problem

How new versions reach users without breaking QA-1 (99.9 % per month in operating hours, no
planned downtime Monday 06:00-09:00). Facts: one time zone; quiet window Mon-Sat 20:00-06:00
and Sundays, although suppliers edit listings in the evening; 2 web instances behind a load
balancer on ECS Fargate (ADR 0003); frequent schema changes while the product takes shape;
no observability or canary skills yet; an audit-minded business (10-year tamper-evident
records, ISO 27001 within 18 months) that wants scheduled go-lives before the fair.

| Consideration | Driver | Key? |
|---|---|---|
| 99.9 % in operating hours; Monday-morning freeze | QA-1 | yes |
| 5 developers, DevOps 2 days a week | BC-2, QA-4 | yes |
| Change control for audits | BC-6, BC-10 | |
| Fixed fair date | BC-1 | yes |

Team skill matrix (draft, OK or Expert out of 5): basic 5, blue-green 2, rolling 2, canary 0,
continuous delivery 2, continuous deployment 1.
`pa decide release --answers docs/architecture/release-answers.json`: basic eliminated
(99.9 % SLA and 20 basic deploys a month would need 20 h of downtime a year, 228.3 % of the
8h 45m 36s budget; plugin rules), canary eliminated (skills, no infrastructure: book; no
business gain, no observability: plugin rules), continuous deployment eliminated (skills, no
infrastructure: book; compliance and risk appetite: plugin rules). Allowed: blue-green
(rank 1) and rolling (rank 2); continuous delivery.

## Decision

- **Rolling deployments on ECS** (minimum healthy 100 %, maximum 200 %, load-balancer health
  checks, deployment circuit breaker with automatic rollback to the previous task
  definition). We deviate from the tool's rank: on ECS rolling is the built-in default and
  needs no second target group or CodeDeploy, so for this platform it is the simpler option.
- **Continuous delivery.** Every merge to `main` builds one image, runs the pipeline (tests,
  architecture checks, dependency, secret and container scanning) and deploys to staging
  automatically; a person promotes the same image to production. Default production slot:
  Tuesday-Friday 13:00-16:00 with the author present. No production deploys Monday
  05:00-10:00; freeze for the two weeks around the fair except for fixes.
- **Database changes are expand/contract (parallel change):** every migration stays
  compatible with the previous release because two versions run during a rolling deploy;
  never stop writing and drop a column in the same release; a snapshot before any
  irreversible step. Long-running migrations (big indexes, back-fills) run in the quiet window.
- **Feature flags** separate deploying from releasing (fair features can be deployed early
  and switched on at the fair); a flag register with owner and removal date.
- **Branches** live at most 1-2 days; incomplete work behind flags.
- **Rollback** is the default when a deploy misbehaves; blameless post-mortem with owned
  actions after every incident that touches operating hours.

Downtime budget: `pa sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 0 --offline-migrations-per-year 2 --downtime-per-migration-min 30`
= 5 min planned per month, 11.42 % of the 43.8-minute monthly budget (24/7 basis), leaving
38.8 min for incidents. The two offline windows a year (database major-version upgrades) are
scheduled on Sundays, outside the operating hours QA-1 measures.

Evolution path: blue-green (CodeDeploy) only if a rolling deploy with mixed versions causes a
customer-visible incident twice in a quarter; continuous deployment once the smoke suite,
dashboards per version and 3 months of green builds exist and the audit trail is automated;
canary only if the business wants gradual exposure for a risky feature.

## Consequences

### Pros

- Zero planned downtime for normal releases; fits QA-1 with most of the budget left.
- Uses only what ECS provides; nothing extra to build or run before the fair.
- One image promoted from staging to production gives an audit trail per release.

### Cons

- Two versions serve traffic for a few minutes: every schema and API change needs
  expand/contract discipline, and the mobile app must tolerate both API versions.
- Rollback restores the code, not the data: a bad data migration needs a forward fix or a
  point-in-time restore.
- A human promotion step slows lead time; accepted until the evolution trigger.

## Considered alternatives

- Basic (stop and restart): rejected, eliminated by the downtime budget and the 99.9 % target.
- Blue-green with CodeDeploy now: rejected for now, adds a second target group and tooling the
  team has not run (2 of 5); kept as the next step with its trigger.
- Canary: rejected, no skills, no per-version observability, no business gain recorded.
- Continuous deployment: rejected for now, compliance, risk appetite before the fair, skills.

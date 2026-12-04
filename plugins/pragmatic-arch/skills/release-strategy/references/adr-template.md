# Release Strategy ADR and `release.md` templates

## The ADR

Create it with
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Release with basic deployment, blue-green after MVP"`,
then fill it. Book format: numbered title, ISO date, Problem, Decision, Consequences (pros AND
cons), Considered alternatives. Records are immutable; a later change (e.g. the move to
blue-green) is a new ADR that supersedes this one.

```markdown
# 4. Release with basic deployment, blue-green after MVP

Date: 2026-03-09

## Problem

How often and how new versions reach users, given the drivers below.

| Consideration | Driver type | Key? |
|---|---|---|
| 99.5% SLA (yearly budget from `sla downtime`) | Quality attribute (availability) | yes |
| ~1,600 users, one time zone, ~12 h daily use | Quality attribute / context | |
| No canary or continuous-deployment experience | Technical constraint | yes (simplicity) |
| No existing infrastructure, one instance | Technical constraint | |
| Budget cap, 2-month deadline | Business constraint | yes (cost-efficiency) |

Team skill matrix (OK or Expert out of 5): basic 5, blue-green 4, continuous delivery 3,
canary 2, continuous deployment 1.

## Decision

- Cadence: always deployable; one production deploy per day outside business hours.
- Deployment strategy: basic now; blue-green after the MVP (trigger: first paying clinics
  outside the current time zone, or SLA raised above 99.5%).
- Automation: continuous delivery (scheduled promotion), continuous deploys to staging.
- Visibility: feature flags for unfinished or timed features; flag register with owners.
- Compatibility: parallel change for every breaking schema or API change; backup before
  irreversible steps.
- Branching and review: short-lived branches (≤ 1 day target), small PRs or pairing.
- Rollback policy: roll back by default inside the window; post-mortem for every incident.
- Budget check: expected deploy downtime (from `sla budget`) vs the allowed downtime.

Eliminated (from `pa decide release`): rolling — one instance (book); canary and continuous
deployment — skills and no infrastructure (book).

## Consequences

Pros: simplest process the team already masters; one version to support; low cost.

Cons: downtime on every deploy; some people work off-hours (accepted, and the reason to move
to blue-green soon); fix-forward temptation inside the window (mitigated by rollback-first).

## Considered alternatives

- Blue-green from day one: rejected for now; two environments and DB compatibility work do
  not pay off before the MVP is validated.
- Canary: rejected; no routing or per-version observability, and no clear business gain yet.
- Continuous deployment: rejected; one person rated OK, and the business prefers a fixed slot.
```

## `docs/architecture/release.md`

```markdown
# Release strategy

Decision: basic now, blue-green after MVP. ADR: architecture-decision-log/0004-...

## Cadence and slot
Target cadence, default deploy slot, who decides visibility, lead-time goal.

## Strategy and evolution path
| Now | Next | Trigger to switch |
|---|---|---|

## Automation and pipeline
Continuous delivery or deployment; pipeline stages; production candidate; smoke tests;
security scanning; staging deploys.

## Visibility and feature flags
Flag tool, register location, removal policy.

## Compatibility policy
Parallel change for breaking schema/API/message changes; link each active plan.

## Branching, review, collaboration
Maximum branch lifetime, PR or pairing, swarming practice.

## Rollback and incidents
Rollback-first rule, all hands on deck, post-mortem template location.

## Downtime budget check
Allowed downtime per year, expected deploy downtime, share used.
```

End the file with exactly one block (read by `journey`, `stage` and the testing skill):

```pragmatic-arch release
{"strategy": "basic", "automation": "continuous-delivery",
 "cadence": "daily, outside business hours", "db_compat_policy": "parallel-change"}
```

Allowed values: `strategy` basic | blue-green | canary | rolling; `automation`
continuous-deployment | continuous-delivery | manual. `cadence` and `db_compat_policy` are
short free text (e.g. `parallel-change`, `none-single-version`). Keep the block valid JSON.

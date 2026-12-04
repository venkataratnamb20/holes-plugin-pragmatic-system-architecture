# Incident response and the blameless post-mortem

## During the incident: all hands on deck

- Everyone who can help joins, whatever their role: tester, DevOps, frontend, product owner.
- Focus on the problem, not on who caused it.
- One person keeps an incident log as you go: time, observation, action, result.
- Prefer rollback to a hurried fix when a release caused it (see `strategies.md`).

## After the incident: the post-mortem (seven steps)

A calm, blameless but honest meeting, usually within a few days.

1. Gather everyone involved.
2. Rebuild the timeline.
3. List the resolution steps that were taken.
4. Find the root cause with 5 Whys or Fault Tree Analysis.
5. Measure the impact (money, users, SLA budget consumed).
6. Define preventive actions.
7. Assign an owner to every action (plus a due date — plugin addition).

Include external causes too (a cloud-provider outage is still a lesson about resilience).
The goal is learning, not blame.

## Template: `docs/postmortems/2026-03-02-checkout-outage.md`

Name the file `<ISO date>-<slug>.md`.

```markdown
# Post-mortem: checkout unavailable after release 1.4.0

Date of incident: 2026-03-02   Duration: 47 min   Severity: high
Participants: (names and roles)
Facilitator: (name)            Status: actions in progress

## Summary
Two or three sentences: what users saw, for how long, and what fixed it.

## Timeline (UTC)
| Time | Event / observation | Action | Who |
|---|---|---|---|
| 21:02 | release 1.4.0 promoted | — | pipeline |
| 21:05 | 5xx on /checkout rises to 40% | on-call paged | alerting |
| 21:12 | all hands join | rollback started | team |
| 21:49 | 5xx back to baseline | rollback complete | release manager |

## Resolution steps
What was done, in order, and what worked.

## Root cause (5 Whys)
1. Why did checkout fail? (answer)
2. Why ...? (answer)
3. Why ...? (answer)
4. Why ...? (answer)
5. Why ...? (root cause)

## Impact
Users affected, failed orders, revenue lost, share of the yearly SLA downtime budget used
(from the SLA downtime calculator), support tickets.

## What went well / what was hard
Short lists; no names attached to mistakes.

## Preventive actions
| # | Action | Owner | Due | Status |
|---|---|---|---|---|
| 1 | Parallel-change plan for the payment-status column | (owner) | 2026-03-09 | open |
| 2 | Smoke test for checkout on the production candidate | (owner) | 2026-03-06 | open |

## Follow-up
ADRs to write or supersede; checks to add to the pipeline; date of the review of actions.
```

## Signals that post-mortems are missing

- No `postmortems/` or `incidents/` folder or template in the repository.
- Incidents recorded without root cause, actions or owners.
- Repeated hotfixes in the same area (`scan history` hotspots plus hotfix tags), or several
  patch tags the same night (fixing forward under pressure).

## Turning actions into architecture work

- An action that changes a component, the release strategy or the SLA promise → an ADR.
- A missing test → the critical-process register and smoke tests (`testing-strategy`).
- A recurring dead-letter cause → the DLQ runbook (`messaging-reliability`).
- A resilience upgrade (multi-region, second provider) → only when the cost of downtime per
  minute justifies it; record the numbers.

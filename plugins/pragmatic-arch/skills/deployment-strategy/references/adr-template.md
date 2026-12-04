# Deployment-strategy ADR and `deployment.md` templates

## The ADR

Create the file with `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Deploy as a single unit (modular monolith)"`
(it picks the next number in the decision log), then fill it. Book format: numbered title, ISO date,
Problem, Decision, Consequences with pros AND cons, Considered alternatives. No Status field
is required; records are immutable, so a later change is a new ADR that supersedes this one.
Commit the ADR together with the change it describes.

```markdown
# 3. Deploy as a single unit (modular monolith)

Date: 2026-03-02

## Problem

What has to be decided and why now. Key facts with numbers: bounded contexts, users and
tenants (now / 12 months), RPS average and peak, SLA and its yearly downtime, response-time
target, team size and skill matrix totals, infrastructure ownership, budget, deadline.

Drivers (ids from docs/architecture/drivers.md when they exist):

| Consideration | Driver type | Key? |
|---|---|---|
| 5 bounded contexts + registration/login | Functional requirement | |
| 99.5% availability | Quality attribute (availability) | yes |
| < 1 s responses for ~1,500 users | Quality attribute (performance) | yes |
| Team new to distributed systems | Technical constraint | yes (simplicity) |
| No existing infrastructure | Technical constraint | |
| Budget cap, 2-month deadline | Business constraint | yes (cost-efficiency) |

## Decision

One deployment unit: a modular monolith with modules 1:1 with the bounded contexts, a schema
per module, in-process public APIs and an in-memory event queue.

Six-factor scorecard (book rule: at least 2 present → extraction often pays off):

| Factor | Score (0/1/2, plugin default) | Evidence |
|---|---|---|
| MS1 Known numbers | 0 | forecast only |
| MS2 Going off the scale | 0 | one instance suffices |
| MS3 Change frequency | 0 | greenfield |
| MS4 High usage of one module | 0 | no traffic data |
| MS5 Different security needs | 0 | one data tier |
| MS6 Number of teams | 0 | one team of 5 |

Counter-forces present: (list with evidence). Heavy-operation exception: absent (longest
operation under 1 s). Readiness gates passed: 0 of 8. Verdict from `pa decide deployment`:
`single-unit` (verdict names are plugin defaults).

## Consequences

Pros: simple deployment and versioning, low latency, easy testing, low running cost, fits
the team's skills and the deadline.

Cons: the whole app scales and redeploys as one; one fatal fault (e.g. out of memory) stops
every module; one runtime; contention grows if more teams join.

Revisit triggers (metric → threshold):
- a second team starts working on the codebase (MS6);
- one module exceeds 40% of traffic or is redeployed several times a day (MS4, MS3);
- whole-app scaling cost exceeds about a year of the estimated extraction cost (MS2);
- one area falls under a stricter compliance tier (MS5).

## Considered alternatives

- Microservices per bounded context: rejected, 0 of 6 factors present and all counter-forces
  hold; would need a broker, gateway, observability and infra skills the team lacks.
- Monolith with one module extracted: rejected, no module shows a hotspot or change pressure yet.
```

Superseding later: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Extract patient treatment into a service" --supersedes 3`.

## `docs/architecture/deployment.md`

```markdown
# Deployment strategy

Decision: single deployment unit (modular monolith). ADR: architecture-decision-log/0003-...

## Drivers and key drivers
(table as in the ADR, plus one line per key driver explaining why it is key)

## Scorecard
Factors present: 0 of 6 (book rule: at least 2). Counter-forces: 7 of 7. Heavy operations: no.
Readiness: 0 of 8 gates (plugin default scale).

## Modules (or services)
| Module | Bounded context | Public API | Events published | Events consumed | Schema | Owner |
|---|---|---|---|---|---|---|

## Communication matrix
| Producer | Consumer | Kind (command/query/event) | Sync? | Why sync | Transport | Guarantee | Retry cap | DLQ |
|---|---|---|---|---|---|---|---|---|

## Instances and entry point
Instances per unit and how they were computed (`pa capacity instances`), load balancer from
2 instances, gateway or direct entry.

## Revisit triggers
(one per absent factor, metric + threshold)
```

End the file with exactly one block (keys required by `journey`, `decide release`, `stage`):

```pragmatic-arch deployment
{"verdict": "single-unit", "instances": 1,
 "communication": [{"from": "patient-treatment", "to": "invoicing", "style": "event", "sync": false}],
 "revisit_triggers": ["a second team joins (MS6)"]}
```

`instances` is the production instance count of the main unit (feeds the release skill's
"single instance → no rolling" rule). `communication[].style` is `command`, `query` or
`event`; `sync` is a boolean. Keep the block valid JSON: no comments, no trailing commas.

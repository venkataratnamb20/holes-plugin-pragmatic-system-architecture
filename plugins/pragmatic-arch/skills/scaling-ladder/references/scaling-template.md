# `docs/architecture/scaling.md` template

One file per system, newest analysis first. Each analysis records the rungs climbed, so a later
reader can see why a cache or an extraction was (or was not) added.

```markdown
# Scaling analysis — 2026-11-04

Trigger: customers report slow screens; infra cost 16% of revenue (finance, October).
Stage: 3 (growth) — record in evolution.md. ADRs: 0012, 0013.

## What changed
| Area | Previous | Current | Source |
|---|---|---|---|
| Clinics | 20 | 300 (+30–35 a month) | CRM |
| Users | 10,500 | 130,000 | auth logs |
| RPS (average) | ~15 | ~730 | `capacity rps` |

## Capacity worksheet
(see measure-and-size.md: RPS average/peak, per-component p50/p95/p99, I/O vs CPU, threads,
threads per instance, instances, time to add an instance, cost)

## Bottleneck
Dominant tier and evidence (trace ids, slow-query log extracts, p95 per tier).

## Rungs climbed
| Rung | Done? | Result | Evidence |
|---|---|---|---|
| API sizing / async I/O | yes | instances 12 → 19; p95 API 4 ms | dashboards |
| Indexes | yes | 3 missing FK indexes added | migration 0042 |
| Queries | yes | N+1 removed in treatment list | PR link |
| Vertical DB scaling | yes | 8 → 16 vCPU | cloud console |
| Read replicas | yes | 2 replicas for reports and listings | ADR 0012 |
| Partitioning | no | no single table dominates | — |
| Sharding | no | one node copes | — |
| Cache | no | DB rungs restored targets | — |

## Database checklist
(see database-ladder.md)

## Cache card
(only if a cache was added; see cache.md)

## P&L sheet
| C0 | C1 | S | M | A | Payback | Decision |
|---|---|---|---|---|---|---|

## Extraction plan (only if the P&L is positive)
Module, trigger evidence, dependency audit, repo strategy, building-blocks package and
versioning policy, message contracts, outbox/inbox, allowed sync calls, scaling configuration,
rollback.

## Result
| Area | Decision |
|---|---|
| Performance | read replicas; API instances sized from p95 |
| Deployment strategy | Patient Treatment extracted (ADR 0013) |
| Communication | external broker with outbox/inbox between units; no HTTP between units |

Next review trigger: (metric and threshold).
```

When an extraction happens, also update the `deployment` block in `deployment.md` (keep one
block per repository) and add the stage record through the `evolutionary-architecture` skill.

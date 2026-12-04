# Stage detector: rubric, tie-break, proxies and the answers file

## Rubric (book signals per stage)

| Stage | Observable signals | Next actions |
|---|---|---|
| 1 Simplicity | Greenfield or MVP; unvalidated assumptions; low RPS (case ~2.5); one small team; one deployable with module folders, vertical slices and behavioral entities; one DB with a schema per module; in-process calls and an in-memory queue | Stay minimal; build for today; start the decision log; watch entities for God-class growth |
| 2 Maintainability | Team grows (case 14) → merge conflicts and all-hands package upgrades; CRUD-like and complex modules side by side but one pattern everywhere; bloated endpoints; lost events fixed by hand; one instance still enough (~15 RPS) | Several projects (worst module first); pattern per module; teams per bounded context; outbox/inbox |
| 3 Growth | Performance falling; speed complaints; infra cost high and rising (case > 15% of revenue); slow or expensive scaling; one module ~40% of traffic and changed several times a day, forcing whole-app redeploys; a second team on it | Measure the bottleneck → API sizing and async → DB ladder → cache last → P&L → extract the hot module |
| 4 Complexity | Performance and cost fine; growth slowing; new external rules land in one module; entities or scripts full of conditionals and cross-checks; several services mutate one object; changes cause regressions; team raises maintainability concerns | Design-Level Event Storming → aggregates → Domain Model; one aggregate per use case |

## Tie-break (plugin addition — label it when you use it)

1. The stage is set by the **worst driver that is trending down**.
2. Performance falling → Stage 3.
3. Maintainability falling because of **team size or code organisation** → Stage 2.
4. Maintainability falling because of **business-rule complexity in one module** → Stage 4
   for that module.
5. Different modules may be in different stages; report `per_module` and the system stage
   as the stage of the module that hurts most.
6. Signals pointing to both "too complex from the start" and an early stage mean the system
   is **over-engineered for Stage 1**, not in a later stage: recommend simplification.

## Book triggers vs repo proxies

The book's triggers are business and operations numbers. A repository only shows proxies,
so `pa stage` caps its confidence at **medium** until the user supplies answers.

| Book trigger | Repo proxy `pa` can measure | Ask the user |
|---|---|---|
| Team grew (case 14) with merge conflicts in one project | `active_authors_90d`, authors per module, single build manifest | team size now and six months ago; conflicts per week; who must agree on upgrades |
| Modules grow unevenly; a "simple" module turned complex | `module_loc`, `module_churn`, `DOM-COMPLEX-METHOD` per module | which module surprised you; which are CRUD-like |
| Lost events fixed by hand | in-memory bus without outbox/inbox tables | failures per day or per week; repair time |
| Infra cost above ~15% of revenue | none | monthly infra cost; monthly revenue; trend |
| Speed complaints; scaling slow or expensive | none (maybe replica counts in IaC) | p95/p99 per component; time to add an instance |
| One module ~40% of traffic, redeployed several times a day | `module_churn` share, `HIS-HOTSPOT`, `HIS-COCHANGE` | traffic share per module; deploys per day per module |
| Regulation bloating one module | conditionals per method, entity growth in history | which rules are coming; which module absorbs them |
| Greenfield / MVP | few commits, no tags, no production config | is it live? since when? how many users? |

When answers and proxies disagree, the answers win; write the disagreement into the record
("repo shows 22 active authors, user reports a team of 9: contractors counted").

## The answers file

Save what the user tells you as JSON (at `.pragmatic-arch/stage-answers.json` when they want
it kept, otherwise a temporary file) and run `stage --answers FILE`. Use `null` for unknowns;
never invent numbers. A key that does not apply (no revenue in a non-profit or internal
back-office, a single module) is `null` too: say "not applicable" in the record instead of
asking again. Keys the skill collects (all optional):

```json
{
  "live_in_production": true,
  "months_in_production": 14,
  "team_size": 14,
  "team_size_previous": 4,
  "merge_conflicts_per_week": 6,
  "rps_avg": 15,
  "rps_peak": 40,
  "latency_ms_p95": 50,
  "instances": 1,
  "performance_complaints": false,
  "infra_cost_monthly": 4000,
  "revenue_monthly": 90000,
  "hot_module": {"name": "patient-treatment", "traffic_share": 0.4, "deploys_per_day": 3},
  "lost_events_per_week": 10,
  "complex_modules": ["patient-treatment"],
  "crud_modules": ["reporting"],
  "regulation_module": null,
  "maintainability_concerns": ["endpoint classes too long"]
}
```

If `pa stage` reports an unknown key, drop it from the file and keep the fact in the
record's "what changed" list instead. Module complexity (`crud | complicated | complex`) can
also come from `.pragmatic-arch.json` modules or the `domain` block of the context map.

## Confidence rules (plugin defaults)

- **low**: no git history or fewer than ~20 commits, and no answers.
- **medium** (ceiling without answers): repo proxies agree with each other.
- **high**: answers cover the book triggers of the verdict stage and do not contradict
  the proxies.

Always state the confidence and what would raise it ("give me infra cost and revenue to
confirm Stage 3").

## Reading `pa stage` output

| Field | Use it for |
|---|---|
| `stage`, `label`, `confidence` | the verdict line; quote confidence verbatim |
| `signals[]` (`signal`, `value`, `points_to_stage`) | evidence bullets in the record; cite numbers |
| `over_engineering` (score, evidence) | "too complex from the start" check |
| `under_evolution` (score, evidence) | "too trivial for too long" check |
| `per_module` | module rows of the record; modules may differ |
| `next_actions` | candidate steps; keep only the smallest one as the recommendation |
| `record` | pre-filled what-changed, P/C/M, problems and decisions to refine with the user |

## Over- vs under-engineering verdict template

```
Stage: 2 Maintainability (confidence: medium — no cost or traffic-share answers yet)
Over-engineering: low — 1 deployable, no cache or broker (deployment analyzer)
Under-evolution: rising — 14 active authors on one project, top module 3× median churn
Focus driver: Maintainability (team and code organisation) → tie-break rule 3 (plugin default)
Smallest next step: extract the most conflicted module into its own project (2 people, days)
Revisit when: infra cost or speed complaints appear; one module dominates traffic
```

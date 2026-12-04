---
name: evolutionary-architecture
description: "Use when asking if the current system is over- or under-engineered ('overkill', 'too complex', premature), which evolution stage it is in, whether Kubernetes, CQRS, event sourcing or layers belong now or later, or 'our monolith is getting messy'."
user-invocable: false
---

# Evolutionary architecture (book Step 7)

Goal: keep the architecture matched to today's measured needs, change it in small steps when
real signals appear, and leave a stage record plus ADRs behind every change.

## Hard rules

1. **Business and ops numbers decide the stage first**: team size and merge pain, infra cost
   as a share of revenue, one module's share of traffic and its redeploy rate, regulation
   landing in one module. Repo metrics from `pa stage` are proxies. Without the user's
   answers, say the confidence is at most **medium**.
2. **Build for the coming hours and days, not for imagined scale.** Any new component
   (cache, broker, orchestrator such as Kubernetes, extra service or database, a CQRS read
   store, event sourcing) needs a present, evidenced problem, its cost as a share of the
   running cost, and an ADR. Cache comes last.
3. **Smallest next step.** One module at a time; never a big-bang rewrite or restructure.
4. **The four stages are a map, not a ladder.** Modules may sit in different stages; a module
   is not moved forward because another one was.
5. **Every stage re-plots Performance, Complexity and Maintainability** (P/C/M) against the
   previous snapshot, picks ONE focus driver, and names the damage accepted on the others.
6. **React at the first rise of problems**, not at the spike: the cheap moment comes early.
7. **Label plugin additions.** The stage tie-break and every threshold that is not the
   book's are plugin defaults: say "(plugin default)" when you cite them.
8. **Every decision becomes an immutable ADR** committed with its change (apply the
   `architecture-decision-log` skill). Growth work follows `scaling-ladder`; Stage 4 design
   work follows `domain-model-design`.

## The map

| Stage | Focus | Book triggers (case numbers) | Default moves |
|---|---|---|---|
| 1 Simplicity | ship fast, plain code | greenfield or MVP, unvalidated assumptions, ~2.5 RPS, one small team | one deployable; module folders with process slices; BuildingBlocks folder; one DB, schema and connection string per module; in-process calls plus in-memory queue; ADL from day one |
| 2 Maintainability | keep shipping | team ~14 with merge conflicts; uneven module growth; one pattern everywhere; fat endpoints; lost events fixed by hand; one instance still enough (~15 RPS) | worst module into its own project; BuildingBlocks project; pattern per module; teams per bounded context; outbox/inbox |
| 3 Growth | scale selectively | speed complaints; infra > 15% of revenue; one module ~40% of traffic, redeployed several times a day | measure the bottleneck → size API, async I/O → DB ladder → cache last → P&L → extract the hot module |
| 4 Complexity | fit the domain | new rules pile into one module; entities or scripts full of conditionals; several services mutate one object; the team voices worries | Design-Level Event Storming → aggregates → Domain Model; one aggregate per use case |

Two pitfalls frame every verdict: **too complex from the start** (about 50% of the cases the
author met) and **too trivial for too long** (about 30%). Check both directions every time.

## When new machinery is requested without a measured problem

"Move us to Kubernetes", "add CQRS / event sourcing / a cache now", "split it up": do not
start, and do not dismiss it. Ask which problem it should solve, then compute: `pa stage`
(stage, over-engineering and under-evolution evidence), the load with `pa capacity rps` and
`pa capacity instances`, and the cost share with `pa economics component-share`. Explain with
those figures, respectfully, why it does not pay off at this stage (or that it does), offer the
smallest step that serves the goal (measure the bottleneck, fix one module, a load test), and
give revisit triggers as metric + threshold. Ask before writing `evolution.md`, an ADR or any
code; if the user still wants the change, record their decision with its risks once they
approve the wording. A split is a Step 4 question: use the `deployment-strategy` skill's
pushback steps.

## Procedure

1. **Load context.** Read `docs/architecture/evolution.md` (previous `stage` block),
   `environment.md` (`environment` block: team size, RPS, SLA, budget) and `drivers.md`.
   List the decision log with `adr list`.
2. **Measure the repo.** Run `stage` (fast). Run `review` instead when a full brownfield
   picture is also wanted; it attaches the same stage verdict.
3. **Ask what changed**, only for facts you lack (question list and answers file in
   [references/stage-detector.md](references/stage-detector.md)). Save the answers (to
   `.pragmatic-arch/stage-answers.json` if the user wants them kept, otherwise a temporary
   file) and re-run `stage --answers`.
4. **Recompute the numbers**: RPS average and peak, instances; for Stage 3 also payback
   and component share. Use the calculators, never mental arithmetic.
5. **Re-plot P/C/M** with arrows against the previous record; choose the focus driver.
6. **Fill the problems table**: each problem tagged Performance, Deployment strategy, Code
   structure, Team structure, Communication or Functional requirements.
7. **Decide per area** from the stage defaults
   ([references/stages.md](references/stages.md),
   [references/module-patterns.md](references/module-patterns.md)); test every proposal
   against [references/pitfalls.md](references/pitfalls.md) in both directions.
8. **Write the record, once the user agrees**, to `docs/architecture/evolution.md` from
   [references/evolution-template.md](references/evolution-template.md), including the
   `stage` block, and draft one ADR per decision with `adr new` (via the
   `architecture-decision-log` skill).
9. **Close with** the smallest next step, its measurable benefit, and the revisit triggers
   (the numbers that would move the system, or one module, to another stage).

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" stage --path .
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" stage --path . --answers .pragmatic-arch/stage-answers.json --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" review --path . --out docs/architecture/review
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 500 --requests-per-user 1000 --per day --active-days 20 --active-hours 12
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 400 --running-monthly 5000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr list
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Extract patient treatment into its own project"
```

Reading `stage` output: `stage`/`label`/`confidence`, `signals` (each with the stage it
points to), `over_engineering` and `under_evolution` scores with evidence, `per_module`
stages, `next_actions` and the `record` draft. Quote evidence (file:line or number) for
every claim; when the user's numbers contradict a repo proxy, the user's numbers win and
the record says so.

## Artifact: `docs/architecture/evolution.md`

One record per stage, newest first, plus exactly one machine-readable block describing the
current stage (full template in [references/evolution-template.md](references/evolution-template.md)):

```pragmatic-arch stage
{"stage": 2, "label": "maintainability", "date": "2026-03-02", "confidence": "high",
 "what_changed": [{"area": "team", "previous": "4", "current": "14"}],
 "numbers": {"rps_avg": 15, "rps_peak": null, "instances": 1, "infra_cost_share": null},
 "drivers": {"performance": {"level": "medium", "trend": "down"},
             "complexity": {"level": "medium", "trend": "up"},
             "maintainability": {"level": "low", "trend": "down"}},
 "focus_driver": "maintainability",
 "problems": [{"problem": "All teams commit to one project", "category": "code-structure"}],
 "decisions": [{"area": "Production code projects", "decision": "5", "adr": "0006"}],
 "per_module": {"patient-treatment": 2}, "revisit_triggers": ["infra cost > 15% of revenue"]}
```

## Read when…

- `${CLAUDE_PLUGIN_ROOT}/skills/architecture-journey/references/principles.md`: before
  recommending any new component or restructuring, or when a proposal needs a pragmatism
  challenge.
- [references/stages.md](references/stages.md): entering or leaving a stage; per-stage
  defaults and the Area → Decision tables.
- [references/pitfalls.md](references/pitfalls.md): the project paradox, too complex from
  the start, too trivial for too long, and their detectable signals.
- [references/stage-detector.md](references/stage-detector.md): the rubric, the tie-break
  (plugin addition), repo proxies vs book triggers, the answers file, confidence rules.
- [references/module-patterns.md](references/module-patterns.md): code layout, project
  extraction, Transaction Script vs CQRS vs Domain Model, API versioning, team split
  maths, outbox/inbox and broker thresholds.
- [references/evolution-template.md](references/evolution-template.md): the stage record
  and `stage` block fields.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

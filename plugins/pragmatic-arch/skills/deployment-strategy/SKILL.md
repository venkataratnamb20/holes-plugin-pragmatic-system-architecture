---
name: deployment-strategy
description: "Use when deciding how many deployable units a new or restructured system needs: monolith, modular monolith or microservices, a distributed monolith, or a request to split into services. For a running system under load use scaling-ladder; for 'is our setup overkill' evolutionary-architecture."
user-invocable: false
---

# Deployment strategy (book Step 4)

Goal: decide whether the system ships as ONE deployment unit or SEVERAL, justify it with this
project's drivers and numbers, and leave an ADR plus revisit triggers behind.

## Hard rules

1. **Start with one deployment unit** (a modular monolith). Distribution is earned by this
   project's numbers, never by fashion, a conference talk or another company's choice.
2. **The book's rule:** when **at least two** of the six factors below are present, moving
   parts out often pays off. Fewer than two → one unit, and every factor becomes a revisit
   trigger with a metric and a threshold.
3. **Extract part by part.** Even when the rule fires, move one module at a time (the hot or
   fast-changing one). Never a big-bang split, never microservices "to be ready".
4. **Decide with numbers and P&L:** users, RPS (average and peak), teams, data volume,
   whole-app scaling cost vs one-time extraction cost. If extraction costs more than about a
   year of whole-app scaling, it rarely makes sense. Compute with `pa`, never in your head.
5. **Always print the counter-forces and the heavy-operation exception** next to the verdict,
   even when they do not change it.
6. **Label provenance.** The six factors, the counter-forces and "at least two" are the
   book's. The 0/1/2 scores, readiness percentages, MM/RG thresholds and the four verdict
   names are plugin defaults: write "(plugin default)" whenever you quote them.
7. Modules in one process never call each other over HTTP; one service never reads another
   service's tables. No broker, gateway or orchestrator without a present problem and an ADR.

## The six factors (book) and what pushes back

| ID | Factor | Evidence to look for |
|---|---|---|
| MS1 | Known numbers (e.g. replacing a legacy app with ~1M heavy users) | measured or legacy load |
| MS2 | Going off the scale: scaling the whole unit stops paying | cost trend vs extraction cost |
| MS3 | Change frequency: a few modules change far more, yet every release ships all | git churn per module |
| MS4 | High usage of one module (a single hotspot) | per-route or per-module traffic share |
| MS5 | Different security requirements for one area | data classification, compliance scope |
| MS6 | Number of teams (one team of about 5 copes with one codebase) | org chart, CODEOWNERS |

**Counter-forces toward one unit** (book heuristics, MM1–MM5 and MM7): many unknowns or
volatile requirements; average numbers (several thousand to a dozen thousand users, short
operations); a single team; no distributed-systems experience; full ownership of (or no)
infrastructure; a capped budget. The plugin adds a short deadline (MM6, plugin default).

**Heavy-operation exception** (book): few users but long, heavy operations (about 1,000
devices each syncing 5–50 GB for up to 15 minutes) may not fit one unit even though the user
count looks average.

**Readiness gates** (book prerequisites for distribution): observability; retry, timeout and
partition plan for sync calls; broker on 3 instances; outbox, inbox and DLQ; gateway with more
than one instance; database replica; team skills; infrastructure ownership.

## When a split or a broker is requested without evidence

"Add Kafka and split it into microservices": do not start the work, and do not refuse flatly.
1. **Ask what problem drives it** (load, a second team, release pace, a security boundary).
2. **Compute**: load with `pa capacity rps` (missing facts become labelled assumptions; a
   pessimistic bound is fine), then `pa decide deployment`; check for an existing ADR.
3. **Explain respectfully, with figures, why it does not pay off now**: "N of 6 factors
   present (book rule: at least 2)", the counter-forces that hold, missing readiness gates,
   the cost (`pa economics payback`, `pa sla composite` for a sync chain).
4. **Offer the smallest useful step** toward the goal behind the request (enforce module
   boundaries, an in-process event, an outbox table, a load test), not the migration.
5. **Give revisit triggers** in this project's numbers (10× today's peak RPS, a second team).
6. **Ask before writing** an answers file, ADR, `deployment.md` or code. If the user still
   chooses the split, record *their* decision with its risks in an ADR they approve
   (superseding any existing deployment ADR), then extract one module at a time.

## Procedure

1. **Load earlier steps.** Read the `drivers`, `domain` and `environment` blocks under
   `docs/architecture/` (and `context-map.json`). Ask only for missing facts: contexts, users,
   RPS average and peak, SLA, team size, skill matrix, infra team, budget, deadline, regulation.
   If the user wants an answer now, state each missing fact as an explicit assumption and
   proceed; the verdict is then provisional and says so.
2. **Team skill matrix**: topics (modular monolith, microservices, brokers, REST, ...) ×
   people, each cell Expert / OK / No idea, Total = OK or better. A low total on distribution
   topics is a technical constraint.
3. **Classify the key facts** as FR, QA, TC or BC and pick the key drivers (often Simplicity,
   Performance, Cost-efficiency, Availability), one justification each.
4. **First pass from the docs**: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --from-docs`.
   It pre-fills counter-forces and gates from the blocks; read which items it left unknown.
5. **Brownfield evidence**: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan deployment database messaging --format json`
   (deployables, shared tables and connections, sync chains, lock-step CI, broker/outbox state)
   and `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history` (module churn for MS3).
6. **Score the matrices with evidence** into an answers file
   ([references/answers-schema.md](references/answers-schema.md); kept in `docs/architecture/`
   only if the user wants the evidence kept, otherwise a temporary file), then run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --answers docs/architecture/deployment-answers.json`.
7. **When MS2 or MS4 is in play, put money on it**:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 10000 --new-monthly 1000 --migration-cost 10000 --extra-monthly 500`
   (whole-app scaling cost now vs after extracting the hot module; replace the figures).
8. **State the verdict in plain words**: "N of 6 factors present (book rule: at least 2)",
   then counter-forces, heavy-operation check, readiness, extraction candidates. All answers
   unknown → the verdict is provisional. Turn the generic revisit triggers into this
   project's numbers (e.g. 10× today's peak RPS, a second team).
9. **Communication**: list every interaction, classify it command / query / event, and choose
   sync or async with the two questions in the `messaging-reliability` skill.
10. **Record, once the user agrees** with the verdict and with writing it down: hand off to the
    `architecture-decision-log` skill (`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Deploy as a single unit (modular monolith)"`,
    filled from [references/adr-template.md](references/adr-template.md); supersede an
    existing deployment ADR rather than duplicating it), plus `docs/architecture/deployment.md`
    with the block below. Every absent factor becomes a revisit trigger (metric + threshold).

Verdicts (plugin defaults encoding the book's default and rule): `single-unit`,
`monolith-prepare-to-extract`, `extract-triggering-modules`, `microservices`. Logic and the
extraction-candidate ranking: [references/scoring-matrices.md](references/scoring-matrices.md).

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --help
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --answers docs/architecture/deployment-answers.json --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla composite --expr "serial(99.5, 99.5, 99.5)"
```
The procedure's calls above (`--from-docs`, scans, payback, `adr new`) complete the set.

`--help` prints the answers schema the installed version accepts; if it differs from the
reference file, `--help` wins. `sla composite` puts a number on a synchronous chain: three
services at 99.5% each give roughly 98.5% together.

## Artifact: `docs/architecture/deployment.md`

Human sections (decision, drivers, scorecard, module map, communication matrix, revisit
triggers) plus exactly one block, read by `journey`, `decide release` and `stage`:

```pragmatic-arch deployment
{"verdict": "single-unit", "instances": 1, "revisit_triggers": ["a second team joins (MS6)"],
 "communication": [{"from": "patient-treatment", "to": "invoicing", "style": "event", "sync": false}]}
```

## Read when…

- `${CLAUDE_PLUGIN_ROOT}/skills/architecture-journey/references/principles.md`: the 12
  guardrails, before recommending a split, a broker or any new component.
- [references/scoring-matrices.md](references/scoring-matrices.md): scoring Matrices A/B/C,
  explaining a verdict, ranking extraction candidates, the book's worked case.
- [references/answers-schema.md](references/answers-schema.md): writing the answers JSON or
  checking what `--from-docs` derives from each block.
- [references/adr-template.md](references/adr-template.md): drafting the ADR and
  `deployment.md`.
- [references/microservices.md](references/microservices.md): a distributed verdict or existing
  services: boundaries, database per service, gateway, smells, extraction procedure.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

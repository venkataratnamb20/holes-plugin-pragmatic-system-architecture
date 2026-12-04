# Answers JSON for `decide deployment`

The calculator scores Matrices A, B and C from one JSON file. The schema is closed (unknown
keys are rejected with their JSON path, exit code 2). The installed version prints it with:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --help
```

If `--help` and this page disagree, follow `--help`.

## File: `docs/architecture/deployment-answers.json`

Keep it in the repo next to the ADR: it is the evidence behind the verdict. Example: the
book's clinic case at the start of the project.

```json
{
  "notes": "Clinic SaaS, Step 4, before the MVP",
  "factors": {
    "MS1": {"score": 0, "evidence": "forecast only: 1,000-1,500 patients, no legacy load"},
    "MS2": {"score": 0, "evidence": "one instance is enough at ~2.5 RPS"},
    "MS3": {"score": 0, "evidence": "greenfield, no change history yet"},
    "MS4": {"score": 0, "evidence": "no traffic data; no known hotspot"},
    "MS5": {"score": 0, "evidence": "all modules share the same health-data tier"},
    "MS6": {"score": 0, "evidence": "one team of 5"}
  },
  "counter_forces": {
    "MM1": {"score": 2, "evidence": "MVP, assumptions unvalidated"},
    "MM2": {"score": 2, "evidence": "~1,600 users, short operations"},
    "MM3": {"score": 2, "evidence": "single team of 5"},
    "MM4": {"score": 2, "evidence": "microservices 2/5, brokers 2/5 in the skill matrix"},
    "MM5": {"score": 2, "evidence": "no infrastructure, no infra team"},
    "MM6": {"score": 2, "evidence": "2-month deadline"},
    "MM7": {"score": 2, "evidence": "budget capped at $500k"}
  },
  "heavy_operations": false,
  "readiness": {
    "RG1": {"pass": false, "evidence": "no tracing or central logs yet"},
    "RG2": false, "RG3": false, "RG4": false,
    "RG5": false, "RG6": false, "RG7": false, "RG8": false
  },
  "modules": [
    {"name": "patient-treatment", "factors": {"MS3": 0, "MS4": 0}, "chatty_with": ["drug-prescription"]},
    {"name": "drug-prescription", "factors": {}, "chatty_with": ["patient-treatment"]},
    {"name": "invoicing", "factors": {}, "chatty_with": []}
  ]
}
```

### Field rules

| Field | Type | Meaning |
|---|---|---|
| `factors.MS1`..`MS6` | 0, 1, 2 or `{"score": 0..2, "evidence": "..."}` | Matrix A; a score of 1 or more counts as "present" for the book rule |
| `counter_forces.MM1`..`MM7` | same as factors | Matrix B |
| `heavy_operations` | boolean | the book's heavy-operation exception (few users, long heavy operations) |
| `readiness.RG1`..`RG8` | boolean or `{"pass": bool, "evidence": "..."}` | Matrix C pass/fail |
| `modules[].name` | non-empty string | module or bounded context |
| `modules[].factors` | `MS2`..`MS5` → score | module-scope factors for the extraction ranking |
| `modules[].chatty_with` | list of module names | pairs that talk on most business operations; every name must also appear as a `modules[].name` |
| `notes` | string | free text, echoed in the report |

Always give evidence (a number, file:line, document or person) for any score of 1 or more:
the object form carries it into the report. Omitted entries score 0 or fail and are listed as
unanswered, so the verdict never looks more certain than the inputs.

## `--from-docs`

`decide deployment --from-docs` reads the `pragmatic-arch` blocks under the docs directory
(`docs/architecture/` by default) and pre-fills what they can support; the output lists every
item it left unanswered. Use it as a first pass, then write the answers file for the real
decision. The blocks that inform each item, whether filled automatically or by you:

| Block key | Informs |
|---|---|
| `environment.team_size` | MS6 (several teams?), MM3 (single team of about 5) |
| `environment.competency` (rows whose name contains microservice, broker, kafka, rabbit, messag, event or distributed) | MM4 and RG7 (majority rule from Step 3) |
| `environment.infra_team` (`none` / `limited` / `deep`) | MM5 and RG8 |
| `environment.rps_avg`, `rps_peak` | MM2 (average numbers), MS1 when measured |
| `environment.deadline_weeks` | MM6 |
| `environment.budget_monthly` | MM7 (a cap is present) |
| `environment.regulation` | MS5 candidate (one area in a stricter tier) |
| `domain.contexts[]` | the module list for the ranking |
| `domain.relations[]` | chattiness hints (pairs with many relations) |
| `drivers.drivers[]` with `key: true` | the key drivers quoted in the ADR |

MS2, MS3 and MS4 need cost, git or traffic evidence that the blocks do not hold: score them
from `scan history`, APM data and the P&L.

## Reading the output (`--format json` → `result`)

- `verdict` and `label`: `single-unit`, `monolith-prepare-to-extract`,
  `extract-triggering-modules` or `microservices` (names and logic: plugin default).
- `book_rule`: the book's rule, always printed.
- `factors`, `factors_present`: Matrix A with effective scores and the count against "at
  least 2".
- `counter_forces`, `strong_counter_forces`: Matrix B (always listed).
- `readiness`, `readiness_pct`: Matrix C.
- `heavy_operation`: the exception, always stated.
- `reasons`, `thresholds`: each tagged `book` or `plugin-default` — copy the tags into the ADR.
- `revisit_triggers`: when to run the decision again.
- `extraction_candidates`: ranked modules.
- `warnings`, `unanswered`: what to double-check or still ask.

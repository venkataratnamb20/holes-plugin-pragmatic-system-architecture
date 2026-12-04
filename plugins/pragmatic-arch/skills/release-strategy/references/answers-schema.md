# Answers JSON for `decide release`

The schema is closed (unknown keys are rejected with their JSON path, exit code 2). The
installed version prints it with:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --help
```

If `--help` and this page disagree, follow `--help`.

## File: `docs/architecture/release-answers.json`

Example: the book's clinic case (modular monolith, one instance, 99.5% SLA, ~1,600 users in
European business hours, team of 5, no infrastructure).

```json
{
  "notes": "Clinic SaaS, Step 5, before the MVP",
  "instances": 1,
  "sla": 99.5,
  "users": 1600,
  "time_zones": 1,
  "off_hours_window": true,
  "existing_infra": false,
  "team_size": 5,
  "skills": {
    "basic": 5,
    "blue-green": 4,
    "continuous-delivery": 3,
    "canary": 2,
    "continuous-deployment": 1
  },
  "compliance": false,
  "risk_averse": true,
  "db_changes": true,
  "canary_business_gain": false,
  "observability": false,
  "deploys_per_month": 20,
  "downtime_per_deploy_min": 5,
  "platform": "paas-single",
  "operating_window": {"hours_per_day": 12, "days_per_week": 5},
  "deploy_outside_window": true
}
```

### Field rules

| Field | Type | Used by |
|---|---|---|
| `instances` | integer ≥ 1 | production instances of the unit; `1` rules out rolling (book) |
| `sla` | number, percent (e.g. 99.5) | downtime budget; 99.9 or more rules out basic (plugin rule) |
| `users` | integer | context for basic ("up to a few thousand users") |
| `time_zones` | integer ≥ 1 | 3 or more rule out basic (plugin rule) |
| `off_hours_window` | boolean | `false` rules out basic (plugin rule) |
| `existing_infra` | boolean | `false` rules out canary and continuous deployment (book) |
| `team_size` | integer ≥ 1 | required when `skills` is given |
| `skills.<row>` | integer: people rated OK or Expert | rows `basic`, `blue-green`, `rolling`, `canary`, `continuous-delivery`, `continuous-deployment`; fewer than a majority of the team rules out canary / continuous deployment (book, Step 3 majority rule) |
| `compliance` | boolean | per-version manual checks or audits keep continuous delivery (plugin rule) |
| `risk_averse` | boolean | a business preferring scheduled go-lives keeps continuous delivery (plugin rule) |
| `db_changes` | boolean | frequent schema changes: blue-green rollback is smooth mainly without them; demands a parallel-change policy |
| `canary_business_gain` | boolean | canary is allowed only when gradual exposure clearly pays (plugin rule from the book's recommendation) |
| `observability` | boolean | canary needs versions compared on errors, latency, usage and feedback (plugin rule) |
| `deploys_per_month`, `downtime_per_deploy_min` | numbers | expected basic-deploy downtime vs the yearly budget; over budget rules out basic (plugin rule) |
| `platform` | `kubernetes`, `ecs`, `app-service`, `vm`, `paas-single` or `unknown` | where production runs. Kubernetes, ECS and App Service roll instances natively: with 2+ instances and `db_changes: false`, rolling ranks before blue-green, which there needs a second environment (plugin default) |
| `operating_window` | object `{hours_per_day, days_per_week}` (0 < h ≤ 24, 0 < d ≤ 7; defaults 24 and 7) | the hours a business-hours SLA covers; the downtime budget counts only downtime inside them (plugin addition) |
| `deploy_outside_window` | boolean | basic deploys run outside the operating window: only an overrun past the nightly gap counts against the budget, and the strict-SLA rule no longer rules out basic (book Step 5: an off-hours window makes basic acceptable). Needs an `operating_window` that leaves time outside it; contradicts `off_hours_window: false`; implies `true` |
| `notes` | string | free text |

Omitted keys are unanswered: their rules do not fire and the output lists them, so ask for
them rather than guessing.

## Pre-filling from earlier steps

| Field | Source |
|---|---|
| `instances` | `deployment` block `instances` |
| `sla`, `time_zones`, `team_size` | `environment` block |
| `existing_infra` | `environment.infra_team` plus what already runs (ask) |
| `compliance` | `environment.regulation` non-empty and requiring per-version checks (ask) |
| `skills` | the Step 5 skill matrix (ask; Step 3 competency rarely covers strategies) |
| `users` | `environment` / `drivers` blocks |
| `platform` | `environment` infrastructure section or the deployment manifests (ask when unclear) |
| `operating_window`, `deploy_outside_window` | the SLA's scope in `drivers.md` or the contract (ask: "does the SLA cover only business hours?") |

## Reading the output (`--format json` → `result`)

- `recommended`, `recommended_automation`: the simplest allowed strategy and automation level.
- `strategies`, `automation`: every option with `allowed`, `rank`, `fits`, `cautions` and,
  when ruled out, `eliminated_by` (rule id, project-specific reason, `source` `book` or
  `plugin-default`).
- `downtime_budget`: allowed downtime per year and month, planned deploy downtime, share used,
  whether it fits, and the year convention used.
- `evolution_path`: the next strategy and automation step with their triggers.
- `practices`, `rules`, `warnings`, `unanswered`.

The book's case yields basic first (blue-green next, the evolution path after the MVP) and
continuous delivery; canary and continuous deployment are ruled out by skills and the missing
infrastructure, rolling by the single instance.

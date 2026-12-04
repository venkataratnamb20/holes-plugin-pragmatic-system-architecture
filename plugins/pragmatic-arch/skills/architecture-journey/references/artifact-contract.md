# Artifact contract: the `pragmatic-arch` blocks

Each step's artifact is Markdown for people plus exactly ONE fenced JSON block for tools. The
block lets the next step pre-fill its questions (for example `decide deployment --from-docs`
reads the `drivers`, `domain` and `environment` blocks) and lets `journey` and `stage` judge
progress without guessing from prose.

## Parser rules (what the tools accept)

- Opening fence: three backticks, then `pragmatic-arch`, a space, and the kind, alone on the
  line (up to three leading spaces). Closing fence: three backticks alone on the line.
- Body: one JSON **object**. No comments, no trailing commas, double-quoted keys.
- Required keys (below) must be present; extra keys are allowed and ignored by tools that do
  not know them. Lists may be empty while a step is in progress; use `null` for unknown
  scalars rather than inventing values.
- One block per artifact. If a file holds two blocks of the same kind, the first valid one
  wins; do not rely on that, keep one.
- `context-map.json` is a whole-file JSON document with the `domain` shape; it needs no fence.
- Blocks are found in Markdown files under `docs/architecture/` (`docs_dir`).
- Units: availability in percent (`99.5`), RPS as requests per second, money as a plain number
  in the project's currency (state the currency in the prose), durations in the unit the
  key name says.

## Overview

| Kind | File (under `docs/architecture/`) | Written in | Required keys | Read by |
|---|---|---|---|---|
| `drivers` | `drivers.md` | Step 1 | `drivers` | ADRs, `decide`, testing, journey |
| `domain` | `domain/context-map.json` | Step 2 | `processes`, `subdomains`, `contexts`, `relations` | modules config, `decide`, testing, stage |
| `environment` | `environment.md` | Step 3 | `team_size`, `competency`, `infra_team`, `sla`, `rps_avg`, `rps_peak`, `budget_monthly`, `deadline_weeks`, `time_zones`, `regulation` | `decide deployment`, `decide release`, testing, stage |
| `deployment` | `deployment.md` | Step 4 | `verdict`, `instances`, `communication`, `revisit_triggers` | `decide release`, testing, stage |
| `release` | `release.md` | Step 5 | `strategy`, `automation`, `cadence`, `db_compat_policy` | testing, migration checks, stage |
| `testing` | `testing.md` | Step 6 | `critical_processes`, `target_shape`, `deferred_tests`, `pentest_cadence_months` | tech-debt register, security, journey |
| `stage` | `evolution.md` | Step 7 | `stage` | journey, next stage record |

The running example below is an original scenario: **GymSlot**, a booking and membership
SaaS for independent climbing gyms in one EU country; six developers, no ops team, a
ten-week deadline.

## `drivers` (Step 1)

| Key | Type | Meaning |
|---|---|---|
| `drivers[].id` | string | `FR-n`, `BC-n`, `TC-n` or `QA-n`; stable, never reused |
| `drivers[].type` | `FR` \| `BC` \| `TC` \| `QA` | functional requirement, business constraint, technical constraint, quality attribute |
| `drivers[].subtype` | string | BC: time, resource, budget, regulation, market, org-rule. TC: platform, language, infra, compatibility, standard. QA: availability, performance, scalability, maintainability, complexity, security, reliability, flexibility, portability, usability (theme drivers such as simplicity or cost-efficiency are allowed). FR: the process or capability it serves |
| `drivers[].statement` | string | FR as *what*, never *how* |
| `drivers[].measure` | string or null | number + unit + condition for QAs (`"p95 <= 800 ms at 20 RPS"`) |
| `drivers[].key` | boolean | one of the few drivers that steer Steps 4-5 |

Optional keys the skills add: `source`, `priority`, `couples_with` (list of ids), `status`.

```pragmatic-arch drivers
{"drivers": [
  {"id": "FR-1", "type": "FR", "subtype": "booking", "statement": "A member books a climbing slot at a gym and receives a confirmation.", "measure": null, "key": false},
  {"id": "BC-1", "type": "BC", "subtype": "time", "statement": "The first paying gyms go live before the spring season.", "measure": "live within 10 weeks", "key": false},
  {"id": "BC-2", "type": "BC", "subtype": "regulation", "statement": "Member data follows GDPR: consent, access and erasure.", "measure": null, "key": false},
  {"id": "TC-1", "type": "TC", "subtype": "language", "statement": "Backend in Python, the stack most of the team rates OK or expert.", "measure": null, "key": false},
  {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Booking stays available during opening hours.", "measure": ">= 99.5% per year", "key": true},
  {"id": "QA-2", "type": "QA", "subtype": "performance", "statement": "Slot search is fast at the evening peak.", "measure": "p95 <= 800 ms at 20 RPS", "key": true},
  {"id": "QA-3", "type": "QA", "subtype": "simplicity", "statement": "Six developers, no ops team, ten weeks: fewest moving parts.", "measure": "one deployment unit on managed services", "key": true}
]}
```

## `domain` (Step 2; usually `domain/context-map.json`)

| Key | Type | Meaning |
|---|---|---|
| `processes[]` | `{name, criticality}` | criticality `critical` \| `normal`; critical ones become the E2E smoke scope |
| `subdomains[]` | `{name, classification, decision}` | `core` \| `supporting` \| `generic`; `build` \| `buy` \| `outsource` |
| `contexts[]` | `{name, subdomain, complexity}` | complexity `crud` \| `complicated` \| `complex` |
| `relations[]` | `{upstream, downstream, pattern}` | pattern: `ohs`, `published-language`, `conformist`, `acl`, `customer-supplier`, `partnership`, `shared-kernel`, `separate-ways` (skill `bounded-contexts`) |

```json
{
  "processes": [
    {"name": "Book a slot", "criticality": "critical"},
    {"name": "Sell a membership", "criticality": "critical"},
    {"name": "Check in at the desk", "criticality": "normal"}
  ],
  "subdomains": [
    {"name": "Slot scheduling", "classification": "core", "decision": "build"},
    {"name": "Memberships", "classification": "supporting", "decision": "build"},
    {"name": "Payments", "classification": "generic", "decision": "buy"}
  ],
  "contexts": [
    {"name": "Scheduling", "subdomain": "Slot scheduling", "complexity": "complicated"},
    {"name": "Memberships", "subdomain": "Memberships", "complexity": "crud"}
  ],
  "relations": [
    {"upstream": "Memberships", "downstream": "Scheduling", "pattern": "conformist"},
    {"upstream": "Payment provider", "downstream": "Memberships", "pattern": "acl"}
  ]
}
```

In a Markdown file the same object goes inside a `pragmatic-arch domain` fence.

## `environment` (Step 3)

| Key | Type | Meaning |
|---|---|---|
| `team_size` | integer | developers on the product |
| `competency` | object | technology → `{expert, ok, no_idea}` head counts from the whole-team matrix |
| `infra_team` | `deep` \| `limited` \| `none` | infra team with deep expertise, with limited expertise, or no infra team |
| `sla` | number | target availability in percent |
| `rps_avg`, `rps_peak` | number | from `capacity rps` (peak = busiest window, not the 3x check) |
| `budget_monthly` | number or null | monthly running-cost ceiling |
| `deadline_weeks` | number or null | weeks to the first release |
| `time_zones` | integer | time zones with active users (off-hours window for Step 5) |
| `regulation` | list of strings | e.g. `"GDPR"`, sector rules, data residency |

A technology is viable when `expert + ok` is more than half of `team_size` (book majority rule).

```pragmatic-arch environment
{"team_size": 6,
 "competency": {"python": {"expert": 2, "ok": 3, "no_idea": 1},
                "postgresql": {"expert": 1, "ok": 4, "no_idea": 1},
                "kubernetes": {"expert": 0, "ok": 1, "no_idea": 5}},
 "infra_team": "none", "sla": 99.5, "rps_avg": 4.8, "rps_peak": 20,
 "budget_monthly": 3000, "deadline_weeks": 10, "time_zones": 1, "regulation": ["GDPR"]}
```

## `deployment` (Step 4)

| Key | Type | Meaning |
|---|---|---|
| `verdict` | string | `single-unit`, `monolith-prepare-to-extract`, `extract-triggering-modules` or `microservices` (names are plugin defaults; skill `deployment-strategy`) |
| `instances` | integer | production instances of the main unit (1 rules out rolling releases) |
| `communication[]` | `{from, to, style, sync}` | style `command` \| `query` \| `event`; `sync` boolean |
| `revisit_triggers` | list of strings | measurable conditions that reopen the decision |

```pragmatic-arch deployment
{"verdict": "single-unit", "instances": 1,
 "communication": [{"from": "scheduling", "to": "memberships", "style": "query", "sync": true},
                   {"from": "memberships", "to": "scheduling", "style": "event", "sync": false}],
 "revisit_triggers": ["peak above 150 RPS for a week", "a second team forms",
                      "scheduling redeploys more than 3 times a day"]}
```

## `release` (Step 5)

| Key | Type | Meaning |
|---|---|---|
| `strategy` | `basic` \| `blue-green` \| `canary` \| `rolling` | current strategy (simplest sufficient first) |
| `automation` | `continuous-deployment` \| `continuous-delivery` \| `manual` | who presses the production button |
| `cadence` | string | how often production can and does change |
| `db_compat_policy` | string | how schema changes stay backward compatible (expand/contract) |

```pragmatic-arch release
{"strategy": "basic", "automation": "continuous-delivery",
 "cadence": "always deployable; default one production deploy per day outside opening hours",
 "db_compat_policy": "expand/contract: each schema change stays compatible with the previous release, so blue-green after the MVP needs no rework"}
```

## `testing` (Step 6)

| Key | Type | Meaning |
|---|---|---|
| `critical_processes` | list of strings | agreed with the business; the only E2E/smoke scope |
| `target_shape` | string | `pyramid`, `diamond` or another shape name used by skill `testing-strategy` |
| `deferred_tests` | list of strings | accepted gaps; each goes to the tech-debt register |
| `pentest_cadence_months` | integer | months between penetration tests |

```pragmatic-arch testing
{"critical_processes": ["Book a slot", "Sell a membership"], "target_shape": "diamond",
 "deferred_tests": ["load test before the first gym chain with more than 10 sites signs"],
 "pentest_cadence_months": 12}
```

## `stage` (Step 7; `evolution.md`)

Only `stage` (1-4) is required by the parser. The stage record written by skill
`evolutionary-architecture` adds: `label`, `date`, `confidence`, `what_changed`, `numbers`,
`drivers` (performance / complexity / maintainability with level and trend), `focus_driver`,
`problems`, `decisions` (Area to Decision rows with ADR numbers), `per_module`,
`revisit_triggers`. Keep one block per file describing the current stage.

`journey` derives its Step-7 loops from the latest record (highest `date`). Every problem
`category` loops: `Functional requirements` to Step 2, `Performance` or `Team structure` to
Step 3, `Deployment strategy` or `Communication` to Step 4. A decision `area` loops only when
the decision changes an earlier step's outcome (a deployment-strategy decision that extracts,
splits, decouples, merges or folds back units — a decision that says keep/stay/remain does not
loop — or any decision in a record past Stage 1). A `what_changed` entry
other than a `baseline:` line loops to Step 3. Area names may use the book's words
(Performance, Deployment strategy, Code structure, Team structure, Communication, Functional
requirements) or kebab-case (`code-structure`); both are normalised. A first Stage 1 record
that restates the initial design, like the one above, triggers no loop.

```pragmatic-arch stage
{"stage": 1, "label": "simplicity", "date": "2026-05-04", "confidence": "medium",
 "what_changed": [],
 "numbers": {"rps_avg": 4.8, "rps_peak": 20, "instances": 1, "infra_cost_share": null},
 "drivers": {"performance": {"level": "high", "trend": "flat"},
             "complexity": {"level": "low", "trend": "flat"},
             "maintainability": {"level": "high", "trend": "flat"}},
 "focus_driver": "complexity",
 "problems": [],
 "decisions": [{"area": "Code structure", "decision": "Modules as folders, vertical slices inside", "adr": "0003"}],
 "per_module": {"scheduling": 1, "memberships": 1},
 "revisit_triggers": ["peak above 150 RPS for a week"]}
```

## Artifacts without a block

`tradeoffs.md`, `domain/*.board.md`, `domain/*.story.md`, `security.md`, `tech-debt.md` and the
ADRs carry no block: their own linters (`board lint`, `adr lint`) or the analyzers read them.

## Writing and repairing blocks

1. Fill values from earlier blocks and calculator output, never from memory.
2. Keep keys exactly as listed (snake_case, lower case enum values).
3. After editing, run `journey`; an invalid block shows up as an incomplete step.
4. When a fact changes, rewrite the block and the prose together in the same commit.

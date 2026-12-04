# `docs/architecture/evolution.md` template

Rules:
- One file for the whole history. Newest stage record first; older records stay below,
  unchanged (like ADRs, past records are history, not drafts).
- Exactly **one** `pragmatic-arch stage` block in the file, at the top, describing the
  **current** stage. When a new record is added, rewrite the block; the old values live on
  in the older record's tables.
- Numbers come from `pa` calculator output; paste the command next to each computed figure.
- Every decision row links its ADR number.

## `stage` block fields

| Key | Type | Meaning |
|---|---|---|
| `stage` | 1–4 | system stage (required) |
| `label` | `simplicity` \| `maintainability` \| `growth` \| `complexity` | stage name |
| `date` | ISO date | date of this record |
| `confidence` | `low` \| `medium` \| `high` | from `pa stage`, raised only by user answers |
| `what_changed` | list of `{area, previous, current, note?}` | areas: customers, users, traffic, features, team, requirements, modules |
| `numbers` | object | `rps_avg`, `rps_peak`, `latency_ms_p95`, `instances`, `infra_cost_share` (0–1), `team_size`; `null` when unknown |
| `drivers` | object | `performance`, `complexity`, `maintainability` → `{level: low\|medium\|high, trend: up\|down\|flat}` |
| `focus_driver` | string | the one driver this stage restores; `coupling` when coupled deployment units, not performance, put the system at Stage 3 |
| `problems` | list of `{problem, category}` | category: `performance`, `deployment-strategy`, `code-structure`, `team-structure`, `communication`, `functional-requirements` (the book's words, e.g. `Code structure`, are accepted too) |
| `decisions` | list of `{area, decision, adr}` | the Area → Decision table; `adr` is the 4-digit number or `null` while drafting |
| `per_module` | object | module name → stage (1–4) |
| `revisit_triggers` | list of strings | measurable conditions that reopen the record |

## Template

````markdown
# Architecture evolution

```pragmatic-arch stage
{"stage": 2, "label": "maintainability", "date": "YYYY-MM-DD", "confidence": "medium",
 "what_changed": [{"area": "team", "previous": "4", "current": "14", "note": "merge conflicts weekly"}],
 "numbers": {"rps_avg": 15, "rps_peak": null, "latency_ms_p95": 50, "instances": 1,
             "infra_cost_share": null, "team_size": 14},
 "drivers": {"performance": {"level": "medium", "trend": "down"},
             "complexity": {"level": "medium", "trend": "up"},
             "maintainability": {"level": "low", "trend": "down"}},
 "focus_driver": "maintainability",
 "problems": [{"problem": "All teams commit to one project", "category": "code-structure"}],
 "decisions": [{"area": "Production code projects", "decision": "5", "adr": null}],
 "per_module": {},
 "revisit_triggers": []}
```

## Stage 2 — Maintainability (YYYY-MM-DD)

Verdict from `pa stage` (confidence …) plus user answers; tie-break rule used, if any
(plugin default).

### What changed
| Area | Previous record | Now | Observation |
|---|---|---|---|
| Customers | | | |
| Users | | | |
| Traffic (RPS avg / peak) | | | |
| Features shipped | | | |
| Team | | | |
| Requirements | | | |
| Module behaviour | | | (fastest growing, most used, untouched, turned complex) |

### Numbers
- RPS (`capacity rps` with the flags used): average …, peak …, 3× check …
- Instances (`capacity instances`): …
- (Stage 3) Payback (`economics payback`) and component share (`economics component-share`): …

### Drivers (P/C/M)
| Driver | Previous | Now | Trend |
|---|---|---|---|
| Performance | | | ↑ ↓ → |
| Complexity | | | |
| Maintainability | | | |

Focus driver: … because … . Accepted damage: … .

### Problems
| # | Problem | Category | Evidence (number or file:line) |
|---|---|---|---|

### Decisions (Area → Decision)
| Area | Decision | ADR |
|---|---|---|
| Deployment strategy | | |
| Production code projects | | |
| Code structure | | |
| Team structure | | |
| Communication | | |
| Database | | |

### Per module
| Module | Stage | Complexity (crud/complicated/complex) | Pattern | Owner team |
|---|---|---|---|---|

### Current-state diagram
(Mermaid or a short component list: units, projects, DB, broker, sync/async edges)

### Result and revisit triggers
- Drivers after the change: …
- Smallest next step: … (measurable benefit: …)
- Revisit when: …

---

## Stage 1 — Simplicity (YYYY-MM-DD)
(previous record, unchanged)
````

## Filling it from `pa stage`

- `what_changed`, `drivers`, `problems`, `decisions` come pre-filled in the `record` of
  `stage --format json` output; confirm each row with the user before writing it.
- Copy `per_module` as reported; add modules the user knows are in a different stage.
- Keep `confidence` exactly as reported unless the user's answers were included in that run.

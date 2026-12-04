# `context-map.json`: schema, validation, rendering, hand-off

`docs/architecture/domain/context-map.json` is the project's single machine-readable
`domain` block (see the artifact contract). Discovery writes `processes`; this skill writes the rest.
Later steps read it: testing (critical processes), modules (contexts, complexity, allowed
dependencies), deployment and stage. Keep everything in this one file; never add a second
`domain` block elsewhere.

## Schema

Required top-level keys: `processes`, `subdomains`, `contexts`, `relations` (lists; empty
is allowed while work is in progress). Optional: `external_systems`. Every entry has a
unique `name`.

| Section | Keys (★ = required by the artifact contract) | Values |
|---|---|---|
| `processes[]` | ★`name`, ★`criticality` | `critical` \| `normal` |
| `subdomains[]` | ★`name`, ★`classification`, ★`decision`, `chart` | `core` \| `supporting` \| `generic`; `build` \| `buy` \| `outsource` |
| `subdomains[].chart` | `current`, `predicted`: `{differentiation, complexity, classification, horizon_months, rationale}` | coordinates `low` \| `medium` \| `high` or a number 0–1 |
| `contexts[]` | ★`name`, ★`subdomain` (or `subdomains` list when merged), ★`complexity`, `canvas`, `team`/`teams`, `merge_rationale`, `big_ball_of_mud` | complexity `crud` \| `complicated` \| `complex` (`simple` is read as `crud`) |
| `contexts[].canvas` | `purpose`, `roles`, `business_model`, `evolution` | roles: analysis, enforcer, funnel, execution, engagement, gateway, draft, other; business model: revenue, engagement, reputation, compliance, cost-reduction, other; evolution: genesis, custom-built, product, commodity |
| `external_systems[]` | `name`, `kind` | `third-party` \| `legacy` \| `government` \| `saas` \| `other` |
| `relations[]` | ★`upstream`, ★`downstream`, ★`pattern` (string or list), `upstream_patterns`, `downstream_patterns`, `interactions`, `translation_exempt_reason` | endpoints must be declared contexts or external systems |
| `relations[]` (symmetric) | `between: [a, b]`, `pattern` | partnership, shared-kernel, separate-ways |

Pattern names (abbreviations accepted): `open-host-service` (OHS), `published-language`
(PL), `supplier`, `conformist` (CF), `anticorruption-layer` (ACL), `customer`,
`customer-supplier`, `partnership`, `shared-kernel` (SK), `separate-ways` (SW),
`big-ball-of-mud` (BBoM). A `pattern` list may hold both sides, e.g. `["OHS", "ACL"]`; the
validator places each on its side.

`interactions` entries are strings or `{"kind": "query|command|event", "name": "..."}`
(copy them from the canvases' inbound/outbound lists).

## Book case (paraphrased)

```json
{
  "processes": [
    {"name": "Patient treatment", "criticality": "critical"},
    {"name": "Appointment scheduling", "criticality": "normal"},
    {"name": "Drug prescription", "criticality": "normal"},
    {"name": "Medical records management", "criticality": "normal"},
    {"name": "Invoicing", "criticality": "normal"}
  ],
  "subdomains": [
    {"name": "Patient Treatment", "classification": "core", "decision": "build",
     "chart": {"current": {"differentiation": "high", "complexity": "high"},
               "predicted": {"differentiation": "high", "complexity": "high",
                             "classification": "core", "horizon_months": 12,
                             "rationale": "why clinics buy the product"}}},
    {"name": "Drug Prescription", "classification": "supporting", "decision": "build",
     "chart": {"current": {"differentiation": "medium", "complexity": "medium"},
               "predicted": {"differentiation": "medium", "complexity": "medium",
                             "classification": "supporting", "horizon_months": 12,
                             "rationale": "registry rules; products exist"}}},
    {"name": "Medical Records Management", "classification": "generic", "decision": "buy",
     "chart": {"current": {"differentiation": "low", "complexity": "low"},
               "predicted": {"differentiation": "low", "complexity": "low",
                             "classification": "generic", "horizon_months": 12,
                             "rationale": "standard records keeping"}}}
  ],
  "contexts": [
    {"name": "Patient Treatment", "subdomain": "Patient Treatment", "complexity": "complex",
     "canvas": {"purpose": "Plan, run and complete patient treatments",
                "roles": ["execution"], "business_model": ["revenue"],
                "evolution": "custom-built"}},
    {"name": "Drug Prescription", "subdomain": "Drug Prescription", "complexity": "complicated",
     "canvas": {"purpose": "Automate drug selection and prescription",
                "roles": ["execution"], "business_model": ["compliance"],
                "evolution": "product"}},
    {"name": "Medical Records Management", "subdomain": "Medical Records Management",
     "complexity": "crud",
     "canvas": {"purpose": "Keep and share medical records", "roles": ["funnel"],
                "business_model": ["compliance"], "evolution": "commodity"}}
  ],
  "external_systems": [
    {"name": "National Prescription Registry", "kind": "government"},
    {"name": "National Healthcare System", "kind": "government"}
  ],
  "relations": [
    {"upstream": "National Prescription Registry", "downstream": "Drug Prescription",
     "pattern": ["OHS", "ACL"],
     "interactions": [{"kind": "query", "name": "Get current guidelines"},
                      {"kind": "command", "name": "Send prescription copy"}]},
    {"upstream": "Medical Records Management", "downstream": "Patient Treatment",
     "pattern": ["OHS", "conformist"]},
    {"upstream": "National Healthcare System", "downstream": "Medical Records Management",
     "pattern": ["conformist"],
     "translation_exempt_reason": "regulation requires the original record format"}
  ]
}
```

Only three of the case's five contexts are shown. Chart values, roles, the decision "buy"
for records and the third relation are illustrative; the book classifies the first three
contexts and draws the first two relations.

## Validate and render

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map validate --file docs/architecture/domain/context-map.json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map render --file docs/architecture/domain/context-map.json
```

`validate` reports `CTX-` findings, most severe first, and exits 1 when one is MEDIUM or
higher (change with `--fail-on high|medium|low|none`). Fix HIGH and MEDIUM ones; LOW and
INFO ones are review prompts. Without `--file` it looks for `domain/context-map.json` under
the configured docs directory (`--path` sets the repository root).

| Finding | Meaning |
|---|---|
| `CTX-SCHEMA`, `CTX-MISSING-KEY`, `CTX-INVALID-VALUE`, `CTX-CANVAS-VALUE` | shape or vocabulary problems |
| `CTX-DUPLICATE-NAME`, `CTX-UNKNOWN-REFERENCE`, `CTX-SELF-RELATION`, `CTX-DUPLICATE-RELATION` | names must be unique and resolve (declare external systems!) |
| `CTX-PATTERN-SIDE`, `CTX-ACL-AND-CONFORMIST`, `CTX-SYMMETRIC-MIXED`, `CTX-SEPARATE-WAYS-INTERACTIONS` | pattern on the wrong side or contradictory |
| `CTX-UD-CYCLE`, `CTX-CS-CYCLE` | upstream/downstream or customer/supplier loops (plugin default) |
| `CTX-GENERIC-BUILT`, `CTX-CORE-BOUGHT` | sourcing contradicts the classification: buy generic, build core, or write an ADR |
| `CTX-CHART-MISMATCH`, `CTX-NO-PREDICTION`, `CTX-PREDICTED-MOVE`, `CTX-UNCLASSIFIED` | Core Domain Chart vs classification; missing or moving predictions |
| `CTX-NO-PURPOSE`, `CTX-MERGE-RATIONALE`, `CTX-MULTI-TEAM`, `CTX-UNMAPPED-SUBDOMAIN`, `CTX-ISOLATED-CONTEXT`, `CTX-EMPTY` | canvas and context-boundary prompts |
| `CTX-CONFORMIST-FOREIGN`, `CTX-FOREIGN-NO-ACL`, `CTX-SHARED-KERNEL`, `CTX-OHS-CANDIDATE` | foreign models need an ACL (or a stated regulatory reason); many consumers suggest OHS |
| `CTX-NO-CRITICAL-PROCESS` | mark the most critical process |

`render` prints a Mermaid flowchart (contexts with classification and complexity,
external systems styled apart, upstream → downstream edges with pattern badges) plus
Markdown tables. Paste them into `context-map.md`.

## `context-map.md` outline

```markdown
# Context map
## Map            (rendered Mermaid)
## Contexts       | Context | Classification | Complexity | Business model | Knowledge it answers |
## Core Domain Chart | Context | Now | Predicted | Horizon | Rationale |
## Canvases       (one per context, see bounded-context-canvas.md)
## External systems and gateways
## Assumptions and open questions
```

## Hand-off to modules

The `modular-monolith` skill turns this file into the `modules` list of
`.pragmatic-arch.json`:

| context-map.json | `.pragmatic-arch.json` module |
|---|---|
| `contexts[].name` | `name` (kebab case of the context) |
| `contexts[].complexity` | `complexity` |
| relation with this context downstream of another context | upstream added to `allowed_deps` |
| external upstream | no entry; the ACL lives inside the module |

Example: Patient Treatment is downstream of Medical Records Management, so the
`patient-treatment` module gets `"allowed_deps": ["medical-records-management"]`. Events
flowing the other way (Patient Treatment publishes *Treatment completed*; Invoicing
reacts) make Invoicing depend on Patient Treatment's public contracts: add that relation
to the map too, so the map and the dependency rules never disagree.

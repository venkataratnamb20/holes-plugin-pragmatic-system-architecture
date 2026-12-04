---
name: bounded-contexts
description: "Use when splitting a domain into core/supporting/generic subdomains or bounded contexts (DDD strategic design: where the boundaries go), deciding build vs buy, or drawing a context map (upstream/downstream, ACL, shared kernel, open host)."
user-invocable: false
---

# Subdomains, bounded contexts and the context map (book Step 2)

Turns workshop output (named lanes and groups) into three answers: how the domain divides
(**subdomains**), where each model's language holds (**bounded contexts**), and how the
pieces connect (**context map**). This is the basis for modules, whatever the deployment.

## Hard rules

1. Subdomains come from **workshop lanes and groups** (unique capabilities, own objects,
   high cohesion). Never from departments or the org chart: processes cross departments
   and the org's chaos gets copied into the software.
2. Never one unified model for the whole domain — that road ends in a big ball of mud.
3. Greenfield: **one bounded context per subdomain** while knowledge is limited. Merge
   subdomains only when all three signals hold: same terms with the same meaning,
   consistent rules and workflows, frequent mutual communication. Separate when one term
   has two meanings.
4. Every context must justify itself through the canvas **Purpose**; drop contexts that
   cannot.
5. Classify **core / supporting / generic** (greenfield at context level; legacy at both
   subdomain and context level). Core → build in-house with the best people; supporting →
   in-house or outsource; generic → buy. Flag generic+build and core+buy/outsource.
6. Classification moves: plot **current and predicted** positions on the Core Domain
   Chart with a horizon and a rationale, and review them when the business changes.
7. **Upstream = source of truth / authority**, not the caller.
8. Choose patterns by situation: ACL against messy, legacy or third-party upstreams; OHS
   (often with a published language) for upstreams with many consumers; Conformist only
   when the upstream is stable and yours, or regulation forbids translation. Larger
   systems may use one gateway context as a shared ACL.
9. Give every context a **complexity**: simple (`crud`), `complicated` or `complex`. It
   drives per-module patterns, test shape and domain-model rules downstream.
10. Split a context **promptly** when it starts absorbing a different process (new
    variants, a term with two meanings, a second team); postponing is the mistake.
11. A subdomain hiding dozens of processes is a **separate domain**: stop, plan its own
    workshops, expect a separate application.

## Procedure

1. **Inputs.** Read `docs/architecture/domain/` (boards, stories, case profile,
   `context-map.json` with `processes`). Brownfield without workshops: run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path .` and treat the discovered
   modules, their vocabulary and import graph as candidate contexts to confirm with experts.
2. **Distil subdomains.** Per lane/group: capabilities, objects, processes. Reject
   department-shaped groups, split out separate domains, flag recurring generic
   candidates (invoicing, payments).
3. **Define contexts.** Start 1:1, apply the merge rule, fill a Bounded Context Canvas per
   context in field order (Name → Purpose → Classification → Roles → Inbound → Language →
   Decisions → Outbound → Assumptions → Verification metrics → Open questions).
4. **Classify and chart.** Core / supporting / generic with business model and evolution;
   Core Domain Chart now and in 6–12 months; decide build / buy / outsource.
5. **Map.** List contexts and external systems; per pair decide upstream/downstream from
   the canvases' inbound/outbound lists; choose patterns; annotate each context with
   classification, complexity and the questions it answers.
6. **Write `context-map.json`** once the user agrees (shape below), then validate and render:
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map validate --file docs/architecture/domain/context-map.json
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map render --file docs/architecture/domain/context-map.json
   ```
   Paste the rendered Mermaid into `context-map.md` with the canvases and the chart table.
7. **Hand off.** Contexts become modules 1:1 by default (`modular-monolith` skill):
   context → module name, `complexity` → module `complexity`, downstream → upstream
   relation → `allowed_deps`. Record strategic choices (buy vs build, a split) as ADRs with
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Buy invoicing as off-the-shelf product"`.

## Artifacts (under `docs/architecture/domain/`)

- `context-map.json` — the single `domain` block (artifact contract). Keep `processes` from
  discovery:

```json
{
  "processes": [{"name": "Patient treatment", "criticality": "critical"}],
  "subdomains": [
    {"name": "Patient Treatment", "classification": "core", "decision": "build"},
    {"name": "Drug Prescription", "classification": "supporting", "decision": "build"},
    {"name": "Medical Records Management", "classification": "generic", "decision": "buy"}
  ],
  "contexts": [
    {"name": "Patient Treatment", "subdomain": "Patient Treatment", "complexity": "complex"},
    {"name": "Drug Prescription", "subdomain": "Drug Prescription", "complexity": "complicated"},
    {"name": "Medical Records Management", "subdomain": "Medical Records Management", "complexity": "crud"}
  ],
  "relations": [
    {"upstream": "Medical Records Management", "downstream": "Patient Treatment", "pattern": "conformist"}
  ]
}
```

  Shortened: the full example with canvas, chart, external systems and interactions is in
  `references/context-map-json.md`.
- `context-map.md` — rendered Mermaid map, one canvas per context, Core Domain Chart table
  (current, predicted, horizon, rationale), external systems and gateway decisions.

## Read when…

| Reference | Read when |
|---|---|
| `references/subdomains-and-classification.md` | distilling subdomains, core/supporting/generic, build/buy/outsource, Core Domain Chart |
| `references/bounded-context-heuristics.md` | 1:1 vs merge, splitting a bloated context, unified-model smells, brownfield inference |
| `references/bounded-context-canvas.md` | filling a canvas, domain roles, message types, verification metrics |
| `references/context-map-patterns.md` | choosing upstream/downstream and any context-map pattern |
| `references/context-map-json.md` | writing, validating or rendering `context-map.json`; handing contexts to modules |

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

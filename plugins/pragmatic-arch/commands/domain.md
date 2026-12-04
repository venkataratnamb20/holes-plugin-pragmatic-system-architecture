---
description: "Discover the business domain: plan workshops, record boards and stories, classify subdomains, map contexts."
argument-hint: "[workshop|contexts|map]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:domain — Step 2

Mode: $ARGUMENTS (empty → the first unfinished mode: workshop → contexts → map).
Runs in the main thread: the user is the domain expert, so no agents.

| Mode | Load skill | Writes (under `docs/architecture/domain/`) |
|---|---|---|
| `workshop` | `pragmatic-arch:domain-discovery-workshops` | `case-profile.md`, `workshops/` plans, `*.board.md`, `*.story.md` |
| `contexts` | `pragmatic-arch:bounded-contexts` | subdomains, criticality, contexts with complexity, canvases |
| `map` | `pragmatic-arch:bounded-contexts` | `context-map.json` (the `domain` shape) + `context-map.md` |

## Inputs
- `drivers` block in `docs/architecture/drivers.md`: FRs seed the kickoff process list; key
  drivers and constraints frame the case profile.
- Existing files under `docs/architecture/domain/` — extend them; keep names and ids stable.

## workshop
- The skill picks big-picture or process level, live or async; agree an agenda before any board.
- Turn the user's notes into board or story files, then lint each one:
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/[process].board.md`
  (same for `*.story.md`). A kickoff process with no lane or group is a discovery gap: ask about
  it; do not paper over it.

## contexts
- Classify each subdomain core / supporting / generic with build / buy / outsource; mark each
  process `critical` or `normal` with the user; give every context a `complexity`
  (`crud` | `complicated` | `complex`).

## map
- Write `context-map.json` (processes, subdomains, contexts, relations with pattern), then run
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map validate --file docs/architecture/domain/context-map.json`
  and `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" context-map render --file docs/architecture/domain/context-map.json`;
  paste the Mermaid output into `context-map.md` with the canvases and the Core Domain Chart.

## Done when
- Every lint/validate call exits 0, and each kickoff process is covered or listed as open.
- `context-map.json` has processes (criticality), subdomains (classification + decision),
  contexts (subdomain + complexity) and relations (upstream, downstream, pattern).
- Hand-offs named: contexts → `/pragmatic-arch:boundaries` (modules), critical processes →
  `/pragmatic-arch:testing` (E2E smoke scope).

Next: /pragmatic-arch:environment

---
description: "Infer and confirm module boundaries, save them to .pragmatic-arch.json, then check imports and data ownership."
argument-hint: "[optional source root]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:boundaries — modules inside one deployable (Steps 2, 4, 7)

Source root hint from the user: $ARGUMENTS

Load skill `pragmatic-arch:modular-monolith` (boundary rules, public module APIs, data per
module, the `modules` config schema, per-stack enforcement tools).

## Inputs
- `docs/architecture/domain/context-map.json`: contexts map 1:1 to modules; relations →
  `allowed_deps`; context complexity → module `complexity` (crud | complicated | complex).
- The `modules` array already in `.pragmatic-arch.json` — edit it; never drop user entries silently.
- The code as it is: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path . --format json`
  shows inferred modules, the module graph and cycles before anything is declared.

## Do
1. Propose a modules table — name, `paths` globs, `public` paths, `allowed_deps`, `complexity` —
   each row traced to a context or to code evidence. Call out top-level technical layers
   (`controllers/`, `services/`, `repositories/`) that hide the business modules.
2. Confirm it with the user, then write the `modules` array into `.pragmatic-arch.json`. Create
   that file only with consent: it also opts the project in to the architecture hooks.
3. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database --path .` and walk the
   findings: imports of another module's internals, cycles, undeclared dependencies, tables
   written by two modules. Fix config mistakes now; real violations become a short refactoring
   list, smallest first.
4. Recommend the stack's enforcement tool from the skill so CI keeps the boundaries, and note
   that post-write boundary warnings now apply to these modules.

## Done when
- The scan runs without a config error and every module traces to a context or to code.
- Each remaining violation has file:line and a decision: fix now, accept with an ADR
  (`/pragmatic-arch:adr new "[title]"`), or log as debt (`/pragmatic-arch:debt add`).

Next: /pragmatic-arch:deployment

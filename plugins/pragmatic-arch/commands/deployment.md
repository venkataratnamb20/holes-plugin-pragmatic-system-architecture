---
description: "Decide one deployable or many (modular monolith vs microservices) from your drivers and numbers; records an ADR."
argument-hint: "[optional context]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Agent, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:deployment — Step 4

Extra context from the user: $ARGUMENTS

Load skill `pragmatic-arch:deployment-strategy` (matrices, verdict logic, answers schema,
microservices reference). Also load `pragmatic-arch:modular-monolith` when the verdict keeps one
unit, and `pragmatic-arch:messaging-reliability` when the communication matrix has async edges.
Default stance: one deployment unit until the drivers and the numbers say otherwise.

## Inputs (the `pragmatic-arch` blocks under `docs/architecture/`)
- `drivers` (key drivers), `domain/context-map.json` (contexts, relations → communication
  matrix, complexity), `environment` (competency, infra_team, rps, budget, deadline).

## Do
1. Brownfield? Launch agent `pragmatic-arch:boundary-reviewer` **in the background** with the
   absolute project root, the review JSON path if `docs/architecture/review/architecture-review.json`
   exists, and "assess modules, data ownership, communication and distribution; use your schema".
2. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --from-docs` to pre-fill from the
   blocks. Ask the user only for the answers it reports missing (at most five per turn), write
   the full answers to `docs/architecture/deployment-answers.json`, then run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide deployment --answers docs/architecture/deployment-answers.json`.
3. Present the verdict with its reasons, the counter-forces, the heavy-operation exception and
   the revisit triggers; label plugin-default thresholds as such. The user decides.
4. Record the verdict the user accepted (theirs, even when it differs from the matrix; if a
   deployment ADR already exists, supersede it with `--supersedes N` instead of adding a
   duplicate): `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Deployment strategy: [verdict]"`,
   then fill the created file (problem, decision, pros and cons, considered alternatives, driver
   ids) and run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint`.
5. Write `docs/architecture/deployment.md` with ONE fenced `pragmatic-arch deployment` block
   (`verdict`, `instances`, `communication` [{from, to, style command|query|event, sync}],
   `revisit_triggers`), merging the boundary reviewer's evidence when it returns.

## Done when
- The user accepted a verdict; the ADR exists and lints without errors.
- The `deployment` block is valid and every communication edge traces to a context relation.
- One unit with modules → point to `/pragmatic-arch:boundaries` to declare them.

Next: /pragmatic-arch:release

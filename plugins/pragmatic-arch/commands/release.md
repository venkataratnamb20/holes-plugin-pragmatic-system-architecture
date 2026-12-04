---
description: "Choose a release strategy, plan a backward-compatible parallel change, or write a blameless post-mortem."
argument-hint: '[assess|parallel-change "change"|postmortem]'
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Agent, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:release — Step 5

Mode: $ARGUMENTS (empty → `assess`).
Load skill `pragmatic-arch:release-strategy` (strategies, elimination rules, expand/contract
steps, post-mortem template). Ranking is simplest-sufficient first; no default to canary.

## Inputs (the `pragmatic-arch` blocks under `docs/architecture/`)
- `environment` (sla, time_zones, competency, infra_team, regulation), `deployment`
  (instances), `drivers` (key drivers), and an existing `release` block in `release.md`.

## assess
1. Brownfield: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan release history --path .` (CI/CD,
   current strategy, automation, breaking migrations, branch lifetimes, cadence). For a second
   opinion launch agent `pragmatic-arch:release-reviewer` with the project root and the review
   JSON path if `docs/architecture/review/architecture-review.json` exists.
2. `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --from-docs`; ask only for the answers it
   lists as missing (also `platform`, and `operating_window` when the SLA covers business
   hours only), write them all to `docs/architecture/release-answers.json`, then run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --answers docs/architecture/release-answers.json`.
3. Present the allowed strategies ranked, the eliminations and the downtime-budget check;
   mark rules the plugin derived. The user picks.
4. `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Release strategy: [choice]"`, fill it, then
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint`.
5. Write `docs/architecture/release.md` with ONE fenced `pragmatic-arch release` block
   (`strategy`, `automation`, `cadence`, `db_compat_policy`), the evolution trigger (what makes
   you move to the next strategy) and the pipeline's security steps (SAST, SCA, IaC scanning).

## parallel-change "[change]"
Plan expand → migrate → contract for that change from the skill's reference: every step
deployable and reversible on its own, the `db_compat_policy` respected. Add the plan to
`release.md` under "Compatibility plans". No new ADR unless the policy itself changes.

## postmortem
Interview blamelessly: timeline, impact in numbers, causes (external ones too), what worked,
actions with an owner and a date. Write `docs/postmortems/[ISO-date]-[slug].md` from the
skill's template.

## Done when
- assess: strategy chosen, ADR lints clean, `release` block valid.
- parallel-change: each step can ship and roll back alone.
- postmortem: every action has an owner; lasting shortcuts go to `/pragmatic-arch:debt add`.

Next: /pragmatic-arch:testing

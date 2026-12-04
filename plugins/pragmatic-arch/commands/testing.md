---
description: "Measure your test shape, then agree the target shape, critical processes and load/pentest plans in testing.md."
argument-hint: "[optional context]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Agent, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:testing — Step 6

Extra context from the user: $ARGUMENTS

Load skill `pragmatic-arch:testing-strategy` (shape per architecture, E2E as a smoke test of
critical processes only, real infrastructure over fakes, load/stress and pentest planning).

## Inputs (the `pragmatic-arch` blocks under `docs/architecture/`)
- `domain/context-map.json`: processes marked `critical` → draft critical-process register;
  context complexity → shape per module.
- `deployment`: communication edges → integration or contract tests at each edge.
- `release`: automation and cadence → load-test cadence and production-candidate smoke.
- `environment`: `rps_avg` / `rps_peak` → load targets. `drivers`: QA measures → pass criteria.

## Do
1. Brownfield: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan tests_shape --path .` for counts, shape
   and the per-module view. If tests exist, launch agent `pragmatic-arch:test-reviewer` **in the
   background** with the project root and the review JSON path if
   `docs/architecture/review/architecture-review.json` exists.
2. Agree the critical-process register with the user — the business owns it, and it is the
   only E2E scope.
3. Choose the target shape per module and name the gap from today; thresholds the plugin adds
   are labelled plugin defaults.
4. Draft the load-test plan from the skill (targets from the numbers above, headroom, ramp,
   duration, stress trigger) and set the pentest cadence in months. Re-compute any number with
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps` (flags via `--help`).
5. Write `docs/architecture/testing.md` with ONE fenced `pragmatic-arch testing` block
   (`critical_processes`, `target_shape`, `deferred_tests`, `pentest_cadence_months`); the CI
   plan includes SAST and dependency scanning.

## Done when
- The register is agreed, the target shape is justified by the architecture, the load plan has
  numeric targets, the pentest cadence is set and the block is valid.
- Each deferred test is offered as a debt item via `/pragmatic-arch:debt add`.

Next: /pragmatic-arch:evolve

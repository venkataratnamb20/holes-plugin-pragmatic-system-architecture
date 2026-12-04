---
description: "Track technical debt (add, list, 1:5 budget) and see DORA delivery metrics estimated from git history."
argument-hint: "[add|list|budget|dora]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:debt — tech-debt register and DORA view (Extra 1)

Action: $ARGUMENTS (empty → `list`).

Load skill `pragmatic-arch:engineering-practices` (register template, the 1:5 budget, DORA
definitions and their git proxies, how to explain debt risk to decision-makers).

Register: `docs/architecture/tech-debt.md` — created from the skill's template on the first
`add`. It has no machine-readable block.

| Action | Do |
|---|---|
| `add` | Ask for what, where (file or module), why it was taken on, cost of delay, effort, and the trigger to repay it. Append one row with a stable id. |
| `list` | Show open items by cost of delay; flag items whose repayment trigger has fired. |
| `budget` | Apply the skill's budget ratio to the next iteration's capacity and propose which items fit. |
| `dora` | Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history --path . --format json`; report deploy frequency, lead time (p50), change-failure-rate proxy and MTTR (null without incident data), each labelled a git proxy. Offer hotspots and knowledge silos as debt candidates. |

## Inputs
- `deferred_tests` in the `testing` block of `docs/architecture/testing.md` — each should be a
  debt item; offer to add the missing ones.
- Post-mortem actions in `docs/postmortems/` and security items marked "later" in
  `docs/architecture/security.md`.

## Done when
- The register keeps stable ids; nothing is deleted — repaid items are marked done with a date.
- `dora`: every number comes from the scan, labelled as a proxy, with its evidence; without git
  history say so instead of guessing.

Next: /pragmatic-arch:review

---
description: "Find your evolution stage, spot over- or under-engineering, pick the smallest next step; writes evolution.md."
argument-hint: "[what changed, with numbers]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Agent, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:evolve — Step 7

What changed since the last stage record: $ARGUMENTS
(traffic, team size, incidents, costs, regulation, a module's share of load… Ask for numbers
when missing — the book's stage triggers are mostly business and operations numbers.)

Load skill `pragmatic-arch:evolutionary-architecture` (four stages, the stage loop, pitfalls,
record template). Add `pragmatic-arch:scaling-ladder` for performance or capacity problems and
`pragmatic-arch:domain-model-design` when a complex module's model is the problem.

## Inputs
- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" stage --path .` — repo signals; they are proxies.
- The `pragmatic-arch` blocks under `docs/architecture/`: `environment` (rps, team, budget), `deployment`
  (revisit triggers), `drivers` (key drivers), `release`, and the previous `stage` block in
  `evolution.md`.
- Brownfield: launch agent `pragmatic-arch:evolution-reviewer` **in the background** with the
  project root and the review JSON path if `docs/architecture/review/architecture-review.json`
  exists, for an independent over/under-engineering check.

## Do
1. Walk the skill's stage loop: what changed → recompute RPS with
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps` (flags via `--help`) → driver snapshot →
   focus driver → problems table (performance, deployment strategy, code structure, team
   structure, communication, functional requirements) → decisions. Use the skill's answers
   step for the user's numbers.
2. State the stage, its confidence and why; without the user's answers it stays at most medium.
3. Propose the smallest next step. New infrastructure needs an evidenced problem, a cost share
   from `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share` and an ADR. Never a
   big-bang rewrite; modules may sit in different stages.
4. Add a dated stage record to `docs/architecture/evolution.md` with ONE fenced
   `pragmatic-arch stage` block (the latest record); earlier records stay as history.
5. Each accepted decision: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "[title]"` and fill it;
   a reversed earlier decision → `/pragmatic-arch:adr supersede N "[title]"`. If a driver
   moved, update it via `/pragmatic-arch:drivers`.

## Done when
- Stage, confidence and focus driver are stated; the problems table is filled.
- The next step is small, measurable and has a revisit trigger.
- `evolution.md` is updated and accepted decisions have ADRs.

Next: /pragmatic-arch:security

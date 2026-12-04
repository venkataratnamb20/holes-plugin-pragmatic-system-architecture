---
description: "A driver changed? Decide which bar absorbs it (scope, date, infrastructure or quality); records tradeoffs.md."
argument-hint: "[driver change]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:tradeoff — four-bar trade-off (Step 1)

Driver change: $ARGUMENTS
(Empty → ask for it in one sentence: what moved, by how much, and why.)

Load skill `pragmatic-arch:architectural-drivers` and read its trade-off reference (four-bar
analysis, the book's three cases, the `tradeoffs.md` record). Principle: a driver never moves
alone — one of four bars absorbs it: **scope** (cut or defer features), **date** (extend),
**infrastructure** (add or pay for capacity), **quality** (relax a quality-attribute target).

## Inputs
- `drivers` block in `docs/architecture/drivers.md` (ids, key drivers, measures).
- `environment` block in `docs/architecture/environment.md` (`budget_monthly`,
  `deadline_weeks`, `team_size`, `sla`, `rps_peak`) when present.
- Existing `docs/architecture/tradeoffs.md` — append only; never rewrite past records.

## Do
1. Restate the change against concrete driver ids. Compute every number involved, e.g.
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.95` or
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly C --running-monthly R`
   (check flags with `--help`).
2. For each of the four bars give the concrete option, its cost or consequence, and the drivers
   it touches. Say which options break a key driver.
3. Recommend the simplest bar that keeps the key drivers intact; the user decides.
4. Append the record to `docs/architecture/tradeoffs.md` (date, change, the four options,
   decision, who decided, revisit trigger). If a driver itself changed, update the `drivers`
   block and run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" drivers lint --file docs/architecture/drivers.md`.

## Done when
- All four bars were weighed, with numbers wherever they exist, and the user chose one.
- `tradeoffs.md` holds the record; `drivers.md` is consistent and lints clean.
- A choice with lasting architectural effect is queued as an ADR (`/pragmatic-arch:adr new "[title]"`).

Next: /pragmatic-arch:adr

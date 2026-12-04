---
name: architecture-decision-log
description: "Use when a technology or architecture decision is made, questioned ('why did we pick X?') or reversed, or the user wants to write it down ('record this', 'ADR', 'decision record'). Writes immutable ADRs, supersedes instead of editing; other skills hand their ADRs here."
user-invocable: false
---

# Architecture Decision Log (book Step 7, used from day one)

Goal: every architectural decision, small or large, lives in the repository as one numbered,
immutable record that states the problem, the decision, its pros and cons and the
alternatives rejected, and is committed together with the change it describes.

## Hard rules

1. **One decision per file** in the decision log: `architecture-decision-log/` at the repo
   root (the book's convention, next to `src/` and the README). An existing `docs/adr/`,
   `docs/decisions/`, `doc/adr/` or `adr/` is reused; `adr_dir` in `.pragmatic-arch.json`
   overrides both.
2. **Create records only with `pa adr new`** (next 4-digit number, kebab-case slug, template).
   Never pick numbers by hand. Create one only when the user asked for it or agreed to it, and
   record the decision the user made, even when a matrix suggested another.
3. **Book format, in this order:** title heading `N. Title` (N = the file number, short,
   sentence case, imperative), `Date:` in ISO form, **Problem**, **Decision**,
   **Consequences** with pros AND cons, **Considered alternatives** (recommended: every option
   discussed and why it lost). No Status field is required. Any extension works (`.md`,
   `.adoc`, `.txt`).
4. **Immutable.** Never change the content of a committed record. A changed decision is a new
   record with the next number that supersedes the old one (`--supersedes N`).
5. **Commit the ADR in the same commit as the change** it describes.
6. **Start on day one.** The first record is the decision to keep a log
   (`0001-record-architecture-decisions`, written by `pa adr init`). Steps 4 and 5 each end
   with an ADR.
7. **Link drivers** with a `Drivers: QA-1, BC-2` line (plugin addition that ties decisions to
   Step 1). It is never required by `--strict-book`.
8. **Only decided things.** An open question is not an ADR; record it in `drivers.md` open
   questions until someone decides. Numbers in an ADR come from the calculators.

## When to write one

- Adding, changing or replacing an infrastructure component (database, cache, broker,
  gateway, orchestrator, managed cloud service).
- The deployment strategy (Step 4) and the release strategy (Step 5).
- Choosing another architectural pattern (modular monolith, extraction of one module, CQRS in
  one module) or another code-level pattern (vertical slices, schema per module, domain model).
- A breaking API change and its versioning and deprecation policy; an approved temporary
  solution; a deliberate deviation from a default the plugin recommends.
- In general: any architectural decision, small or large. Many small records beat one long
  document that nobody updates.

## Procedure

1. **Find the log**: `pa adr list`. If there is none, ask once, then `pa adr init` (a first
   `pa adr new` on an empty log also writes record 0001 before the new one).
2. **Gather** from the conversation: the trigger and facts (with numbers), options discussed,
   what was decided, pros, cons, driver ids, and whether an earlier record is replaced. Ask
   explicitly for the cons and the rejected alternatives when they are missing.
3. **Create**: `pa adr new "Use a schema per module"`; for a change of an earlier decision
   add `--supersedes 4`. The command prints the new file path.
4. **Fill** the generated file in the book order. Replace every bracketed prompt the template
   contains. Keep the title short and searchable; one decision only.
5. **Lint**: `pa adr lint` (add `--strict-book` to check the book format exactly, and
   `--git-immutability` to detect edits to committed records). Fix errors; missing cons or
   alternatives are warnings worth fixing.
6. **Index**: `pa adr index` regenerates the table in the log's `README.md` (text outside its
   markers is kept).
7. **Commit** the record with the code or configuration change it explains, and say so to the
   user.

## Superseding in one minute

Run `pa adr new "<new title>" --supersedes N`, explain in the new Problem what changed since
record N (numbers, events), and leave record N untouched. The index marks N as superseded.
Never delete records: the history of reasons is the point of the log.

## CLI calls

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr list
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr init
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Use a schema per module"
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Publish order events through a managed broker with an outbox" --supersedes 6
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint --strict-book
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint --git-immutability
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr index
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr list --dir docs/adr
```

`--dir PATH` points any subcommand at a non-default log. Exit 1 from `lint` means errors.

## Artifact shape

ADRs carry no `pragmatic-arch` block. Step 4 and Step 5 records are paired with
`deployment.md` and `release.md`, which carry the `deployment` and `release` blocks.

````markdown
# 4. Use a schema per module

Date: 2026-03-02
Drivers: QA-3, BC-1

## Problem
Five modules share one PostgreSQL database; without separation their tables entangle and a
later split becomes a rewrite. Forecast load is about 2.5 RPS, so one database is enough.

## Decision
One database with one schema per module and one connection-string key per module (all
pointing at the same database for now).

## Consequences
### Pros
- No data entanglement; a module can move to its own database by changing its connection string.
### Cons
- Schema and migration upkeep per module; cross-module reporting needs explicit queries.

## Considered alternatives
- A separate database per module: too complex for the start and for the forecast traffic.
````

## Read when…

- `${CLAUDE_SKILL_DIR}/references/adr-format.md`: writing or reviewing a record; section
  names and accepted aliases, filename rules, Markdown and AsciiDoc templates, lint checks.
- `${CLAUDE_SKILL_DIR}/references/when-to-write.md`: deciding whether something deserves a
  record; Step 4/5 records; single-repo and multi-repo log placement.
- `${CLAUDE_SKILL_DIR}/references/immutability-and-superseding.md`: changing or reversing a
  decision, linking drivers, committing with the change, git checks.
- `${CLAUDE_SKILL_DIR}/references/example-adr.md`: a complete worked pair (original record and
  its superseding record) to imitate.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

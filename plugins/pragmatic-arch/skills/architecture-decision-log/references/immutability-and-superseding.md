# Immutability, superseding, driver links and committing with the change

## Why records are immutable

A record captures what was known and decided on its date. Editing it later rewrites history:
readers can no longer see why the team chose differently back then, and reviews lose their
reference point. The book's rule is simple: never edit a past record; when a decision
changes, add a new record with the next number.

Allowed edits to a committed record (plugin convention): fixing a typo or a broken link that
does not change meaning. `--git-immutability` tolerates only a handful of changed characters
(a plugin default); everything else is a new record.

## Superseding procedure

1. Confirm what changed: new numbers, an incident, a new driver, a failed assumption.
2. `pa adr new "<new decision as an imperative title>" --supersedes N` creates the next record
   pre-linked to record N (a `Supersedes: N` line). Record N is not touched.
3. In the new **Problem**, summarise record N's decision in one sentence and state what is
   different now, with numbers.
4. In **Decision**, state the new decision in full; do not write "same as N except ...".
5. In **Considered alternatives**, include "keep decision N" and why it no longer works.
6. `pa adr index` regenerates the index, which marks N as superseded by the new record.
7. Commit the new record with the change.

Partial changes: if only one aspect of record N changes (for example the retry count of a
messaging decision), the new record still supersedes N and restates the whole decision; two
half-valid records are harder to read than one complete one.

Reversals: going back to an earlier approach is a new record too ("Return to a single
deployment unit"), superseding the record that introduced the abandoned approach.

## Linking drivers (plugin addition)

- Add a `Drivers:` line under the date with the ids from `docs/architecture/drivers.md`
  (`Drivers: QA-1, QA-2, BC-3`).
- Mention the same ids where they matter in Problem and Considered alternatives
  ("rejected: breaks QA-2").
- When a driver is retired or changed, existing records keep citing the old id; that is the
  historical truth. New records cite the current ids.
- `pa adr lint --strict-book` never requires driver links, because the book does not.

## Committing the ADR with its change

- The record goes into the same commit (or the same pull request, squashed) as the code,
  configuration or infrastructure change it explains. Reviewers then see the reason next to
  the diff, and history shows them together.
- If the decision precedes the work (for example a deployment strategy at the start of a
  project), commit the record with the first change that implements it, or on its own when no
  change follows immediately, and reference the record number in the later commits.
- Hooks help: when an edit adds infrastructure (redis, kafka, rabbitmq, a new service) the
  plugin reminds you to record the decision; at the end of a session with such changes and no
  new record, it suggests `/pragmatic-arch:adr`.

## Git checks

- `pa adr lint --git-immutability` lists records whose content changed after their first
  commit. Treat each hit as either a typo fix (fine) or a decision change that needs a
  superseding record.
- Numbers must stay unique: if two branches both created record 12, renumber the one that
  merges second before merging (it was never part of the shared history, so renaming it is
  not an edit of a committed record).

## Index

`pa adr index` writes a table of number, title, date, supersedes and superseded-by into the
log's `README.md`, between marker comments (your own text around them survives). The
superseded-by column is derived from newer records' `Supersedes:` lines, so old records never
need editing. Regenerate it after every new record instead of editing the table by hand.

## Common mistakes

| Mistake | Fix |
|---|---|
| Editing record N to reflect the new decision | revert the edit; write record N+k with `--supersedes N` |
| Deleting an obsolete record | restore it; supersede it |
| "Superseded" written by hand into the old record | remove it; the index tracks supersession |
| A record with only pros | add the honest cons (cost, complexity, learning, lock-in) |
| A record that bundles three decisions | split into three records |
| Hand-numbered file colliding with an existing number | create files only with `pa adr new` |

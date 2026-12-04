# When to write an ADR, and where the log lives

## Always write one for

| Trigger | Examples | Book step |
|---|---|---|
| Adding, changing or replacing infrastructure | a cache, a broker, a search cluster, Kubernetes, a second database, a CDN, a new managed cloud service | Steps 3, 7 |
| The deployment strategy | one unit (modular monolith) or several; extracting one module | Step 4 |
| The release strategy | basic, blue-green, canary or rolling; continuous delivery or deployment; the evolution path and its trigger | Step 5 |
| Another architectural pattern | moving to a modular monolith; CQRS in one module; event-driven integration between units | Steps 4, 7 |
| Another logical (code-level) pattern | vertical slices; schema per module; domain model with aggregates in one module | Step 7 |
| Data and API contracts | breaking API change with versioning and a deprecation window; database split | Step 7 |
| Organisational decisions with architectural effect | a temporary solution approved under deadline pressure; splitting a team and its modules | Steps 3, 7 |
| Accepted risks | deferring load tests or monitoring for an MVP, with the trigger that ends the deferral | Steps 3, 6 |

Rule of thumb from the book: any architectural decision, small or large. If someone could
later ask "why is it like this?", write the record now.

## Do not write one for

- Choices nobody else is affected by and that are trivially reversible (a local variable
  name, a test helper).
- Undecided options: keep them as open questions until someone decides.
- Pure requirement changes: those go to `drivers.md` (and `tradeoffs.md` if a driver moved);
  write an ADR only if the architecture changes as a result.

## From day one

The log is started at the beginning of Stage 1, not when the system is already complex:
1. `pa adr init` creates the folder and `0001-record-architecture-decisions`.
2. The first Stage-1 decisions follow immediately (in the book's case: one production
   project, modules as namespaces, schema per module, vertical slices).
3. Steps 4 and 5 each end with a record; every later stage adds records for its decisions.

On an existing codebase without a log, start now: record each decision you make from today,
and write a record for an undocumented component the next time someone changes it (plugin
practice; never invent the historical reasoning, say what is known and when it was recorded).

## Where the log lives

**Single repository:** `architecture-decision-log/` at the repository root, a sibling of the
source folder and the README. Keeping it in the repository (not in a wiki or a word processor)
keeps it versioned, reviewable and next to the code it explains; out-of-repo documents go
stale.

**Several repositories (services):**
- One log per repository or service, because services differ in technology, storage and
  patterns.
- System-wide decisions (for example "every service runs on the shared Kubernetes platform")
  go into a common entry-point repository that also holds general system information.
- Name an owner for that common repository; without one it goes stale.

**Existing conventions:** if the project already keeps records in `docs/adr/`,
`docs/decisions/`, `doc/adr/` or `adr/`, the plugin uses that folder. Set `adr_dir` in
`.pragmatic-arch.json` to make it explicit.

## Signals that records are missing (plugin checks)

- Infrastructure in compose files, Kubernetes manifests, Terraform or package manifests that
  no record mentions (the post-write hook and the Stop reminder point at these).
- A decision log whose last record is months older than the code churn around it.
- All records dated in the first week and none after: decisions were made up front and the
  architecture stopped evolving on paper.
- Records that never mention a con or an alternative.

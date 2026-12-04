# Pitfalls: the project paradox, over-engineering and under-evolution

Signals marked *(plugin)* are this plugin's operationalisations of the book's symptoms; the
`pa` rule ids show which analyzer finding points at them.

## The project paradox

At the start of a project the team knows the least about the domain while the number of
open decisions is at its highest. By the time knowledge has grown, most decisions are
already made. Consequences:

- Defer every decision that can wait; invest first in understanding *what* and *why*
  (Step 2 workshops).
- Treat early boundaries as provisional: even good ones shift a lot in the first weeks and
  months.
- Show the paradox to business people when they push for an up-front "final" design.

Ask: which decisions must be made now? Which assumptions about market and load are we
betting on? What would a simpler setup cost?

## Pitfall 1: too complex from the start

**What.** Components and styles arrive before any need: microservices, Kubernetes, cache,
streaming, multiple databases. Root causes: low business knowledge plus fascination with
trends, conference talks or big-tech stories at a different scale. The author saw this in
about 50% of the projects he met.

**Symptoms.**
- many places to look when something fails; months of onboarding;
- high infrastructure cost (one consulting case could have cut it by about 90%);
- distributed-system pain: network errors, latency, version skew, independent deploys;
- boundaries that keep moving (services merged, split, deleted);
- delivery that takes about twice the plan for a few thousand rarely active users;
- components that are hard to remove later.

**Signals *(plugin)*.**

| Signal | Where `pa` sees it |
|---|---|
| Many deployables per active contributor, or per stated RPS | `DEP-OVERENGINEERING`, `deployable_count`, `active_authors_90d` |
| Cache or streaming dependencies with few call sites and no ADR or benchmark | `DEP-OVERENGINEERING`, `infra_components`, `HOL-NO-ADR` |
| One database shared by several "services" | `DEP-DISTRIBUTED-MONOLITH`, `DB-SHARED-TABLE`, `DB-SHARED-CONNECTION` |
| Long synchronous chains between services | `DEP-SYNC-CHAIN` |
| Services renamed, merged or deleted in the early months | `history` churn |

**Remedy.** A modular monolith on simple hosting; defer components until a driver demands
them; record the reasoning (including the rejected "dream stack") in ADRs. When this
happened to a live system (kata case 2), right-size: fewer units, regions and replicas,
low autoscale minimums, merge low-traffic services, keep elasticity where growth is real.

## Pitfall 2: too trivial for too long

**What.** The simple start was right, but the system never evolves while the product
succeeds; MVP debt is never repaid and one table or class absorbs every variant. The result
is a big ball of mud. The author saw this in about 30% of projects.

**Symptoms.**
- extreme slowness; releases dropping to about twice a year because testing is manual;
- every fix creates new bugs; customers leaving;
- one table reaching dozens of variant-specific columns (the book's example: 85 in a year).

**Signals *(plugin)*.**

| Signal | Where `pa` sees it |
|---|---|
| Very wide tables or models (more than 30–40 columns, nullable variant columns) | reading migrations; `DOM-COMPLEX-METHOD` for growing conditionals |
| Growing `if`/`switch` on type or category; huge classes | `DOM-COMPLEX-METHOD`, `MOD-GOD-MODULE` |
| Change coupling across features | `HIS-COCHANGE`, `HIS-HOTSPOT` |
| Rising share of fix commits; sparse release tags | `HIS-CADENCE` (info only: tags are not deploys) |
| Few tests per production file | `TST-NONE`, `TST-INVERTED`, `tests_shape` counts |
| Growing contributor count on a single project; one-author areas | `active_authors_90d`, `HIS-SILO` |
| Long-lived MVP "to do later" comment markers | tech-debt register |

**Remedy.** React at the first rise of problems; schedule debt repayment once the product
succeeds; move the affected modules to Stage 2 practices. Never a big-bang rewrite: a
rewrite in new technology is usually a terrible idea, and legacy-refactoring consultants
are expensive.

## Smaller pitfalls

| Pitfall | Signals | Remedy |
|---|---|---|
| Deciding everything up front | most ADRs dated in week one, none after; frozen design document | defer; discover first |
| Technical layers at the top (Stage 1) | top-level `controllers/`, `services/`, `repositories/`; one feature spans 4–5 folders (`MOD-TECHNICAL-LAYER-ROOT`) | process slices inside module folders |
| Cross-module coupling | imports of another module's internals; shared entities; SQL joins across schemas (`MOD-INTERNAL-IMPORT`, `MOD-CYCLE`, `DB-CROSS-MODULE-QUERY`) | facade or events, enforced by architecture tests |
| Business logic in BuildingBlocks | module or entity nouns under `BuildingBlocks/`, `Common/`, `Shared/` (`MOD-DOMAIN-IN-BUILDING-BLOCKS`) | move it to the owning module |
| God-class entity | entity size and method count rising; nested rule checks | better-fitting patterns early (Stage 4) |
| Unversioned breaking API change | routes removed or renamed without a version | version early, run versions in parallel, deprecation window |
| Premature DB split or outbox | separate DB per module or outbox at MVP load | schemas + connection strings; measure failure rates first |
| Docs outside the repo; unexplained components | no decision log; infra with no ADR (`HOL-NO-ADR`) | in-repo log, ADR in the same commit |
| Editing past ADRs | content edits after the first commit (`adr lint --git-immutability`) | write a new superseding record |

## Stage 2 pitfalls

- **Everyone in one project**: single build manifest for 10+ developers; many authors per
  module folder; lockfile edited by many; no code ownership. Remedy: incremental extraction.
- **Same pattern everywhere**: identical skeletons regardless of complexity; layers in
  modules whose entities are property bags. Remedy: choose per module.
- **Fat endpoints**: persistence, validation and domain logic in endpoints; several early
  4xx returns per method. Remedy: commands, queries and handlers.
- **Forced four layers** on CRUD modules: tiny domain projects and pass-through classes.
  Remedy: keep vertical slices.
- **Circular reference after extraction**: shared code still inside the host project.
  Remedy: a separate BuildingBlocks project.
- **Big-bang restructuring**: all modules split at once. Remedy: one at a time.
- **Premature pattern selection** before the first release. Remedy: observe, then choose.
- **Overgrown Transaction Script**: long procedural handlers with many sequential guards.
  Remedy: CQRS handlers and/or a richer model.
- **Dogmatic rejection of Transaction Script**: handlers, domain layer and repositories
  wrapping a single SELECT. Remedy: Transaction Script with parameterised SQL.
- **"CQRS needs two databases"**: a read store and projection job introduced with the first
  handlers. Remedy: one store first.
- **Oversized single team**, or a split by headcount only, or boundaries treated as
  permanent. Remedy: split by contexts, balanced by competency; revisit.
- **Lost events repaired by hand at scale**, or a **premature broker**, or **unbounded
  outbox/inbox tables**. Remedy: outbox/inbox with cleanup; broker only on volume or pain.

## Stage 3 pitfalls

- Migration without a P&L; optimising the wrong tier; sizing from averages.
- Scaling before indexing; skewed partition keys (range or category); a store that cannot
  partition.
- Cache first, or caching volatile data, or no TTL, invalidation or rebuild path.
- Scaling the whole app for one hot module; redeploying everything for one module.
- Copy-pasted plumbing across services; an unpinned shared package; domain logic in the
  shared package.
- Direct HTTP between units; an in-memory bus used across processes after a split
  (`MSG-DUAL-WRITE`, `MSG-NO-IDEMPOTENCY` become relevant only now: an external broker
  between deployment units).

## Stage 4 pitfalls

- "Ifology": entities or scripts full of conditionals (`DOM-COMPLEX-METHOD`).
- Scattered state changes: several per-operation services mutating one object
  (`DOM-ANEMIC`, only meaningful for modules marked `complex`; never for CRUD modules).
- Primitive obsession for email, national ids, codes (`DOM-PRIMITIVE-SENSITIVE`).
- One use case saving several aggregates (`DOM-MULTI-AGGREGATE-TX`).
- Children mutated directly instead of through the root; present-tense event names.
- Drawing the design-level board over the Big Picture or Process boards.

## Pragmatism challenges to ask before any proposal

- Is this driven by our drivers and numbers, or by a talk or another company's story?
- What problem do we have **today** that this solves, measured how?
- What does it cost per month, as a share of the running cost?
- Can the database alone serve these reads? Have indexes and queries been reviewed?
- What would a simpler setup cost, and when would we revisit?
- Which other driver absorbs the change: scope, date, infra or quality?

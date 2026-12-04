# When a module deserves a Domain Model

The book chooses patterns **per module** and only after real usage data exists. Uniform
patterns are fine in the first release; from Stage 2 on, each module gets the pattern its
complexity justifies. The Domain Model arrives at Stage 4, for the module whose business
logic explodes.

## The per-module pattern ladder

| Module complexity | Pattern | Shape | Move up when |
|---|---|---|---|
| `crud` — create/read/update/delete, at most a trivial check (reporting: caller must be an administrator) | **Transaction Script** | one procedure per business transaction; SQL or a thin ORM, even straight from the endpoint; no layers | guards and side actions pile up |
| `complicated` — endpoints with many rules guarding writes; reads worth optimising separately | **CQRS on one database** | commands + handlers own load → checks → domain call → save; queries + handlers return data (plain SQL is fine); endpoints only dispatch | the write side keeps growing rules, state transitions and cross-checks |
| `complex` — rules, transitions and invariants multiply; regulation keeps adding more | **Domain Model** (aggregates, entities, value objects, domain events) | behaviour lives with the data inside aggregates; handlers stay thin | (end of the ladder; split the context if it absorbs a different process) |

Notes:
- Transaction Script is **not** an anti-pattern. Rejecting it for CRUD modules (handlers,
  domain layer and repositories wrapping one SELECT) is the dogmatic mistake.
- CQRS does **not** need two databases. A second store is a possible later step, driven by
  measured read needs.
- Do not force four layers (API / Application / Infrastructure / Domain) on every module;
  layer only modules complex enough to benefit.
- Stage 1's default — behavioural entities whose methods check rules before changing
  state, called directly from endpoints — is fine until the entity becomes a God class.

## Transaction Script tipping point (book illustration)

Fine: one lookup, one guard, one write. Time to switch: a script that returns not-found,
then conflict for a date in the past, then conflict for an already scheduled slot, then
five more checks, an insurance check and three extra actions. It is hard to read, to
change and above all to test. This is an illustration, not a threshold; the plugin's
`DOM-COMPLEX-METHOD` uses 8 conditionals per method as a configurable default.

## Stage-4 signals (the book's complexity triggers)

- Performance and cost are fine; growth slows.
- New external rules (regulation) land in one module.
- Entities or transaction scripts fill with conditionals and cross-checks ("ifology").
- Several services change the same object; callers can set state directly.
- Changing one rule breaks another; small changes get slow and expensive.
- The owning team raises maintainability concerns.

Tie-break (plugin addition): maintainability pain caused by **business-rule complexity in
one module** → Stage 4 for that module; caused by team size or code organisation → Stage 2.
Different modules may sit in different stages.

## Smells and what they mean

| Smell | Signal in code | Remedy |
|---|---|---|
| Ifology / God entity | many `if`/`elif` per method; entity size growing in git history | Design Level ES → aggregate → Domain Model |
| Scattered state changes (anemic model in a complex module) | several `*Service`/`*Handler` classes assigning the same class's attributes; public setters; separate validator classes | aggregate root with guarded methods |
| Primitive obsession | `email: str`, `ssn: str`, `drugs: list[str]`; duplicated format checks | value objects |
| Identity confusion | an individually updated class without an id; a value-like class whose equality includes a UUID | entity = identity; value object = values |
| Multi-aggregate transaction | one handler saves two or more repositories in one unit of work | redraw the boundaries |
| Child mutated directly | ORM updates on child tables bypassing the root | change state only through root methods |
| Present-tense events | `ScheduleAppointmentEvent`, `PrescriptionPrepare` | past tense: `PrescriptionPrepared` |

The plugin maps these to `DOM-COMPLEX-METHOD`, `DOM-ANEMIC`, `DOM-PRIMITIVE-SENSITIVE` and
`DOM-MULTI-AGGREGATE-TX`. `DOM-ANEMIC` fires only for modules marked `complex`; with
unknown complexity it is informational, and it never fires for `crud`.

## Questions before deciding

- Which regulations or process changes are coming, and which module absorbs them?
- Are entities growing in fields and conditionals? Do several services change the same
  object? Can callers set state directly?
- Does changing one rule break another? Is the team voicing maintainability worries?
- For each transition: which actor, which command, which rules, which resulting event?
- What must stay consistent within one transaction? That defines the aggregate.
- Which concepts have identity, which are pure values, which primitives hide format rules?

If most answers are "no", the module is not complex yet: recommend Transaction Script or
CQRS and set `complexity` accordingly instead of building a Domain Model.

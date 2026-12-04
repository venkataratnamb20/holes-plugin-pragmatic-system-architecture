# Module boundaries and public APIs

A **modular monolith** runs as one process while its code is split into highly cohesive
modules (a package, namespace, project or folder, depending on the platform). Internals
stay hidden; modules cooperate through public APIs and events.

## 1. Where module boundaries come from

| Option | When |
|---|---|
| One module per **bounded context** | default for greenfield: the canvases already list each context's inbound commands/queries and outbound events |
| One module per subdomain | when contexts are not yet defined |
| One module per process | very process-centric systems |
| Task-based modules | technical products (an algorithm library: Sorting, Searching); a new task gets a new module |

Adjust the default: merge closely related contexts, split a large or complex one, or bend
to technical and team constraints — and write the reason down.

Procedure (from contexts):
1. Take the context list and canvases (`docs/architecture/domain/`).
2. Create one module per context, named in the business's words.
3. Merge or split for cohesion, team or technical reasons.
4. Per module define its public API, the public events it publishes and consumes, its
   private events and its schema.
5. Choose an inter-module style per dependency (facade, gateway, events) — never HTTP.

## 2. Public API vs internals

Ways for module A to use module B, from tightest to loosest:

| Style | Coupling | Note |
|---|---|---|
| Direct reference to B's classes | tight, full access to internals | leads to spaghetti; avoid |
| **Public API facade** | reference only to exposed methods | internals protected; caller still knows B exists |
| Gateway to B | caller depends only on the gateway | more flexible, one more layer to understand |
| **Events** | loose | in-memory first, broker later |
| Combination | — | facade where an answer is needed now, events elsewhere |

The facade is an in-process interface: plain method calls by reference, not REST.

What belongs in the public part of a module:
- the facade (`api.py`, `index.ts` barrel, `*Api` interface, `*.Contracts` project);
- request/response DTOs of the facade;
- **integration events** (public events) other modules may consume.

What stays internal: entities, aggregates, repositories, ORM mappings, private (domain)
events, handlers, validators, infrastructure.

## 3. Private vs public events

- **Private (domain) event**: stays inside the module (coordination, audit). Book example:
  *Drug prescribed* audited inside Drug Prescription.
- **Public (integration) event**: published for other modules. Book example: *Treatment
  completed* lets Invoicing bill the patient.
- Never let another module handle a type from your `domain/events`; publish a separate
  integration event from the contracts package. Signals of leaking: a handler in module B
  importing `a.domain.events`, MediatR handlers of another module's domain event, Spring
  `@EventListener` on another module's domain class.

## 4. Allowed dependencies

- Derive them from the context map: a downstream context may depend on its upstream's
  public API; events flowing to a consumer make the consumer depend on the publisher's
  contracts.
- No cycles. Break one by inverting through events, introducing a gateway, or merging the
  two modules if they are really one context.
- Building Blocks are a sink: every module may use them, they depend on no module.

## 5. Signals of broken boundaries (language examples)

- **Python**: `from app.modules.invoicing.domain.models import Invoice` inside
  `app/modules/appointments/`; imports of `_private` names; any subpackage other than the
  allowed `api`/`contracts`.
- **TypeScript**: deep imports past the barrel (`@app/invoicing/src/domain/...`,
  `../../invoicing/internal/...`); no `exports` map in the module's `package.json`; NestJS
  injecting a provider the other module does not export; `TypeOrmModule.forFeature` with
  another module's entity.
- **Java**: `com.acme.appointments` importing `com.acme.invoicing.internal|domain|infrastructure`;
  internal classes declared `public`; `module-info.java` exporting internal packages.
- **C#**: a `ProjectReference` to `Invoicing.Core`/`.Infrastructure` instead of
  `Invoicing.Contracts`; `InternalsVisibleTo` granted to sibling modules; `using
  X.Modules.Invoicing.Domain` from another module.

The plugin reports these as `MOD-INTERNAL-IMPORT`, `MOD-UNDECLARED-DEP` and `MOD-CYCLE`.

## 6. External entry point

- **Direct**: each module exposes its own HTTP endpoints in the one deployable.
- **API gateway**: one entry with routing, authorization and rate limiting; costs an extra
  component to deploy, host and pay for. Choose it for a driver (central auth, rate
  limits), not by default.

## 7. Legacy: modularise, do not rewrite

The author saw rewrites fail consistently: they miss grey zones outside the app, process
details and accumulated knowledge. In about 99 % of cases he prefers behavioural
decomposition, tactical forking or a strangler fig:
1. Find the simplest process (fewest inbound references, smallest table footprint).
2. Extract it into one or more cohesive modules with their own API and data.
3. Repeat. A parallel `v2/` growing with no routing facade is the big-bang smell.

## 8. Questions

- Does every bounded context map to a module? What does each module expose?
- Is each event private or public? Who consumes it?
- Any cross-schema queries or tables shared by several modules?
- Are instances stateless (no in-memory sessions, no local-disk state)?
- What is the simplest process to carve out first, and why does anyone propose a rewrite?

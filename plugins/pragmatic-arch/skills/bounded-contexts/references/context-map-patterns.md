# Context map: directions and patterns

A **context map** shows all bounded contexts and external systems with the direction of
dependency and the integration pattern on each relation — like countries with borders,
languages, regulations and trade. A pile of canvases is not a map.

## 1. Upstream or downstream?

Ask: who is the provider and source of truth, and who depends on it? Direction of calls
does not decide it.

Book example: Drug Prescription queries guidelines from, and sends prescription copies to,
the national prescription registry. The registry is still **upstream**: it owns the
guidelines and mandates registration; Drug Prescription is downstream.

Upstream influences downstream, not the reverse; influence covers schedule and
responsiveness, not only the model.

## 2. Team relationships

- **Mutually dependent** — both must be delivered together.
- **Free** — no organisational or technical link.
- **Upstream/downstream** — one side affects the other one-way.

## 3. Pattern catalogue

| Pattern | Side | Meaning | Use when |
|---|---|---|---|
| Open Host Service (OHS) | upstream | a defined set of services any consumer can integrate with | many consumers through a public API (a registry used by thousands); or an upstream that must change internally while keeping its data easy to consume (book) |
| Published Language (PL) | upstream (often with OHS) | a documented shared exchange language (iCalendar, vCard) | standard interchange formats |
| Conformist (CF) | downstream | adopts the upstream model untranslated, coupling its own domain model to it | both sides under your control and the upstream exposes a stable OHS (book: Patient Treatment ← Medical Records Management); or regulation forbids translation |
| Anticorruption Layer (ACL) | downstream | a translation layer; only the adapter knows the foreign model | upstream model is messy, too complex or speaks another language — especially legacy and third-party systems (book) |
| Customer/Supplier | both | downstream is the customer; its needs feed upstream planning | internal teams where the upstream is willing to plan for consumers (added) |
| Partnership | symmetric | teams co-plan development and jointly manage the integration | teams that succeed or fail together (added) |
| Shared Kernel (SK) | symmetric | a shared subset of model, code, maybe schema; mutual dependency (often should be a partnership) | only a small, stable, jointly owned core (added) |
| Separate Ways (SW) | none | no connection; each side builds its own | integration costs more than it brings (added) |
| Big Ball of Mud (BBoM) | region | a zone of mixed models and inconsistent boundaries | mark legacy mess and fence it so it does not spread |

"(book)" = applied guidance in the book; "(added)" = usage notes from the DDD Crew context
mapping cheat sheet, which the book recommends as the full reference.

Overall spectrum: from tight integration (shared kernel, partnership) to separate ways,
chosen by the system's needs and the team set-up.

## 4. Special cases

- **Forced conformity.** Regulation may require storing external data in its original
  format; translation is then impossible. Accept the conformist relation and record the
  reason in the relation's `translation_exempt_reason` (otherwise the validator reports
  `CTX-CONFORMIST-FOREIGN`).
- **Gateway ("fake") context.** In larger systems, one extra context alone talks to legacy
  or external systems and acts as a shared ACL for everyone, instead of one ACL per
  context.
- **Consuming a foreign model directly** — vendor SDK or external DTO types inside a
  context's domain code, external field names in entities, many modules importing the same
  external client — calls for an ACL or a gateway context unless regulation forbids it.

## 5. Procedure

1. List all contexts and external systems.
2. Per context, read the canvas inbound/outbound lists; list interactions per collaborator.
3. Decide upstream/downstream per pair (section 1); draw lines labelled U and D.
4. Annotate each context: classification and value label, complexity
   (simple/complicated/complex), and the knowledge questions it answers.
5. Choose patterns per side (section 3); consider a gateway context.
6. Repeat until the system is covered; keep assumptions and open questions visible.

Questions per pair: who is the source of truth? Many consumers with a public API (OHS)?
A standard format (PL)? A clean, stable, internal upstream (Conformist) or a messy,
legacy, third-party one (ACL)? Does regulation forbid translation? Should a gateway shield
everyone from the legacy system? What questions can each context answer?

## 6. Book case map

| Upstream | Downstream | Patterns | Why |
|---|---|---|---|
| National prescription registry (external) | Drug Prescription | OHS → ACL | public API used by thousands; messy model |
| Medical Records Management | Patient Treatment | OHS → Conformist | both internal; upstream stays free to change internally behind a stable service |

Context descriptions on the map: Drug Prescription — supporting, complicated, compliance;
Patient Treatment — core, complex, revenue; Medical Records Management — generic, simple,
informative.

## 7. From map to code

- Every downstream → upstream relation becomes an allowed module dependency
  (`allowed_deps` of the downstream module); anything not on the map is a leak.
- ACL and gateway contexts become explicit adapter code at the module edge; the
  `modular-monolith` skill keeps foreign types out of module internals.
- Shared kernel code lives in one jointly owned package, never in Building Blocks.

# Tactical building blocks

The Domain Model pattern (Fowler): domain objects carry both data and behaviour. Tactical
DDD gives it shape with value objects, entities, aggregates, domain events and
repositories.

## Value object

- No identity; equal when all values are equal.
- Immutable: "changing" it means creating a new one.
- Self-validating: the constructor rejects invalid input, so an invalid instance cannot
  exist. No external services inside; parsing and conversion helpers are fine.
- Book examples: Drug, Diagnosis, PatientName, PatientEmail, SocialSecurityNumber (a
  country-specific digit format; malformed input is rejected), date types.
- Cures **primitive obsession**: concepts held as raw `str`/`int` force every caller to
  repeat the validation.

## Entity

- Has a unique identity that persists across time and state changes; mutable.
- Equality by identity, not by values.
- Fields are preferably value objects.
- Book examples: Patient, Doctor.
- Identity confusion is a smell: an individually updated class with no id should be an
  entity; a value-like class whose equality includes a UUID should be a value object.

## Aggregate and aggregate root

- A cluster of entities and value objects with its own identity and rules.
- The **root** entity is the only public interface. Inner entities are reachable and
  changeable only through root methods.
- It is the atomic transaction boundary: all changes commit, or none do.
- Root methods are intention-revealing (`provide`, `cancel`, `enroll`), check invariants
  first, then change state, then record a domain event.
- **One use case changes one aggregate.** Cross-aggregate consistency is eventual, through
  domain events handled in separate transactions.
- Keep aggregates small: as large as the invariants require, no larger.

## Domain event

- A past-tense fact raised inside an aggregate method (`PrescriptionPrepared`).
- It mirrors the business events found in Event Storming.
- Uses: store it in the module database (history, audit), trigger actions inside the
  module, or notify other modules and external systems.
- Inside a module it is a private event. When another module needs it, publish a separate
  **integration event** from the module's public contracts (and use an outbox when the
  transport is out of process).

## Repository

- One per aggregate root, loading and saving the whole aggregate.
- Interface in the module's domain or application code; implementation in infrastructure
  (ORM, SQL). Never a repository per inner entity.

## Application service / handler

The book's flow per use case:
1. load the aggregate from its repository;
2. not found → 404;
3. call **one** root method (it enforces the invariants);
4. save;
5. return success (200 or 204); publish the pending events after the commit.

The handler holds no business rules. If it needs to touch two aggregates, revisit the
boundaries.

## Aggregate card template (`docs/architecture/domain/<module>-aggregates.md`)

```markdown
## Aggregate: Prescription

- Root and identity: Prescription (PrescriptionId, unique registration number; never deleted)
- Inner entities: PrescribedDrug
- Value objects: Drug, Diagnosis, PatientName, PatientEmail, SocialSecurityNumber
- Transaction boundary: one prescription
- Repository: PrescriptionRepository

| Method | Guards (invariants) | Resulting state | Event |
|---|---|---|---|
| prepare | doctor and patient given | Draft | PrescriptionPrepared |
| add_drug | preparing doctor only; status Draft; ≤ 10 drugs; no adverse interaction | drug added | DrugAdded |
| provide | status Draft; valid insurance | Provided | PrescriptionProvided |
| cancel | issuing doctor; within 1 hour of provision | Cancelled | PrescriptionCancelled |

Invariant tests: one per guard (see invariant-tests.md).
```

## Domain event catalogue

| Event | Raised by | Payload | Consumers | Persisted |
|---|---|---|---|---|
| PrescriptionProvided | Prescription.provide | prescription id, patient id, drugs | Invoicing (integration event), registry copy job | yes |

## Rules of thumb

- Name events in the past tense.
- One use case touches one aggregate.
- Steps with no state change can live in the frontend.
- Invariants become unit tests that need no database.
- Keep framework annotations out of the domain where the stack allows; map in
  infrastructure.

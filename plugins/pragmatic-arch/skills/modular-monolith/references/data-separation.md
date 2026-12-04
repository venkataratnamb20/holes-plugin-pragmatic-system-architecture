# Data separation per module

## Options, in increasing isolation

| Option | Verdict |
|---|---|
| One shared database without boundaries | the big-ball-of-mud path: tables reference each other freely, one ever-growing table ends up named after three modules — avoid |
| **One database, one schema per module** | the default from day one |
| One database per module on the same server instance | when a module's growth or load demands it; can later move to its own instance |
| Separate database servers per module | only with a proven need (usually after extraction) |

Rule: **split data logically from the start**; cross-schema access then needs an explicit
schema name, which keeps boundaries visible. **Do not separate databases until it is
really needed.**

## Stage-1 setup (book)

1. One relational database with one schema per module.
2. One connection-string key per module, all pointing at the same database at first.
3. To move a module to its own database later, change only its connection string.

Example (`settings`):

```json
{
  "ConnectionStrings": {
    "AppointmentScheduling": "Host=db;Database=clinic;Search Path=appointment_scheduling",
    "PatientTreatment": "Host=db;Database=clinic;Search Path=patient_treatment",
    "Invoicing": "Host=db;Database=clinic;Search Path=invoicing"
  }
}
```

The book's ADR for this decision lists pros (no data entanglement; schemas can move to
separate databases and scale individually) and cons (schema maintenance and migration
effort; harder cross-module aggregation), and rejects a database per module as too
complex for the start and the forecast traffic.

## Gradual migration

1. Start with a schema per module.
2. Monitor growth and load per module.
3. Move the fastest-growing or busiest module to its own database on the same instance;
   tune it for reads or writes.
4. Repeat as needed; an own database can later move to its own instance.
5. Record each move as an ADR.

## Ownership rules

- Each table belongs to exactly one module; only that module's code maps or queries it.
- No foreign keys across schemas; reference other modules' data by id only.
- Cross-module data flows through the owner's public API (query) or its integration
  events (the consumer keeps its own copy of what it needs).
- One ORM context/session/entity manager per module; never one context holding every
  module's entities.

## Signals of data spaghetti

- One table mapped or queried by repositories of two or more modules.
- Cross-schema foreign keys: SQL `REFERENCES other_schema.t`; SQLAlchemy
  `ForeignKey("invoicing.invoices.id")` in another module's model; Django `ForeignKey`
  across apps; JPA `@ManyToOne` to another module's `@Entity`; EF Core navigation to
  another module's entity; Prisma `@relation` across `@@schema` groups; TypeORM
  `@ManyToOne(() => OtherEntity)`.
- No schema declared anywhere (SQLAlchemy `__table_args__ = {"schema": ...}`, JPA
  `@Table(schema = ...)`, EF `HasDefaultSchema`, TypeORM `@Entity({schema})` all missing;
  everything in `public`/`dbo`).
- Raw SQL in module A naming `b_schema.` objects.
- Table names concatenating nouns of several domains.

The plugin reports these as `DB-SHARED-TABLE`, `DB-CROSS-MODULE-QUERY`,
`DB-SHARED-CONNECTION` and `DB-NO-SCHEMA-PER-MODULE`.

## Declaring a schema per module (stack snippets)

```python
# SQLAlchemy: every model of the module inherits a base bound to its schema
class InvoicingBase(DeclarativeBase):
    metadata = MetaData(schema="invoicing")
```

```java
// JPA
@Entity
@Table(name = "invoices", schema = "invoicing")
class Invoice { /* ... */ }
```

```csharp
// EF Core: one DbContext per module
protected override void OnModelCreating(ModelBuilder b) => b.HasDefaultSchema("invoicing");
```

```typescript
// TypeORM
@Entity({ name: "invoices", schema: "invoicing" })
export class Invoice { /* ... */ }
```

Migrations: one migration history per module (per schema), so modules evolve their data
independently and a later database split is a configuration change.

## Reporting across modules

Options: a third-party reporting tool; reports inside each module; a dedicated Reporting
module. The book's Stage-2 choice: a **Reporting module** as its own project using
Transaction Script with **parameterised SQL** (its only check is the administrator role),
switching to a third-party tool once the number of reports grows. A read-only reporting
module is the one place where reading other schemas is acceptable; make it explicit in
the config (`allowed_deps`) and the ADR.

## Premature separation

A separate database per module, or an outbox, at MVP load is a pitfall: schemas plus
connection strings give the same option value at a fraction of the cost. Measure first.

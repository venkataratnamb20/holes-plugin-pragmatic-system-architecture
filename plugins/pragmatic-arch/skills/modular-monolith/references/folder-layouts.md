# Folder layouts per stage

Paraphrased from the book's figures (the book's case uses C#); per-stack variants are
plugin translations. Root-level technical folders (`Controllers/`, `Services/`,
`Repositories/`) appear nowhere: business modules first, processes inside.

## Stage 1 — one project, modules as folders, process slices

```
App/                                  # the single production project
  AppointmentScheduling/              # module = bounded context, own DB schema
    ScheduleAppointment/              # one folder per business process (vertical slice)
      ScheduleAppointmentEndpoint     # whole workflow: load, 404, call entity, save, 204
      ScheduleAppointmentRequest
      CannotBeScheduledWithoutValidInsurance   # business rule
    ConfirmAppointment/
    Appointment                       # shared within the module: behavioural entity
    AppointmentSchedulingPersistence  # module persistence (its schema)
  PatientTreatment/  DrugPrescription/  Invoicing/  MedicalRecordsManagement/
  BuildingBlocks/                     # technical only: ErrorHandling/, EndpointFiltering/, validation
architecture-decision-log/            # next to the source, from day one
tests/ArchitectureTests/              # one test per structural rule, run in CI
```

## Stage 2 — several projects, still one process

Extract the most problematic modules first (complex or most used), one at a time; create
new modules directly as projects; Main registers and runs everything.

```
Main/                                 # composition root: registers all modules, starts the app
  AppointmentScheduling/  Invoicing/  MedicalRecordsManagement/   # still folders
PatientTreatment/      (project)      # extracted; CQRS commands/queries/handlers
DrugPrescription/      (project)      # extracted; slices unchanged
BuildingBlocks/        (project)      # referenced by Main and every module; breaks the cycle
Reporting/             (project)      # new; Transaction Script, parameterised SQL
```

Allowed project references: Main → modules; Main and modules → BuildingBlocks;
BuildingBlocks → nothing module-specific. The graph is acyclic and BuildingBlocks is a sink.
With careful initial modularisation, one extraction took about a few days for two people.

Optional layered module (complex modules only): `<Module>.Api`, `<Module>.Application`,
`<Module>.Infrastructure`, `<Module>.Core` (or `.Domain`).

## Stage 3 — after extracting a deployment unit

The extracted module leaves the monolith entirely (the monolith keeps no knowledge of it);
Building Blocks become a **versioned package** referenced by both units; cross-unit async
messages go through a broker with outbox/inbox; no direct HTTP between units except
critical, immediate-answer calls.

## Per-stack translations (Stage 1 shape)

### Python

```
src/app/
  modules/
    appointment_scheduling/
      __init__.py
      api.py                    # public facade (functions/classes other modules may call)
      contracts/events.py       # public integration events
      schedule_appointment/     # process slice: endpoint.py, request.py, rules.py
      appointment.py            # module entity
      persistence.py            # SQLAlchemy models with schema="appointment_scheduling"
    patient_treatment/ ...
  building_blocks/              # errors.py, validation.py, endpoint_filters.py
  main.py                       # composition root (FastAPI/Django app, registers routers)
tests/architecture/test_boundaries.py   # or an import-linter contract in pyproject.toml
```
Stage 2: each extracted module becomes its own distribution package (`packages/<module>/`
with its own `pyproject.toml`), `building_blocks` too.

### TypeScript (Node, NestJS or Nx)

```
src/modules/
  appointment-scheduling/
    index.ts                    # barrel: the only importable entry (facade + contracts)
    contracts/                  # integration events, DTOs
    schedule-appointment/       # slice: controller, request, rules
    appointment.entity.ts
  patient-treatment/ ...
src/building-blocks/
src/main.ts
```
Stage 2 with Nx: `libs/<module>/` per module with `project.json` tags
(`scope:<module>`, `type:feature|contracts|building-blocks`); `apps/api` is Main.

### Java (Spring)

```
src/main/java/com/acme/clinic/
  appointmentscheduling/        # top-level package = module (Spring Modulith convention)
    AppointmentSchedulingApi.java      # public facade
    events/AppointmentScheduled.java   # public integration event (named interface)
    internal/                   # everything else, package-private where possible
  patienttreatment/ ...
  buildingblocks/
  ClinicApplication.java
```
Stage 2: Maven/Gradle modules per extracted module plus `building-blocks`; the app module
is Main.

### C# / .NET

```
src/
  Clinic.Api/                         # Main: registers modules
  Modules/
    AppointmentScheduling/            # Stage 1 folders inside Clinic.Api, or Stage 2 projects:
      Clinic.Modules.AppointmentScheduling/            # internal types
      Clinic.Modules.AppointmentScheduling.Contracts/  # public API + integration events
  BuildingBlocks/Clinic.BuildingBlocks/
tests/Clinic.ArchitectureTests/
```
Module internals are `internal`; other modules reference only `*.Contracts` projects; no
`InternalsVisibleTo` between siblings.

## Matching `.pragmatic-arch.json` paths

| Stack | `paths` | `public` (relative to module root) |
|---|---|---|
| Python | `src/app/modules/appointment_scheduling/**` | `api.py`, `contracts/**`, `__init__.py` |
| TypeScript | `src/modules/appointment-scheduling/**` | `index.ts`, `contracts/**` |
| Java | `src/main/java/com/acme/clinic/appointmentscheduling/**` | `*Api.java`, `events/**` |
| .NET | `src/Modules/AppointmentScheduling/**` | `Clinic.Modules.AppointmentScheduling.Contracts/**` |

## Smells

- Top-level `controllers/ services/ repositories/ models/` with no business modules
  (`MOD-TECHNICAL-LAYER-ROOT`); every feature commit touches all of them.
- Department-named folders (`sales/`, `backoffice/`) instead of capabilities.
- A shared folder inside Main after extraction (cycle).
- Everyone committing to one project with 10+ developers (merge conflicts, all-hands
  agreement for package upgrades) → Stage-2 extraction.

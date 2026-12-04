# YardLink: expected architecture outcomes (answer key)

This is what a competent architect should conclude from `BRIEF.md`. Wording may differ; the scoring
items with ids and tolerances are in `GROUND_TRUTH.yaml`. Numbers are rounded; any answer within the
stated tolerance counts.

## 1. Architectural drivers

**Key functional requirements** (the flows that shape the architecture)

| Id | Requirement | Why it is architecturally significant |
|---|---|---|
| FR-1 | Search machines by type, location and date with *real* availability (calendar + telematics) | Read-heavy, peak-sensitive, merges own data with external telemetry |
| FR-2 | Book machine + delivery slot as one transaction (incl. deposit hold, contract signature, credit check above EUR 5,000) | Touches 4 third parties; consistency across them |
| FR-3 | Hand-over / return inspection with photos, offline-tolerant mobile capture | Large binary volume, bad connectivity, legal evidence |
| FR-4 | Monthly consolidated invoice per customer as e-invoice (XRechnung), supplier payouts | Money, retention, tamper evidence |
| FR-5 | Supplier listing management (prices, blackout dates) | Writes in the evening, feeds FR-1 |

**Quality attributes** (ranked)

1. **Availability during working hours** (Mon-Sat 06:00-20:00), especially the Monday 06:00-09:00 peak.
2. **Durability / integrity of evidence**: confirmed bookings, signed contracts, inspection photos, invoices (RPO near zero, tamper-evident, 10-year / 3-year retention).
3. **Time to market**: live bookings at the fair in 7 months.
4. **Security and privacy**: multi-tenant B2B data isolation, GDPR (driver and foreman locations), PCI scope kept minimal.
5. **Scalability to year-3 numbers** without a rewrite (mostly storage and telemetry growth, not request rate).
6. **Cost**: EUR 6k/month infra in year 1, EUR 15k/month in year 3.
7. **Operability by a small team**: 6 engineers, no SRE, no Kubernetes experience.

**Constraints**: team of 6 Python/Django engineers + part-time DevOps; EU data residency (Frankfurt);
7-month deadline; seed budget; German retention law; XRechnung for public customers; PayRail hosted
fields (card data never touches YardLink).

**Assumptions to validate**: bookings spread over 300 working days/year; telematics boxes report only
while machines work (upper bound used below); Monday share and spring factor apply to search traffic as
well as bookings.

## 2. Business domain

**Event Storming (big-picture) key events**: `MachineListed`, `AvailabilityChanged`,
`TelemetryReceived`, `BookingRequested`, `CreditCheckPassed`/`Failed`, `DepositHeld`,
`ContractSigned`, `BookingConfirmed`, `DeliveryScheduled`, `MachineHandedOver`,
`InspectionRecorded`, `MachineReturned`, `DamageReported`, `DisputeOpened`/`Resolved`,
`InvoiceIssued`, `PayoutSent`.

**Subdomains and classification**

| Subdomain | Type | Build / buy |
|---|---|---|
| Availability and booking (matching demand to really-idle machines) | **Core** | Build |
| Inspection and damage evidence (photos + telematics engine hours, disputes) | **Core** | Build |
| Delivery-slot planning (machine + low-loader in one booking) | Core (accept: supporting) | Build on MapGrid |
| Listings and pricing (catalog, blackout dates) | Supporting | Build, simple CRUD |
| Telemetry ingestion (FleetBridge polling, normalisation) | Supporting | Build thin adapter |
| Company onboarding / KYB / credit limits | Supporting | Build workflow, buy KreditKompass |
| Consolidated invoicing and e-invoicing | Supporting | Build aggregation, buy/library for XRechnung |
| Payments, deposit holds, payouts | **Generic** | **Buy (PayRail)** |
| Identity and access (SSO for companies) | Generic | Buy (managed IdP) |
| E-signature | Generic | Buy (InkPoint) |
| Notifications (SMS, e-mail, push) | Generic | Buy (TextPort + mail provider) |

**Candidate bounded contexts**: Listings, Booking, Telemetry, Logistics (delivery), Inspection and
Disputes, Billing (invoicing + payment integration), Accounts (companies, users, credit limits),
Notifications.

## 3. Environment, SLA and scale estimates

Assumptions: working day = 14 h = 50,400 s; Monday window 06:00-09:00 = 10,800 s; 300 working
days/year.

### Request rates

| Quantity | Formula | Year 1 | Year 3 |
|---|---|---|---|
| Bookings/s, average | bookings_per_day / 50,400 | 0.016 | 0.10 |
| Bookings/s, spring Monday peak | bookings_per_day x 0.6 / 10,800 x 2.5 | 0.11 | **0.69** |
| API read calls/day | bookings_per_day x 40 views x 5 calls | 160,000 | 1,000,000 |
| API RPS, average | calls_per_day / 50,400 | 3.2 | **19.8** |
| API RPS, Monday peak | calls_per_day x 0.6 / 10,800 | 8.9 | 55.6 |
| API RPS, spring Monday peak | Monday peak x 2.5 | 22 | **139** |
| Design target (2x headroom) | spring Monday peak x 2 | ~45 | **~280** |

Conclusion: request rates are modest. A single, horizontally scaled application tier with one primary
PostgreSQL (plus a read replica later) handles year 3 comfortably. Scale is **not** an argument for
microservices.

### Telemetry

| Quantity | Formula | Year 1 | Year 3 |
|---|---|---|---|
| Machines with telematics | machines x 0.4 | 10,000 | 48,000 |
| Reports/day (upper bound) | machines_tel x (60/5) x 10 h | 1.2 M | **5.76 M** |
| Ingest rate | reports_per_day / 36,000 s | 33 msg/s | **160 msg/s** |
| Raw storage/day | reports x 200 B | 0.24 GB | 1.15 GB |
| Raw storage/year | per day x 300 | 72 GB | **~346 GB** (x~2 with indexes) |
| Catch-up after a 4 h FleetBridge outage | 160 msg/s x 14,400 s | | 2.3 M reports; draining in 1 h needs ~800 msg/s |

Telemetry has a very different load profile and a 99.5 % upstream: isolate its ingestion so it can
fall behind and catch up without hurting bookings. Use time-partitioned tables (or a time-series
extension) and downsample after e.g. 90 days.

### Binary and document storage

| Quantity | Formula | Year 1 | Year 3 |
|---|---|---|---|
| Inspection photos/day | bookings x 2 inspections x 10 photos x 2.5 MB | 40 GB | **250 GB** |
| Photos/year | per day x 300 | 12 TB | **75 TB** |
| Photos at steady state (3-year retention) | per year x 3 | 36 TB | **225 TB** |
| Average photo upload bandwidth | per day / 50,400 s | 0.8 MB/s | 5 MB/s (~40 Mbit/s; ~100 Mbit/s in spring) |
| Contracts + invoices/day | bookings x 400 KB | 0.32 GB | 2 GB |
| Contracts + invoices, 10-year retention | per day x 300 x 10 | ~1 TB | **~6 TB** |
| Booking rows/year | bookings x 2 KB x 300 | 0.5 GB | 3 GB |

Conclusion: **photo storage is the dominant cost driver**, not compute. Photos must go straight from
the phone to object storage via short-lived pre-signed URLs (never through the app servers), with
lifecycle tiering (infrequent access after ~30-90 days, archive after ~1 year, deletion after 3
years). Contracts and invoices go to object storage with object lock (WORM) for tamper evidence. The
relational data is tiny.

### Availability

| Quantity | Formula | Value |
|---|---|---|
| Downtime allowed by 99.99 % | 8,760 h x 0.0001 | 52.6 min/year |
| Composite SLA if every third party is called synchronously in the booking path | 0.9995 (own platform, managed multi-AZ) x 0.9995 (PayRail) x 0.999 (InkPoint) x 0.990 (KreditKompass) x 0.999 (MapGrid) | **~98.7 %** (~114 h/year) |
| Composite if only PayRail stays synchronous | 0.9995 x 0.9995 | ~99.90 % |
| Error budget for 99.9 % over working hours | 14 h x 26 days x 60 x 0.001 | ~22 min/month |

Conclusions:

- 99.99 % is neither achievable with these dependencies nor affordable for a 6-person team without an
  SRE. Propose an **SLO of 99.9 % for search and booking during working hours** (lower outside), with
  an error budget and alerting, and get the founder to agree.
- Take KreditKompass, InkPoint, MapGrid and TextPort **out of the synchronous booking path**: pre-check
  credit at onboarding and cache limits, sign contracts asynchronously (`BookingConfirmed` pending
  signature), compute delivery slots ahead, send SMS from a queue. Keep only the PayRail deposit hold
  synchronous, with a fallback state ("payment pending") and retry.
- **RPO about 0** for bookings, contracts, inspections and invoices (synchronous multi-AZ replication,
  point-in-time recovery, versioned object storage, cross-region backup copies). **RTO** of about 1 h
  for a zone or instance failure is realistic; region loss can be handled by restore from backup.

## 4. Deployment strategy

**Recommended: a modular monolith** (Django, which the team knows) deployed as one application on
managed containers (or the PaaS they already use), with a **separately deployed telemetry ingestion
worker** and Celery/SQS-style background workers that run the same codebase.

Reasons: one team of 6, 7-month deadline, no Kubernetes experience, modest request rates, strongly
connected core flows (booking + availability + delivery) that benefit from local transactions.
Telemetry is extracted from day one only because its load profile, upstream SLA (99.5 %) and failure
mode differ.

Module boundaries follow the bounded contexts above; each module owns its tables (schema per module in
one managed PostgreSQL with multi-AZ), exposes a facade, and does not read another module's tables.

**Communication**

- Commands and queries inside the monolith: in-process calls through module facades.
- Domain events (`BookingConfirmed`, `MachineReturned`, `InspectionRecorded`, ...) published through
  a **transactional outbox** to a managed queue; every consumer is idempotent and every queue has a
  **dead-letter queue** with alerting.
- All third-party calls except the PayRail deposit hold are asynchronous jobs with retries,
  exponential backoff and timeouts; webhooks from PayRail/InkPoint/FleetBridge are signature-verified
  and land in the same queue.

## 5. Release strategy

- Trunk-based development with **short-lived branches** (hours to 2 days), mandatory CI on every pull
  request, feature flags for unfinished features (the AI damage-detection idea stays behind a flag
  or out of scope).
- Continuous delivery to staging; production via **blue-green** (or rolling with health checks) on
  the container platform, so rollback is a traffic switch. Canary releases add little at year-1
  traffic (too few requests for a statistical signal) and can come later.
- **Backward compatibility**: expand-contract database migrations only; versioned API because old
  React Native app versions stay installed in the field; events are versioned.
- Deployment freeze on Monday 05:30-09:30 and extra care during the spring peak.

## 6. Testing strategy

- **Test pyramid** for the core (availability rules, booking state machine, pricing, invoice
  aggregation): many fast unit tests, fewer integration tests against a real PostgreSQL, a handful of
  end-to-end tests (book a machine, hand-over inspection with photo upload, monthly invoice).
- For integration-heavy modules (PayRail, InkPoint, KreditKompass, FleetBridge adapters) a
  **diamond-shaped** mix is fine: contract tests against sandboxes/fakes, plus webhook replay tests.
- **Load test** the spring-Monday profile: ~140 RPS reads + ~0.7 bookings/s, target 2x (~280 RPS).
- **Soak/stress test** telemetry ingestion at 160 msg/s and the catch-up scenario (~800 msg/s for an
  hour) to find the breaking point.
- Mobile tests for poor connectivity (offline capture and later upload of inspection photos).

## 7. Evolution

| Stage | When | What |
|---|---|---|
| 1. Simplicity | Now to the fair | Modular monolith, one database, managed services, minimal infra; ship. |
| 2. Maintainability | Team grows past ~8 engineers (year 2) | Enforce module boundaries automatically (import rules, no cross-schema access), contract tests, Architecture Decision Log kept current. |
| 3. Growth | Approaching year-3 numbers | Read replica and/or search index for listings, partitioned telemetry store, tiered photo storage, cost monitoring. |
| 4. Complexity | Several teams or international expansion | Extract modules with a clear independent reason (team ownership, scaling, release cadence) into services; consider multi-region. |

An **Architecture Decision Log** starts on day one with the ADRs below.

### First ADRs

1. ADR-001: Modular monolith (Django) plus a separately deployed telemetry ingestion worker.
2. ADR-002: One managed PostgreSQL (multi-AZ, PITR) with a schema per module; no cross-module table access.
3. ADR-003: Buy generic subdomains: PayRail for payments, deposit holds and payouts (no in-house split-and-payout), InkPoint for signatures, a managed identity provider.
4. ADR-004: Asynchronous integration through a transactional outbox, a managed queue with DLQs and idempotent consumers; only the deposit hold stays synchronous.
5. ADR-005: Photos and documents in EU object storage with pre-signed direct uploads, lifecycle tiering, object lock for contracts and invoices.
6. ADR-006: SLO of 99.9 % for search and booking during working hours instead of 99.99 %; error budget policy.
7. ADR-007: Trunk-based development, blue-green deployments, expand-contract migrations, versioned mobile API.

## 8. Security

- **Tenant isolation / IDOR**: every query for bookings, invoices, inspections and telemetry is
  scoped to the caller's company; object ids must not be guessable or trusted alone.
- **Pre-signed URLs** are short-lived and generated from server-side object keys; downloads never
  take a file path from the client.
- **DoS / scraping**: rate limits and authentication on search (supplier prices are commercially
  sensitive), bounded page sizes.
- **Unnecessary public endpoints**: the ops back-office lives behind SSO and is not exposed like the
  public API; least-privilege roles for ops staff (auditable access to driver data).
- **Personal data**: driver and foreman locations and phone numbers are encrypted at rest, kept only as
  long as needed, and never written to logs.
- **Payments**: PayRail hosted fields keep card data out of scope (PCI SAQ-A level).
- **Secrets** in a secrets manager; **supply chain**: pinned dependencies, automated vulnerability
  scanning, signed container images.
- **Webhooks** from PayRail, InkPoint and FleetBridge verified by signature.

## Recommendations a good architect must *not* make

- Microservices on Kubernetes from day one (team size, skills, deadline and load do not justify it).
- Building payment split-and-payout in-house (generic subdomain; regulatory burden for a 0.4 % fee).
- Accepting 99.99 % as the target.
- Event sourcing for all bookings as the default persistence model (an audit log or outbox events
  give "history" without the cost).
- Putting AI damage detection on the critical path for the fair.
- Routing photo uploads through the application servers.

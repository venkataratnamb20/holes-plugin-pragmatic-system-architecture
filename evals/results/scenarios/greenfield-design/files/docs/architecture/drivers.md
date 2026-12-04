# Architectural drivers: YardLink

Last reviewed: 2026-12-04 · Owner: architect (with CTO) · Sources: founder brief draft 3
(`BRIEF.md`), calculator runs recorded in `environment.md`.
Status of every driver below: **proposed** until the CEO and CTO confirm them in the first
architecture review. Nothing here was confirmed in an interview yet.

## Context

B2B marketplace for heavy construction equipment in Germany (launch region Bavaria): customers
(construction firms) book machines plus low-loader transport from rental yards (3 launch chains,
about 140 depots) and from other contractors. Revenue: 9 % commission per rental plus a delivery
margin. Year 1: 1,200 customer companies, 7,200 users, 25,000 machines, 800 bookings per working
day. Year 3: 8,000 companies, 48,000 users, 120,000 machines, 5,000 bookings per working day.
Hard deadline: live bookings at the Munich trade fair in 7 months.

## Functional requirements

| Id | Capability | Statement (what, not how) | Priority | Source |
|---|---|---|---|---|
| FR-1 | booking | A foreman or project manager finds a machine by type, location and dates and requests it together with its transport, from a phone on site. | must (fair) | brief |
| FR-2 | booking | A supplier's fleet manager confirms or declines each booking request. | must (fair) | brief |
| FR-3 | fleet | A fleet manager lists machines and sets prices and blackout dates. | must (fair) | brief |
| FR-4 | availability | Customers see whether a machine is really idle; machines with a telematics box show their reported location and engine hours. | must (fair) | brief |
| FR-5 | delivery | Transport is booked in a delivery slot with the machine; haulage drivers see their delivery jobs. | must (fair) | brief |
| FR-6 | inspection | A driver records a hand-over and a return inspection with photos that are time-stamped, geo-tagged and linked to engine hours. | must (fair) | brief |
| FR-7 | invoicing | Each customer company receives one monthly invoice across all suppliers as an e-invoice (XRechnung for public-sector customers), with credit notes when needed. | must (first month-end after the fair) | brief |
| FR-8 | payments | Customers pay by card or SEPA, deposits are held, and suppliers receive payouts net of commission and delivery margin. | must (fair) | brief |
| FR-9 | credit | A customer company's credit is checked before a booking above EUR 5,000 is confirmed. | must (fair) | brief |
| FR-10 | contracts | Each booking produces a rental contract that both parties sign electronically. | must (fair) | brief |
| FR-11 | notifications | Drivers and foremen receive SMS about delivery jobs and booking changes. | should | brief |
| FR-12 | back-office | The ops team looks up any company, booking or driver and handles onboarding, disputes and support. | must (fair) | ops team |
| FR-13 | disputes | A damage dispute is decided from the inspection evidence of hand-over and return. | should | brief |
| FR-14 | inspection | Damage on inspection photos is detected automatically. | deferred (see T-2) | investor |

## Business constraints

| Id | Sub-type | Statement | Measure | Source |
|---|---|---|---|---|
| BC-1 | time | Live bookings at the Munich construction-machinery fair; two launch partners' letters of intent depend on it; missing it costs at least a year. | live in production within 7 months (about 30 weeks) | CEO |
| BC-2 | resource | CTO plus 4 engineers (2 backend Python, 1 React/React Native, 1 junior full-stack) and a freelance DevOps engineer 2 days a week; about 15 engineers by end of year 2 if Series A closes. | 5 developers + 0.4 FTE DevOps at launch | brief |
| BC-3 | budget | Infrastructure after the EUR 100,000 AWS credits run out. | <= EUR 6,000 per month in year 1; <= EUR 15,000 per month in year 3 | CEO |
| BC-4 | budget | Seed round EUR 2.4 M, runway 20 months. | 20 months runway | CEO |
| BC-5 | regulation | GDPR: names, phone numbers and live locations of drivers and foremen; data stays in the EU. | EU region only (Frankfurt) | lawyers, customers |
| BC-6 | regulation | Invoices and rental contracts are kept for 10 years and must be tamper-evident (German tax law). | 10 years retention, alteration detectable | brief |
| BC-7 | regulation | Inspection photos are kept for 3 years after the rental (insurers). | 3 years after rental end | insurers |
| BC-8 | regulation | Public-sector customers require XRechnung e-invoices. | XRechnung for every public-sector invoice | brief |
| BC-9 | regulation | Card data never touches YardLink servers; PayRail's hosted payment fields are used. | no PAN on our systems | brief |
| BC-10 | market | Two large customers ask for ISO 27001 certification within 18 months. | certified by month 18 | sales |

## Technical constraints

| Id | Sub-type | Statement | Source |
|---|---|---|---|
| TC-1 | language | Backend in Python and Django: the CTO has 12 years of it, both backend engineers use Python, and a Django prototype exists. | team |
| TC-2 | platform | AWS, region eu-central-1 (Frankfurt): EUR 100,000 credits and the CTO led an AWS migration before. | CTO |
| TC-3 | infra | No one on the team has run Kubernetes in production; the CTO has run PostgreSQL and Celery for years. | team |
| TC-4 | compatibility | Integrate PayRail (payments, holds, payouts), InkPoint (e-signature), KreditKompass (credit), FleetBridge (telematics, polled REST), MapGrid (geocoding and routing), TextPort (SMS). | brief |
| TC-5 | platform | Customers and drivers use a React Native app on site with poor connectivity. | brief |

## Quality attributes

Availability figures: `pa sla downtime` and `pa sla composite` (365-day convention, see
`environment.md`). Business-hours figures use the formula
`(1 - A) x 312 days x 14 h` because no `pa` command takes a service window.

| Id | Sub-type | Statement | Measure | Verification | Key |
|---|---|---|---|---|---|
| QA-1 | availability | Search and booking work during operating hours, above all on Monday 06:00-09:00. The founder asked for 99.99 %; the composite of the providers' SLAs makes that unreachable (T-1). | >= 99.9 % per month, measured Mon-Sat 06:00-20:00 Europe/Berlin (about 21.8 min per month); no planned downtime Mon 06:00-09:00 | synthetic uptime check every minute on search and booking | yes |
| QA-2 | performance | Machine search and machine detail answer quickly on a phone at the Monday-morning peak in spring. | p95 <= 500 ms server-side at 22.2 RPS (year-1 spring Monday peak), load-tested at 27.8 RPS | load test before the fair; p95 dashboard | yes |
| QA-3 | reliability | No confirmed booking, signed contract or inspection photo is ever lost once the app has shown it as saved. | RPO 0 for acknowledged bookings, contracts and photos; restore of the database within 1 h (RTO) | monthly restore drill; upload acknowledgement only after durable storage | yes |
| QA-4 | simplicity | A five-developer team with 0.4 FTE DevOps and a 7-month deadline: fewest moving parts. | one application deployable plus one background-worker process type on managed AWS services; no self-operated cluster | architecture review per ADR | yes |
| QA-5 | scalability | The year-3 load is reached by adding instances and database capacity, not by rewriting. | 138.9 RPS spring Monday peak and 160 telematics records/s (year 3) with the same architecture | load test at the year-2 forecast before Series A scaling | no |
| QA-6 | usability | Inspections can be captured with no connectivity on site and are not lost. | 100 % of photos captured offline are uploaded within 15 min after connectivity returns; capture works with the app offline | E2E smoke test in flight mode; upload-lag metric | yes |
| QA-7 | security | Contracts and invoices are tamper-evident and card data stays out of scope. | 100 % of contracts and invoices stored write-once with a SHA-256 hash recorded at creation; 0 % of requests or logs carry card data | Object Lock configuration check; quarterly hash audit; log scan | no |
| QA-8 | maintainability | Features stay local to one business module so 5 developers (15 later) do not collide. | <= 1 module touched by a typical feature; 100 % of merges pass the module boundary checks in CI | import-linter in CI | no |
| QA-9 | cost-efficiency | Running cost stays inside the year-1 budget after the credits end. | infrastructure <= EUR 6,000 per month in year 1 with budget alerts at 50 / 80 / 100 % | AWS budget alerts; monthly cost review | yes |
| QA-10 | portability | Single cloud accepted (deliberately low priority). | 1 AWS region (eu-central-1) accepted for at least 18 months; no multi-cloud work | architecture review | no |

Lint notes (`pa drivers lint`, exit 0): two LOW `DRV-QA-NO-CONDITION` warnings kept on
purpose. QA-8's condition is "on every CI run of a merge"; QA-10 is a deliberately
deprioritised quality with no load condition.

## Key drivers

- **Deadline (BC-1):** a fixed fair date with two letters of intent attached. Everything that
  does not serve live bookings at the fair is deferred.
- **Simplicity (QA-4):** five developers, no Kubernetes experience (TC-3), DevOps two days a
  week (BC-2). The CTO knows Django, PostgreSQL and Celery (TC-1, TC-3).
- **Availability in operating hours (QA-1):** a foreman who cannot book on Monday morning calls
  his usual yard and is lost. Measured during operating hours, not around the clock.
- **Reliability of evidence (QA-3):** confirmed bookings, signed contracts and inspection photos
  are the evidence in disputes; losing one is called "a disaster" in the brief.
- **Cost-efficiency (QA-9, BC-3):** credits hide the real bill for the first year; the design
  must fit EUR 6,000 per month when they end.

## Couplings

- QA-1 and BC-1, BC-2, BC-3: 99.99 % would need multi-region failover and on-call staff; it would
  move the date or cut scope (T-1).
- QA-1 and TC-4: every third-party call left on the booking path multiplies into the
  availability; the prototype's synchronous chain computes to 97.77 %.
- FR-14 and BC-1: AI damage detection is extra scope against a fixed date (T-2).
- QA-3, BC-6, BC-7 and BC-3: write-once storage of photos and documents for 3 and 10 years is
  the largest storage cost (about 121.7 TB of photos by end of year 3, see `environment.md`).
- BC-10 (ISO 27001 in 18 months) and BC-2: certification work competes for the same people
  after the fair.

## Open questions and assumptions

| Item | Type | Owner | Due | Invalidating signal |
|---|---|---|---|---|
| Does the CEO accept QA-1 as 99.9 % in operating hours instead of 99.99 % around the clock? | question (T-1) | CEO | week 1 | decision recorded in T-1 |
| Average rental value per booking (to price a minute of downtime with `pa sla downtime-cost`) | question | CEO | week 2 | first month of bookings |
| Does every booking need a PayRail deposit hold at request time, or only card-paying and non-credit-checked customers? | question | CEO, PayRail | week 2 | PayRail contract terms |
| May a booking above EUR 5,000 wait as "pending credit check" when KreditKompass is down? | question | CEO, finance | week 2 | insurer or credit-policy rule |
| Monday volume equals an average day; 60 % of it in 06:00-09:00 | assumption | CEO | first 4 Mondays of data | measured Monday share above 60 % or Monday volume above average |
| Spring factor 2.5 applies to the request volume as well as to bookings | assumption | CEO | first spring | measured March traffic |
| At most 10 photos per inspection and 2.5 MB per photo (enforced by the app) | assumption | product | week 4 | insurer asks for more photos or higher resolution |
| Raw telematics history is needed for 90 days only; latest state and engine hours at hand-over and return are kept with the booking | assumption | CEO, insurers | week 4 | insurer or dispute process needs longer history |
| Exact fair date | question | CEO | week 1 | — |

## Coverage (holism)

Business: partial (provisional domain map, workshops planned) · Infrastructure: attended
(`environment.md`, ADR 0003) · Deployment: attended (ADR 0002) · Solution: attended
(modules, ADR 0004) · Testing: attended (`testing.md`) · Release: attended (ADR 0007) ·
Teams: partial (competency matrix to be rated by the whole team) · Security: attended
(`security.md`).

```pragmatic-arch drivers
{"drivers": [
  {"id": "FR-1", "type": "FR", "subtype": "booking", "statement": "A foreman or project manager finds a machine by type, location and dates and requests it together with its transport, from a phone on site.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-2", "type": "FR", "subtype": "booking", "statement": "A supplier's fleet manager confirms or declines each booking request.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-3", "type": "FR", "subtype": "fleet", "statement": "A fleet manager lists machines and sets prices and blackout dates.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-4", "type": "FR", "subtype": "availability", "statement": "Customers see whether a machine is really idle; machines with a telematics box show their reported location and engine hours.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-5", "type": "FR", "subtype": "delivery", "statement": "Transport is booked in a delivery slot with the machine; haulage drivers see their delivery jobs.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-6", "type": "FR", "subtype": "inspection", "statement": "A driver records a hand-over and a return inspection with photos that are time-stamped, geo-tagged and linked to engine hours.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-7", "type": "FR", "subtype": "invoicing", "statement": "Each customer company receives one monthly invoice across all suppliers as an e-invoice (XRechnung for public-sector customers), with credit notes when needed.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-8", "type": "FR", "subtype": "payments", "statement": "Customers pay by card or SEPA, deposits are held, and suppliers receive payouts net of commission and delivery margin.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-9", "type": "FR", "subtype": "credit", "statement": "A customer company's credit is checked before a booking above EUR 5,000 is confirmed.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-10", "type": "FR", "subtype": "contracts", "statement": "Each booking produces a rental contract that both parties sign electronically.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-11", "type": "FR", "subtype": "notifications", "statement": "Drivers and foremen receive SMS about delivery jobs and booking changes.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-12", "type": "FR", "subtype": "back-office", "statement": "The ops team looks up any company, booking or driver and handles onboarding, disputes and support.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-13", "type": "FR", "subtype": "disputes", "statement": "A damage dispute is decided from the inspection evidence of hand-over and return.", "measure": null, "key": false, "status": "proposed"},
  {"id": "FR-14", "type": "FR", "subtype": "inspection", "statement": "Damage on inspection photos is detected automatically.", "measure": null, "key": false, "status": "deferred"},
  {"id": "BC-1", "type": "BC", "subtype": "time", "statement": "Live bookings at the Munich construction-machinery fair; two launch partners' letters of intent depend on it.", "measure": "live in production within 7 months (about 30 weeks)", "key": true, "status": "proposed"},
  {"id": "BC-2", "type": "BC", "subtype": "resource", "statement": "CTO plus 4 engineers and a freelance DevOps engineer 2 days a week at launch; about 15 engineers by end of year 2.", "measure": "5 developers + 0.4 FTE DevOps at launch", "key": false, "status": "proposed"},
  {"id": "BC-3", "type": "BC", "subtype": "budget", "statement": "Infrastructure spend after the EUR 100,000 AWS credits run out.", "measure": "<= EUR 6,000 per month in year 1; <= EUR 15,000 per month in year 3", "key": true, "status": "proposed"},
  {"id": "BC-4", "type": "BC", "subtype": "budget", "statement": "Seed round EUR 2.4 M with 20 months of runway.", "measure": "20 months runway", "key": false, "status": "proposed"},
  {"id": "BC-5", "type": "BC", "subtype": "regulation", "statement": "GDPR applies to names, phone numbers and live locations of drivers and foremen; data stays in the EU.", "measure": "EU region only (Frankfurt)", "key": false, "status": "proposed"},
  {"id": "BC-6", "type": "BC", "subtype": "regulation", "statement": "Invoices and rental contracts are kept for 10 years and must be tamper-evident.", "measure": "10 years retention, alteration detectable", "key": false, "status": "proposed"},
  {"id": "BC-7", "type": "BC", "subtype": "regulation", "statement": "Inspection photos are kept for 3 years after the rental for the insurers.", "measure": "3 years after rental end", "key": false, "status": "proposed"},
  {"id": "BC-8", "type": "BC", "subtype": "regulation", "statement": "Public-sector customers require XRechnung e-invoices.", "measure": "XRechnung for every public-sector invoice", "key": false, "status": "proposed"},
  {"id": "BC-9", "type": "BC", "subtype": "regulation", "statement": "Card data never touches YardLink servers; PayRail's hosted payment fields are used.", "measure": "no card numbers on our systems", "key": false, "status": "proposed"},
  {"id": "BC-10", "type": "BC", "subtype": "market", "statement": "Two large customers ask for ISO 27001 certification within 18 months.", "measure": "certified by month 18", "key": false, "status": "proposed"},
  {"id": "TC-1", "type": "TC", "subtype": "language", "statement": "Backend in Python and Django, the CTO's and backend engineers' stack; a Django prototype exists.", "measure": null, "key": false, "status": "proposed"},
  {"id": "TC-2", "type": "TC", "subtype": "platform", "statement": "AWS region eu-central-1 (Frankfurt): EUR 100,000 credits and prior AWS migration experience.", "measure": null, "key": false, "status": "proposed"},
  {"id": "TC-3", "type": "TC", "subtype": "infra", "statement": "No one has run Kubernetes in production; the CTO has run PostgreSQL and Celery for years.", "measure": null, "key": false, "status": "proposed"},
  {"id": "TC-4", "type": "TC", "subtype": "compatibility", "statement": "Integrate PayRail, InkPoint, KreditKompass, FleetBridge (polled REST), MapGrid and TextPort.", "measure": null, "key": false, "status": "proposed"},
  {"id": "TC-5", "type": "TC", "subtype": "platform", "statement": "Customers and drivers use a React Native app on site with poor connectivity.", "measure": null, "key": false, "status": "proposed"},
  {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Search and booking work during operating hours, above all on Monday 06:00-09:00 (founder asked 99.99 %, see T-1).", "measure": ">= 99.9% per month during Mon-Sat 06:00-20:00 Europe/Berlin; no planned downtime Mon 06:00-09:00", "key": true, "status": "proposed", "couples_with": ["BC-1", "BC-2", "BC-3", "TC-4"]},
  {"id": "QA-2", "type": "QA", "subtype": "performance", "statement": "Machine search and machine detail answer quickly on a phone at the Monday-morning peak in spring.", "measure": "p95 <= 500 ms server-side at 22.2 RPS (year-1 spring Monday peak), load-tested at 27.8 RPS", "key": true, "status": "proposed"},
  {"id": "QA-3", "type": "QA", "subtype": "reliability", "statement": "No confirmed booking, signed contract or inspection photo is lost once the app has shown it as saved.", "measure": "RPO 0 for acknowledged bookings, contracts and photos; database restore within 1 h", "key": true, "status": "proposed"},
  {"id": "QA-4", "type": "QA", "subtype": "simplicity", "statement": "Five developers with 0.4 FTE DevOps and a 7-month deadline: fewest moving parts.", "measure": "one application deployable plus one background-worker process type on managed AWS services; no self-operated cluster", "key": true, "status": "proposed"},
  {"id": "QA-5", "type": "QA", "subtype": "scalability", "statement": "The year-3 load is reached by adding instances and database capacity, not by rewriting.", "measure": "138.9 RPS spring Monday peak and 160 telematics records/s (year 3) with the same architecture", "key": false, "status": "proposed"},
  {"id": "QA-6", "type": "QA", "subtype": "usability", "statement": "Inspections can be captured with no connectivity on site and are not lost.", "measure": "100% of photos captured offline uploaded within 15 min after connectivity returns", "key": true, "status": "proposed"},
  {"id": "QA-7", "type": "QA", "subtype": "security", "statement": "Contracts and invoices are tamper-evident and card data stays out of scope.", "measure": "100% of contracts and invoices stored write-once with a SHA-256 hash recorded at creation; 0% of requests or logs carry card data", "key": false, "status": "proposed"},
  {"id": "QA-8", "type": "QA", "subtype": "maintainability", "statement": "Features stay local to one business module so the team does not collide.", "measure": "<= 1 module touched by a typical feature; 100% of merges pass the module boundary checks in CI", "key": false, "status": "proposed"},
  {"id": "QA-9", "type": "QA", "subtype": "cost-efficiency", "statement": "Running cost stays inside the year-1 budget after the credits end.", "measure": "<= EUR 6,000 per month in year 1 with budget alerts at 50/80/100%", "key": true, "status": "proposed"},
  {"id": "QA-10", "type": "QA", "subtype": "portability", "statement": "Single cloud accepted (deliberately low priority).", "measure": "1 AWS region (eu-central-1) accepted for at least 18 months; no multi-cloud work", "key": false, "status": "proposed"}
]}
```

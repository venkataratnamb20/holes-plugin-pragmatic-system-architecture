# Context map: YardLink (provisional)

Status: **hypothesis from the founder brief**, to be confirmed in the first Big Picture Event
Storming (`case-profile.md`). Source of truth for tools: `context-map.json`
(`pa context-map validate`: exit 0, six LOW chart prompts and two INFO prompts, see below).
Rendered with `pa context-map render`.

## Map

```mermaid
flowchart LR
  %% context map: U = upstream (source of truth), D = downstream
  ctx_booking["Booking<br/>core · complicated"]
  ctx_telematics["Telematics<br/>core · complicated"]
  ctx_delivery["Delivery<br/>core · complicated"]
  ctx_inspection["Inspection<br/>core · complicated"]
  ctx_fleet_catalogue["Fleet Catalogue<br/>supporting · crud"]
  ctx_billing["Billing<br/>supporting · complicated"]
  ctx_accounts["Accounts<br/>supporting · crud"]
  ctx_payments["Payments<br/>generic · crud"]
  ctx_notifications["Notifications<br/>generic · crud"]
  ext_payrail[["PayRail<br/>external · third-party"]]
  ext_inkpoint[["InkPoint<br/>external · third-party"]]
  ext_kreditkompass[["KreditKompass<br/>external · third-party"]]
  ext_fleetbridge[["FleetBridge<br/>external · third-party"]]
  ext_mapgrid[["MapGrid<br/>external · third-party"]]
  ext_textport[["TextPort<br/>external · third-party"]]
  ctx_accounts -->|"U SUP → D CUS"| ctx_booking
  ctx_fleet_catalogue -->|"U SUP → D CUS"| ctx_booking
  ctx_fleet_catalogue -->|"U SUP → D CUS"| ctx_telematics
  ctx_telematics -->|"U SUP → D CUS"| ctx_booking
  ctx_telematics -->|"U SUP → D CUS"| ctx_inspection
  ctx_payments -->|"U SUP → D CUS"| ctx_booking
  ctx_payments -->|"U SUP → D CUS"| ctx_billing
  ctx_booking -->|"U SUP → D CUS"| ctx_delivery
  ctx_booking -->|"U SUP → D CUS"| ctx_inspection
  ctx_delivery -->|"U SUP → D CUS"| ctx_inspection
  ctx_booking -->|"U SUP → D CUS"| ctx_billing
  ctx_delivery -->|"U SUP → D CUS"| ctx_billing
  ctx_inspection -->|"U SUP → D CUS"| ctx_billing
  ctx_accounts -->|"U SUP → D CUS"| ctx_billing
  ctx_booking -->|"U SUP → D CUS"| ctx_notifications
  ctx_delivery -->|"U SUP → D CUS"| ctx_notifications
  ext_kreditkompass -->|"U OHS → D ACL"| ctx_accounts
  ext_fleetbridge -->|"U OHS → D ACL"| ctx_telematics
  ext_mapgrid -->|"U OHS → D ACL"| ctx_delivery
  ext_inkpoint -->|"U OHS → D ACL"| ctx_booking
  ext_payrail -->|"U OHS → D ACL"| ctx_payments
  ext_textport -->|"U OHS → D ACL"| ctx_notifications
  classDef core fill:#fde68a,stroke:#b45309,color:#111
  classDef supporting fill:#bfdbfe,stroke:#1d4ed8,color:#111
  classDef generic fill:#e5e7eb,stroke:#4b5563,color:#111
  classDef unclassified fill:#ffffff,stroke:#9ca3af,color:#111
  classDef external fill:#fbcfe8,stroke:#be185d,color:#111
  classDef unknown fill:#ffffff,stroke:#dc2626,stroke-dasharray:4 3,color:#111
  class ctx_booking core
  class ctx_telematics core
  class ctx_delivery core
  class ctx_inspection core
  class ctx_fleet_catalogue supporting
  class ctx_billing supporting
  class ctx_accounts supporting
  class ctx_payments generic
  class ctx_notifications generic
  class ext_payrail external
  class ext_inkpoint external
  class ext_kreditkompass external
  class ext_fleetbridge external
  class ext_mapgrid external
  class ext_textport external
```

### Bounded contexts

| Context | Subdomain(s) | Classification | Decision | Complexity | Team(s) | Purpose |
|---|---|---|---|---|---|---|
| Booking | Equipment Booking | core | build | complicated |  | Turn a customer's need into a confirmed rental with transport, contract and credit cover |
| Telematics | Live Availability | core | build | complicated |  | Know which machines are really idle, where they are and their engine hours |
| Delivery | Delivery Scheduling | core | build | complicated |  | Plan low-loader transport in slots customers can trust and give drivers their jobs |
| Inspection | Inspection Evidence | core | build | complicated |  | Record tamper-evident hand-over and return evidence and decide damage disputes |
| Fleet Catalogue | Fleet Catalogue | supporting | build | crud |  | Let suppliers list machines with prices and blackout dates |
| Billing | Billing and Settlement | supporting | build | complicated |  | Issue one monthly e-invoice per customer, credit notes and supplier settlements |
| Accounts | Company Accounts | supporting | build | crud |  | Know which companies and users may book or supply, and their credit limits |
| Payments | Payments | generic | buy | crud |  | Hold deposits, collect payments and pay out suppliers through the payment provider |
| Notifications | Notifications | generic | buy | crud |  | Tell drivers and foremen about jobs and booking changes by SMS |

### Relations

| Upstream | Downstream | Patterns | Interactions |
|---|---|---|---|
| Accounts | Booking | SUP → CUS | query: Get company status and credit limit |
| Fleet Catalogue | Booking | SUP → CUS | event: Machine listed; event: Blackout dates set |
| Fleet Catalogue | Telematics | SUP → CUS | query: Machines with a telematics box |
| Telematics | Booking | SUP → CUS | event: Machine idle status changed |
| Telematics | Inspection | SUP → CUS | query: Engine hours at a point in time |
| Payments | Booking | SUP → CUS | command: Hold deposit; event: Deposit held |
| Payments | Billing | SUP → CUS | command: Collect invoice; command: Pay out supplier; event: Payment received |
| Booking | Delivery | SUP → CUS | event: Booking confirmed |
| Booking | Inspection | SUP → CUS | query: Rental details |
| Delivery | Inspection | SUP → CUS | event: Machine delivered |
| Booking | Billing | SUP → CUS | event: Rental completed |
| Delivery | Billing | SUP → CUS | event: Delivery completed |
| Inspection | Billing | SUP → CUS | event: Damage charged |
| Accounts | Billing | SUP → CUS | query: Billing address and public-sector flag |
| Booking | Notifications | SUP → CUS | event: Booking confirmed |
| Delivery | Notifications | SUP → CUS | event: Delivery job assigned |
| KreditKompass | Accounts | OHS → ACL |  |
| FleetBridge | Telematics | OHS → ACL |  |
| MapGrid | Delivery | OHS → ACL |  |
| InkPoint | Booking | OHS → ACL |  |
| PayRail | Payments | OHS → ACL |  |
| TextPort | Notifications | OHS → ACL |  |

### Subdomains (Core Domain Chart)

| Subdomain | Classification | Decision | Current (differentiation / complexity) | Predicted |
|---|---|---|---|---|
| Equipment Booking | core | build | high / medium | core at high / medium (12 months) |
| Live Availability | core | build | high / medium | core at high / medium (12 months) |
| Delivery Scheduling | core | build | high / medium | core at high / medium (12 months) |
| Inspection Evidence | core | build | high / medium | core at high / medium (12 months) |
| Fleet Catalogue | supporting | build | low / low | supporting at low / low (12 months) |
| Billing and Settlement | supporting | build | medium / medium | supporting at medium / medium (12 months) |
| Company Accounts | supporting | build | low / low | supporting at low / low (12 months) |
| Payments | generic | buy | low / medium | generic at low / medium (12 months) |
| Notifications | generic | buy | low / low | generic at low / low (12 months) |

### External systems

| Name | Kind |
|---|---|
| PayRail | third-party |
| InkPoint | third-party |
| KreditKompass | third-party |
| FleetBridge | third-party |
| MapGrid | third-party |
| TextPort | third-party |

### Processes

| Process | Criticality |
|---|---|
| Book equipment | critical |
| Hand over and return inspection | critical |
| Invoice and pay out | critical |
| Track machine availability | normal |
| List fleet | normal |
| Onboard company | normal |
| Resolve damage dispute | normal |

## Core Domain Chart

| Context | Now | Predicted (12 months) | Rationale |
|---|---|---|---|
| Booking | core (high differentiation, medium complexity) | core | why customers stop phoning six yards |
| Telematics | core | core | real idle status is the main differentiator |
| Delivery | core | core | delivery slots booked with the machine |
| Inspection | core | core | disputes in days; the photo archive later trains damage detection (T-2) |
| Fleet Catalogue | supporting | supporting | needed, not why customers come |
| Billing | supporting | supporting | one monthly e-invoice is valued, the rules are standard |
| Accounts | supporting | supporting (may become generic with a bought identity provider) | companies, users, roles, credit limits |
| Payments | generic, buy (PayRail) | generic | regulated commodity; see ADR 0008 |
| Notifications | generic, buy (TextPort) | generic | commodity |

Validator notes kept on purpose: `CTX-CHART-MISMATCH` (LOW) on the four core subdomains
because their complexity is rated medium, not high: the rules are known, the value is in the
combination. `CTX-OHS-CANDIDATE` (INFO) for Booking and Delivery: inside one deployable their
public module facades plus published events serve as the open host service (ADR 0004).

## External systems and gateways

Every provider sits behind an anticorruption layer inside the one module that owns it
(PayRail only in Payments, InkPoint only in Booking, KreditKompass only in Accounts,
FleetBridge only in Telematics, MapGrid only in Delivery, TextPort only in Notifications).
None of them is called while a user waits for a booking request to be accepted (ADR 0005).

## Assumptions and open questions

- Contracts belong to Booking (the contract is the booking's legal form); Billing keeps the
  invoices. Confirm in the workshop.
- Disputes live in Inspection while they are decided from inspection evidence; split them out
  if insurers bring their own process and language (HS-6).
- Hand-over is recorded by the driver in Inspection; Delivery is not told by Inspection, to
  keep the map acyclic.

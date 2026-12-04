# Subdomains and strategic classification

## 1. Distilling subdomains

A **subdomain** is a cohesive group of business capabilities with its own objects; a
domain consists of many. Input: the named lanes (Event Storming) and groups (Domain
Storytelling) from the workshops.

Procedure:
1. For each named lane or group, list its capabilities (verbs: select drugs, issue
   prescription) and its objects (nouns: Drug, Prescription).
2. Check uniqueness and cohesion: do these capabilities and objects belong only here?
3. Map processes to groups. A group may cover a whole process (Appointment Scheduling,
   Invoicing, Medical Records Management), or several groups may share one process
   (starting treatment involves Patient Treatment and Drug Prescription).
4. Reject department-shaped groups. Processes cross departments; copying the org chart
   copies its chaos into the code.
5. Split out separate domains: a subdomain hiding dozens of processes that keeps
   splitting is a domain of its own (sports club → events management → ticketing,
   scheduling, catering). Remove it from the current workshops and plan follow-ups with
   its own experts; a separate application is common.
6. Flag recurring areas (invoicing, payments) as generic candidates — sometimes bought,
   sometimes built because the local process is complex or unique.

Questions: which capabilities and objects belong only to this group? Is it shaped like a
department? Does it hide dozens of processes? Is it a recurring, possibly buyable area?

Subdomain list template:

| Subdomain | Capabilities | Objects | Processes | Separate domain? | Generic candidate? |
|---|---|---|---|---|---|
| Drug Prescription | select drugs, issue prescription, send copy to registry | Drug, Prescription | start treatment | no | no |

## 2. Core, supporting, generic

| Type | Recognise by | Investment | Sourcing |
|---|---|---|---|
| Core | why customers choose you; main return on investment; unique, complex, changing, needs innovation | highest priority, best people | build in-house |
| Supporting | needed and supports the core, but no competitive edge; specific yet simpler logic | moderate | in-house or outsource |
| Generic | common across industries (payment gateway, invoice creation); standardised, mature products exist | minimal | buy off the shelf |

Where to classify: greenfield → at **context** level (likely 1:1 with subdomains, avoids
redundant work); legacy → at **both** levels, which helps locate problems.

The Bounded Context Canvas adds two questions to the classification:
- **Business model**: does it earn revenue directly, drive engagement (the main reason
  users come), protect reputation, ensure compliance, or reduce cost?
- **Evolution**: genesis, custom built, product, or commodity — are there products on the
  market, or is the area emerging and must be built?

`pa context-map validate` flags generic + build (`CTX-GENERIC-BUILT`) and core + buy or
outsource (`CTX-CORE-BOUGHT`); either needs a written justification (ADR) or a fix.

## 3. Core Domain Chart

Axes: x = business differentiation, y = model complexity.
- **Generic** = the low-differentiation strip, at any complexity.
- **Core** = high differentiation and high complexity.
- **Supporting** = everything else.

Plot each context's **current** position and an arrow to its **predicted** position, with
a horizon (6–12 months) and a rationale. The chart also helps assign teams to contexts.

Archetype movements from the book:

| Archetype | Today | Prediction | Reason |
|---|---|---|---|
| A | core (high/high) | → supporting | competitors will match it within about a year |
| B | supporting, simple | → generic | nothing to buy today, a product is expected within months |
| C | complex but generic; off-the-shelf fits only partly | → supporting (build later) | under deadline, adapt the process to the tool now as an explicit trade-off; build custom later |
| D | complex, already differentiating | → core | potential to become unique |

Questions: how complex and how differentiating is it today, and in 6–12 months
(competitors, emerging products, rising uniqueness)? Are we bending our process to a tool
because of the deadline, and when must we replace it?

Chart table template (in `context-map.md`):

| Context | Complexity | Differentiation | Now | Predicted | Horizon | Rationale |
|---|---|---|---|---|---|---|
| Patient Treatment | high | high | core | core | 12 m | why clinics buy the product |
| Drug Prescription | medium | medium | supporting | supporting | 12 m | compliance-driven, registry rules |
| Medical Records Management | low | low | generic | generic | — | standard records keeping |

Static classification is a pitfall: re-plot when the business changes and revisit
sourcing when a predicted position differs from the current one. In `context-map.json`
record both positions under `subdomains[].chart` (`current`, `predicted` with
`classification`, `horizon_months`, `rationale`); the validator reports a missing
prediction (`CTX-NO-PREDICTION`), a planned move (`CTX-PREDICTED-MOVE`) and a position that
contradicts the classification (`CTX-CHART-MISMATCH`).

## 4. Book case summary

Clinic SaaS: Patient Treatment is the core (complex, revenue). Drug Prescription is
supporting (complicated, compliance, products exist). Medical Records Management is
generic (simple, informative). Appointment Scheduling and Invoicing are further contexts
from the five workshop lanes.

## 5. Where it feeds

- Build/buy decisions and investment priority (ADR per buy/outsource decision).
- Deployment step: a core, fast-changing context is a candidate for independent
  deployment only when the deployment matrices say so.
- Security step: the core and regulated contexts get the deepest review.
- Team design: one team per context or group of related contexts.

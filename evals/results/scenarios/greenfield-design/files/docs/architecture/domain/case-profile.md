# Case profile: YardLink

Source: founder brief draft 3 (`BRIEF.md`), read 2026-12-04. **No kickoff or workshop has
happened yet**: every row is a reading of the brief, to be confirmed in the kickoff and the
first Big Picture Event Storming (plan below). The authoritative process list with
criticality is `processes` in `context-map.json`.

| Field | Value | Source | Confidence | Hot spot |
|---|---|---|---|---|
| Business domain | B2B rental marketplace for heavy construction equipment, Germany (Bavaria first) | brief | high | |
| Processes | onboard company; list fleet; track machine availability; book equipment; hand over and return inspection; resolve damage dispute; invoice and pay out | brief | medium | HS-1 |
| Current procedures | foremen phone up to six yards; vague delivery windows; damage discussed for weeks; PDF invoices retyped by accountants | brief | high | |
| Stakeholder involvement | CEO (domain expert, 9 years of contractor operations) and CTO decide; ops team of 4 | brief | high | |
| End customers | construction firms (foremen, project managers, accounting); suppliers: 3 rental chains (about 140 depots) and contractors with idle machines; haulage drivers | brief | high | |
| Business model | 9 % commission per rental plus a margin on delivery | brief | high | HS-2 (average rental value) |
| SLA (availability) | asked 99.99 %; proposed 99.9 % in operating hours (T-1) | brief | medium | HS-3 |
| Expected customers (horizon) | 1,200 companies in year 1; 8,000 in year 3 | brief | low (founder's guess) | |
| Expected end users | 7,200 in year 1; 48,000 in year 3 | brief | low | |
| Scale class | small to medium (year-1 peak 22.2 RPS; year-3 peak 138.9 RPS, see `environment.md`) | calculator | medium | |
| Existing dev teams | CTO + 4 engineers, freelance DevOps 2 days a week | brief | high | |
| Existing infrastructure | Django prototype on a PaaS with one PostgreSQL database | brief | high | |
| Budget limit | EUR 100,000 AWS credits, then EUR 6,000 per month (year 1); seed EUR 2.4 M | brief | high | |
| Deadline | live bookings at the Munich fair in 7 months | brief | high | HS-4 (exact date) |

## Key facts

| Fact | Interpretation | Next step |
|---|---|---|
| Two launch partners' letters of intent depend on live bookings at the fair | demand is evidenced, deadline is fixed | scope everything against the fair |
| Differentiators: live availability, trustworthy delivery slots, photo inspections, one monthly e-invoice | these are the core subdomains; payments, signatures, SMS and credit checks are generic | buy the generic ones (context map) |
| 60 % of Monday's bookings arrive 06:00-09:00; spring is 2.5x the average | a narrow, predictable peak | size for it in Step 3 |
| The prototype calls six providers while the user waits | the booking path is as weak as its weakest provider (97.77 % composite) | Step 4: take them off the path |
| Inspection photos, contracts and bookings are dispute evidence | durability matters more than speed for these | write-once storage (ADR 0006) |

## Hot-spot backlog

| Id | Question | Owner | Due |
|---|---|---|---|
| HS-1 | Is the process list complete (cancellations, no-shows, extensions of a running rental, machine breakdown during rental)? | CEO | first workshop |
| HS-2 | Average rental value per booking, to price downtime | CEO | week 2 |
| HS-3 | Accept 99.9 % in operating hours (T-1)? | CEO | week 1 |
| HS-4 | Exact fair date and what "live bookings" must show there | CEO | week 1 |
| HS-5 | Does a supplier confirm each booking by hand, or can yards opt into instant confirmation? | CEO, launch partners | first workshop |
| HS-6 | Who decides damage when the photos are ambiguous, and within how many days? | ops, insurers | first workshop |

## First workshop plan

- **Technique:** Big Picture Event Storming, remote board, preceded by a short domain story of
  "Monday-morning excavator booking" told by the CEO.
- **Participants (8):** CEO, CTO, one ops team member, a fleet manager from a launch partner, a
  foreman, a haulage driver, the senior backend engineer, the architect as facilitator.
- **Timebox:** 3.5 h = 3 x (60 min + 5 min break) + 15 min buffer, in week 2.
- **Goal:** confirm or correct the provisional board `equipment-rental.board.md` and the
  context map; resolve HS-1, HS-5 and HS-6; then a process-level session on "Book equipment".

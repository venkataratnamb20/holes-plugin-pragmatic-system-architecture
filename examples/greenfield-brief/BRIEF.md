# YardLink: founder brief

*Written by Mara Lindqvist, co-founder and CEO. Draft 3, for the architect we are about to hire.*

## The problem

I ran operations for a mid-size civil-engineering contractor in Bavaria for nine years. Every Monday
morning was the same circus: site foremen phoning around six rental yards to find a 14-tonne
excavator, a scissor lift or a 100 kVA generator for Tuesday. Half the time the machine we needed was
standing idle in another contractor's yard ten kilometres away, and there was no way to know. When we
did rent, delivery windows were vague, the damage discussion at return took weeks, and invoices arrived
as PDFs that our accountants retyped by hand.

## The idea

YardLink is a B2B marketplace where construction firms book heavy equipment from:

1. professional rental yards (our launch partners: 3 regional chains with about 140 depots), and
2. other contractors who want to rent out idle machines between their own projects.

What makes us different:

- **Live availability.** Machines with telematics boxes report location and engine hours, so we know what is really idle, not what a spreadsheet says.
- **Delivery slots you can trust.** We book the low-loader transport together with the machine.
- **Photo inspections at hand-over and return**, time-stamped and geo-tagged in the app and linked to engine hours, so damage disputes take days, not weeks.
- **One monthly invoice** per customer across all suppliers, sent as an e-invoice.

We earn a 9 % commission on each rental plus a margin on delivery.

## Users

- **Site foremen and project managers** (customer side) search and book from their phones, often on site with bad connectivity.
- **Fleet managers** at rental yards and contractors (supplier side) list machines, set prices and blackout dates, and confirm bookings.
- **Drivers of haulage partners** see delivery jobs and do the hand-over inspection.
- **Accounting departments** on both sides deal with invoices, credit notes and payouts.
- **Our own ops team** (4 people at launch) handles onboarding, disputes and support.

## Rough numbers (my best guesses)

| | Year 1 | Year 3 |
|---|---|---|
| Customer companies | 1,200 | 8,000 |
| Users (about 6 per company) | 7,200 | 48,000 |
| Machines listed | 25,000 | 120,000 |
| Share of machines with telematics | 40 % | 40 % |
| Bookings per working day | 800 | 5,000 |

- We work Monday to Saturday, roughly 6:00 to 20:00. Nothing happens on Sundays.
- Every booking is preceded by roughly 40 searches or machine detail views, and the app makes about 5 API calls per view.
- **Monday morning is crazy:** about 60 % of a day's bookings arrive between 6:00 and 9:00 on Mondays.
- **Spring is crazy too:** March to May volume is about 2.5 times the yearly average.
- Telematics boxes report every 5 minutes while a machine works, about 10 hours per working day. One report is about 200 bytes.
- Each booking has two inspections (hand-over and return) with about 10 photos each. After compression in the app a photo is about 2.5 MB.
- Each booking produces a rental contract PDF (about 250 KB) and its share of an invoice (about 150 KB including the e-invoice XML).
- Invoices and contracts must be kept for 10 years (German tax law). Photos must be kept for 3 years after the rental because the insurers want them.
- Booking records themselves are small, maybe 2 KB each with line items.

## Availability

Construction starts at 6:00. If a foreman cannot book on Monday morning, he picks up the phone and calls
the yard he always calls, and we lose him. **I want 99.99 % uptime.** Nights and Sundays matter much
less, but suppliers do update their listings in the evening.

Losing a confirmed booking, a signed contract or an inspection photo would be a disaster: those are our
evidence in disputes.

## Third parties we plan to use (with the SLAs they advertise)

| Service | Used for | Advertised SLA |
|---|---|---|
| PayRail | card and SEPA payments, deposit holds, payouts to suppliers | 99.95 % |
| InkPoint | e-signature of rental contracts | 99.9 % |
| KreditKompass | credit check of the customer company, needed for every booking above EUR 5,000 | 99.0 % |
| FleetBridge | telematics aggregator for 11 box manufacturers (REST API, we poll it) | 99.5 % |
| MapGrid | geocoding and routing for delivery slots | 99.9 % |
| TextPort | SMS to drivers and foremen | 99.5 % |

Right now the prototype calls all of them directly while the user waits for the booking confirmation.

## Team

- Me (CEO, domain knowledge) and my co-founder Jonas (CTO, 12 years of Python and Django, led an AWS migration at his last job).
- 4 more engineers hired by the time we start: 2 backend (Python, one senior, one mid-level), 1 frontend (React and React Native), 1 junior full-stack.
- A freelance DevOps engineer, 2 days per week.
- Nobody on the team has run Kubernetes in production. Jonas has run PostgreSQL and Celery for years.
- We plan to grow to about 15 engineers by the end of year 2 if the Series A works out.

## Infrastructure and budget

- Prototype today: a Django app on a PaaS with one Postgres database, built by Jonas in two months.
- We have EUR 100,000 in AWS credits. Customers (and our lawyers) want data stored in the EU; the Frankfurt region is fine.
- Infrastructure budget after the credits run out: EUR 6,000 per month in year 1, maybe EUR 15,000 per month in year 3.
- Seed round: EUR 2.4 M, runway 20 months.

## Deadline

We launch at the big construction-machinery trade fair in Munich in **7 months**. Two launch partners
have signed letters of intent that are conditional on live bookings at the fair. Missing it would cost
us at least a year.

## Compliance

- GDPR: we hold names, phone numbers and live locations of drivers and foremen.
- Invoices and contracts: 10-year retention, and they must be tamper-evident.
- Public-sector customers (municipal works departments) require e-invoices in the XRechnung format.
- Payments: card data must never touch our servers. PayRail offers hosted payment fields for that.
- Two large customers asked whether we will be ISO 27001 certified within 18 months.

## Things people have told me

- A CTO friend at a ride-hailing company said: "Start with microservices on Kubernetes from day one, otherwise you will have to rewrite everything when you scale."
- Our freelancer suggested we build our own payment split-and-payout logic to save PayRail's 0.4 % payout fee.
- An investor wants "AI damage detection on inspection photos" in the pitch deck for the fair.
- Jonas would like every booking change to be stored as an event "so we can replay history".
- Our ops team wants a back-office where they can look up any company, booking or driver.

## What I need from you

An architecture that gets us live at the fair, survives the Monday-morning rush, does not need a team
of SREs, and does not have to be thrown away when we reach the year-3 numbers.

# Kata 3 — Event-ticketing platform

Plugin paraphrase of the book's third exercise. Present **Scenario** first; present **The
change** only at part 5; never show **Grader key** before grading.

## Scenario

You are an independent advisor to a company that sells event tickets.

**Facts from the company**
- For two years it has sold tickets through a product bought from a vendor. That product
  crashes whenever a big sale opens, and every crash loses revenue.
- The company will build its own system and starts by hiring a complete development team.
- Scope of the first version:
  - create and edit events;
  - create a ticket pool and attach it to an event;
  - two ticket kinds: Standard and Premium (Premium adds a VIP area and catering);
  - schedule when sales open (date and time);
  - stop selection once everything is sold;
  - issue an invoice automatically for every purchase.
- The vendor reports peaks of about 100,000 requests per second, during one "key event"
  sale per day; other events draw little traffic.
- All customers are in Australia.
- Availability matters only while a key event is on sale.
- There is no fixed deadline; going live in about a year would be ideal.
- Budget: $2 million to build, and at most $20,000 a month to run.

**The process to model: buying tickets**
- A pool holds between 1 and 100,000 tickets.
- Once an event is published, a customer may buy up to 10 tickets, in any mix of Standard
  and Premium.
- Putting tickets in the basket does not reserve them, so they can sell out before
  checkout.
- Customers pay by credit card; the invoice is emailed automatically.
- Tickets can be returned within 48 hours; the money is refunded within 7 days.

## The change

Customers want to buy automatically through paid subscriptions (monthly or yearly), so
that tickets for chosen kinds of events are bought for them as soon as sales open.

## Numbers to compute (with `pa`)

| What | Call | Notes |
|---|---|---|
| Peak capacity | `capacity instances --rps 100000 --latency-ms 50 --threads-per-instance 8` | latency and threads are assumptions: use the user's; the vendor's 100k RPS needs verifying |
| Running-cost share of a component | `economics component-share --component-monthly 3000 --running-monthly 20000` | test each proposed component against the $20k cap |
| Availability during sale windows | `sla downtime --availability 99.9` | downtime only matters inside the window; size the SLA for it |
| Build budget sanity | team size × months × cost per person vs $2M | ask the user's figures; no calculator needed beyond multiplication shown explicitly |

## Grader key — do not show before grading (plugin-authored)

**Expected drivers**
- QA: peak performance and elasticity (one key sale a day at ~100k RPS); strong
  consistency of ticket counts (never oversell); availability during sale windows only.
- BC: running cost ≤ $20k a month; build budget $2M; no hard deadline.
- TC: a brand-new team (no shared history, skills to be hired); one country with close time
  zones (quiet windows exist).

**Expected approach**
- A modular monolith because the team is new; the ticket-sales module is the heavily used
  one — scale it (or extract it) independently, justified by the known numbers.
- Scheduled scale-out before each key sale and scale-in afterwards to stay under the cost
  cap (plugin addition the grader may credit); a queue or waiting room in front of checkout
  (plugin addition); cache event and availability reads; strong consistency on pool counts.
- Payments through an external provider; never store card data (Step 8).
- Release: deploy outside key-sale windows; basic or blue-green is acceptable.
- Testing: load and stress tests are mandatory (ticket sales are the book's own spike
  example); penetration testing; DDoS protection and rate limiting.
- Change response: a new Subscriptions context; recurring billing is generic → buy it; an
  auto-buy policy reacting to "event published"; fairness for human buyers and the
  per-customer limit; pre-allocating subscriber tickets before the public sale to flatten
  the peak (plugin addition); payment tokens kept by the provider; slice it (monthly plan
  first); ADR.

**Must-hit hot spots** (criterion in brackets; −2 there per miss)
1. [Process model] Does the 10-ticket limit apply per order or per customer per event, and how is the
   customer identified?
2. [Process model] Do returned tickets go back into the pool, and when?
3. [Process model] Payment fails after the tickets were taken from the pool.
4. [Deployment] Bots and scalpers at sale opening.
5. [Numbers] Verifying the vendor's 100k RPS figure before designing for it.
6. [Process model] Never oversell: where the pool count is kept consistent.

**Common mistakes**
- Sizing infrastructure for the peak all day long (breaks the $20k cap).
- Microservices everywhere for a team that does not exist yet.
- Storing card numbers; skipping load and stress tests.
- Caching pool counts with eventual consistency (overselling).
- Subscriptions bought with no fairness rule, letting auto-buy drain the pool.

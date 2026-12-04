# Kata 1 — Real-estate agency

Plugin paraphrase of the book's first exercise. Present **Scenario** first; present **The
change** only at part 5; never show **Grader key** before grading.

## Scenario

You work for a software house. A real-estate agency asks you to build its first system.

**Facts from the client**
- The agency has run on spreadsheets for more than thirty years.
- It has about 100 agents who spend almost all their time outside the office, so a mobile
  app matters most to them.
- The wish list covers the whole business: preparing and publishing offers, property
  listings, marketing, leads and buyers, contracts, transactions.
- Around 5,000 new properties come in each month. Each advert attracts roughly 100 phone
  calls, and about three in ten callers want a viewing.
- No offer may go live until a second agent has approved it.
- Money is not a concern, they say; they want a first version in three to four weeks.
- Buyers contact them from every continent, so they expect the system to run around the
  clock and never be down.
- Nobody at the agency has worked with software projects before; your company provides
  every role on the team.

**The process to model: offer approval**
- An agent drafts an offer: title, description and a starting price based on comparable
  properties on the market. The agent submits the draft for review.
- Every other agent gets a notification. Exactly one of them takes the review, and the
  reviewer earns a $100 bonus per reviewed draft.
- If the reviewer rejects the draft, the author revises it and sends it back to the same
  reviewer, as many times as needed.
- Once approved, the draft becomes an offer and is published immediately for everyone to
  see.
- An agent can take an offer off the market and put it back at any time, without another
  review.

## The change

Some months after launch:
- Listing traffic has grown to about 100 million views a month across 10,000 properties,
  and users notice the listings slowing down.
- The agency wants photos: up to 25 images per property, each at most 5 MB.

## Numbers to compute (with `pa`)

| What | Call | Notes |
|---|---|---|
| Calls and viewings per month | business volume: 5,000 × 100 = 500k calls; ~150k viewing leads | not system traffic: ask how many requests a lead creates |
| Uptime negotiation | `sla downtime --availability 99.9` (and 99.5, 99.95) | turn "never down" into a cost-backed number |
| Listing traffic after the change | `capacity rps --requests-per-day 3333333 --active-hours 24` | 100 M views ÷ 30 days; global, so 24 active hours; peak equals the average unless a peak window or `--peak-factor` from the user's assumptions is added: say so; quote average, peak, 3× |
| Image requests | multiply the view RPS by images actually loaded per view | up to 25 per view → CDN territory |
| Image storage now | `capacity storage --users 10000 --items-per-user 25 --max-item-bytes 5000000` | 10,000 properties as "users": worst case |
| Image storage growth | `capacity storage --records-per-day 167 --bytes-per-record 125000000 --years 1` | ~5,000 new properties a month, 25 × 5 MB each |

## Grader key — do not show before grading (plugin-authored)

**Expected drivers**
- BC: MVP in 3–4 weeks; client without IT experience (the software house owns delivery and
  must explain trade-offs); spreadsheet data to migrate (hidden requirement).
- QA: availability for global buyers 24/7 — negotiate the "never down" demand: 100% is
  impossible and each extra nine costs more; propose e.g. 99.9% tied to the cost of
  downtime. Mobile-first usability for agents.
- FR: offer drafting, single-reviewer approval with bonus, publish/unpublish, public
  listing, lead capture.
- "No budget limit" is still spent as if it were your own money (Epilogue lesson 7).

**Expected approach**
- MVP sliced to: draft → review → publish → public listing, plus lead capture; the rest of
  the wish list deferred with the client's agreement.
- One deployment unit: a modular monolith on managed cloud/PaaS; a responsive web app or
  PWA for agents before native apps.
- Release: no quiet window for global buyers, so blue-green or rolling with at least two
  instances rather than basic; canary is premature for this team and scale. An answer that
  negotiated a business-hours SLA with the client may use the resulting quiet window.
- Testing: a unit-heavy pyramid around the offer state machine (draft, in review,
  rejected, approved/published, unpublished); one end-to-end smoke test of publishing; a
  load test of the listing.
- Change response: the load is read-heavy → measure first, then read replicas, object
  storage plus CDN for images; a cache or separate read model for listings only after the
  database rungs; scale or extract only the listing module; recompute numbers; write an ADR;
  load- and stress-test the new figures.

**Must-hit hot spots** (criterion in brackets; −2 there per miss)
1. [Process model] Two agents trying to take the same review at the same time (who wins, how it is
   enforced).
2. [Process model] The reviewer becomes unavailable mid-review (reassignment, timeouts).
3. [Process model] Is the bonus paid per draft or per review round, and how is bonus abuse prevented
   (collusion, trivial rejections)?
4. [Process model] Where the comparable market prices come from (external source? manual?).
5. [Facts and drivers] "Never down" turned into a negotiated, measurable SLA.
6. [Facts and drivers] Migration of the spreadsheet history.

**Common mistakes**
- Microservices, Kubernetes or a message broker for an MVP built in weeks for 100 agents.
- Accepting 100% uptime without negotiation.
- Building the whole wish list in the first release.
- Caching before measuring and before the database rungs after the change.
- No ADR or no recomputed numbers for the change.

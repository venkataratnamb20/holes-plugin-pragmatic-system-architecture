# 5. Take third-party calls off the booking path with a PostgreSQL job outbox

Date: 2026-12-04
Drivers: QA-1, QA-3, TC-4, FR-1, FR-8, FR-9, FR-10, FR-11

## Problem

The prototype calls PayRail, InkPoint, KreditKompass, FleetBridge, MapGrid and TextPort while
the foreman waits for the booking confirmation. In series that path computes to 97.7676398 %
(`pa sla composite --expr "serial(payrail:99.95, inkpoint:99.9, kreditkompass:99.0,
fleetbridge:99.5, mapgrid:99.9, textport:99.5)"`), about 8 days of failures a year before our
own code. KreditKompass alone at 99.0 % allows 3d 15h 36m of downtime a year
(`pa sla downtime --availability 99.0`), so its outages are not rare events to fix by hand:
over a year they land on Monday mornings too. Even PayRail on the path drops the composite to
99.880046 %, below QA-1. Moving the calls into background work raises a second risk: a process
crash between saving the booking and calling the provider would silently lose a deposit hold,
a contract or a payout (QA-3).

## Decision

1. **The booking request needs only our own system.** Submitting a booking writes the booking
   (status `requested`) and its follow-up jobs in **one database transaction** and returns at
   once. The supplier's confirmation is asynchronous anyway (FR-2), so the user flow does not
   change: "requested" now, "confirmed" by push and SMS later.
2. **Job outbox in PostgreSQL.** Each module that talks to a provider writes jobs to an outbox
   table in its own schema inside the business transaction. The `worker` process (ADR 0002)
   claims jobs with `SELECT ... FOR UPDATE SKIP LOCKED`, calls the provider with a timeout, and
   records the result as a business event (`Deposit held`, `Contract sent for signature`,
   `Credit check passed`). Retries: at most 8 attempts with exponential backoff (about 2 hours
   in total), then status `dead` and an alert to the ops back-office (dead-letter view with a
   "retry" button and an owner per module). A daily job archives processed rows older than
   30 days.
3. **Idempotency.** Every provider call carries an idempotency key derived from the job id
   (PayRail and InkPoint accept one; for the others the handler checks state before acting).
   Payout and collection handlers must tolerate replays (no double payout).
4. **Per provider:**
   - PayRail (payments module): deposit hold after the request is saved; the supplier sees
     the request only once the hold succeeded or the customer pays by invoice.
   - InkPoint (booking): contract sent after supplier confirmation; status "awaiting
     signature" until signed.
   - KreditKompass (accounts): a credit limit per company at onboarding, refreshed weekly by
     a scheduled job; a booking above EUR 5,000 checks the cached limit in-process. Without a
     fresh limit the booking waits as "pending credit check" (open question for the CEO).
   - MapGrid (delivery): site addresses geocoded in the background; delivery slots come from
     our own depot-to-area travel-time table, refreshed from MapGrid nightly; if MapGrid is
     down, slots fall back to the area's default width.
   - FleetBridge (telematics): polled every 5 minutes by a scheduled job; search reads the
     latest stored state and shows "last seen" when a reading is older than 30 minutes.
   - TextPort (notifications): SMS sent from jobs; failure never blocks a business step.
5. **Between modules** inside the unit: synchronous facade calls for queries that need an
   answer now; events through the same outbox when a loss would cost money or evidence
   (rental completed → billing, damage charged → billing); an in-process dispatch for
   read-model refreshes that the next telematics poll would correct anyway.

## Consequences

### Pros

- The booking path depends only on the load balancer, the application and the database:
  99.930011 % composite, above QA-1.
- A provider outage delays a follow-up step instead of losing a booking; nothing is lost
  between commit and call (QA-3).
- No new infrastructure: the outbox lives in the existing database and the worker is the
  same image.

### Cons

- Bookings have more states (`requested`, `pending credit check`, `awaiting signature`); the
  app and the ops team must show and handle them.
- Polling the outbox adds a small, constant load on PostgreSQL.
- The team writes and owns the outbox processor, retry policy and dead-letter view
  (estimated a few days of work; Celery experience transfers).
- A booking above EUR 5,000 may wait during a KreditKompass outage; that is a business choice
  the CEO has to confirm.

Revisit triggers: more than 10 dead jobs a day for a week, or outbox lag above 5 minutes at the
Monday peak, then consider a managed queue (Amazon SQS) behind the same outbox with a new ADR.

## Considered alternatives

- Keep calling providers synchronously with timeouts and retries: rejected, the composite
  stays below 98 % and timeouts make the Monday peak slower.
- Celery with Redis or RabbitMQ: rejected for now. It adds a broker to run and still needs an
  outbox to avoid losing tasks when the process dies between commit and enqueue; revisit with
  the trigger above.
- Fire-and-forget background threads: rejected, a restart loses the work (QA-3).

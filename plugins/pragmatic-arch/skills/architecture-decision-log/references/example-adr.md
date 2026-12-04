# Worked example: a record and the record that supersedes it

Original scenario (not from the book): **FreshCrate**, an online grocery delivery start-up in
one city. Seven developers, one deployment unit on a managed platform (record 2), one
production instance, peak about 15 RPS. Relevant drivers in `drivers.md`:
- `QA-5` checkout p95 <= 800 ms at 15 RPS;
- `QA-3` simplicity: one deployment unit on managed services;
- `BC-3` running costs <= 2,500 per month;
- `QA-1` availability >= 99.5% per year.

The numbers below came from the calculators (`capacity rps`, `economics component-share`);
the commands are cited in the step artifacts, not repeated here.

---

## File: `architecture-decision-log/0006-keep-order-notifications-on-an-in-process-queue.md`

```markdown
# 6. Keep order notifications on an in-process queue

Date: 2026-02-11
Drivers: QA-5, QA-3, BC-3

## Problem
After an order is paid, three things must happen: a confirmation email, a picking task for
the warehouse module and a loyalty-points update. Doing all three inside the payment request
raised checkout p95 from 450 ms to 1.4 s, breaking QA-5. We run one deployment unit on one
instance at about 15 RPS peak, and one of seven developers has operated a message broker.

## Decision
The payment module publishes an `OrderPaid` event to an in-process, in-memory queue. The
notification, warehouse and loyalty modules handle it asynchronously in the same process.
A failed handler is retried 3 times, then logged with the order id for manual follow-up.
We revisit this when failed deliveries reach dozens a day or when a second deployment unit
needs these events.

## Consequences
### Pros
- Checkout returns as soon as the payment is stored; p95 back to about 450 ms.
- No new infrastructure: no extra running cost, nothing new to learn or operate.
- Modules depend on an event contract, not on each other; a broker can carry the same
  event later without changing producers or consumers.

### Cons
- Events live in memory: a crash between payment and handling loses them. We accept this
  while failures stay rare and reconcile from the orders table.
- Consumers cannot scale independently of the API.
- Retry state is not persisted; repeated failures need a person to act.

## Considered alternatives
- Managed message broker: rejected for now. About 35% of current monthly running cost
  (BC-3), only one person can operate it, and there is a single deployable (QA-3).
- Transactional outbox with a background relay: rejected for now. Failures happen about
  once a month and a manual fix is cheaper than the extra moving parts.
- Keep the synchronous calls: rejected, breaks QA-5.
```

Why it is a good record: the problem has numbers and driver ids; the decision is one
sentence plus its operating rule and revisit trigger; the cons are honest; each rejected
option has a reason tied to a driver or a number.

---

Seven months later the warehouse module was extracted into its own deployment unit
(record 8: it redeploys several times a day and carries most background load). Record 6 can
no longer work, because an in-memory queue cannot cross process boundaries.

The team ran `pa adr new "Publish order events through a managed broker with an outbox" --supersedes 6`.

## File: `architecture-decision-log/0009-publish-order-events-through-a-managed-broker-with-an-outbox.md`

```markdown
# 9. Publish order events through a managed broker with an outbox

Date: 2026-09-22
Supersedes: 6
Drivers: QA-1, QA-5, BC-3

## Problem
Record 6 kept order events on an in-process queue. Since record 8 the warehouse module runs
as a separate deployment unit, so events must cross process boundaries. Failed or lost
notifications rose to about 40 a day at a peak of 120 RPS, well past the "dozens a day"
trigger set in record 6.

## Decision
Producers write events to an outbox table in the same database transaction as the business
change; a relay publishes them to a managed broker run by the cloud provider (three nodes).
Consumers store each message in an inbox table before handling it, which makes handling
idempotent. After 5 failed attempts a message moves to a dead-letter queue reviewed daily by
the on-call developer. A daily job deletes processed outbox and inbox rows older than 7 days.
Inside the main unit, modules keep calling each other in process; there is no HTTP between
the main unit and the warehouse unit.

## Consequences
### Pros
- No lost events between units; delivery survives restarts of either side.
- The warehouse unit scales and redeploys independently.
- Failed messages are visible in one place instead of scattered logs.

### Cons
- A new component: about 6% of the current monthly running cost, plus operations.
- Network errors, partitions and latency now exist between the units.
- Ordering and picking are eventually consistent; the support team needed new guidance.
- Two developers trained; an on-call runbook for the broker is required.

## Considered alternatives
- Keep record 6 and call the warehouse unit over HTTP: rejected. Checkout availability
  would depend on the warehouse unit, and direct calls between units are reserved for
  operations that need an immediate answer.
- Self-hosted broker on our own virtual machines: rejected. No infrastructure team; the
  operational load outweighs the saving.
- Publish to the broker right after the database commit, without an outbox: rejected. A
  failure between commit and publish loses the event (dual write).
```

What the team did NOT do: edit record 6. It still explains, correctly, why an in-memory
queue was right in February. The index now shows `6` superseded by `9`.

---

## Checklist used for both records

- [x] Created with `pa adr new`; number and slug from the tool.
- [x] Title is `N. Title`, short and imperative; one decision.
- [x] Date in ISO format.
- [x] Problem states facts, numbers and driver ids.
- [x] Consequences list pros and cons.
- [x] Considered alternatives list each option with its reason.
- [x] Committed together with the change (record 6 with the event-queue code; record 9 with
      the outbox migration and broker configuration).
- [x] `pa adr lint` and `pa adr index` run before the commit.

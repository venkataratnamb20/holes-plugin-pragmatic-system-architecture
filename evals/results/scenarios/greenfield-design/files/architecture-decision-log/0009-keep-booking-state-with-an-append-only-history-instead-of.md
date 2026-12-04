# 9. Keep booking state with an append-only history instead of event sourcing

Date: 2026-12-04
Drivers: QA-3, QA-4, BC-1, BC-6, FR-13

## Problem

The CTO would like every booking change stored as an event "so we can replay history". The
real needs behind it: a complete, trustworthy history of each booking for disputes and audits
(who changed what, when), and the ability to answer "what did the booking look like at
hand-over". Event sourcing (state rebuilt from events, projections, snapshots, event
versioning) is new to the team, adds concepts to every module that touches bookings, and the
deadline is 30 weeks away. Booking records are small: 4.87 GB over three years
(`pa capacity storage --records-per-day 800 --bytes-per-record 2KB --years 3 --days-per-year 312 --yearly-growth 1.5`).

## Decision

- Bookings are stored as current state in the booking schema, as usual in Django.
- Every state change also appends a row to `booking_history` in the **same transaction**:
  booking id, sequence number, event type in the past tense (`BookingRequested`,
  `BookingConfirmed`, `DeliverySlotChanged`), payload with the changed fields, actor, time.
  The table is insert-only (no update or delete grants for the application role).
- Public events for other modules go through the outbox (ADR 0005); the history table is the
  module's private audit trail.

## Consequences

### Pros

- Full, ordered history per booking for disputes and audits with one extra insert.
- Normal Django models, queries and admin stay usable; no projections to rebuild.
- A later move to event sourcing in the booking module stays possible: the history already
  holds past-tense events per booking.

### Cons

- History and state can diverge if a code path forgets to append; mitigated by one booking
  service function that does both and a test that every state transition writes history.
- No automatic "replay" to rebuild state; reconstructing a past state means reading the
  history, not re-running handlers.

## Considered alternatives

- Full event sourcing for bookings: rejected for now, unfamiliar to the team, more moving parts
  than the deadline allows, and no present problem that only it solves. Revisit if the booking
  module becomes `complex` (many invariants, temporal queries the history cannot answer).
- Database-level audit triggers only: rejected, they record row changes, not business events
  and actors.

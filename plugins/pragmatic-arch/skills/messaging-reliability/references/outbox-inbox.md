# Delivery guarantees, outbox, inbox and idempotency

## Why there is no perfect guarantee

Two parties talking over an unreliable channel can never be certain they agree (the Two
Generals' Problem). Sending more messages improves the odds but proves nothing, so the
guarantee is a design decision made per flow. Walk through the failure cases for each flow:

1. delivered and processed (the happy path);
2. sent but never received;
3. received but never processed;
4. sent several times hoping one gets processed;
5. sent several times and processed every time;
6. the send itself fails (the broker or the network is down when you publish).

## Choosing the guarantee

| Guarantee | Mechanism | Pick when | Accept |
|---|---|---|---|
| At-most-once | one attempt, no retry | losing a message is acceptable (book example: a daily-discount marketing SMS) | loss |
| At-least-once | **outbox** on the sender, retries until delivered | nothing may be lost | duplicates, an extra table, delayed publishing |
| Exactly-once processing | **inbox** on the receiver + idempotent handler | a duplicate would cause harm (double invoice, double charge) | an extra table, latency, idempotent design work |
| Both | outbox + inbox | the book's recommendation to minimise missed events | the complexity may not pay off in a small app where a lost or repeated event matters little |

## Stage thresholds

| Situation | What to do | Source |
|---|---|---|
| One process, in-memory queue, a lost event about once every two weeks | fix by hand; record the decision | book (Stage 1) |
| Lost events reach dozens a day, or manual repair becomes routine | add outbox + inbox, whatever the transport | book (Stages 1–2) |
| Traffic grew 7–10× and handlers fail more often | the book's case adopts outbox + inbox at this point | book (Stage 2) |
| Messages cross process boundaries (separate deployment units) | external broker required; keep outbox + inbox | book (Stage 3) |
| External broker used only for in-app module events at low traffic | go back to the in-memory bus until a trigger appears | book caution |

## Outbox (sender side, at-least-once)

Table (book columns, plugin additions marked):

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | the message id; consumers deduplicate on it |
| `occurred_at` | timestamp | |
| `status` | `NotSent` / `Sent` | |
| `event_type` | text | contract name and version, e.g. `TreatmentCompleted.v1` |
| `event_data` | JSON | the payload |
| `attempts`, `last_error`, `sent_at` | int, text, timestamp | plugin additions for operations |

Procedure:

1. In ONE database transaction: perform the business change, save it, insert the outbox row
   with `status = NotSent`. Commit both or roll back both.
2. A background relay (polling job or change-data-capture) reads unsent rows in `occurred_at`
   order, publishes each, and marks it `Sent`.
3. A failed publish leaves the row unsent; the relay retries on its next pass. Consumers
   must therefore tolerate duplicates.

Smells the scanner looks for (`MSG-DUAL-WRITE`): commit then publish in the same function
outside the transaction (e.g. `session.commit()` then `producer.send(...)`,
`repository.save(x)` then `kafkaTemplate.send(...)`, `SaveChangesAsync()` then
`bus.Publish(...)` without the framework outbox), or publishing BEFORE commit, which can
emit events for changes that were rolled back.

Relay tips (plugin additions): lock rows with `SELECT ... FOR UPDATE SKIP LOCKED` (PostgreSQL,
MySQL 8) so several relay instances never send the same row concurrently; publish in batches;
keep ordering per aggregate id when consumers rely on it.

## Inbox (receiver side, exactly-once processing)

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | the SENDER's message id (the outbox id) — the deduplication key; unique index |
| `received_at` | timestamp | |
| `status` | `Received` / `Processed` | |
| `event_type`, `event_data` | text, JSON | |
| `processed_at`, `attempts`, `last_error` | | plugin additions |

Procedure:

1. On receipt, insert the message with `status = Received`. A unique-key violation means it
   was seen before: acknowledge and stop.
2. A processor takes `Received` rows, runs the handler, marks them `Processed`; on failure it
   retries up to the cap, then dead-letters.
3. Make the handler itself idempotent (next section). Storing the message alone does not make
   reprocessing safe.

Variant (plugin addition): when the handler's writes live in the same database as the inbox,
insert the inbox row and apply the handler's changes in one transaction; the unique key then
guarantees a single effect.

## Idempotent handlers

Reprocessing must cause no further side effects. Techniques, simplest first:

1. **Natural idempotency**: set a value rather than increment it (`status = 'Paid'`, not
   `balance += x`).
2. **Unique business key**: one invoice per treatment id; insert with
   `ON CONFLICT DO NOTHING` / upsert.
3. **Processed-message table** (the inbox) checked inside the handler's transaction.
4. **Version check**: apply only if the aggregate version matches the one the event expects.
5. **Idempotency key to external systems**: pass the message id to payment or e-mail
   providers that support idempotency keys.

Smells (`MSG-NO-IDEMPOTENCY`, medium confidence): consumers with no message-id lookup and no
unique constraint on it; handlers doing plain INSERTs or increments without a natural key.

## Message contracts

- Public events are contracts: put them in the module's contracts package, version the name
  (`.v1`), add fields compatibly, never reuse a name for a different meaning.
- Private (domain) events never leave the module; translate to a public integration event at
  the boundary. A consumer in another module handling a type from `<module>/domain/events`
  is a leak.
- Carry what consumers need to act without calling back synchronously (or accept the call
  and say why it must be synchronous).

## Questions to ask

- What does one lost message cost? One duplicate?
- How many messages a day, and how many get lost or stuck today? How long does a manual fix
  take?
- Does the flow cross a process or deployment-unit boundary?
- What is the idempotency key? What happens if the handler runs twice?
- Who owns the DLQ, and how is a message fixed and replayed?
- Who cleans up the outbox and inbox, and how often?

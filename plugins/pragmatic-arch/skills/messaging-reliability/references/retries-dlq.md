# Retries, dead-letter queues and housekeeping

## Retry policy

- **Cap every retry loop.** The book suggests 5 or 10 attempts, after which the message is
  moved to the dead-letter queue automatically.
- (plugin defaults) Back off between attempts (e.g. 1 s, 5 s, 30 s, 2 min, 10 min) with
  jitter; retry only transient errors (timeouts, connection loss, lock conflicts); send
  permanent errors (schema mismatch, validation failure, missing aggregate) to the DLQ at once.
- Synchronous calls get a timeout and a bounded retry too, plus a decision for total failure
  (fallback, error to the user, or queue the work).
- A retry policy lives in configuration or code that a reviewer can see — not in a
  `while True` loop.

## Dead-letter queue (DLQ)

A holding area for messages that cannot be delivered or processed (bad schema, a logic error
that always fails). Without one, a poison message must be deleted by hand or keeps blocking
the queue.

Broker configuration that the scanner recognises (`MSG-NO-DLQ` fires when it is missing):

| Broker / library | DLQ and retry cap |
|---|---|
| RabbitMQ | queue argument `x-dead-letter-exchange` (+ `x-dead-letter-routing-key`); quorum queues: `x-delivery-limit` to cap redeliveries |
| Amazon SQS | `RedrivePolicy` with `deadLetterTargetArn` and `maxReceiveCount` |
| Kafka | a dead-letter topic (`<topic>.DLT`), e.g. Spring Kafka `DeadLetterPublishingRecoverer`; Kafka Connect `errors.deadletterqueue.topic.name` |
| Azure Service Bus | built-in dead-letter sub-queue; set and monitor `MaxDeliveryCount` |
| Celery | `max_retries` on tasks with `autoretry_for`; route final failures to a dead-letter queue or table |
| BullMQ | `attempts` + `backoff`; keep failed jobs (`removeOnFail: false`) as the dead-letter set |
| MassTransit | `UseMessageRetry` limits; faulted messages land in the `<queue>_error` queue |

### DLQ runbook (template)

```markdown
## DLQ: <queue name>
Owner: <team>          Alert: DLQ depth > 0 for 15 min, or > 50 messages (plugin default)
1. Inspect: message id, type, payload, last error, attempts, first/last failure time.
2. Classify: transient (dependency was down) / data (bad payload) / bug (handler logic).
3. Fix: deploy the code fix, or correct the payload, or fix the upstream producer.
4. Replay: move the message back to the main queue (or re-insert into the inbox as Received).
   Replays are safe only because handlers are idempotent.
5. Discard policy: who may delete a message, after how long, and where it is archived.
6. Post-incident: if one cause produced many dead letters, run a blameless post-mortem.
```

## Housekeeping

- Outbox and inbox tables grow forever unless cleaned; performance decays. Schedule a job,
  daily in the book's example, that archives processed rows to a history table or deletes
  them (`MSG-OUTBOX-NO-CLEANUP` flags tables without such a job).
- Keep sent/processed rows long enough to deduplicate late duplicates: the retention must
  exceed the longest redelivery window of the broker (plugin addition; e.g. 7 days).
- Options: cron, Celery beat, Spring `@Scheduled`, Quartz, Hangfire, a database TTL or
  time-based partitions dropped as a whole.

Example (PostgreSQL):

```sql
-- daily, off-peak: move processed inbox rows older than 7 days to the archive, then delete
WITH moved AS (
  DELETE FROM invoicing.inbox
  WHERE status = 'Processed' AND processed_at < now() - interval '7 days'
  RETURNING *
)
INSERT INTO invoicing.inbox_archive SELECT * FROM moved;

DELETE FROM patient_treatment.outbox
WHERE status = 'Sent' AND sent_at < now() - interval '7 days';
```

## Monitoring (plugin additions)

- Outbox lag: age of the oldest `NotSent` row; alert when it exceeds a few minutes.
- Inbox backlog: count of `Received` rows; failure rate per handler.
- DLQ depth and growth; broker queue depth; consumer lag (Kafka).
- One dashboard per flow listed in the communication matrix.

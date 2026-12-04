# Node / TypeScript templates (node-postgres, BullMQ, SQS, KafkaJS-style clients)

Examples follow the book's case: Patient Treatment publishes `TreatmentCompleted`, Invoicing
consumes it. Tables live in one schema per module (`patient_treatment`, `invoicing`).

## Stage 1: in-process events (no extra infrastructure)

```ts
import { EventEmitter } from "node:events";

export const bus = new EventEmitter();

bus.on("TreatmentCompleted.v1", (event: TreatmentCompleted) => {
  invoicing.onTreatmentCompleted(event).catch((err) => {
    // Count these: dozens a day is the book's signal to add outbox/inbox.
    logger.error({ err, event }, "event handler failed");
  });
});

// Emit only after COMMIT, never before (a rollback would leave a phantom event).
bus.emit("TreatmentCompleted.v1", { treatmentId, patientId });
```

Redis-backed queues (BullMQ) or a broker are new infrastructure: add them when a trigger
appears, with an ADR.

## Outbox: state change and outbox row in one transaction

```ts
import { randomUUID } from "node:crypto";
import type { Pool, PoolClient } from "pg";

async function inTransaction<T>(pool: Pool, work: (c: PoolClient) => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const result = await work(client);
    await client.query("COMMIT");
    return result;
  } catch (err) {
    await client.query("ROLLBACK");
    throw err;
  } finally {
    client.release();
  }
}

export function completeTreatment(pool: Pool, treatmentId: string): Promise<void> {
  return inTransaction(pool, async (c) => {
    const { rows } = await c.query(
      `UPDATE patient_treatment.treatments SET status = 'Completed'
       WHERE id = $1 AND status <> 'Completed' RETURNING patient_id`,
      [treatmentId],
    );
    if (rows.length === 0) return; // already completed: no new event
    await c.query(
      `INSERT INTO patient_treatment.outbox (id, occurred_at, status, event_type, event_data)
       VALUES ($1, now(), 'NotSent', $2, $3)`,
      [randomUUID(), "TreatmentCompleted.v1", { treatmentId, patientId: rows[0].patient_id }],
    );
  });
}
```

## Outbox relay (every second, from a worker process)

```ts
type Publish = (eventType: string, messageId: string, data: unknown) => Promise<void>;

export function relayOnce(pool: Pool, publish: Publish): Promise<number> {
  return inTransaction(pool, async (c) => {
    const { rows } = await c.query(
      `SELECT id, event_type, event_data FROM patient_treatment.outbox
       WHERE status = 'NotSent' ORDER BY occurred_at LIMIT 100
       FOR UPDATE SKIP LOCKED`,
    );
    for (const row of rows) {
      await publish(row.event_type, row.id, row.event_data); // throws → ROLLBACK, rows stay NotSent
      await c.query(
        `UPDATE patient_treatment.outbox SET status = 'Sent', sent_at = now() WHERE id = $1`,
        [row.id],
      );
    }
    return rows.length;
  });
}
```

A failure mid-batch rolls back the `Sent` marks, so earlier rows are published again:
at-least-once, which is why the consumer deduplicates.

## Inbox + idempotent handler

```ts
export function onTreatmentCompleted(
  pool: Pool,
  messageId: string,
  data: { treatmentId: string; patientId: string },
): Promise<void> {
  return inTransaction(pool, async (c) => {
    const inbox = await c.query(
      `INSERT INTO invoicing.inbox (id, received_at, processed_at, status, event_type, event_data)
       VALUES ($1, now(), now(), 'Processed', $2, $3)
       ON CONFLICT (id) DO NOTHING`,
      [messageId, "TreatmentCompleted.v1", data],
    );
    if (inbox.rowCount === 0) return; // duplicate delivery
    await c.query(
      `INSERT INTO invoicing.invoices (id, treatment_id, patient_id) VALUES ($1, $2, $3)
       ON CONFLICT (treatment_id) DO NOTHING`, // business key: one invoice per treatment
      [randomUUID(), data.treatmentId, data.patientId],
    );
  });
}
```

The inbox row and the handler's writes commit together; a failure rolls both back and the
transport's retry cap applies.

## BullMQ (Redis): capped retries, failed set as the DLQ

```ts
import { Queue, Worker } from "bullmq";

const connection = { host: process.env.REDIS_HOST ?? "localhost", port: 6379 };

export const invoicingQueue = new Queue("invoicing", {
  connection,
  defaultJobOptions: {
    attempts: 5,                                   // book: cap retries (5 or 10)
    backoff: { type: "exponential", delay: 1_000 },
    removeOnComplete: 1_000,                       // housekeeping for completed jobs
    removeOnFail: false,                           // keep failures: they are the dead letters
  },
});

// jobId = message id: BullMQ ignores a duplicate add while the job still exists.
await invoicingQueue.add("TreatmentCompleted.v1", data, { jobId: messageId });

new Worker("invoicing", (job) => onTreatmentCompleted(pool, job.id!, job.data), { connection });
```

Alert on the failed-set size; inspect, fix, then `job.retry()` (DLQ runbook).

## Amazon SQS: redrive policy

```ts
import { CreateQueueCommand, SQSClient } from "@aws-sdk/client-sqs";

await new SQSClient({}).send(
  new CreateQueueCommand({
    QueueName: "invoicing-treatment-completed",
    Attributes: {
      RedrivePolicy: JSON.stringify({ deadLetterTargetArn: dlqArn, maxReceiveCount: "5" }),
      VisibilityTimeout: "60", // longer than the slowest handler
    },
  }),
);
```

Prefer declaring this in infrastructure code (Terraform, CDK) next to the DLQ itself.

## Kafka (KafkaJS-style API): retries then a dead-letter topic

```ts
await consumer.run({
  eachMessage: async ({ topic, message }) => {
    const messageId = message.headers?.message_id?.toString() ?? `${topic}:${message.offset}`;
    try {
      await withRetries(
        () => onTreatmentCompleted(pool, messageId, JSON.parse(message.value!.toString())),
        { attempts: 5, baseDelayMs: 1_000 },
      );
    } catch (err) {
      await producer.send({
        topic: `${topic}.DLT`,
        messages: [{ key: message.key, value: message.value,
                     headers: { ...message.headers, error: String(err) } }],
      });
    }
  },
});

async function withRetries<T>(fn: () => Promise<T>, o: { attempts: number; baseDelayMs: number }) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await fn();
    } catch (err) {
      if (attempt >= o.attempts || isPermanent(err)) throw err;
      await new Promise((r) => setTimeout(r, o.baseDelayMs * 3 ** (attempt - 1)));
    }
  }
}
```

The plain KafkaJS client has no built-in dead-letter topic, so the cap and the DLT are
explicit here. Check the maintenance status of the Kafka client you pick.

## Housekeeping

Schedule the daily SQL from `retries-dlq.md` (node-cron, a Kubernetes CronJob, or the
platform scheduler) and run it on one instance only.

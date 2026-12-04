# Communication between modules

## 1. Classify every interaction

- **Command** — tells the system to act; changes state.
- **Query** — reads without changing state.
- **Event** — a recorded business fact that may trigger further logic elsewhere.

Sync or async? Ask whether the caller needs an immediate result (or an immediate failure
to take another path) and whether the business process is inherently long (order →
shipping → invoice). Commands are sync and events async only by custom: a command may be
accepted quickly (for example 204 No Content) and finish asynchronously through events.

## 2. The rules inside one deployable

| Need | Mechanism |
|---|---|
| answer needed now | **sync call to the target's public facade** (in-process, by reference) |
| react to a fact | **event** on an in-memory queue (in-process) |
| both | combination: facade where an answer is needed, events elsewhere |
| HTTP between modules | **never** — it adds network errors and latency for nothing |

Book case: Invoicing calls Drug Prescription's facade synchronously (it needs the drugs
now); Patient Treatment emits *Treatment completed* to the in-memory queue for Invoicing.

Signals of the forbidden HTTP call: module code calling its own host (`requests` or
`httpx` to `http://localhost…` or a `SELF_URL` setting; `fetch`/`axios` to the app's own
port or `APP_URL`; `RestTemplate`/`WebClient`/`@FeignClient` pointing at the app itself;
an `HttpClient` whose base address is the app's own URL). The plugin reports
`MOD-SELF-HTTP`.

## 3. Event transport: in-memory first

- Start with an **in-memory queue** — the simplest async set-up in one process, and
  groundwork for a later broker.
- Move to an **external broker** when message volume outgrows the in-memory queue, or
  managing it becomes painful (many complaints are the cue), or when modules are about to
  be extracted into separate deployment units (then a broker is required).
- Cost of the move: in-process speed and reliability traded for network errors, latency
  and one more component. A broker used only for in-app module events at low traffic with
  no extraction plan is premature.

## 4. Reliability: when outbox and inbox pay off

| Pattern | Guarantee | Mechanism |
|---|---|---|
| none | at-most-once (loss possible) | publish after commit; acceptable when loss costs little (marketing SMS) |
| **Outbox** | at-least-once delivery | state change and outgoing message row written in the **same transaction**; a background job publishes unsent rows and marks them sent; consumers must tolerate duplicates |
| **Inbox** + idempotent handler | exactly-once processing | receiver stores each message (id = sender's message id), processes it, marks it processed; the handler logic itself must be idempotent |

Thresholds from the book: implement outbox/inbox when delivery failures happen **dozens
of times a day**; at about **one failure every two weeks** a manual fix is fine. Once
units run as separate processes, outbox/inbox plus a broker become mandatory. Add a retry
cap (5 or 10) and a dead-letter queue with the broker, and a daily cleanup job for
processed outbox/inbox rows.

Book Stage-2 flow: Patient Treatment → outbox → job sends to the in-memory queue →
Invoicing stores it in its inbox → processes it idempotently.

Details per stack (templates, DLQ settings): the `messaging-reliability` skill.

## 5. Communication matrix

One row per interaction; it feeds the deployment step's `deployment` block
(`communication`: `from`, `to`, `style` command|query|event, `sync`).

| From | To | Kind | Sync | Transport | Guarantee | Idempotency key | Retry cap | DLQ |
|---|---|---|---|---|---|---|---|---|
| invoicing | drug-prescription | query | yes | facade | — | — | — | — |
| patient-treatment | invoicing | event *Treatment completed* | no | in-memory queue | at-least-once (outbox) + inbox | message id | 5 | after broker |

## 6. Questions

- Is each interaction a command, query or event? Does the caller need the result now?
- Is each event private (stays in the module) or public (integration)?
- What does a lost message cost? A duplicate?
- How often do deliveries fail today, and how long does a manual repair take?
- Is the in-memory queue coping; are developers complaining?
- Who owns the dead-letter queue and the reprocessing procedure? Who cleans the tables?

## 7. Pitfalls

- HTTP between modules of the same process.
- Private events consumed by other modules (couples them to internals).
- Dual write: saving and then publishing outside the transaction (lost or phantom events).
- Premature broker or outbox at MVP load.
- Unbounded outbox/inbox tables (no archive or delete job).
- Endless retries without a dead-letter queue.

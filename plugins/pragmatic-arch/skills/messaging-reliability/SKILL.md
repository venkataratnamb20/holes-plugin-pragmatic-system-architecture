---
name: messaging-reliability
description: "Use when modules or services talk through events, queues or a broker (Kafka, RabbitMQ, SQS, Celery), when messages are duplicated, lost or processed twice, or when choosing sync vs async, delivery guarantees, outbox/inbox, retries or dead-letter queues."
user-invocable: false
---

# Messaging reliability (book Steps 4 and 7)

Goal: every interaction between modules or services is classified, gets the simplest style and
transport that meets its needs, and every asynchronous flow has an explicit guarantee, a retry
cap, a dead-letter path and housekeeping — sized to the system's current stage.

## Hard rules

1. **Classify first**: command (asks for a state change), query (reads, changes nothing),
   event (a business fact that happened, past tense). Events are private (stay inside the
   module) or public (integration contract for others).
2. **Sync or async = two questions.** Does the caller need an immediate answer (or immediate
   failure, to take another path)? Does the flow need strong consistency? Yes to either →
   synchronous; otherwise an event. A command may still finish asynchronously: accept fast
   (e.g. 204), then emit an event.
3. **Inside one process, modules never call each other over HTTP**: synchronous = in-process
   public API; asynchronous = in-memory queue first. Between deployment units, events are the
   default and direct HTTP is kept for critical operations that need an immediate answer.
4. **Guarantee per flow, chosen by the business cost of loss vs duplication**: at-most-once
   (loss acceptable), at-least-once via outbox (nothing may be lost), exactly-once
   processing via inbox plus an idempotent handler (duplicates would hurt). No silver bullet.
5. **Business cost of loss first, frequency second.** In Stage 1 an in-memory queue without
   outbox/inbox is fine for internal events while failures are rare (about one every two
   weeks → fix by hand) and a lost one is cheap to repair. Add outbox and inbox when failures
   reach dozens a day, always once messages cross process boundaries, and from the start for
   work that must not be lost, such as calls to an external provider moved off the request
   path (payments, payouts, contracts).
6. **Retries are capped** (the book suggests 5 or 10 attempts), then the message moves to a
   dead-letter queue automatically. Never an endless retry loop; never delete poison
   messages by hand.
7. **An inbox does not make a handler idempotent.** The handler logic must tolerate a replay.
8. **Housekeeping is part of the design**: a scheduled job (daily) archives or deletes
   processed outbox and inbox rows.
9. **No external broker inside a monolith without a trigger**: message volume beyond what
   the in-memory queue handles, operational pain with it, or preparing a module for
   extraction. Once units are separate processes, a broker is required; run 3 instances.

## When a broker is requested without a trigger

"Add Kafka", "we need RabbitMQ between the modules": do not install it, and do not wave it
away. Ask what it should fix (volume, lost events, preparing an extraction, a team's wish),
then compute: messages per second with `pa capacity rps --requests-per-day N`, today's
lost or stuck events, and whether any flow crosses deployment units (`pa scan messaging
deployment`). Explain with those numbers, respectfully, why the in-process queue (or an
outbox table) still covers it, offer that smallest step, and name the revisit triggers
(message rate, lost events per day, a unit being extracted). Ask before writing an ADR,
`deployment.md` or code; if the user still chooses the broker, record their decision with its
operating cost (3 instances, DLQ ownership) once they approve. Splitting units as well? Use the
`deployment-strategy` skill's pushback steps.

## Procedure

1. **List interactions** from the `domain` block (`relations`), the bounded-context canvases
   (inbound commands/queries, outbound events) and, on brownfield, the code.
2. **Classify each** (rule 1) and **choose sync or async** (rule 2). Write one line of "why
   sync" for every synchronous interaction.
3. **Pick the transport**: in-process call; in-memory queue; events persisted in the DB and
   processed by a recurring job; external broker. Prefer the first that works today.
4. **Pick the guarantee per async flow** (rule 4) and record: idempotency key, retry cap,
   backoff, DLQ name, DLQ owner. Details in
   [references/outbox-inbox.md](references/outbox-inbox.md).
5. **Size to the stage**: ask how many messages a day and how many get lost or stuck today;
   check whether the flow crosses deployment units (`deployment` block, `scan deployment`).
6. **Implement** with the per-stack template (index below) and add the DLQ runbook and
   cleanup job from [references/retries-dlq.md](references/retries-dlq.md).
7. **Check the code**: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan messaging deployment --format json`.
   Read the findings stage-aware: `MSG-DUAL-WRITE` and `MSG-NO-IDEMPOTENCY` are high only
   with an external broker across deployment units and info for in-process buses;
   `MSG-NO-DLQ` flags queues or consumers without a DLQ or retry cap;
   `MSG-OUTBOX-NO-CLEANUP` flags missing housekeeping. Metrics: `brokers`,
   `outbox_present`, `inbox_present`.
8. **Record, once the user agrees**: the communication matrix in
   `docs/architecture/deployment.md`, the `communication` list of its `deployment` block, and
   an ADR for each new mechanism (broker, outbox/inbox) via the `architecture-decision-log`
   skill: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Add outbox and inbox for cross-module events"`.

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan messaging
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan messaging deployment --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --requests-per-day 13000000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Add outbox and inbox for cross-module events"
```

`capacity rps` turns a daily message count into messages per second (average, peak and the
3× check) when judging whether the in-memory queue still copes.

## Artifact: communication matrix in `docs/architecture/deployment.md`

| Producer | Consumer | Kind | Sync? | Why sync | Transport | Guarantee | Idempotency key | Retry cap | DLQ |
|---|---|---|---|---|---|---|---|---|---|
| patient-treatment | invoicing | public event TreatmentCompleted | no | — | in-memory queue | at-least-once + inbox | message id | 5 | invoicing.dlq |
| invoicing | drug-prescription | query | yes | price needed now | public API | — | — | — | — |

Mirror each row in the `deployment` block (the deployment-strategy skill owns the rest of it):

```pragmatic-arch deployment
{"verdict": "single-unit", "instances": 1,
 "communication": [{"from": "patient-treatment", "to": "invoicing", "style": "event", "sync": false},
                   {"from": "invoicing", "to": "drug-prescription", "style": "query", "sync": true}],
 "revisit_triggers": ["lost or stuck events reach dozens a day → outbox/inbox"]}
```

Keep one `deployment` block per repository: edit the existing one instead of adding another.

## Read when…

- `${CLAUDE_PLUGIN_ROOT}/skills/architecture-journey/references/principles.md`: before
  recommending a broker or any new component (the 12 guardrails).
- [references/outbox-inbox.md](references/outbox-inbox.md): choosing a guarantee, the failure
  cases, outbox and inbox tables and processors, idempotent handler techniques, stage
  thresholds.
- [references/retries-dlq.md](references/retries-dlq.md): retry caps and backoff, DLQ
  configuration per broker, the DLQ runbook, housekeeping jobs.
- [references/python.md](references/python.md): Python (SQLAlchemy, Celery, RabbitMQ/pika,
  in-memory bus).
- [references/dotnet-masstransit.md](references/dotnet-masstransit.md): .NET with
  MassTransit and EF Core outbox/inbox.
- [references/java-spring.md](references/java-spring.md): Java with Spring Modulith events,
  Spring Kafka and Spring AMQP.
- [references/node.md](references/node.md): Node/TypeScript with PostgreSQL, BullMQ, SQS and
  KafkaJS.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.

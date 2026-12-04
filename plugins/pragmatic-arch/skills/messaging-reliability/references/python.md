# Python templates (SQLAlchemy 2.x, pika/RabbitMQ, Celery)

Adapt names and schemas; keep the shapes. Module schemas follow the modular-monolith rule
(one schema per module). Examples use the book's case: Patient Treatment publishes
`TreatmentCompleted`, Invoicing consumes it.

## Stage 1: in-process bus (no outbox while failures are rare)

```python
import logging
from collections import defaultdict
from collections.abc import Callable

logger = logging.getLogger(__name__)
Handler = Callable[[dict], None]


class InMemoryBus:
    """In-process events between modules of one deployable (book Stage 1)."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self._handlers[event_type].append(handler)

    def publish(self, event_type: str, data: dict) -> None:
        for handler in self._handlers[event_type]:
            try:
                handler(data)
            except Exception:
                # Count these: dozens a day is the book's signal to add outbox/inbox.
                logger.exception("event handler failed", extra={"event_type": event_type})
```

Publish only AFTER the transaction commits (never before: a rollback would leave a phantom
event). Keep a failure counter or log query: it tells you when the threshold is reached.

## Outbox: model and write in the same transaction

```python
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OutboxMessage(Base):
    __tablename__ = "outbox"
    __table_args__ = {"schema": "patient_treatment"}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    status: Mapped[str] = mapped_column(String(16), default="NotSent", index=True)
    event_type: Mapped[str] = mapped_column(String(200))
    event_data: Mapped[dict] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


def complete_treatment(session: Session, treatment_id: uuid.UUID) -> None:
    with session.begin():  # one transaction: state change + outbox row
        treatment = session.get_one(Treatment, treatment_id)
        treatment.complete()
        session.add(
            OutboxMessage(
                event_type="TreatmentCompleted.v1",
                event_data={
                    "treatment_id": str(treatment_id),
                    "patient_id": str(treatment.patient_id),
                },
            )
        )
```

## Outbox relay (run every second from a worker, cron or Celery beat)

```python
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

Publish = Callable[[str, str, dict], None]  # (event_type, message_id, data)


def relay_once(make_session: sessionmaker[Session], publish: Publish, batch: int = 100) -> int:
    with make_session() as session, session.begin():
        rows = session.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.status == "NotSent")
            .order_by(OutboxMessage.occurred_at)
            .limit(batch)
            .with_for_update(skip_locked=True)  # safe with several relay instances
        ).all()
        for row in rows:
            try:
                publish(row.event_type, str(row.id), row.event_data)
            except Exception as exc:  # broker down: keep NotSent, retry on the next pass
                row.attempts += 1
                row.last_error = str(exc)[:500]
                break
            row.status, row.sent_at = "Sent", _now()
        return len(rows)
```

If the commit fails after a publish, the row is sent again: that is at-least-once, so the
consumer must deduplicate.

## RabbitMQ publisher and consumer with a capped retry and a DLQ (pika)

```python
import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.confirm_delivery()  # basic_publish raises if the broker does not confirm

channel.exchange_declare("events", exchange_type="topic", durable=True)
channel.exchange_declare("invoicing.dlx", exchange_type="fanout", durable=True)
channel.queue_declare("invoicing.dlq", durable=True)
channel.queue_bind("invoicing.dlq", "invoicing.dlx")
channel.queue_declare(
    "invoicing.treatment-completed",
    durable=True,
    arguments={
        "x-queue-type": "quorum",
        "x-delivery-limit": 5,  # book: cap retries (5 or 10), then dead-letter
        "x-dead-letter-exchange": "invoicing.dlx",
    },
)
channel.queue_bind("invoicing.treatment-completed", "events", "TreatmentCompleted.v1")


def publish(event_type: str, message_id: str, data: dict) -> None:
    channel.basic_publish(
        exchange="events",
        routing_key=event_type,
        body=json.dumps(data),
        properties=pika.BasicProperties(
            message_id=message_id,
            type=event_type,
            delivery_mode=2,
            content_type="application/json",
        ),
    )


def on_message(ch, method, properties, body) -> None:
    try:
        handle_treatment_completed(make_session, properties.message_id, json.loads(body))
    except TransientError:
        ch.basic_nack(method.delivery_tag, requeue=True)  # counts toward x-delivery-limit
    except Exception:
        ch.basic_nack(method.delivery_tag, requeue=False)  # permanent error: straight to DLQ
    else:
        ch.basic_ack(method.delivery_tag)


channel.basic_qos(prefetch_count=10)
channel.basic_consume("invoicing.treatment-completed", on_message)
```

Requeueing retries immediately. For spaced retries, route failures through a delay queue
(a queue with `x-message-ttl` whose dead-letter exchange points back at the work queue).

## Inbox + idempotent handler (PostgreSQL, one transaction)

```python
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert


def handle_treatment_completed(make_session, message_id: str, data: dict) -> None:
    msg_id = uuid.UUID(message_id)
    with make_session() as session, session.begin():
        inserted = session.execute(
            insert(InboxMessage)
            .values(
                id=msg_id, event_type="TreatmentCompleted.v1", event_data=data, status="Received"
            )
            .on_conflict_do_nothing(index_elements=["id"])
        ).rowcount
        if inserted == 0:
            return  # seen before: acknowledge and stop
        # Idempotent by business key too: one invoice per treatment (unique constraint).
        create_invoice_once(session, treatment_id=data["treatment_id"])
        session.execute(
            update(InboxMessage)
            .where(InboxMessage.id == msg_id)
            .values(status="Processed", processed_at=_now())
        )
```

A failure rolls back the inbox row as well, so the broker redelivers and the retry cap
applies. `InboxMessage` mirrors `OutboxMessage` in the `invoicing` schema with a primary key
on `id`.

## Celery tasks: capped retries and a dead-letter table

```python
from celery.signals import task_failure


@app.task(
    bind=True,
    acks_late=True,  # redeliver if the worker dies mid-task
    autoretry_for=(TransientError,),
    max_retries=5,  # book: cap retries
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
)
def create_invoice_task(self, message_id: str, data: dict) -> None:
    handle_treatment_completed(make_session, message_id, data)


@task_failure.connect
def dead_letter(sender=None, task_id=None, exception=None, args=None, kwargs=None, **_):
    # Final failure after retries: park it for inspection and replay (DLQ runbook).
    with make_session() as session, session.begin():
        session.add(
            DeadLetter(
                task=sender.name, task_id=task_id, args=args, kwargs=kwargs, error=repr(exception)
            )
        )
```

`task_failure` fires once the task has finally failed (retries raise `Retry`, not a failure).

## Housekeeping (daily)

Use the SQL in `retries-dlq.md`, scheduled with Celery beat, cron or the platform scheduler.
Keep processed rows longer than the broker's redelivery window so late duplicates are still
recognised.

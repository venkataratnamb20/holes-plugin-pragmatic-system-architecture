"""Behaviour of the ``messaging`` analyzer rules on small in-memory repositories."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from pragmatic_arch.analyzers.messaging import (
    ANALYZER,
    RULES,
    consumer_sites,
    queue_declarations,
    store_declarations,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context

CFG = parse_config({})


def _run(files: Mapping[str, str], ctx: Context) -> AnalyzerResult:
    return ANALYZER(snapshot_from_texts(files), CFG, ctx)


def _rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


def _where(findings: list[Finding]) -> list[tuple[str, int | None, Severity]]:
    return [(f.location.path, f.location.line, f.severity) for f in findings if f.location]


def test_spec_shape() -> None:
    assert ANALYZER.name == "messaging"
    assert ANALYZER.steps == (4, 7)
    assert ANALYZER.requires == ()
    categories = {r.id: r.category for r in RULES}
    assert categories == {
        "MSG-DUAL-WRITE": "missing-outbox",
        "MSG-NO-DLQ": "missing-dlq",
        "MSG-NO-IDEMPOTENCY": "missing-idempotency",
        "MSG-OUTBOX-NO-CLEANUP": "tech-debt",
    }


def test_empty_repository(context: Context) -> None:
    result = _run({}, context)
    assert result.findings == ()
    assert result.metrics == {
        "brokers": [],
        "outbox_present": False,
        "inbox_present": False,
        "in_process_buses": [],
        "transport": "none",
    }


SERVICES = {
    "services/orders/Dockerfile": "FROM node:20\n",
    "services/inventory/Dockerfile": "FROM node:20\n",
    "db/Dockerfile": "FROM postgres:16\n",
    "services/orders/src/events.ts": (
        'import amqp from "amqplib";\n'
        "export async function publish(e) { (await ch()).publish(EX, e.type, buf(e)); }\n"
    ),
    "services/orders/src/routes.ts": (
        'router.post("/orders", async (req, res) => {\n'
        "  await insertOrder(order);\n"
        "  await publish({ type: 'order.placed' });\n"
        "});\n"
    ),
    "services/inventory/src/consumer.ts": (
        'import amqp from "amqplib";\n'
        "// TODO: add a dead-letter exchange\n"
        "export async function start() {\n"
        "  await channel.assertQueue(QUEUE, { durable: true });\n"
        "  await channel.consume(QUEUE, async (msg) => {\n"
        "    try { await handle(msg); channel.ack(msg); }\n"
        "    catch (e) { channel.nack(msg, false, false); }\n"
        "  });\n"
        "}\n"
    ),
    "db/0001.sql": "CREATE TABLE processed_messages (id text);\n",
    "README.md": "We use RabbitMQ and Kafka.\n",
    "docs/notes.adoc": "kafkajs everywhere\n",
    "package-lock.json": '{"kafkajs": "1"}\n',
    "tests/consumer.test.ts": 'import { Kafka } from "kafkajs";\n',
}


def test_external_broker_across_units(context: Context) -> None:
    result = _run(SERVICES, context)
    assert _where(_rule(result, "MSG-DUAL-WRITE")) == [
        ("services/orders/src/routes.ts", 3, Severity.HIGH)
    ]
    dual = _rule(result, "MSG-DUAL-WRITE")[0]
    assert dual.message == (
        "<lambda> writes the database (line 2) and publishes via publish without an outbox "
        "over an external broker shared by several deployment units."
    )
    assert dual.confidence == "medium"
    dlq = _rule(result, "MSG-NO-DLQ")
    assert _where(dlq) == [("services/inventory/src/consumer.ts", 4, Severity.HIGH)]
    assert dlq[0].message == (
        "The rabbitmq queue has no dead-letter queue or retry cap and rejected messages are "
        "dropped."
    )
    idem = _rule(result, "MSG-NO-IDEMPOTENCY")
    assert _where(idem) == [("services/inventory/src/consumer.ts", 5, Severity.MEDIUM)]
    cleanup = _rule(result, "MSG-OUTBOX-NO-CLEANUP")
    assert _where(cleanup) == [("db/0001.sql", 1, Severity.LOW)]
    # No scheduled jobs in this repository: cleanup may run elsewhere, so low confidence.
    assert cleanup[0].confidence == "low"
    assert cleanup[0].message.startswith(
        "The inbox table processed_messages has no archive or cleanup job in this repository"
    )
    assert result.metrics == {
        "brokers": ["rabbitmq"],
        "outbox_present": False,
        "inbox_present": True,
        "in_process_buses": [],
        "transport": "external",
    }


def test_single_unit_with_external_broker_is_one_level_lower(context: Context) -> None:
    files = {
        "Dockerfile": "FROM python:3.12\n",
        "app/orders.py": (
            "from confluent_kafka import Producer\n"
            "def place(session, producer):\n"
            "    session.commit()\n"
            "    producer.produce('orders', b'x')\n"
        ),
    }
    result = _run(files, context)
    assert _where(result.findings) == [("app/orders.py", 4, Severity.MEDIUM)]
    assert "over an external broker." in result.findings[0].message


def test_in_process_bus_is_never_above_info(context: Context) -> None:
    files = {
        "app/shared/events.py": (
            "class EventBus:\n"
            "    def publish(self, event):\n"
            "        for handler in self._subscribers[type(event)]:\n"
            "            handler(event)\n"
        ),
        "app/loans/api.py": (
            "def borrow(self):\n    self._conn.commit()\n    self._bus.publish(LoanStarted())\n"
        ),
        "app/billing/handlers.py": "def register(bus, a):\n    bus.subscribe(LoanReturned, a.on)\n",
        "app/notify/handlers.py": "def register(bus, a):\n    bus.subscribe(LoanStarted, a.on)\n",
    }
    result = _run(files, context)
    assert {f.severity for f in result.findings} == {Severity.INFO}
    assert _where(result.findings) == [
        ("app/billing/handlers.py", 2, Severity.INFO),
        ("app/loans/api.py", 3, Severity.INFO),
    ]
    idem = _rule(result, "MSG-NO-IDEMPOTENCY")[0]
    assert idem.message == (
        "2 in-process event handler file(s) have no processed-message check; acceptable while "
        "the bus is in-memory (Stage 1)."
    )
    assert "Stage 1" in _rule(result, "MSG-DUAL-WRITE")[0].message
    assert result.metrics["transport"] == "in-process"
    assert result.metrics["in_process_buses"] == ["in-process-bus"]


def test_framework_outbox_and_inbox_cover_their_unit(context: Context) -> None:
    files = {
        "a/Dockerfile": "FROM dotnet\n",
        "b/Dockerfile": "FROM dotnet\n",
        "a/Bus.cs": "x.AddEntityFrameworkOutbox<Db>(o => {}); cfg.UsingRabbitMq((c, r) => {});\n",
        "a/Handler.cs": (
            "class H : IConsumer<Evt> {\n"
            "  public async Task Consume(Ctx c)\n"
            "  { await db.SaveChangesAsync(); await bus.Publish(e); }\n"
            "}\n"
        ),
        "b/Bus.cs": "cfg.UsingRabbitMq((c, r) => {});\n",
        "b/Handler.cs": (
            "class H : IConsumer<Evt> {\n"
            "  public async Task Consume(Ctx c)\n"
            "  { await db.SaveChangesAsync(); await bus.Publish(e); }\n"
            "}\n"
        ),
    }
    result = _run(files, context)
    assert [(f.rule_id, f.location.path) for f in result.findings if f.location] == [
        ("MSG-NO-IDEMPOTENCY", "b/Handler.cs"),
        ("MSG-DUAL-WRITE", "b/Handler.cs"),
    ]
    assert result.metrics["outbox_present"] is True
    assert result.metrics["inbox_present"] is True
    assert result.metrics["brokers"] == ["masstransit", "rabbitmq"]


def test_inbox_table_covers_its_unit_and_cleanup_is_found(context: Context) -> None:
    files = {
        "app/schema.sql": (
            "CREATE TABLE outbox_messages (id int);\nCREATE TABLE inbox_messages (id int);\n"
        ),
        "app/jobs.py": "def cleanup():\n    db.execute('DELETE FROM outbox_messages WHERE sent')\n",
        "app/handlers.py": (
            "@shared_task\ndef on_paid(event_id):\n    db.commit()\n    notify.delay(event_id)\n"
        ),
    }
    result = _run(files, context)
    assert [(f.rule_id, f.location.line) for f in result.findings if f.location] == [
        ("MSG-DUAL-WRITE", 4),
        ("MSG-OUTBOX-NO-CLEANUP", 2),
    ]
    assert result.findings[0].severity == Severity.MEDIUM


def test_deployment_results_drive_topology(context: Context) -> None:
    deployment = AnalyzerResult(
        "deployment",
        (),
        {
            "deployable_count": 2,
            "deployables": [{"name": "a", "path": "a/Dockerfile"}, "junk", {"name": "k"}],
        },
    )
    ctx = replace(context, results=MappingProxyType({"deployment": deployment}))
    files = {
        "a/app.py": "import pika\ndef f(session, channel):\n    session.commit()\n"
        "    channel.basic_publish('x', 'k', b'')\n"
    }
    assert _run(files, ctx).findings[0].severity == Severity.HIGH
    listless = AnalyzerResult("deployment", (), {"deployable_count": 1, "deployables": None})
    ctx = replace(context, results=MappingProxyType({"deployment": listless}))
    assert _run(files, ctx).findings[0].severity == Severity.MEDIUM


def test_deadline_makes_the_result_partial(context: Context) -> None:
    ctx = replace(context, deadline=0.0, clock=lambda: 1.0)
    result = _run({"a.py": "import pika\n"}, ctx)
    assert result.metrics["partial"] is True
    assert result.errors == ("stopped at the deadline; results are partial",)


# --- queue declarations ---------------------------------------------------------------------


def test_rabbit_dead_letter_arguments_and_policies(context: Context) -> None:
    with_dlx = "import pika\nch.queue_declare('q', arguments={'x-dead-letter-exchange': 'dlx'})\n"
    assert queue_declarations("a.py", with_dlx, "python") == ()
    files = {
        "a.py": "import pika\nch.queue_declare('q')\n",
        "rabbit/definitions.json": '{"policies": [{"definition": {"dead-letter-exchange": "d"}}]}',
    }
    assert _rule(_run(files, context), "MSG-NO-DLQ") == []


def test_sqs_terraform_cloudformation_and_sdk() -> None:
    tf = (
        'resource "aws_sqs_queue" "orders" {\n  name = "orders"\n}\n'
        'resource "aws_sqs_queue" "orders_dlq" {\n  name = "orders-dlq"\n}\n'
        'resource "aws_sqs_queue" "payments" {\n'
        "  redrive_policy = jsonencode({ deadLetterTargetArn = aws_sqs_queue.parked.arn })\n"
        "}\n"
        'resource "aws_sqs_queue" "parked" {\n  name = "parked"\n}\n'
        'resource "aws_sqs_queue" "broken" {\n'
    )
    sites = queue_declarations("infra/sqs.tf", tf)
    assert [(s.line, s.name) for s in sites] == [(1, "orders"), (13, "broken")]
    cfn = (
        "Resources:\n"
        "  Orders:\n    Type: AWS::SQS::Queue\n    Properties:\n      VisibilityTimeout: 30\n"
        "  Payments:\n    Type: AWS::SQS::Queue\n    Properties:\n"
        "      RedrivePolicy: { deadLetterTargetArn: !GetAtt PaymentsDlq.Arn }\n"
        "  PaymentsDlq:\n    Type: AWS::SQS::Queue\n"
    )
    assert [(s.line, s.name) for s in queue_declarations("template.yaml", cfn)] == [(2, "Orders")]
    sdk = "const c = new SQSClient({}); // client-sqs\nawait c.send(new CreateQueueCommand({}));\n"
    assert [s.kind for s in queue_declarations("q.ts", sdk, "typescript")] == ["sqs-queue"]


def test_kafka_consumers_need_a_dead_letter_topic() -> None:
    java = '@KafkaListener(topics = "orders")\nvoid on(String m) {}\n'
    assert [s.kind for s in queue_declarations("L.java", java, "java")] == ["kafka-consumer"]
    java_ok = java + "new DeadLetterPublishingRecoverer(template);\n"
    assert queue_declarations("L.java", java_ok, "java") == ()


# --- consumers and stores -------------------------------------------------------------------


def test_consumer_sites() -> None:
    handler = "public class H : IIntegrationEventHandler<OrderPaid> { }\n"
    assert [s.kind for s in consumer_sites(handler, "csharp")] == ["broker-consumer"]
    interface = "public interface IIntegrationEventHandler<in T> { }\n"
    assert consumer_sites(interface, "csharp") == ()
    adapter = (
        "public class RabbitMQEventBus : IEventBus {\n"
        "  void Start() { channel.BasicConsume(q, false, consumer); }\n}\n"
    )
    assert consumer_sites(adapter, "csharp") == ()
    deduped = "channel.consume(Q, async (m) => { if (await alreadyProcessed(m)) return; });\n"
    assert consumer_sites(deduped, "typescript") == ()
    mediatr = "public class D : INotificationHandler<Shipped> { }\n"
    assert [s.kind for s in consumer_sites(mediatr, "csharp")] == ["in-process-handler"]
    assert consumer_sites("x: 1", "yaml") == ()


def test_store_declarations() -> None:
    text = (
        "CREATE TABLE IF NOT EXISTS app.outbox_messages (id int);\n"
        '__tablename__ = "inbox"\n'
        'b.ToTable("IntegrationEventLog");\n'
        "services.AddEntityFrameworkOutbox<Db>();\n"
    )
    sites = [(s.line, s.kind, s.name) for s in store_declarations(text)]
    assert sites == [
        (1, "outbox", "outbox_messages"),
        (2, "inbox", "inbox"),
        (3, "outbox", "integrationeventlog"),
        (4, "framework", "AddEntityFrameworkOutbox"),
    ]

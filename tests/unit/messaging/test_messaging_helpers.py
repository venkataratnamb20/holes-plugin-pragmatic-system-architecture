"""Unit tests for the pure helpers of ``analyzers.messaging``."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.messaging import (
    TRANSPORTS,
    call_sites,
    detect_transports,
    dual_writes,
    function_blocks,
    mask_code,
    scaled_severity,
)
from pragmatic_arch.core.model import Severity

# --- masking -------------------------------------------------------------------------------


def test_mask_code_blanks_strings_and_comments_keeping_layout() -> None:
    text = 'x = "publish(a)"  # publish(b)\ny = 1\n'
    masked = mask_code(text, "python")
    assert len(masked) == len(text)
    assert masked.count("\n") == 2
    assert "publish" not in masked
    assert masked.startswith('x = "')
    ts = "const a = `x\n${publish(e)}`; // c\n/* d\n e */ save();\n"
    masked_ts = mask_code(ts, "typescript")
    assert len(masked_ts) == len(ts)
    assert "publish" not in masked_ts
    assert "save();" in masked_ts
    assert mask_code("a: publish(x)", "yaml") == "a: publish(x)"


# --- function blocks -------------------------------------------------------------------------


def test_python_blocks_follow_indentation() -> None:
    text = (
        "class A:\n"
        "    def first(self):\n"
        '        """doc\n\nstill doc"""\n'
        "        x = 1\n"
        "\n"
        "        return x\n"
        "    async def second(self):\n"
        "        pass\n"
        "def top():\n"
        "    def inner():\n"
        "        pass\n"
        "    return inner\n"
    )
    blocks = function_blocks(text, "python")
    assert [(b.name, b.line, text[b.start : b.end].count("\n")) for b in blocks] == [
        ("first", 2, 7),
        ("second", 9, 2),
        ("top", 11, 4),
        ("inner", 12, 2),
    ]


def test_clike_blocks_detect_methods_arrows_and_skip_control_flow() -> None:
    text = (
        "class Svc {\n"
        "  async save(o: Order): Promise<void> {\n"
        "    if (o) { await repo.save(o); } else { x(); }\n"
        "  }\n"
        "}\n"
        'router.post("/x", async (req, res) => {\n'
        "  for (const a of b) { c(); }\n"
        "});\n"
        "func (r *Repo) Store(ctx context.Context) error {\n  return nil\n}\n"
        "const obj = { a: 1 };\n"
        "publish({ type: 'x' });\n"
    )
    blocks = function_blocks(text, "typescript")
    assert [(b.name, b.line) for b in blocks] == [
        ("save", 2),
        ("<lambda>", 6),
        ("Store", 9),
    ]


def test_unbalanced_braces_do_not_crash() -> None:
    assert function_blocks("}}} void f() { {", "java") == ()


# --- call sites ------------------------------------------------------------------------------


def test_call_sites_skip_declarations() -> None:
    text = (
        "def publish(self, event):\n"
        "    self._bus.publish(event)\n"
        "    publish(event)\n"
        "    await publish(event)\n"
        "    if publish(x): pass\n"
    )
    sites = call_sites(mask_code(text, "python"), "python", "publish")
    assert [(s.line, s.receiver) for s in sites] == [(2, "_bus"), (3, ""), (4, ""), (5, "")]
    java = (
        "public void publish(Event e) {}\n"
        "Task<int> Publish(E e) { return bus.Publish(e); }\n"
        "  publish(e: E): void {\n"
        "  }\n"
        "  publish(e, () => { done(); });\n"
    )
    found = call_sites(mask_code(java, "typescript"), "typescript", "publish|Publish")
    assert [(s.line, s.callee, s.receiver) for s in found] == [
        (2, "Publish", "bus"),
        (5, "publish", ""),
    ]


# --- transports ------------------------------------------------------------------------------


def test_transport_registry_is_well_formed() -> None:
    names = [t.name for t in TRANSPORTS]
    assert len(names) == len(set(names))
    assert {"rabbitmq", "kafka", "sqs", "mediatr", "in-process-bus"} <= set(names)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('import amqp from "amqplib";', {"rabbitmq"}),
        ("from confluent_kafka import Producer", {"kafka"}),
        ("boto3.client('sqs')", {"sqs"}),
        ("from azure.servicebus import ServiceBusClient", {"azure-service-bus"}),
        ("x.UsingRabbitMq((ctx, cfg) => {})", {"masstransit", "rabbitmq"}),
        ("cfg.UsingInMemory();", {"masstransit-in-memory"}),
        ("from celery import shared_task", {"celery"}),
        ("import { Queue } from 'bullmq';", {"bullmq"}),
        ("await r.xadd('s', {})", {"redis-streams"}),
        ("nc = await nats.connect()", {"nats"}),
        ("services.AddMediatR(cfg => {});", {"mediatr"}),
        ("class EventBus:\n    def publish(self, e): ...", {"in-process-bus"}),
        ("q = asyncio.Queue()", {"asyncio-queue"}),
        ("import { EventEmitter } from 'events';", {"event-emitter"}),
        ("@EventListener\nvoid on(E e) {}", {"spring-events"}),
        ("image: confluentinc/cp-kafka:7.6.0", {"kafka"}),
        ("endpoint.UseTransport<RabbitMQTransport>();", {"nservicebus", "rabbitmq"}),
        ("nothing here", set()),
    ],
)
def test_detect_transports(text: str, expected: set[str]) -> None:
    assert set(detect_transports(text)) == expected


def test_custom_bus_marker_is_ignored_next_to_an_external_client() -> None:
    text = "using RabbitMQ.Client;\npublic class RabbitMQEventBus : IEventBus {}\n"
    assert set(detect_transports(text)) == {"rabbitmq"}


# --- severity ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("top", "transport", "crosses", "expected"),
    [
        (Severity.HIGH, "external", True, Severity.HIGH),
        (Severity.HIGH, "external", False, Severity.MEDIUM),
        (Severity.MEDIUM, "external", False, Severity.LOW),
        (Severity.LOW, "external", False, Severity.INFO),
        (Severity.HIGH, "in-process", True, Severity.INFO),
        (Severity.HIGH, "none", False, Severity.INFO),
    ],
)
def test_scaled_severity(top: Severity, transport: str, crosses: bool, expected: Severity) -> None:
    assert scaled_severity(top, transport, crosses=crosses) == expected


# --- dual writes -----------------------------------------------------------------------------


def test_dual_write_commit_then_publish_python() -> None:
    text = (
        "def borrow(self):\n"
        "    loan = self._loans.add(x)\n"
        "    self._conn.commit()\n"
        "    self._bus.publish(LoanStarted(loan.id))\n"
        "def read(self):\n"
        "    self._bus.publish(Viewed())\n"
        "def store(self):\n"
        "    self._conn.commit()\n"
    )
    found = dual_writes(text, "python")
    assert [(d.line, d.function, d.receiver, d.write_line) for d in found] == [
        (4, "borrow", "_bus", 3)
    ]


def test_dual_write_typescript_arrow_handler_and_nested_transaction() -> None:
    text = (
        'router.post("/orders", async (req, res) => {\n'
        "  await withTransaction(async (client) => {\n"
        '    await client.query("INSERT INTO orders (id) VALUES ($1)", [id]);\n'
        "  });\n"
        "  await publish({ type: 'order.placed' });\n"
        "});\n"
    )
    found = dual_writes(text, "typescript")
    assert [(d.line, d.function, d.write_line) for d in found] == [(5, "<lambda>", 3)]


def test_dual_write_variants_and_outbox_exemption() -> None:
    csharp = (
        "public async Task Handle(Cmd c, CancellationToken ct) {\n"
        "    await repo.CommitAsync(ct);\n"
        "    await publishEndpoint.Publish(evt, ct);\n"
        "}\n"
        "public async Task Relay() {\n"
        "    await _context.SaveChangesAsync();\n"
        "    await _outbox.Publish(evt);\n"
        "}\n"
    )
    assert [d.line for d in dual_writes(csharp, "csharp")] == [3]
    java = (
        "void place(Order o) {\n"
        "    orderRepository.save(o);\n"
        '    kafkaTemplate.send("orders", o);\n'
        "}\n"
    )
    assert [(d.receiver, d.callee) for d in dual_writes(java, "java")] == [
        ("kafkaTemplate", "send")
    ]
    python_celery = (
        "def signup(request):\n"
        "    user = User.objects.create(email=e)\n"
        "    welcome_email.delay(user.id)\n"
        "    cursor.execute('SELECT 1')\n"
    )
    assert [d.callee for d in dual_writes(python_celery, "python")] == ["delay"]
    no_write = "def f():\n    cursor.execute('SELECT 1')\n    producer.send('t', b'x')\n"
    assert dual_writes(no_write, "python") == ()
    email = "def f():\n    db.commit()\n    send_email(to, body)\n    smtp.send_message(m)\n"
    assert dual_writes(email, "python") == ()


def test_dual_write_sql_string_counts_as_a_write() -> None:
    text = (
        "async function cancel(id) {\n"
        '  await pool.query("UPDATE orders SET status = $1", [s]);\n'
        "  channel.publish(EX, 'order.cancelled', buf);\n"
        "}\n"
    )
    assert [(d.line, d.write_line) for d in dual_writes(text, "javascript")] == [(3, 2)]


def test_dual_writes_ignore_other_languages() -> None:
    assert dual_writes("commit()\npublish()\n", "yaml") == ()

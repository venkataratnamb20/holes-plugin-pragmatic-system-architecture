"""Integration: ``pa scan messaging`` on small repositories written to disk."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

from pragmatic_arch import cli

MakeRepo = Callable[..., Path]


def _scan(root: Path) -> dict[str, object]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--format", "json", "scan", "messaging", "--path", str(root)],
        stdout=out,
        stderr=err,
        modules=("pragmatic_arch.review",),
    )
    assert code == 0, err.getvalue()
    return json.loads(out.getvalue())["result"]


def _entry(result: dict[str, object]) -> dict[str, object]:
    return next(r for r in result["results"] if r["analyzer"] == "messaging")  # type: ignore[union-attr]


def test_distributed_services_over_rabbitmq(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "orders/Dockerfile": "FROM node:20\n",
            "stock/Dockerfile": "FROM node:20\n",
            "orders/src/routes.ts": (
                'import amqp from "amqplib";\n'
                "export async function place(o) {\n"
                "  await repo.save(o);\n"
                "  channel.publish(EX, 'order.placed', Buffer.from('x'));\n"
                "}\n"
            ),
            "stock/src/consumer.ts": (
                'import amqp from "amqplib";\n'
                "export async function start() {\n"
                "  await channel.assertQueue('stock', { durable: true });\n"
                "  await channel.consume('stock', (m) => handle(m));\n"
                "}\n"
            ),
        }
    )
    entry = _entry(_scan(root))
    found = sorted((f["rule_id"], f["severity"]) for f in entry["findings"])
    assert found == [
        ("MSG-DUAL-WRITE", "high"),
        ("MSG-NO-DLQ", "high"),
        ("MSG-NO-IDEMPOTENCY", "medium"),
    ]
    assert entry["metrics"]["transport"] == "external"
    assert entry["metrics"]["brokers"] == ["rabbitmq"]


def test_stage_one_in_memory_bus_stays_informational(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "app/shared/events.py": (
                "class EventBus:\n"
                "    def publish(self, event):\n"
                "        for h in self.handlers:\n"
                "            h(event)\n"
            ),
            "app/loans/api.py": (
                "def borrow(self):\n    self._conn.commit()\n    self._bus.publish(Started())\n"
            ),
        }
    )
    entry = _entry(_scan(root))
    assert {f["severity"] for f in entry["findings"]} == {"info"}
    assert entry["metrics"]["transport"] == "in-process"

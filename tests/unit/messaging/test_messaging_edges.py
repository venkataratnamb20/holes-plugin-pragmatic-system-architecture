"""Edge cases of the ``messaging`` analyzer (topology, transport classification, parsing)."""

from __future__ import annotations

from collections.abc import Mapping

from pragmatic_arch.analyzers.messaging import ANALYZER, call_sites, function_blocks
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Severity
from pragmatic_arch.core.registry import Context

CFG = parse_config({})


def _run(files: Mapping[str, str], ctx: Context) -> AnalyzerResult:
    return ANALYZER(snapshot_from_texts(files), CFG, ctx)


def test_parsing_corners() -> None:
    assert [b.name for b in function_blocks("x) {\n}\n", "typescript")] == ["<lambda>"]
    assert [s.line for s in call_sites("publish(x", "typescript", "publish")] == [1]


DUAL = "def f(session, producer):\n    session.commit()\n    producer.send('t', b'x')\n"


def test_units_from_compose_k8s_and_projects(context: Context) -> None:
    compose = {
        "docker-compose.yml": "services:\n  a:\n    build: ./a\n  b:\n    build: ./b\n",
        "a/app.py": "from kafka import KafkaProducer\n" + DUAL,
    }
    assert _run(compose, context).findings[0].severity == Severity.HIGH
    k8s = {
        "k8s/a.yaml": "kind: Deployment\n---\nkind: StatefulSet\n",
        "a/app.py": "from kafka import KafkaProducer\n" + DUAL,
    }
    assert _run(k8s, context).findings[0].severity == Severity.HIGH
    nested = {
        "src/Api/Api.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        "src/Dockerfile": "FROM dotnet\n",
        "src/Worker/Worker.csproj": '<Project Sdk="Microsoft.NET.Sdk.Worker"/>',
        "tools/Tool.Tests/Tool.Tests.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        "src/app.py": "from kafka import KafkaProducer\n" + DUAL,
    }
    assert _run(nested, context).findings[0].severity == Severity.MEDIUM
    projects = {
        "a/A.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        "b/B.csproj": '<Project Sdk="Microsoft.NET.Sdk.Worker"/>',
        "a/app.py": "from kafka import KafkaProducer\n" + DUAL,
    }
    assert _run(projects, context).findings[0].severity == Severity.HIGH


def test_library_code_belongs_to_the_nearest_unit(context: Context) -> None:
    files = {
        "chapter1/app/Dockerfile": "FROM x\n",
        "chapter2/app/Dockerfile": "FROM x\n",
        "chapter2/app/bus.py": "import pika\n",
        "chapter1/lib/orders.py": DUAL.replace("producer.send", "bus.publish"),
        "chapter2/lib/orders.py": DUAL.replace("producer.send", "bus.publish"),
        "chapter2/top.py": DUAL.replace("producer.send", "bus.publish"),
        "shared/orders.py": DUAL.replace("producer.send", "bus.publish"),
    }
    result = _run(files, context)
    assert [(f.location.path, f.severity) for f in result.findings if f.location] == [
        ("chapter1/lib/orders.py", Severity.INFO),
        ("chapter2/lib/orders.py", Severity.HIGH),
        ("chapter2/top.py", Severity.HIGH),
        ("shared/orders.py", Severity.INFO),
    ]


def test_in_process_receivers_and_markers(context: Context) -> None:
    files = {
        "a/Dockerfile": "FROM x\n",
        "b/Dockerfile": "FROM x\n",
        "a/bus.py": "import pika\n",
        "a/one.py": "def f(db, _mediator):\n    db.commit()\n    _mediator.publish(e)\n",
        "a/two.py": "from blinker import signal\n" + DUAL.replace("producer.send", "hub.publish"),
        "a/three.py": DUAL.replace("producer.send", "hub.publish"),
    }
    result = _run(files, context)
    assert [(f.location.path, f.severity) for f in result.findings if f.location] == [
        ("a/one.py", Severity.INFO),
        ("a/three.py", Severity.HIGH),
        ("a/two.py", Severity.INFO),
    ]

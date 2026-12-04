"""Property tests: messaging extractors never crash; in-process transports are never HIGH."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.messaging import (
    ANALYZER,
    call_sites,
    consumer_sites,
    detect_transports,
    dual_writes,
    function_blocks,
    mask_code,
    queue_declarations,
    scaled_severity,
    store_declarations,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import Severity
from pragmatic_arch.core.registry import Context

LANGUAGES = ("python", "typescript", "javascript", "java", "csharp", "go", "yaml", "hcl")
CODE_TOKENS = [
    *"ab_.(){}[];,:=>\"'`#/*\n \t",
    *("def ", "publish(", "commit()", "save(", "async ", "=> {", "class ", "if ("),
]
CODEISH = st.lists(st.sampled_from(CODE_TOKENS), max_size=120).map("".join)
CTX = Context(now=datetime(2026, 1, 1, tzinfo=timezone.utc))


@given(text=st.one_of(st.text(max_size=300), CODEISH), language=st.sampled_from(LANGUAGES))
def test_extractors_never_crash(text: str, language: str) -> None:
    masked = mask_code(text, language)
    assert len(masked) == len(text)
    assert masked.count("\n") == text.count("\n")
    for block in function_blocks(text, language):
        assert 0 <= block.start <= block.end <= len(text)
    call_sites(masked, language, "publish|commit")
    dual_writes(text, language)
    consumer_sites(text, language)
    queue_declarations("x.tf" if language == "hcl" else "x", text, language)
    store_declarations(text)
    detect_transports(text)


@given(
    top=st.sampled_from(list(Severity)),
    transport=st.sampled_from(["external", "in-process", "none"]),
    crosses=st.booleans(),
)
def test_scaled_severity_is_never_high_without_an_external_broker(
    top: Severity, transport: str, crosses: bool
) -> None:
    result = scaled_severity(top, transport, crosses=crosses)
    assert result.rank <= top.rank
    if transport != "external":
        assert result == Severity.INFO


IN_PROCESS_LINES = st.sampled_from(
    [
        "class EventBus:\n    def publish(self, e):\n        pass\n",
        "def handle(self):\n    self._conn.commit()\n    self._bus.publish(Evt())\n",
        "def register(bus, a):\n    bus.subscribe(Evt, a.on)\n",
        "def save(self):\n    self.session.commit()\n    self.queue.put_nowait(e)\n",
        "q = asyncio.Queue()\n",
        "def f(db):\n    db.commit()\n    emitter.emit('x')\n",
    ]
)


@given(
    bodies=st.lists(IN_PROCESS_LINES, min_size=1, max_size=6),
    dockerfiles=st.integers(min_value=0, max_value=3),
)
def test_in_process_transport_never_yields_high(bodies: list[str], dockerfiles: int) -> None:
    files = {f"app/m{i}.py": body for i, body in enumerate(bodies)}
    files.update({f"svc{i}/Dockerfile": "FROM python:3.12\n" for i in range(dockerfiles)})
    result = ANALYZER(snapshot_from_texts(files), parse_config({}), CTX)
    assert result.metrics["transport"] in ("in-process", "none")
    assert all(f.severity != Severity.HIGH for f in result.findings)
    assert all(f.severity in (Severity.INFO, Severity.LOW) for f in result.findings)

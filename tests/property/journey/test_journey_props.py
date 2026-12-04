"""Property tests: the journey never crashes, whatever the file tree or block contents."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch import journey
from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.core.config import Config

_NAMES = st.sampled_from(
    [
        "drivers.md",
        "environment.md",
        "evolution.md",
        "domain/context-map.json",
        "domain/a.board.md",
        "release.md",
        "notes.txt",
        "x.md",
    ]
)
_KINDS = st.sampled_from(
    ["drivers", "domain", "environment", "deployment", "release", "testing", "stage", "odd"]
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner),
    max_leaves=12,
)


def _body(kind: str, payload: object) -> str:
    return f"intro\n```pragmatic-arch {kind}\n{json.dumps(payload)}\n```\n"


@settings(max_examples=60)
@given(
    files=st.lists(
        st.tuples(_NAMES, st.one_of(st.text(max_size=80), st.tuples(_KINDS, _JSON))),
        max_size=6,
    ),
    adrs=st.lists(st.text(max_size=40), max_size=3),
)
def test_status_never_crashes_on_arbitrary_trees(
    files: list[tuple[str, object]], adrs: list[str]
) -> None:
    root = Path(tempfile.mkdtemp())
    try:
        for name, content in files:
            target = root / "docs/architecture" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, tuple):
                kind, payload = content
                text = json.dumps(payload) if name.endswith(".json") else _body(kind, payload)
            else:
                text = str(content)
            target.write_text(text, encoding="utf-8", errors="surrogatepass")
        for number, text in enumerate(adrs, 1):
            adl = root / "architecture-decision-log"
            adl.mkdir(exist_ok=True)
            (adl / f"{number:04d}-x.md").write_text(text, encoding="utf-8", errors="surrogatepass")
        result = journey.status(root, Config())
        assert len(result.steps) == 9
        assert result.progress.endswith("/8")
        assert all(s.status in {"done", "partial", "missing"} for s in result.steps)
        assert journey.journey_text(result).endswith("\n")
        assert journey.journey_markdown(result).endswith("\n")
    finally:
        shutil.rmtree(root, ignore_errors=True)


@given(
    data=st.dictionaries(st.text(max_size=12), _JSON, max_size=6),
    kind=_KINDS,
)
def test_evaluate_and_loops_are_total_on_arbitrary_block_data(
    data: dict[str, object], kind: str
) -> None:
    blocks = {kind: (Block(kind, data, 1, "docs/architecture/x.md"),)}
    first = journey.evaluate("docs/architecture", [], {}, blocks)
    second = journey.evaluate("docs/architecture", [], {}, blocks)
    assert first == second
    assert journey.loops_from_record({"stage": 2, **data}) == journey.loops_from_record(
        {"stage": 2, **data}
    )

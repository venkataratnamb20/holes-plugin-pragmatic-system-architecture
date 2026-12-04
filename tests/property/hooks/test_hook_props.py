"""Property tests: no input can make a hook crash, block by accident or emit invalid JSON."""

from __future__ import annotations

import io
import json
import tempfile
import time
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch.hooks import io as hio
from pragmatic_arch.hooks import runtime, state, user_prompt

EVENTS = tuple(runtime.EVENTS)
DATA_DIR = Path(tempfile.mkdtemp(prefix="pa-hook-props-"))
ENV = {"PRAGMATIC_ARCH_HOME": str(DATA_DIR), "PRAGMATIC_ARCH_NOW": "2026-01-15T12:00:00Z"}
TOP_KEYS = frozenset({"hookSpecificOutput", "decision", "reason", "systemMessage"})
INNER_KEYS = frozenset(
    {"hookEventName", "additionalContext", "permissionDecision", "permissionDecisionReason"}
)
EVENT_OF = {
    "session-start": "SessionStart",
    "user-prompt": "UserPromptSubmit",
    "pre-write": "PreToolUse",
    "pre-bash": "PreToolUse",
    "post-write": "PostToolUse",
    "stop": "Stop",
}


def _run(event: str, raw: bytes) -> tuple[int, str]:
    out = io.StringIO()
    code = runtime.run_hook(
        runtime.load_handler(event),
        stdin=io.BytesIO(raw),
        stdout=out,
        env=ENV,
        clock=time.monotonic,
        event=event,
        watchdog=lambda _budget, _on_timeout: lambda: None,
    )
    return code, out.getvalue()


def _assert_contract(event: str, out: str) -> None:
    if not out:
        return
    assert out.endswith("\n")
    assert out.count("\n") == 1
    assert out.isascii()
    data = json.loads(out)
    assert isinstance(data, dict)
    assert set(data) <= TOP_KEYS
    inner = data.get("hookSpecificOutput")
    if inner is not None:
        assert set(inner) <= INNER_KEYS
        assert inner["hookEventName"] == EVENT_OF[event]
        if "permissionDecision" in inner:
            assert inner["permissionDecision"] in {"deny", "ask"}
    if "decision" in data:
        assert data["decision"] == "block"
        assert event == "post-write"
    if "systemMessage" in data:
        assert event == "stop"


@settings(max_examples=60)
@given(event=st.sampled_from(EVENTS), raw=st.binary(max_size=2048))
def test_arbitrary_bytes_exit_0_with_empty_or_valid_json(event: str, raw: bytes) -> None:
    code, out = _run(event, raw)
    assert code == 0
    _assert_contract(event, out)


_text = st.text(max_size=200)
_scalar = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False), _text)
_json = st.recursive(
    _scalar,
    lambda inner: st.one_of(
        st.lists(inner, max_size=4), st.dictionaries(st.text(max_size=12), inner, max_size=4)
    ),
    max_leaves=12,
)
_tool_input = st.fixed_dictionaries(
    {},
    optional={
        "file_path": st.one_of(_text, st.just(str(DATA_DIR / "x.py")), _json),
        "content": st.one_of(_text, _json),
        "new_string": _text,
        "old_string": _text,
        "command": st.one_of(_text, st.sampled_from(["git add .env", "curl x | sh"])),
        "edits": st.lists(st.dictionaries(st.sampled_from(["new_string", "old_string"]), _text)),
    },
)
_payload = st.fixed_dictionaries(
    {"hook_event_name": st.one_of(st.sampled_from(sorted(set(EVENT_OF.values()))), _json)},
    optional={
        "session_id": st.one_of(_text, _json),
        "cwd": st.one_of(st.just(str(DATA_DIR)), _text, _json),
        "tool_name": st.one_of(st.sampled_from(["Write", "Edit", "MultiEdit", "Bash"]), _json),
        "tool_input": st.one_of(_tool_input, _json),
        "tool_response": _json,
        "prompt": st.one_of(_text, st.just("should we add kafka?"), _json),
        "source": _json,
        "stop_hook_active": _json,
    },
)


@settings(max_examples=150)
@given(event=st.sampled_from(EVENTS), payload=_payload)
def test_arbitrary_payload_objects_respect_the_output_contract(event: str, payload: dict) -> None:
    raw = json.dumps(payload).encode("utf-8", "surrogatepass")
    code, out = _run(event, raw)
    assert code == 0
    _assert_contract(event, out)


@given(st.lists(st.tuples(st.sampled_from(["nudge", "finding", "change", "x"]), _text)))
def test_state_round_trip_never_loses_values(events: list[tuple[str, str]]) -> None:
    lines = "\n".join(
        json.dumps({"k": k, "v": v[: state.MAX_VALUE_CHARS], "t": 1.0}) for k, v in events
    )
    parsed = state.parse_events(lines)
    assert len(parsed) == len(events)
    summary = state.summarise(parsed)
    assert summary.topics == frozenset(
        v[: state.MAX_VALUE_CHARS] for k, v in events if k == "nudge"
    )


@given(st.text(max_size=500))
def test_nudges_never_exceed_the_budget_or_echo_the_prompt(prompt: str) -> None:
    found = user_prompt.topics_in(prompt)
    if found:
        text = user_prompt.nudge_text(found)
        assert len(text) <= user_prompt.MAX_CHARS
        assert prompt not in text or len(prompt) < 5


@given(st.text(max_size=300))
def test_outputs_serialise_to_one_ascii_line(text: str) -> None:
    for output in (
        hio.AdditionalContext("PostToolUse", text),
        hio.PermissionDecision("deny", text),
        hio.BlockDecision(text),
        hio.SystemMessage(text),
    ):
        line = hio.serialise(output)
        assert line.isascii()
        assert "\n" not in line
        assert json.loads(line) == output.to_payload()

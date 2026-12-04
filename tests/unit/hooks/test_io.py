"""Unit tests for pragmatic_arch.hooks.io (typed hook input and output)."""

from __future__ import annotations

import json
import types

import pytest

from pragmatic_arch.hooks import io as hio


def test_from_payload_reads_every_known_field() -> None:
    inp = hio.HookInput.from_payload(
        {
            "hook_event_name": "PostToolUse",
            "session_id": "s1",
            "cwd": "/repo",
            "tool_name": "Edit",
            "tool_input": {"file_path": "/repo/a.py"},
            "tool_response": {"filePath": "/repo/a.py"},
            "prompt": "hi",
            "source": "startup",
            "stop_hook_active": True,
        }
    )
    assert inp.event == "PostToolUse"
    assert inp.session_id == "s1"
    assert inp.cwd == "/repo"
    assert inp.tool_name == "Edit"
    assert inp.tool_input == {"file_path": "/repo/a.py"}
    assert inp.tool_response == {"filePath": "/repo/a.py"}
    assert (inp.prompt, inp.source, inp.stop_hook_active) == ("hi", "startup", True)


def test_from_payload_coerces_wrong_types_to_safe_defaults() -> None:
    inp = hio.HookInput.from_payload(
        {
            "hook_event_name": 3,
            "session_id": None,
            "tool_input": ["not", "a", "dict"],
            "stop_hook_active": "yes",
            "prompt": {"x": 1},
        }
    )
    assert inp.event == ""
    assert inp.session_id == ""
    assert inp.tool_input == {}
    assert inp.stop_hook_active is False
    assert inp.prompt == ""
    assert inp.tool_response is None


def test_direct_construction_defaults_to_empty_tool_input() -> None:
    inp = hio.HookInput("Stop")
    assert dict(inp.tool_input) == {}
    assert inp.tool_str("file_path") == ""


def test_tool_text_and_tool_strings() -> None:
    inp = hio.HookInput.from_payload(
        {"tool_input": {"file_path": "a.py", "n": 1, "edits": [{"new_string": "x"}, 5]}}
    )
    assert inp.tool_str("file_path") == "a.py"
    assert inp.tool_str("n") == ""
    assert inp.tool_str("missing") == ""
    assert inp.tool_list("edits") == ({"new_string": "x"},)
    assert inp.tool_list("file_path") == ()


def test_additional_context_payload() -> None:
    out = hio.AdditionalContext("SessionStart", "facts")
    assert out.to_payload() == {
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "facts"}
    }


def test_permission_decision_payload() -> None:
    out = hio.PermissionDecision("deny", "no secrets")
    assert out.to_payload() == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "no secrets",
        }
    }


def test_block_and_system_message_payloads() -> None:
    assert hio.BlockDecision("why").to_payload() == {"decision": "block", "reason": "why"}
    assert hio.SystemMessage("hello").to_payload() == {"systemMessage": "hello"}


def test_serialise_is_single_line_ascii_json() -> None:
    text = hio.serialise(hio.SystemMessage("café → ok\nnext"))
    assert text.isascii()
    assert "\n" not in text
    assert json.loads(text) == {"systemMessage": "café → ok\nnext"}


def test_texts_are_capped_at_the_claude_code_limit() -> None:
    long = "x" * (hio.MAX_TEXT + 50)
    payload = hio.AdditionalContext("PostToolUse", long).to_payload()
    inner = payload["hookSpecificOutput"]
    assert isinstance(inner, dict)
    assert len(inner["additionalContext"]) == hio.MAX_TEXT


def test_clip_handles_short_and_zero_limits() -> None:
    assert hio.clip("abc", 10) == "abc"
    assert hio.clip("abcdef", 4) == "abc…"
    assert hio.clip("abc", 0) == ""


def test_hook_env_expiry_debug_and_helpers() -> None:
    fake = types.ModuleType("fake_mod")
    fake.answer = lambda: 42  # type: ignore[attr-defined]
    fake.value = 7  # type: ignore[attr-defined]

    def importer(name: str) -> types.ModuleType:
        if name == "fake_mod":
            return fake
        if name == "broken_mod":
            raise SyntaxError("half-written module")
        raise ModuleNotFoundError(name)

    ticks = iter([1.0, 5.0])
    env = hio.HookEnv(
        environ={"PRAGMATIC_ARCH_DEBUG": "1"},
        now=0.0,
        clock=lambda: next(ticks),
        deadline=2.0,
        import_module=importer,
    )
    assert env.expired() is False
    assert env.expired() is True
    assert env.debug is True
    helper = env.helper("fake_mod", "answer")
    assert helper is not None
    assert helper() == 42
    assert env.helper("fake_mod", "value") is None
    assert env.helper("fake_mod", "missing") is None
    assert env.helper("missing_mod", "x") is None
    assert env.helper("broken_mod", "x") is None


def test_hook_env_defaults() -> None:
    env = hio.HookEnv(environ={}, now=0.0, clock=lambda: 0.0, deadline=1.0)
    assert env.debug is False
    assert env.helper("json", "dumps") is json.dumps


@pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
def test_debug_flag_values(value: str) -> None:
    env = hio.HookEnv(environ={"PRAGMATIC_ARCH_DEBUG": value}, now=0, clock=float, deadline=0)
    assert env.debug is True

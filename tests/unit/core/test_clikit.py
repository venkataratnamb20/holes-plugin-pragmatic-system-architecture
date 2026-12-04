"""Unit tests for pragmatic_arch.core.clikit."""

from __future__ import annotations

import argparse
import io
import json
from datetime import datetime, timezone

import pytest

from pragmatic_arch.core.clikit import (
    command_name,
    common_parent,
    emit,
    ensure_utf8,
    output_format,
    parse_now,
    resolve_now,
)
from pragmatic_arch.core.errors import ConfigError


def _parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser()
    root.add_argument("--format", default=None)
    sub = root.add_subparsers(dest="command")
    sub.add_parser("go", parents=[common_parent()])
    return root


def test_common_parent_keeps_root_format_and_accepts_late_format() -> None:
    parser = _parser()
    assert parser.parse_args(["--format", "json", "go"]).format == "json"
    assert parser.parse_args(["go", "--format", "md"]).format == "md"
    late = parser.parse_args(["go", "--now", "2026-01-01"])
    assert late.now == "2026-01-01"
    assert not hasattr(parser.parse_args(["go"]), "now")
    with pytest.raises(SystemExit):
        parser.parse_args(["go", "--format", "yaml"])


def test_output_format_and_command_name() -> None:
    assert output_format(argparse.Namespace(format=None), "md") == "md"
    assert output_format(argparse.Namespace(), "text") == "text"
    assert output_format(argparse.Namespace(format="json"), "md") == "json"
    assert command_name(argparse.Namespace()) == ""
    assert command_name(argparse.Namespace(_pa_command="adr new")) == "adr new"


@pytest.mark.parametrize(
    ("fmt", "text", "is_json"),
    [
        ("json", "ignored", True),
        ("text", "plain\n", False),
        ("md", "# md\n", False),
        ("text", None, True),
    ],
)
def test_emit(fmt: str, text: str | None, is_json: bool) -> None:
    out = io.StringIO()
    emit(out, command="sla downtime", fmt=fmt, result={"m": 1.5}, text=text)
    if is_json:
        data = json.loads(out.getvalue())
        assert data["command"] == "sla downtime"
        assert data["schema_version"] == 1
        assert data["result"] == {"m": 1.5}
    else:
        assert out.getvalue() == text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1767225600", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00Z", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T02:00:00+02:00", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00", datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ],
)
def test_parse_now(raw: str, expected: datetime) -> None:
    assert parse_now(raw) == expected


def test_parse_now_rejects_garbage() -> None:
    with pytest.raises(ConfigError, match="PRAGMATIC_ARCH_NOW"):
        parse_now("yesterday")


def test_resolve_now_precedence() -> None:
    flag = argparse.Namespace(now="2026-02-01T00:00:00Z")
    env = {"PRAGMATIC_ARCH_NOW": "2026-03-01T00:00:00Z"}
    assert resolve_now(flag, env).month == 2
    assert resolve_now(argparse.Namespace(now=None), env).month == 3
    assert resolve_now(None, env).month == 3
    assert resolve_now(None, {}).tzinfo is timezone.utc


def test_ensure_utf8_only_touches_real_text_streams() -> None:
    raw = io.BytesIO()
    wrapper = io.TextIOWrapper(raw, encoding="ascii")
    assert ensure_utf8(wrapper) is wrapper
    assert wrapper.encoding == "utf-8"
    buffer = io.StringIO()
    assert ensure_utf8(buffer) is buffer

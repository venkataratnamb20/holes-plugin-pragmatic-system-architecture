"""Unit tests for pragmatic_arch.hooks.state (append-only session JSONL)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from pragmatic_arch.hooks import state as st


def _env(tmp_path: Path) -> dict[str, str]:
    return {"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")}


def test_session_key_is_a_short_sha256() -> None:
    expected = hashlib.sha256(b"abc").hexdigest()[:16]
    assert st.session_key("abc") == expected
    assert st.session_key("../../etc/passwd").isalnum()


def test_state_path_lives_in_the_plugin_state_dir(tmp_path: Path) -> None:
    path = st.state_path(_env(tmp_path), "s1")
    assert path.parent == tmp_path / "data" / "state"
    assert path.name == f"{st.session_key('s1')}.jsonl"


def test_record_then_load_round_trip(tmp_path: Path) -> None:
    env = _env(tmp_path)
    assert st.record(env, "s1", [(st.NUDGE, "cache"), (st.FINDING, "fp1")], now=100.0)
    assert st.record(env, "s1", [(st.INJECT, ""), (st.INFRA, "redis")], now=200.0)
    assert st.record(env, "s1", [(st.CHANGE, "infra:redis"), (st.CHANGE, "infra:redis")], now=300)
    assert st.record(env, "s1", [(st.ADR, "0002-x.md"), (st.STOP, ""), (st.OVERFLOW, "")], now=400)
    session = st.load(env, "s1")
    assert session == st.SessionState(
        started=100.0,
        topics=frozenset({"cache"}),
        fingerprints=frozenset({"fp1"}),
        injections=1,
        overflowed=True,
        components=frozenset({"redis"}),
        changes=("infra:redis",),
        adr_written=True,
        stop_reminded=True,
    )
    other = st.load(env, "s2")
    assert other == st.SessionState()


def test_record_with_nothing_to_write_is_a_no_op(tmp_path: Path) -> None:
    env = _env(tmp_path)
    assert st.record(env, "s1", [], now=1.0)
    assert not st.state_path(env, "s1").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_state_dir_and_file_are_private(tmp_path: Path) -> None:
    env = _env(tmp_path)
    st.record(env, "s1", [(st.NUDGE, "x")], now=1.0)
    path = st.state_path(env, "s1")
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


def test_record_is_append_only(tmp_path: Path) -> None:
    env = _env(tmp_path)
    st.record(env, "s1", [(st.NUDGE, "a")], now=1.0)
    st.record(env, "s1", [(st.NUDGE, "b")], now=2.0)
    lines = st.state_path(env, "s1").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["v"] for line in lines] == ["a", "b"]


def test_long_values_are_capped(tmp_path: Path) -> None:
    env = _env(tmp_path)
    st.record(env, "s1", [(st.CHANGE, "x" * 1000)], now=1.0)
    assert len(st.load(env, "s1").changes[0]) == st.MAX_VALUE_CHARS


def test_record_failure_returns_false(tmp_path: Path) -> None:
    blocker = tmp_path / "data"
    blocker.write_text("a file where the data dir should be", encoding="utf-8")
    assert st.record(_env(tmp_path), "s1", [(st.NUDGE, "x")], now=1.0) is False
    assert st.load(_env(tmp_path), "s1") == st.SessionState()


def test_parse_events_skips_garbage_lines() -> None:
    text = "\n".join(
        [
            '{"k": "nudge", "v": "cache", "t": 5}',
            "not json",
            "[1]",
            '{"k": 1, "v": "x", "t": 1}',
            '{"k": "nudge", "v": 2, "t": 1}',
            '{"k": "nudge", "v": "x", "t": "late"}',
            '{"k": "nudge", "v": "y", "t": true}',
            '{"k": "unknown-kind", "v": "z", "t": 3}',
            '{"k": "nudge", "v": "partial',
        ]
    )
    events = st.parse_events(text)
    assert [(e.kind, e.value, e.time) for e in events] == [
        ("nudge", "cache", 5.0),
        ("unknown-kind", "z", 3.0),
    ]
    assert st.summarise(events).topics == frozenset({"cache"})
    assert st.summarise(events).started == 3.0


def test_load_reads_only_the_tail_of_a_huge_file(tmp_path: Path) -> None:
    env = _env(tmp_path)
    path = st.state_path(env, "s1")
    path.parent.mkdir(parents=True)
    filler = '{"k": "nudge", "v": "old", "t": 1}\n' * (st.MAX_STATE_BYTES // 30)
    path.write_text(filler + '{"k": "nudge", "v": "new", "t": 2}\n', encoding="utf-8")
    assert "new" in st.load(env, "s1").topics


def test_prune_removes_only_old_state_files(tmp_path: Path) -> None:
    env = _env(tmp_path)
    st.record(env, "old", [(st.NUDGE, "x")], now=1.0)
    st.record(env, "new", [(st.NUDGE, "x")], now=1.0)
    old = st.state_path(env, "old")
    other = old.parent / "notes.txt"
    other.write_text("keep", encoding="utf-8")
    now = 10 * 86400.0
    os.utime(old, (now - 8 * 86400, now - 8 * 86400))
    os.utime(st.state_path(env, "new"), (now - 86400, now - 86400))
    os.utime(other, (0, 0))
    assert st.prune(env, now) == 1
    assert not old.exists()
    assert st.state_path(env, "new").exists()
    assert other.exists()


def test_prune_without_state_dir_or_with_races(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env(tmp_path)
    assert st.prune(env, 0.0) == 0
    st.record(env, "s", [(st.NUDGE, "x")], now=1.0)
    path = st.state_path(env, "s")
    os.utime(path, (0, 0))

    def vanish(self: Path, missing_ok: bool = False) -> None:
        raise FileNotFoundError(str(self))

    monkeypatch.setattr(Path, "unlink", vanish)
    assert st.prune(env, 30 * 86400.0) == 0


def test_record_error_writes_a_redacted_capped_record(tmp_path: Path) -> None:
    env = _env(tmp_path)
    secret = "ghp_" + "b" * 36
    long = f"token={secret} " + "x" * 1000
    assert st.record_error(env, event="pre-write", error_type="ValueError", message=long, now=0.0)
    path = st.last_error_path(env)
    assert path == tmp_path / "data" / "state" / "last-error.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["ts"] == "1970-01-01T00:00:00+00:00"
    assert (data["event"], data["error_type"]) == ("pre-write", "ValueError")
    assert len(data["message"]) <= st.MAX_ERROR_MESSAGE
    assert secret not in data["message"]
    st.record_error(env, event="stop", error_type="Timeout", message="slow", now=60.0)
    assert json.loads(path.read_text(encoding="utf-8"))["event"] == "stop"


def test_record_error_never_raises(tmp_path: Path) -> None:
    (tmp_path / "data").write_text("not a directory", encoding="utf-8")
    assert st.record_error(_env(tmp_path), event="x", error_type="y", message="z", now=0) is False
    assert (
        st.record_error(_env(tmp_path), event="x", error_type="y", message="z", now=1e30) is False
    )


def test_load_never_follows_a_symlinked_state_file(tmp_path: Path) -> None:
    environ = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "home")}
    decoy = tmp_path / "decoy.jsonl"
    decoy.write_text('{"k": "stop", "v": "", "t": 1}\n', encoding="utf-8")
    path = st.state_path(environ, "s")
    path.parent.mkdir(parents=True)
    path.symlink_to(decoy)
    assert st.load(environ, "s") == st.SessionState()


def test_load_ignores_a_state_path_that_is_not_a_regular_file(tmp_path: Path) -> None:
    environ = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "home")}
    st.state_path(environ, "s").mkdir(parents=True)
    assert st.load(environ, "s") == st.SessionState()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_load_never_blocks_on_a_fifo_state_file(tmp_path: Path) -> None:
    environ = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "home")}
    path = st.state_path(environ, "s")
    path.parent.mkdir(parents=True)
    os.mkfifo(path)
    assert st.load(environ, "s") == st.SessionState()

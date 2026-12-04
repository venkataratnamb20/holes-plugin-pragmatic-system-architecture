"""Per-session hook state: append-only JSONL, never read-modify-write (SPEC v1.1 C.6).

Hooks run in parallel (several PostToolUse calls can overlap), so state is a log of
small facts appended with ``O_APPEND`` -- each record is one short ``write`` -- and the
current state is a pure fold over the log (:func:`summarise`). Files live in
``<plugin home>/state/<sha256(session_id)[:16]>.jsonl`` inside a ``0700`` directory, so
a hostile ``session_id`` can never pick the path; SessionStart prunes files older than
seven days.

Record shape: ``{"k": kind, "v": value, "t": epoch seconds}``.

Examples:
    >>> summarise(parse_events('{"k": "nudge", "v": "cache", "t": 1}')).topics
    frozenset({'cache'})
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pragmatic_arch.core.paths import ensure_private_dir, state_dir

START = "start"
"""SessionStart ran (marks the session's start time)."""
NUDGE = "nudge"
"""A prompt nudge was shown for a topic (value: topic key)."""
FINDING = "finding"
"""A post-write finding was shown (value: fingerprint)."""
INJECT = "inject"
"""Post-write injected context once."""
OVERFLOW = "overflow"
"""The "N more suppressed" line was shown; post-write is silent from now on."""
INFRA = "infra"
"""An infrastructure reminder was shown (value: component)."""
CHANGE = "change"
"""An architecture-relevant change happened (value: short description)."""
ADR = "adr"
"""An ADR file was written (value: file name)."""
STOP = "stop"
"""The Stop reminder was shown."""

STATE_SUFFIX = ".jsonl"
MAX_STATE_BYTES = 512 * 1024
"""Only the tail of a (pathologically) large state file is read."""
MAX_VALUE_CHARS = 200
PRUNE_AFTER_S = 7 * 86400
_FILE_MODE = 0o600


@dataclass(frozen=True)
class Event:
    """One state record.

    Attributes:
        kind: Record kind (``nudge``, ``finding`` ...).
        value: Payload (topic, fingerprint, component ...).
        time: Epoch seconds.
    """

    kind: str
    value: str
    time: float


@dataclass(frozen=True)
class SessionState:
    """Everything the hooks remember about one session (a fold over its events).

    Attributes:
        started: Earliest recorded time, if any.
        topics: Prompt-nudge topics already shown.
        fingerprints: Post-write finding fingerprints already shown.
        injections: Number of post-write injections so far.
        overflowed: The "more suppressed" line was already shown.
        components: Infrastructure components already reminded about.
        changes: Architecture-relevant changes, first occurrence order.
        adr_written: An ADR file was written in this session.
        stop_reminded: The Stop reminder was already shown.
    """

    started: float | None = None
    topics: frozenset[str] = frozenset()
    fingerprints: frozenset[str] = frozenset()
    injections: int = 0
    overflowed: bool = False
    components: frozenset[str] = frozenset()
    changes: tuple[str, ...] = ()
    adr_written: bool = False
    stop_reminded: bool = False


def session_key(session_id: str) -> str:
    """Derive a filesystem-safe key from an untrusted session id.

    Args:
        session_id: Claude Code session id.

    Returns:
        First 16 hex characters of its SHA-256.
    """
    return hashlib.sha256(session_id.encode("utf-8", "replace")).hexdigest()[:16]


def state_path(environ: Mapping[str, str], session_id: str) -> Path:
    """Return the state file of a session.

    Args:
        environ: Environment (locates the plugin home).
        session_id: Claude Code session id.

    Returns:
        ``<plugin home>/state/<key>.jsonl``.
    """
    return state_dir(environ) / f"{session_key(session_id)}{STATE_SUFFIX}"


def _event(line: str) -> Event | None:
    """Decode one JSONL record, rejecting anything malformed.

    Args:
        line: One line of the state file.

    Returns:
        The event, or ``None``.
    """
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    kind, value, when = data.get("k"), data.get("v"), data.get("t")
    if not (isinstance(kind, str) and isinstance(value, str)):
        return None
    if isinstance(when, bool) or not isinstance(when, (int, float)):
        return None
    return Event(kind, value, float(when))


def parse_events(text: str) -> tuple[Event, ...]:
    """Decode a state file, skipping torn or garbage lines.

    Args:
        text: File content.

    Returns:
        Valid events in file order.
    """
    found = (_event(line) for line in text.splitlines() if line.strip())
    return tuple(e for e in found if e is not None)


def summarise(events: Iterable[Event]) -> SessionState:
    """Fold events into the session state (pure).

    Args:
        events: Events in file order.

    Returns:
        The state.
    """
    items = tuple(events)

    def values(kind: str) -> tuple[str, ...]:
        return tuple(e.value for e in items if e.kind == kind)

    kinds = frozenset(e.kind for e in items)
    return SessionState(
        started=min((e.time for e in items), default=None),
        topics=frozenset(values(NUDGE)),
        fingerprints=frozenset(values(FINDING)),
        injections=len(values(INJECT)),
        overflowed=OVERFLOW in kinds,
        components=frozenset(values(INFRA)),
        changes=tuple(dict.fromkeys(values(CHANGE))),
        adr_written=ADR in kinds,
        stop_reminded=STOP in kinds,
    )


def load(environ: Mapping[str, str], session_id: str) -> SessionState:
    """Read a session's state; any problem yields the empty state.

    Args:
        environ: Environment.
        session_id: Claude Code session id.

    Returns:
        The state (empty when the file is missing, unreadable, not a regular file or a
        symlink: a planted link must never feed the hooks).
    """
    path = state_path(environ, session_id)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    try:
        if stat.S_ISLNK(path.lstat().st_mode):  # O_NOFOLLOW does not exist on Windows
            return SessionState()
        fd = os.open(path, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):  # FIFO or directory planted here
                return SessionState()
            with os.fdopen(fd, "rb", closefd=False) as handle:
                size = handle.seek(0, os.SEEK_END)
                handle.seek(max(0, size - MAX_STATE_BYTES))
                data = handle.read()
        finally:
            os.close(fd)
    except OSError:
        return SessionState()
    return summarise(parse_events(data.decode("utf-8", "replace")))


def record(
    environ: Mapping[str, str], session_id: str, events: Iterable[tuple[str, str]], now: float
) -> bool:
    """Append events to a session's state in one ``O_APPEND`` write.

    Args:
        environ: Environment.
        session_id: Claude Code session id.
        events: ``(kind, value)`` pairs.
        now: Epoch seconds stamped on every record.

    Returns:
        ``True`` when written (or nothing to write), ``False`` on an I/O error.
    """
    lines = "".join(
        json.dumps(
            {"k": kind, "v": value[:MAX_VALUE_CHARS], "t": now},
            ensure_ascii=True,
            separators=(",", ":"),
        )
        + "\n"
        for kind, value in events
    )
    if not lines:
        return True
    path = state_path(environ, session_id)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        ensure_private_dir(path.parent)
        fd = os.open(path, flags, _FILE_MODE)
        try:
            os.write(fd, lines.encode("ascii"))
        finally:
            os.close(fd)
    except OSError:
        return False
    return True


def prune(environ: Mapping[str, str], now: float, max_age_s: float = PRUNE_AFTER_S) -> int:
    """Delete state files not modified for ``max_age_s`` seconds.

    Args:
        environ: Environment.
        now: Epoch seconds.
        max_age_s: Maximum age kept.

    Returns:
        Number of files removed.
    """
    removed = 0
    # Path.glob yields nothing for a missing or unreadable directory.
    for path in tuple(state_dir(environ).glob(f"*{STATE_SUFFIX}")):
        with contextlib.suppress(OSError):
            if now - path.stat().st_mtime > max_age_s:
                path.unlink()
                removed += 1
    return removed


ERROR_FILENAME = "last-error.json"
"""Last fail-open hook error, read by ``pa doctor`` to explain a silent hook."""
MAX_ERROR_MESSAGE = 300


def last_error_path(environ: Mapping[str, str]) -> Path:
    """Return where the last hook error is kept.

    Args:
        environ: Environment (locates the plugin home).

    Returns:
        ``<plugin home>/state/last-error.json``.
    """
    return state_dir(environ) / ERROR_FILENAME


def record_error(
    environ: Mapping[str, str], *, event: str, error_type: str, message: str, now: float
) -> bool:
    """Overwrite the last-error record atomically; never raises.

    The record is ``{"ts", "event", "error_type", "message"}`` with the message
    redacted and capped at :data:`MAX_ERROR_MESSAGE` characters, so a secret in an
    exception text never reaches the disk.

    Args:
        environ: Environment (locates the plugin home).
        event: Hook event (``pre-write`` ...), ``""`` when unknown.
        error_type: Exception class name or failure kind (``Timeout``, ``InputError``).
        message: Human-readable detail.
        now: Epoch seconds.

    Returns:
        ``True`` when written.
    """
    from datetime import datetime, timezone  # noqa: PLC0415 - error path only

    from pragmatic_arch.core.paths import atomic_write_text  # noqa: PLC0415
    from pragmatic_arch.core.textutil import redact, sanitize_line  # noqa: PLC0415

    try:
        stamp = datetime.fromtimestamp(now, tz=timezone.utc).isoformat(timespec="seconds")
        record = {
            "ts": stamp,
            "event": sanitize_line(event, max_len=40),
            "error_type": sanitize_line(error_type, max_len=80),
            "message": sanitize_line(redact(message), max_len=MAX_ERROR_MESSAGE),
        }
        path = last_error_path(environ)
        ensure_private_dir(path.parent)
        text = json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n"
        atomic_write_text(path, text, private=True)
    except Exception:  # diagnostics must never break a hook
        return False
    return True

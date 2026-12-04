"""Stop: one reminder to record an ADR after architecture-relevant changes.

Book Step 7 (Architecture Decision Log): adding or replacing infrastructure, or
changing an architectural or logical pattern, deserves a decision record -- best
written while the reasons are fresh. When post-write recorded such changes (new
infrastructure components, module-boundary findings, breaking migrations) and no ADR
was written in the session (neither through a file tool nor by any process touching the
decision log since the session started), the hook shows one ``systemMessage``.

It never blocks (no ``decision``), honours ``stop_hook_active``, speaks at most once per
session and only in opted-in projects with ``reminders`` enabled.
"""

from __future__ import annotations

from collections import Counter

from pragmatic_arch.core.textutil import quote_name, sanitize_line
from pragmatic_arch.hooks import state
from pragmatic_arch.hooks.io import HookEnv, HookInput, HookOutput, SystemMessage, clip
from pragmatic_arch.hooks.profiles import Project, adr_files, advisory_project, session_dir

EVENT = "Stop"
MAX_CHARS = 500
_COMPONENT_CHARS = 40


def _files(count: int) -> str:
    """Pluralise a file count.

    Args:
        count: Number of files.

    Returns:
        ``1 file`` or ``N files``.
    """
    return f"{count} file{'s' if count != 1 else ''}"


def summary(changes: tuple[str, ...]) -> str:
    """Group recorded changes into a short, safe description.

    Args:
        changes: Values such as ``infra:redis``, ``boundary:<path>``, ``migration:<path>``.

    Returns:
        ``infrastructure: redis; module boundaries: 2 files ...``.
    """
    infra: list[str] = []
    counts: Counter[str] = Counter()
    for change in changes:
        kind, _, value = change.partition(":")
        if kind == "infra" and value:
            name = quote_name(sanitize_line(value, max_len=_COMPONENT_CHARS))
            infra += [name] if name not in infra else []
        elif kind in {"boundary", "migration"}:
            counts[kind] += 1
        else:
            counts["other"] += 1
    parts = [f"infrastructure: {', '.join(infra)}"] if infra else []
    if counts["boundary"]:
        parts.append(f"module boundaries: {_files(counts['boundary'])}")
    if counts["migration"]:
        parts.append(f"breaking migrations: {_files(counts['migration'])}")
    if counts["other"]:
        parts.append(f"other: {counts['other']}")
    return "; ".join(parts)


def _adr_touched_since(project: Project, started: float) -> bool:
    """Tell whether any decision-log record was modified since the session started.

    Args:
        project: Opted-in project.
        started: Session start (epoch seconds).

    Returns:
        ``True`` when a record is at least as new as the session.
    """
    return any(a.mtime >= started for a in adr_files(project.root, project.config))


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Remind once per session to record an ADR for architecture-relevant changes.

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        A system message, or ``None``.
    """
    if inp.event != EVENT or inp.stop_hook_active:
        return None
    project = advisory_project(session_dir(inp.cwd, env.environ), env.environ)
    if project is None or not project.policy.reminders:
        return None
    session = state.load(env.environ, inp.session_id)
    if not session.changes or session.adr_written or session.stop_reminded:
        return None
    # Recorded changes imply recorded events, so the session start is known.
    started = session.started if session.started is not None else env.now
    if _adr_touched_since(project, started):
        return None
    state.record(env.environ, inp.session_id, [(state.STOP, "")], env.now)
    return SystemMessage(
        clip(
            "pragmatic-arch: this session made architecture-relevant changes "
            f"({summary(session.changes)}) and no ADR was written. /pragmatic-arch:adr records "
            "the decision while the context is fresh (Book Step 7).",
            MAX_CHARS,
        )
    )

"""PostToolUse (Write|Edit|MultiEdit): a few specific warnings about the file just edited.

Checks on the edited file only (never a repository walk), each skipped when its analyzer
is unavailable or the soft budget is used up:

* module boundaries -- only when modules are DECLARED in ``.pragmatic-arch.json``, using
  the same declared map as ``pa review`` (``lang.discovery.declared_modules``, so modules
  without ``public`` get the default public surface) (Book Steps 4 and 7: a modular
  monolith keeps modules talking through public APIs);
* security rules at the profile's precision floor (non-blocking, Book Step 8);
* migration lint (Book Step 5: backward-compatible, expand/contract changes);
* infrastructure additions -- one reminder per component per session that a new
  component needs a driver and an ADR (Book Step 7, Architecture Decision Log);
* test pitfalls in the strict profile (Book Step 6);
* Event Storming boards (``*.board.md``) and domain stories (``*.story.md``) through the
  workshop linter (Book Step 3: domain discovery).

Noise budget (SPEC v1.1 C.4): HIGH/MEDIUM only, ≤ 3 items and ≤ 600 characters per
edit, a fingerprint is never repeated within a session, and after 8 injections one
"N more suppressed" line is emitted, then silence. Repository-controlled names (the
file path, module names, infrastructure components) are quoted as data and workshop lint
messages, which quote board text, are left out; files over 200 KiB are not scanned.
``boundary=block`` turns a new boundary violation into ``decision: block`` (blocks bypass
the cap). Architecture-relevant changes and ADR writes are recorded for the Stop
reminder. Opted-in projects only.

Files under ``ignore_paths`` are skipped, except that rules locked by an organisation
policy are still checked there (nothing in the repository can suppress a locked rule).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import DiskSource, rel_posix
from pragmatic_arch.core.model import Finding, Severity
from pragmatic_arch.core.textutil import quote_name, sanitize_line
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import state
from pragmatic_arch.hooks.io import (
    AdditionalContext,
    BlockDecision,
    HookEnv,
    HookInput,
    HookOutput,
    clip,
    text,
)
from pragmatic_arch.hooks.profiles import Project, advisory_project, is_adr_path, start_dir

EVENT = "PostToolUse"
MAX_ITEMS = 3
MAX_CHARS = 600
MAX_INJECTIONS = 8
MAX_COMPONENTS = 5
_COMPONENT_CHARS = 40
_RANK_BLOCKING, _RANK_HIGH, _RANK_REMINDER, _RANK_MEDIUM = 0, 1, 2, 3
WORKSHOP_SUFFIXES: tuple[str, ...] = (".board.md", ".story.md")
"""Workshop artifacts linted on edit (``pa board lint`` formats)."""


@dataclass(frozen=True)
class Analysis:
    """What the checks found in one edited file.

    Attributes:
        findings: Reportable findings (HIGH/MEDIUM, not suppressed), in check order.
        boundary: Fingerprints of the boundary findings among them.
        components: Infrastructure components the edit added.
        changes: Architecture-relevant changes for the Stop reminder.
        opaque: Fingerprints of findings whose message quotes file text (shown without it).
        names: Configured module names, quoted wherever they appear.
    """

    findings: tuple[Finding, ...]
    boundary: frozenset[str]
    components: tuple[str, ...]
    changes: tuple[str, ...]
    opaque: frozenset[str] = frozenset()
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Item:
    """One line the hook may show.

    Attributes:
        key: Dedupe key (finding fingerprint or component name).
        kind: State kind recorded when shown (``finding`` or ``infra``).
        rank: Display priority (lower first).
        text: Unabridged, sanitised line.
        blocking: ``True`` for boundary violations in ``block`` mode.
    """

    key: str
    kind: str
    rank: int
    text: str
    blocking: bool = False


def _undo(current: str, old: str, new: str, replace_all: bool) -> str:
    """Reverse one string replacement (best effort).

    Args:
        current: Text after the edit.
        old: Replaced text.
        new: Replacement text.
        replace_all: Whether every occurrence was replaced.

    Returns:
        The text before the edit, or ``current`` when it cannot be located.
    """
    if not new or new not in current:
        return current
    return current.replace(new, old) if replace_all else current.replace(new, old, 1)


def original_text(inp: HookInput, current: str) -> str:
    """Reconstruct the file content before the tool ran.

    Args:
        inp: Hook input (``tool_response.originalFile`` is used when present).
        current: File content after the tool ran.

    Returns:
        The previous content; ``""`` for a Write without an original (all text is new).
    """
    response = inp.tool_response
    original = response.get("originalFile") if isinstance(response, dict) else None
    if isinstance(original, str):
        return text(original)
    if inp.tool_name == "Edit":
        replace_all = inp.tool_input.get("replace_all") is True
        return _undo(current, inp.tool_str("old_string"), inp.tool_str("new_string"), replace_all)
    if inp.tool_name == "MultiEdit":
        result = current
        for edit in reversed(inp.tool_list("edits")):
            olds, news = text(edit.get("old_string")), text(edit.get("new_string"))
            result = _undo(result, olds, news, edit.get("replace_all") is True)
        return result
    return ""


def components(value: object) -> tuple[str, ...]:
    """Normalise ``infra_additions`` output to unique, safe component names.

    Args:
        value: Component names (or findings, named by their ``key`` or rule id).

    Returns:
        Up to :data:`MAX_COMPONENTS` names in first-seen order.
    """
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        return ()
    names: list[str] = []
    for item in value:
        raw = item if isinstance(item, str) else None
        if isinstance(item, Finding):
            raw = item.key or item.rule_id
        name = sanitize_line(raw, max_len=_COMPONENT_CHARS) if raw else ""
        if name and name not in names:
            names.append(name)
    return tuple(names[:MAX_COMPONENTS])


def _pitfalls(env: HookEnv, rel: str, content: str) -> tuple[Finding, ...]:
    """Call the test-pitfall helper from the package or its ``pitfalls`` submodule.

    Args:
        env: Hook environment.
        rel: Edited path.
        content: File content.

    Returns:
        Findings (empty when the helper is unavailable).
    """
    for module in (fx.TESTS_SHAPE, f"{fx.TESTS_SHAPE}.pitfalls"):
        if env.helper(module, "pitfalls") is not None:
            return fx.call_findings(env, module, "pitfalls", rel, content)
    return ()


def _workshop(env: HookEnv, rel: str, content: str) -> tuple[Finding, ...]:
    """Lint an edited Event Storming board or domain story.

    Args:
        env: Hook environment.
        rel: Edited path.
        content: File content.

    Returns:
        The lint report's findings (empty for other files or when the linter is unavailable).
    """
    if not rel.lower().endswith(WORKSHOP_SUFFIXES):
        return ()
    report = fx.invoke(env, fx.WORKSHOP, "lint_document", rel, content)
    return fx.as_findings(getattr(report, "findings", ()))


def analyse(env: HookEnv, project: Project, rel: str, content: str, old: str) -> Analysis:
    """Run every applicable check on the edited file.

    Args:
        env: Hook environment.
        project: Opted-in project.
        rel: Edited path, relative to the project.
        content: File content after the edit.
        old: File content before the edit.

    Returns:
        The analysis.
    """
    cfg, policy = project.config, project.policy
    boundary: tuple[Finding, ...] = ()
    if cfg.modules and policy.boundary != "off" and not env.expired():
        modules = fx.invoke(env, fx.DISCOVERY, "declared_modules", cfg)
        if isinstance(modules, ModuleMap):  # discovery unavailable: skip, never guess
            boundary = fx.call_findings(env, fx.MODULES, "check_file", rel, content, modules, cfg)
    security: tuple[Finding, ...] = ()
    if not env.expired():
        scanned = fx.call_findings(
            env, fx.SECURITY, "scan_text", rel, content, min_precision=policy.min_precision
        )
        security = tuple(f for f in scanned if not fx.exempt_secret(env, f, rel, content))
    migration = (
        () if env.expired() else fx.call_findings(env, fx.RELEASE, "lint_migration", rel, content)
    )
    pitfalls = _pitfalls(env, rel, content) if policy.test_pitfalls and not env.expired() else ()
    workshop = () if env.expired() else _workshop(env, rel, content)
    added = (
        ()
        if env.expired() or fx.ignored_path(rel, cfg)
        else components(fx.invoke(env, fx.DEPLOYMENT, "infra_additions", rel, old, content))
    )
    checked = (*boundary, *security, *migration, *pitfalls, *workshop)
    kept = fx.unsuppressed(checked, rel, content, cfg)
    shown = tuple(f for f in kept if fx.shown(f))
    boundary_fps = frozenset(f.fingerprint() for f in boundary)
    migration_fps = frozenset(f.fingerprint() for f in migration)
    changes = [f"infra:{c}" for c in added]
    if any(f.fingerprint() in boundary_fps for f in kept):
        changes.append(f"boundary:{rel}")
    if any(f.fingerprint() in migration_fps for f in kept):
        changes.append(f"migration:{rel}")
    opaque = frozenset(f.fingerprint() for f in workshop)
    names = tuple(m.name for m in cfg.modules)
    return Analysis(shown, boundary_fps, added, tuple(changes), opaque, names)


def _items(analysis: Analysis, block: bool) -> list[Item]:
    """Turn an analysis into candidate lines.

    Args:
        analysis: Check results.
        block: Whether boundary violations block (``boundary=block``).

    Returns:
        Items in no particular order.
    """
    items = []
    for finding in analysis.findings:
        fingerprint = finding.fingerprint()
        blocking = block and fingerprint in analysis.boundary
        high = finding.severity == Severity.HIGH
        rank = _RANK_BLOCKING if blocking else _RANK_HIGH if high else _RANK_MEDIUM
        line = fx.describe(
            finding,
            max_len=MAX_CHARS,
            names=analysis.names,
            with_message=fingerprint not in analysis.opaque,
        )
        items.append(Item(fingerprint, state.FINDING, rank, line, blocking))
    for component in analysis.components:
        line = (
            f"INFO infra addition: {quote_name(component)}. The pragmatic method adds "
            "infrastructure only "
            "for a named driver after simpler options fall short; /pragmatic-arch:adr records "
            "the decision."
        )
        items.append(Item(component, state.INFRA, _RANK_REMINDER, line))
    return items


def render(header: str, chosen: list[Item]) -> str:
    """Join a header and items within :data:`MAX_CHARS`.

    Args:
        header: First line.
        chosen: Items to show (at least one).

    Returns:
        The message.
    """
    share = max((MAX_CHARS - len(header) - 3 * len(chosen)) // len(chosen), 1)
    return clip("\n".join([header, *(f"- {clip(i.text, share)}" for i in chosen)]), MAX_CHARS)


def _output(
    rel: str, fresh: list[Item], session: state.SessionState
) -> tuple[HookOutput | None, list[tuple[str, str]]]:
    """Apply the noise budget and build the output plus the state events to record.

    Args:
        rel: Edited path.
        fresh: Items not shown before in this session.
        session: Session state.

    Returns:
        ``(output or None, events)``.
    """
    blocking = any(i.blocking for i in fresh)
    if not fresh or (session.overflowed and not blocking):
        return None, []
    if session.injections >= MAX_INJECTIONS and not blocking:
        count = len(fresh)
        noun = "finding" if count == 1 else "findings"
        line = (
            f"pragmatic-arch: {count} more {noun} suppressed this session; "
            "/pragmatic-arch:review lists everything."
        )
        return AdditionalContext(EVENT, line), [(state.OVERFLOW, "")]
    chosen = sorted(fresh, key=lambda i: i.rank)[:MAX_ITEMS]
    events = [(i.kind, i.key) for i in chosen] + [(state.INJECT, "")]
    safe = quote_name(rel, keep_end=True)
    if blocking:
        header = (
            f"pragmatic-arch blocked: module boundary violation in {safe} (hooks.boundary=block)."
        )
        return BlockDecision(render(header, chosen)), events
    return AdditionalContext(EVENT, render(f"pragmatic-arch ({safe}):", chosen)), events


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Warn (or block, in ``boundary=block`` mode) about the file just written.

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        Additional context, a block decision, or ``None``.
    """
    if inp.event != EVENT or inp.tool_name not in fx.FILE_TOOLS:
        return None
    file_path = inp.tool_str("file_path")
    project = advisory_project(start_dir(file_path, inp.cwd), env.environ)
    if project is None:
        return None
    rel = rel_posix(project.root, file_path)
    cfg = project.config
    if rel is None or (fx.ignored_path(rel, cfg) and not cfg.locked_rules):
        return None
    events: list[tuple[str, str]] = []
    if is_adr_path(project.root, project.config, rel):
        events.append((state.ADR, rel))
    content = DiskSource(project.root).read(rel)
    output: HookOutput | None = None
    if content and len(content) <= fx.MAX_SCAN_CHARS:
        session = state.load(env.environ, inp.session_id)
        analysis = analyse(env, project, rel, content, original_text(inp, content))
        events += [(state.CHANGE, c) for c in analysis.changes if c not in session.changes]
        seen = session.fingerprints | session.components
        fresh = [
            i for i in _items(analysis, project.policy.boundary == "block") if i.key not in seen
        ]
        output, shown = _output(rel, fresh, session)
        events += shown
    state.record(env.environ, inp.session_id, events, env.now)
    return output

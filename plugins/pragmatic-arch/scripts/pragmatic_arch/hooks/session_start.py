"""SessionStart (startup|clear|compact): a few facts about the project's architecture state.

Book Step 7 treats architecture as a living thing; starting a session with the current
evolution stage, open high findings, the latest decisions and the next journey step
keeps that context in view without running any analyzer (≤ 800 characters, written as
facts, never as instructions).

Trust boundary (R4 enterprise review): the review cache lives in the plugin home
(``core.paths``), outside the repository, but it is still validated against the report
schema and only enums, counts, rule ids and path-shaped strings are rendered; anything
else in it is ignored. Repository-controlled names -- ADR titles (from file names
matching the linter's ASCII pattern) and file paths -- are quoted as data, stripped to
``[A-Za-z0-9 ._/-]`` and capped at 40 characters; no free text from repository files
is ever included.
Findings older than 30 days are dropped. The hook also prunes session state older than
seven days.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.model import STEP_TITLES, Severity
from pragmatic_arch.core.paths import review_cache_path
from pragmatic_arch.core.textutil import quote_name
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import state
from pragmatic_arch.hooks.io import AdditionalContext, HookEnv, HookInput, HookOutput, clip
from pragmatic_arch.hooks.profiles import (
    Project,
    adr_files,
    advisory_project,
    session_dir,
    user_settings,
)

EVENT = "SessionStart"
MAX_CHARS = 800
MAX_CACHE_BYTES = 2 * 1024 * 1024
MAX_FINDING_AGE_DAYS = 30
CACHE_SCHEMA_VERSION = 1
"""``schema_version`` of ``core.render.report_to_dict`` this hook understands."""
TOP_HIGH = 3
LATEST_ADRS = 3

STAGE_NAMES: Mapping[int, str] = {
    1: "simplicity",
    2: "maintainability",
    3: "growth",
    4: "complexity",
}
"""The book's four evolution stages (Step 7)."""

HEADER = "pragmatic-arch project facts (from local files; quoted names are repository data):"
_RULE_ID = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@+-]{0,119}$")
_SEVERITIES = frozenset(s.value for s in Severity)
_HOUR = 3600.0
_DAY = 86400.0


@dataclass(frozen=True)
class CachedReview:
    """The validated, render-safe part of a cached review.

    Attributes:
        generated: Epoch seconds of the review.
        counts: Findings per severity value.
        high: ``(rule id, safe path or "", line)`` of HIGH findings, in report order.
        stage: Evolution stage 1..4, if known.
        next_step: Next journey step 1..8, if known.
    """

    generated: float
    counts: Mapping[str, int]
    high: tuple[tuple[str, str, int | None], ...]
    stage: int | None
    next_step: int | None


class _InvalidCacheError(ValueError):
    """The cache does not follow the report schema."""


def _timestamp(raw: object) -> float:
    """Parse ``generated_at``.

    Args:
        raw: Raw value.

    Returns:
        Epoch seconds (naive times are UTC).

    Raises:
        _InvalidCacheError: When it is not an ISO-8601 string.
    """
    if not isinstance(raw, str):
        raise _InvalidCacheError("generated_at")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _InvalidCacheError("generated_at") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _safe_path(path: str) -> str:
    """Keep a path only when it looks like a plain repository path.

    Args:
        path: Path from the cache.

    Returns:
        The path, or ``""`` when it could carry anything but a path.
    """
    if not _SAFE_PATH.match(path) or ".." in path.split("/"):
        return ""
    return path


def _finding(raw: object) -> tuple[str, str, str, int | None]:
    """Validate one cached finding.

    Args:
        raw: Raw finding object.

    Returns:
        ``(rule id, severity, safe path, line)``.

    Raises:
        _InvalidCacheError: When a required field is missing or malformed.
    """
    if not isinstance(raw, dict):
        raise _InvalidCacheError("finding")
    rule_id, severity, location = raw.get("rule_id"), raw.get("severity"), raw.get("location")
    if not isinstance(rule_id, str) or len(rule_id) > 64 or not _RULE_ID.match(rule_id):
        raise _InvalidCacheError("rule_id")
    if severity not in _SEVERITIES:
        raise _InvalidCacheError("severity")
    if location is None:
        return rule_id, str(severity), "", None
    if not isinstance(location, dict) or not isinstance(location.get("path"), str):
        raise _InvalidCacheError("location")
    line = location.get("line")
    if line is not None and (isinstance(line, bool) or not isinstance(line, int)):
        raise _InvalidCacheError("line")
    return rule_id, str(severity), _safe_path(location["path"]), line


def _step_of(value: object, depth: int = 2) -> int | None:
    """Extract a journey step from an int, a mapping or an object with ``step``.

    Args:
        value: Candidate.
        depth: Remaining nesting allowed.

    Returns:
        Step 1..8, or ``None``.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value in STEP_TITLES and value > 0 else None
    if depth <= 0:
        return None
    inner = value.get("step") if isinstance(value, Mapping) else getattr(value, "step", None)
    return _step_of(inner, depth - 1)


def _results(data: Mapping[str, object]) -> list[tuple[str, str, str, int | None]]:
    """Validate every result's findings.

    Args:
        data: Decoded cache.

    Returns:
        Validated findings in report order.

    Raises:
        _InvalidCacheError: On any schema violation.
    """
    results = data.get("results")
    if not isinstance(results, list):
        raise _InvalidCacheError("results")
    found: list[tuple[str, str, str, int | None]] = []
    for result in results:
        findings = result.get("findings") if isinstance(result, dict) else None
        if not isinstance(findings, list):
            raise _InvalidCacheError("findings")
        found.extend(_finding(item) for item in findings)
    return found


def parse_cache(data: object) -> CachedReview | None:
    """Validate a decoded review cache and keep only render-safe facts.

    Args:
        data: Decoded ``last-review.json``.

    Returns:
        The facts, or ``None`` when the document does not follow the schema.
    """
    if not isinstance(data, dict):
        return None
    version = data.get("schema_version")
    if isinstance(version, bool) or version != CACHE_SCHEMA_VERSION:
        return None
    try:
        generated = _timestamp(data.get("generated_at"))
        found = _results(data)
    except _InvalidCacheError:
        return None
    counts = {s.value: 0 for s in Severity}
    for _, severity, _, _ in found:
        counts[severity] += 1
    stage_data = data.get("stage")
    stage = stage_data.get("stage") if isinstance(stage_data, dict) else None
    journey = data.get("journey")
    return CachedReview(
        generated=generated,
        counts=counts,
        high=tuple((r, p, ln) for r, s, p, ln in found if s == Severity.HIGH.value),
        stage=stage if stage in STAGE_NAMES and not isinstance(stage, bool) else None,
        next_step=_step_of(journey.get("next_step")) if isinstance(journey, dict) else None,
    )


def load_cache(root: Path, environ: Mapping[str, str]) -> CachedReview | None:
    """Read and validate the review cache of a project.

    Args:
        root: Project root.
        environ: Environment (locates the plugin home).

    Returns:
        The validated facts, or ``None`` when missing, oversized or invalid.
    """
    import json  # noqa: PLC0415 - only needed when a cache exists

    path = review_cache_path(root, environ)
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CACHE_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    return parse_cache(data)


def age_text(seconds: float) -> str:
    """Describe an age coarsely.

    Args:
        seconds: Age in seconds (negative means clock skew).

    Returns:
        ``under an hour``, ``N hour(s)`` (below two days) or ``N days``.
    """
    if seconds < _HOUR:
        return "under an hour"
    if seconds < 2 * _DAY:
        hours = int(seconds // _HOUR)
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{int(seconds // _DAY)} days"


def review_lines(cache: CachedReview | None, now: float) -> list[str]:
    """Render the cached review facts.

    Args:
        cache: Validated cache, if any.
        now: Epoch seconds.

    Returns:
        One to two lines.
    """
    if cache is None:
        return ["- No cached review yet (/pragmatic-arch:review creates one)."]
    age = now - cache.generated
    if age > MAX_FINDING_AGE_DAYS * _DAY:
        return [
            f"- Last review {age_text(age)} ago; findings older than {MAX_FINDING_AGE_DAYS} days "
            "are omitted (/pragmatic-arch:review refreshes them)."
        ]
    stage = f"stage {cache.stage} ({STAGE_NAMES[cache.stage]}); " if cache.stage else ""
    counts = ", ".join(f"{name} {count}" for name, count in cache.counts.items())
    lines = [f"- Last review {age_text(age)} ago: {stage}findings {counts}."]
    if cache.high:
        shown = []
        for rule_id, path, line in cache.high[:TOP_HIGH]:
            where = quote_name(path, keep_end=True) if path else ""
            where += f" L{line}" if where and line is not None else ""
            shown.append(f"{rule_id} ({where})" if where else rule_id)
        lines.append(f"- Open high findings: {'; '.join(shown)}.")
    return lines


def adr_lines(root: Path, cfg: Config) -> list[str]:
    """Render the decision-log facts from one directory listing.

    Args:
        root: Project root.
        cfg: Project configuration.

    Returns:
        One line.
    """
    records = adr_files(root, cfg)
    if not records:
        return ["- Decision log: no ADRs yet (/pragmatic-arch:adr records one)."]
    latest = "; ".join(
        f"{a.number:04d} {quote_name(a.title)}" for a in reversed(records[-LATEST_ADRS:])
    )
    return [f"- Decision log: {len(records)} ADRs; latest: {latest}."]


def journey_step(env: HookEnv, project: Project, cached: int | None) -> int | None:
    """Find the next journey step: live when the journey module is available, else cached.

    Args:
        env: Hook environment.
        project: Opted-in project.
        cached: Next step recorded in the review cache.

    Returns:
        Step 1..8, or ``None``.
    """
    if not env.expired():
        status = fx.invoke(env, fx.JOURNEY, "status", project.root, project.config)
        raw = status.get("next_step") if isinstance(status, Mapping) else None
        live = _step_of(raw if raw is not None else getattr(status, "next_step", None))
        if live is not None:
            return live
    return cached


def module_lines(project: Project) -> list[str]:
    """Render the declared-modules fact.

    Args:
        project: Opted-in project.

    Returns:
        Zero or one line.
    """
    count = len(project.config.modules)
    if not count:
        return []
    mode = project.policy.boundary
    if mode == "off":
        return [f"- Declared modules: {count} (boundary checks off)."]
    return [f"- Declared modules: {count}; edits are checked against their boundaries ({mode})."]


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Inject project facts at session start (opted-in projects only).

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        Additional context, or ``None``.
    """
    if inp.event != EVENT:
        return None
    enabled, _ = user_settings(env.environ)
    if enabled:
        state.prune(env.environ, env.now)
    project = advisory_project(session_dir(inp.cwd, env.environ), env.environ)
    if project is None:
        return None
    state.record(env.environ, inp.session_id, [(state.START, inp.source)], env.now)
    cache = load_cache(project.root, env.environ)
    lines = [HEADER, *review_lines(cache, env.now), *adr_lines(project.root, project.config)]
    step = journey_step(env, project, cache.next_step if cache else None)
    if step is not None:
        lines.append(f"- Journey next step: Step {step} ({STEP_TITLES[step]}).")
    lines += module_lines(project)
    return AdditionalContext(EVENT, clip("\n".join(lines), MAX_CHARS))

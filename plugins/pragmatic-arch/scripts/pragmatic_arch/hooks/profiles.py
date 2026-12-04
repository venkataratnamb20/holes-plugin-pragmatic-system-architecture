"""Hook profiles and the project opt-in gate (SPEC v1.1 C.2 and C.3).

Two layers decide what a hook may do:

1. **User options** (plugin ``userConfig``, exported to hooks as environment variables):
   ``CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED`` (master switch) and
   ``CLAUDE_PLUGIN_OPTION_HOOK_PROFILE``:

   * ``minimal``: secret deny (pre-write) and the bash guard only;
   * ``standard`` (default): + SessionStart facts, prompt nudges, post-write warnings
     (H/M security, declared module boundaries, migrations, infra reminders), Stop;
   * ``strict``: + M/L-precision security, test pitfalls, ``boundary=block``,
     ``security_block=high``.

2. **Project config** (``.pragmatic-arch.json`` ``hooks``, nearest opted-in ancestor of
   the edited file or session directory) may only *tighten* the profile. The single
   exception is an explicit ``"off"`` (never a default, so always deliberate);
   organisation policy floors (:mod:`pragmatic_arch.core.policy`) are already applied
   by ``load_config`` and win over it.

Security hooks are global; every other hook runs only in an opted-in project: one with
``.pragmatic-arch.json``, a decision log or ``docs/architecture/`` (the walk upwards
stops at the repository root, so monorepo packages can opt in on their own).

Examples:
    >>> resolve({"CLAUDE_PLUGIN_OPTION_HOOK_PROFILE": "strict"}, None).security_block
    'high'
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pragmatic_arch.adr.adl import STRICT_FILENAME_PATTERN
from pragmatic_arch.core.config import (
    ADR_DIR_CANDIDATES,
    CONFIG_FILENAME,
    DEFAULT_DOCS_DIR,
    BoundaryMode,
    Config,
    SecurityBlock,
    default_config,
    load_config,
    resolve_adr_dir,
)
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import inside_root

Profile = Literal["minimal", "standard", "strict"]
Precision = Literal["H", "M", "L"]

PROFILES: tuple[Profile, ...] = ("minimal", "standard", "strict")
ENABLED_ENV = "CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED"
PROFILE_ENV = "CLAUDE_PLUGIN_OPTION_HOOK_PROFILE"
PROJECT_DIR_ENV = "CLAUDE_PROJECT_DIR"

MARKER_DIRS: tuple[str, ...] = (*ADR_DIR_CANDIDATES, DEFAULT_DOCS_DIR)
"""Directories whose presence opts a project in (decision log or architecture docs)."""

MAX_DEPTH = 40
"""Ancestors inspected when looking for a project root."""

_FALSE = frozenset({"0", "false", "no", "off"})
_BLOCK_RANK: Mapping[str, int] = {"off": 0, "secrets": 1, "high": 2}
_BOUNDARY_RANK: Mapping[str, int] = {"off": 0, "warn": 1, "block": 2}
_PROFILE_BLOCK: Mapping[Profile, SecurityBlock] = {
    "minimal": "secrets",
    "standard": "secrets",
    "strict": "high",
}
_PROFILE_BOUNDARY: Mapping[Profile, BoundaryMode] = {
    "minimal": "off",
    "standard": "warn",
    "strict": "block",
}


@dataclass(frozen=True)
class HookPolicy:
    """Effective hook behaviour for one invocation.

    Attributes:
        profile: Active profile.
        security: Pre-write and pre-bash guards may run.
        advisory: SessionStart, prompt nudges, post-write and Stop may run.
        security_block: Pre-write deny level (``off``, ``secrets``, ``high``).
        boundary: Module-boundary handling in post-write (``off``, ``warn``, ``block``).
        reminders: Stop-hook ADR reminders.
        prompt_nudges: UserPromptSubmit nudges.
        min_precision: Lowest rule precision scanned by post-write.
        test_pitfalls: Post-write reports test pitfalls.
    """

    profile: Profile = "standard"
    security: bool = True
    advisory: bool = True
    security_block: SecurityBlock = "secrets"
    boundary: BoundaryMode = "warn"
    reminders: bool = True
    prompt_nudges: bool = True
    min_precision: Precision = "M"
    test_pitfalls: bool = False


def user_settings(environ: Mapping[str, str]) -> tuple[bool, Profile]:
    """Read the user's plugin options.

    Args:
        environ: Hook process environment.

    Returns:
        ``(hooks enabled, profile)``; unknown profiles fall back to ``standard``.
    """
    enabled = environ.get(ENABLED_ENV, "").strip().lower() not in _FALSE
    raw = environ.get(PROFILE_ENV, "").strip().lower()
    profile: Profile = next((p for p in PROFILES if p == raw), "standard")
    return enabled, profile


def _tighten(profile_value: str, project_value: str, rank: Mapping[str, int]) -> str:
    """Combine a profile default with a project setting: the stricter wins, ``off`` is final.

    Args:
        profile_value: Value implied by the profile.
        project_value: Value from the project configuration.
        rank: Strictness order.

    Returns:
        The effective value.
    """
    if project_value == "off":
        return "off"
    return max(profile_value, project_value, key=rank.__getitem__)


def resolve(environ: Mapping[str, str], cfg: Config | None) -> HookPolicy:
    """Compute the effective hook policy.

    Args:
        environ: Hook process environment (user options).
        cfg: Project configuration (``None`` when outside any project).

    Returns:
        The policy.
    """
    enabled, profile = user_settings(environ)
    settings = (cfg or default_config()).hooks
    governed = cfg is not None and cfg.policy_source is not None
    project_on = settings.enabled
    advisory = enabled and project_on and profile != "minimal"
    block = _tighten(_PROFILE_BLOCK[profile], settings.security_block, _BLOCK_RANK)
    boundary = _tighten(_PROFILE_BOUNDARY[profile], settings.boundary, _BOUNDARY_RANK)
    return HookPolicy(
        profile=profile,
        security=enabled and (project_on or governed),
        advisory=advisory,
        security_block=cast(SecurityBlock, block),
        boundary=cast(BoundaryMode, boundary),
        reminders=advisory and settings.reminders,
        prompt_nudges=advisory and settings.prompt_nudges,
        min_precision="L" if profile == "strict" else "M",
        test_pitfalls=profile == "strict",
    )


def is_opted_in(directory: Path) -> bool:
    """Tell whether a directory is the root of an opted-in project.

    Args:
        directory: Candidate root.

    Returns:
        ``True`` with a config file, a decision log or ``docs/architecture/``.
    """
    if (directory / CONFIG_FILENAME).is_file():
        return True
    return any((directory / marker).is_dir() for marker in MARKER_DIRS)


@dataclass(frozen=True)
class Roots:
    """Roots found walking up from a start directory.

    Attributes:
        opted_in: Nearest opted-in ancestor (inside the repository), if any.
        repo: Nearest ancestor containing ``.git``, if any.
    """

    opted_in: Path | None
    repo: Path | None


def find_roots(start: Path, *, max_depth: int = MAX_DEPTH) -> Roots:
    """Walk up from ``start`` to the repository root looking for an opted-in project.

    Args:
        start: Directory of the edited file or the session.
        max_depth: Maximum number of directories inspected.

    Returns:
        The nearest opted-in root and the repository root (either may be ``None``).
    """
    current = Path(os.path.abspath(start))  # noqa: PTH100 - lexical, keeps symlinked paths
    for _ in range(max_depth):
        if is_opted_in(current):
            return Roots(current, _repo_root(current, max_depth))
        if (current / ".git").exists():
            return Roots(None, current)
        if current.parent == current:
            break
        current = current.parent
    return Roots(None, None)


def _repo_root(start: Path, max_depth: int) -> Path | None:
    """Find the nearest ancestor (or ``start``) containing ``.git``.

    Args:
        start: Directory to start from.
        max_depth: Maximum number of directories inspected.

    Returns:
        The repository root, or ``None``.
    """
    current = start
    for _ in range(max_depth):
        if (current / ".git").exists():
            return current
        if current.parent == current:
            return None
        current = current.parent
    return None


def start_dir(file_path: str, cwd: str) -> Path | None:
    """Return the directory to start the opt-in walk from for a tool's file path.

    Args:
        file_path: ``tool_input.file_path`` (absolute in Claude Code payloads).
        cwd: Session working directory (for relative paths).

    Returns:
        The file's directory, or ``None`` when it cannot be located.
    """
    if not file_path:
        return None
    path = Path(file_path)
    if not path.is_absolute():
        if not cwd:
            return None
        path = Path(cwd) / path
    return path.parent


def session_dir(cwd: str, environ: Mapping[str, str]) -> Path | None:
    """Return the session's directory: the payload ``cwd``, else ``CLAUDE_PROJECT_DIR``.

    Args:
        cwd: Payload ``cwd``.
        environ: Environment.

    Returns:
        The directory, or ``None``.
    """
    chosen = cwd or environ.get(PROJECT_DIR_ENV, "")
    return Path(chosen) if chosen else None


def project_config(root: Path, environ: Mapping[str, str]) -> Config | None:
    """Load a project's configuration (with organisation policy floors).

    Args:
        root: Project root.
        environ: Environment (policy location).

    Returns:
        The configuration, or ``None`` when the config or policy is invalid.
    """
    try:
        return load_config(root, environ)
    except ConfigError:
        return None


def fallback_config(environ: Mapping[str, str]) -> Config:
    """Return defaults with the organisation policy applied (policy errors ignored).

    Used by the security hooks when no project config is usable, so an unreadable or
    hostile config never switches the secret deny off.

    Args:
        environ: Environment (policy location).

    Returns:
        A configuration.
    """
    from pragmatic_arch.core.policy import apply_policy, load_policy  # noqa: PLC0415

    try:
        return apply_policy(default_config(), load_policy(environ))
    except ConfigError:
        return default_config()


@dataclass(frozen=True)
class Project:
    """An opted-in project an advisory hook may talk about.

    Attributes:
        root: Project root.
        config: Its configuration.
        policy: Effective hook policy.
    """

    root: Path
    config: Config
    policy: HookPolicy


def advisory_project(start: Path | None, environ: Mapping[str, str]) -> Project | None:
    """Return the opted-in project for an advisory hook, or ``None`` to stay silent.

    Args:
        start: Directory of the edited file or the session.
        environ: Environment.

    Returns:
        The project when it is opted in, its config is valid and the policy allows
        advisory hooks; otherwise ``None``.
    """
    if start is None:
        return None
    root = find_roots(start).opted_in
    if root is None:
        return None
    cfg = project_config(root, environ)
    if cfg is None:
        return None
    policy = resolve(environ, cfg)
    return Project(root, cfg, policy) if policy.advisory else None


@dataclass(frozen=True)
class SecurityContext:
    """Where a security hook runs and which settings apply.

    Attributes:
        root: Base for repository-relative paths (project, repository or session
            directory); ``None`` when unknown.
        config: Project configuration, or safe defaults.
        policy: Effective hook policy.
    """

    root: Path | None
    config: Config
    policy: HookPolicy


def security_context(
    start: Path | None, environ: Mapping[str, str], *, cwd: Path | None = None
) -> SecurityContext:
    """Resolve settings for a security hook (runs in every project).

    Args:
        start: Directory of the edited file or the session.
        environ: Environment.
        cwd: Session directory, the path base when no project or repository is found.

    Returns:
        The context; an invalid project config falls back to policy-raised defaults.
    """
    roots = find_roots(start) if start is not None else Roots(None, None)
    cfg = project_config(roots.opted_in, environ) if roots.opted_in else None
    config = cfg if cfg is not None else fallback_config(environ)
    root = roots.opted_in or roots.repo or cwd
    return SecurityContext(root, config, resolve(environ, config))


ADR_FILE = re.compile(STRICT_FILENAME_PATTERN, re.IGNORECASE | re.ASCII)
"""Decision-log record names: ``NNNN-kebab-title.md`` (also ``.adoc``/``.txt``), the
linter's pattern (:data:`pragmatic_arch.adr.adl.STRICT_FILENAME_PATTERN`) with ASCII-only
case folding, so Unicode digits or look-alike letters never count as a record."""


@dataclass(frozen=True)
class AdrFile:
    """One record of the decision log, known from its file name only.

    Attributes:
        number: Record number.
        title: Title derived from the kebab-case slug (lower case, spaces).
        name: File name.
        mtime: Modification time (epoch seconds).
    """

    number: int
    title: str
    name: str
    mtime: float


def adr_files(root: Path, cfg: Config) -> tuple[AdrFile, ...]:
    """List decision-log records with one directory scan (no file is opened).

    Titles come from file names, which the pattern restricts to ASCII ``[a-z0-9-]``;
    callers still quote and cap them (:func:`~pragmatic_arch.core.textutil.quote_name`)
    before showing them to the model.

    Args:
        root: Project root.
        cfg: Project configuration (``adr_dir`` or auto-detection).

    Returns:
        Records sorted by number (empty when the directory is missing or resolves
        outside the project).
    """
    found: list[AdrFile] = []
    directory = resolve_adr_dir(root, cfg)
    if not inside_root(root, directory):
        return ()
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                match = ADR_FILE.match(entry.name)
                if match and entry.is_file(follow_symlinks=False):
                    title = match.group(2).lower().replace("-", " ")
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                    found.append(AdrFile(int(match.group(1)), title, entry.name, mtime))
    except OSError:
        return ()
    return tuple(sorted(found, key=lambda a: (a.number, a.name)))


def is_adr_path(root: Path, cfg: Config, rel: str) -> bool:
    """Tell whether a repository-relative path is a record in the decision log.

    Args:
        root: Project root.
        cfg: Project configuration.
        rel: Repository-relative POSIX path.

    Returns:
        ``True`` for ``<adr dir>/NNNN-title.md`` style paths.
    """
    adr_dir = resolve_adr_dir(root, cfg)
    try:
        parent = adr_dir.relative_to(root).as_posix()
    except ValueError:
        return False
    head, _, name = rel.rpartition("/")
    return head == parent and ADR_FILE.match(name) is not None

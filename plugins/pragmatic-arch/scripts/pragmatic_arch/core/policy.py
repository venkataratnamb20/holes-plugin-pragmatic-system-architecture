"""Organisation policy: floors that a repository's own config cannot lower.

A cloned repository controls ``.pragmatic-arch.json``, so a hostile or careless one could
turn security hooks off or ignore everything. An administrator can ship a policy file
(``$PRAGMATIC_ARCH_POLICY`` or ``<plugin home>/policy.json``)::

    {"min_security_block": "secrets", "locked_rules": ["SEC-SECRET-*"], "max_ignore_globs": 20}

* ``min_security_block``: the pre-write hook blocks at least this much (off < secrets < high);
* ``locked_rules``: rule ids (``fnmatch`` patterns) that nothing in the repository can
  suppress -- not ``disabled_rules``, inline ``pa-ignore`` markers, ``ignore_paths`` nor
  the baseline (see :mod:`pragmatic_arch.core.suppress`);
* ``max_ignore_globs``: extra ``ignore_paths`` entries are dropped.

Whenever a policy is active, catch-all ``ignore_paths`` entries (``**``, ``*``, ``[!.]*``
...) count as a policy violation and are dropped, and the pre-write hook never lets the
repository suppress secret findings. Every adjustment is recorded in ``Config.warnings``
so ``doctor`` can explain it.

Examples:
    >>> from pragmatic_arch.core.config import Config, HookSettings
    >>> cfg = Config(hooks=HookSettings(security_block="off"))
    >>> apply_policy(cfg, Policy(min_security_block="secrets")).hooks.security_block
    'secrets'
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, cast

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import MAX_CONFIG_BYTES, read_small_file
from pragmatic_arch.core.globs import match_path_or_parent
from pragmatic_arch.core.paths import policy_path

if TYPE_CHECKING:
    from pragmatic_arch.core.config import Config, SecurityBlock

_BLOCK_ORDER: Mapping[str, int] = {"off": 0, "secrets": 1, "high": 2}
_KEYS = frozenset({"min_security_block", "locked_rules", "max_ignore_globs"})
IN_MEMORY_SOURCE = "(in-memory policy)"
"""``Config.policy_source`` of a policy that was not loaded from a file."""
_CATCH_ALL_PROBES: tuple[str, ...] = (
    "src/app.py",
    "app/main.go",
    "lib/a/b.ts",
    "0/x.py",
    "Z_y/z.md",
)
"""Unrelated paths; an ignore glob matching all of them hides the whole repository."""


@dataclass(frozen=True)
class Policy:
    """Organisation floors (all optional).

    Attributes:
        min_security_block: Minimum ``hooks.security_block``.
        locked_rules: Rule ids or patterns that cannot be disabled.
        max_ignore_globs: Maximum number of ``ignore_paths`` entries honoured.
        source: Path of the policy file, when loaded from disk.
    """

    min_security_block: SecurityBlock | None = None
    locked_rules: frozenset[str] = frozenset()
    max_ignore_globs: int | None = None
    source: str | None = None


def parse_policy(data: object, source: str | None = None) -> Policy:
    """Validate decoded policy JSON.

    Args:
        data: Result of :func:`json.loads`.
        source: File path for error messages.

    Returns:
        The policy.

    Raises:
        ConfigError: On unknown keys or invalid values.
    """
    if not isinstance(data, dict):
        raise ConfigError("policy: expected a JSON object", source)
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise ConfigError(f"policy.{unknown[0]}: unknown key", source)
    floor = data.get("min_security_block")
    if floor is not None and floor not in _BLOCK_ORDER:
        raise ConfigError("policy.min_security_block: expected off, secrets or high", source)
    locked = data.get("locked_rules", [])
    if not isinstance(locked, list) or not all(isinstance(r, str) and r for r in locked):
        raise ConfigError("policy.locked_rules: expected a list of rule ids", source)
    cap = data.get("max_ignore_globs")
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or cap < 0):
        raise ConfigError("policy.max_ignore_globs: expected a non-negative integer", source)
    return Policy(cast("SecurityBlock | None", floor), frozenset(locked), cap, source)


def load_policy(env: Mapping[str, str]) -> Policy:
    """Load the organisation policy; a missing file means no floors.

    Args:
        env: Environment (``PRAGMATIC_ARCH_POLICY``, ``PRAGMATIC_ARCH_HOME``...).

    Returns:
        The policy.

    Raises:
        ConfigError: When the file exists but is unreadable, not JSON, or invalid.
    """
    path = policy_path(env)
    try:
        raw = read_small_file(path, max_bytes=MAX_CONFIG_BYTES)
    except FileNotFoundError:
        return Policy()
    except OSError as exc:  # FIFO, device, oversized or unreadable: fail fast
        raise ConfigError(f"policy: cannot load ({exc})", str(path)) from exc
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"policy: cannot load ({exc})", str(path)) from exc
    return parse_policy(data, str(path))


def is_catch_all(glob: str) -> bool:
    """Tell whether an ignore glob would hide (nearly) every file of a repository.

    Probing with unrelated paths catches every spelling (``**``, ``*``, ``*/**``,
    ``[!.]*``, ``?*`` ...) without having to enumerate them.

    Args:
        glob: An ``ignore_paths`` entry.

    Returns:
        ``True`` when the glob, or a parent-directory match, covers every probe path.

    Examples:
        >>> is_catch_all("**"), is_catch_all("vendor/**")
        (True, False)
    """
    return all(match_path_or_parent(probe, (glob,)) for probe in _CATCH_ALL_PROBES)


def _locked(rule: str, locked: frozenset[str]) -> bool:
    """Tell whether a disabled entry would disable a locked rule.

    Args:
        rule: Entry of ``disabled_rules`` (id or pattern).
        locked: Locked ids or patterns.

    Returns:
        ``True`` when the entry names or covers a locked rule.
    """
    return any(fnmatchcase(rule, lock) or fnmatchcase(lock, rule) for lock in locked)


def apply_policy(cfg: Config, policy: Policy) -> Config:
    """Raise a project configuration to the organisation floors.

    Args:
        cfg: Project configuration.
        policy: Organisation policy.

    Returns:
        The adjusted configuration (``cfg`` itself when nothing applies).
    """
    if policy == Policy():
        return cfg
    warnings = list(cfg.warnings)
    hooks = cfg.hooks
    floor = policy.min_security_block
    if floor is not None and _BLOCK_ORDER[hooks.security_block] < _BLOCK_ORDER[floor]:
        warnings.append(f"policy raised hooks.security_block to {floor!r}")
        hooks = replace(hooks, security_block=floor)
    overridden = sorted(r for r in cfg.disabled_rules if _locked(r, policy.locked_rules))
    if overridden:
        warnings.append(f"policy keeps locked rules enabled: {', '.join(overridden)}")
    broad = [glob for glob in cfg.ignore_paths if is_catch_all(glob)]
    if broad:
        listed = ", ".join(repr(glob) for glob in broad)
        warnings.append(f"policy violation: catch-all ignore_paths entries ignored: {listed}")
    ignore = tuple(glob for glob in cfg.ignore_paths if glob not in broad)
    cap = policy.max_ignore_globs
    if cap is not None and len(ignore) > cap:
        warnings.append(f"policy honours only the first {cap} ignore_paths entries")
        ignore = ignore[:cap]
    return replace(
        cfg,
        hooks=hooks,
        ignore_paths=ignore,
        locked_rules=cfg.locked_rules | policy.locked_rules,
        warnings=tuple(warnings),
        policy_source=policy.source or IN_MEMORY_SOURCE,
    )

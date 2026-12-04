"""Load and validate ``.pragmatic-arch.json`` (every key optional; SPEC section 3).

:func:`parse_config` is a pure validator turning decoded JSON into an immutable
:class:`Config`; :func:`load_config` is the thin I/O edge. Invalid input raises
:class:`ConfigError` naming the offending key (and file); unknown keys are tolerated for
forward compatibility but reported in :attr:`Config.warnings` so typos do not vanish.

Examples:
    >>> cfg = parse_config({"thresholds": {"hotspot_top_n": 5}})
    >>> cfg.thresholds["hotspot_top_n"], cfg.thresholds["stale_flag_days"]
    (5, 90)
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Literal, cast

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import MAX_CONFIG_BYTES, read_small_file
from pragmatic_arch.core.policy import apply_policy, load_policy

CONFIG_FILENAME = ".pragmatic-arch.json"
"""Project configuration file name, at the repository root."""

DEFAULT_DOCS_DIR = "docs/architecture"
DEFAULT_ADR_DIR = "architecture-decision-log"
ADR_DIR_CANDIDATES: tuple[str, ...] = (
    DEFAULT_ADR_DIR,
    "docs/adr",
    "docs/decisions",
    "doc/adr",
    "adr",
)
"""Decision-log locations probed (in order) when ``adr_dir`` is not configured."""

SecurityBlock = Literal["off", "secrets", "high"]
BoundaryMode = Literal["off", "warn", "block"]
Complexity = Literal["crud", "complicated", "complex"]
SECURITY_BLOCK_MODES: tuple[SecurityBlock, ...] = ("off", "secrets", "high")
BOUNDARY_MODES: tuple[BoundaryMode, ...] = ("off", "warn", "block")
COMPLEXITIES: tuple[Complexity, ...] = ("crud", "complicated", "complex")
MAX_GLOB_LENGTH = 256
MAX_GLOB_WILDCARDS = 12
"""Caps on configured globs: they come from the repository and must not be a ReDoS."""

DEFAULT_THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {
        # history
        "branch_max_age_days": 2,
        "branch_high_age_days": 14,
        "hotspot_top_n": 10,
        "hotspot_min_commits": 5,
        "hotspot_min_fixes": 3,
        "silo_share": 0.8,
        "silo_min_commits": 20,
        "cochange_share": 0.3,
        "cochange_min_commits": 5,
        "cfr_window_days": 7,
        # release
        "stale_flag_days": 90,
        # modules
        "god_module_share": 0.4,
        # deployment
        "sync_chain_depth": 3,
        "deployables_per_dev": 1.0,
        # domain_model
        "max_conditionals": 8,
        "anemic_min_mutators": 2,
        # review pipeline: analyzers slower than this are reported
        "analyzer_budget_s": 20.0,
    }
)
"""Analyzer thresholds; analyzers read ``cfg.thresholds.get(key, default)``."""

_TOP_KEYS = frozenset(
    {"docs_dir", "adr_dir", "modules", "ignore_paths", "disabled_rules", "thresholds", "hooks"}
)
_MODULE_KEYS = frozenset({"name", "paths", "public", "allowed_deps", "complexity"})
_IGNORED_KEYS = frozenset({"$schema"})

__all__ = [
    "ADR_DIR_CANDIDATES",
    "BOUNDARY_MODES",
    "COMPLEXITIES",
    "CONFIG_FILENAME",
    "DEFAULT_ADR_DIR",
    "DEFAULT_DOCS_DIR",
    "DEFAULT_THRESHOLDS",
    "SECURITY_BLOCK_MODES",
    "BoundaryMode",
    "Complexity",
    "Config",
    "ConfigError",
    "HookSettings",
    "ModuleSpec",
    "SecurityBlock",
    "config_to_dict",
    "decode_json",
    "default_config",
    "load_config",
    "parse_config",
    "repo_relative_dir",
    "resolve_adr_dir",
]


@dataclass(frozen=True)
class ModuleSpec:
    """A declared module (bounded context) of a modular monolith.

    Attributes:
        name: Module name.
        paths: Globs selecting the module's files.
        public: Globs (relative to the module root) of its public API.
        allowed_deps: Modules it may depend on; ``None`` means not declared.
        complexity: Domain complexity (``crud``, ``complicated``, ``complex``) or
            ``None`` when unknown; drives rules such as ``DOM-ANEMIC``.
    """

    name: str
    paths: tuple[str, ...]
    public: tuple[str, ...] = ()
    allowed_deps: frozenset[str] | None = None
    complexity: Complexity | None = None


@dataclass(frozen=True)
class HookSettings:
    """Hook behaviour switches.

    Attributes:
        enabled: Master switch for all hooks.
        security_block: ``off``, ``secrets`` (deny only secret material) or ``high``.
        boundary: ``off``, ``warn`` or ``block`` for module-boundary violations.
        reminders: Stop-hook ADR reminders.
        prompt_nudges: UserPromptSubmit pragmatism nudges.
    """

    enabled: bool = True
    security_block: SecurityBlock = "secrets"
    boundary: BoundaryMode = "warn"
    reminders: bool = True
    prompt_nudges: bool = True


def _default_thresholds() -> Mapping[str, float]:
    """Return the default thresholds mapping (dataclass default factory).

    Returns:
        :data:`DEFAULT_THRESHOLDS`.
    """
    return DEFAULT_THRESHOLDS


@dataclass(frozen=True)
class Config:
    """Validated project configuration; every field has the documented default.

    Attributes:
        docs_dir: Architecture artifacts directory.
        adr_dir: Configured decision-log directory, or ``None`` to auto-detect
            (see :func:`resolve_adr_dir`).
        modules: Declared modules.
        ignore_paths: Globs excluded from analysis and findings.
        disabled_rules: Rule ids (``fnmatch`` patterns allowed) never reported.
        thresholds: Defaults overlaid with configured thresholds (read-only).
        hooks: Hook settings.
        warnings: Non-fatal problems such as unknown keys or policy adjustments.
        locked_rules: Rule ids (``fnmatch`` patterns allowed) that an organisation
            policy forbids suppressing: they win over ``disabled_rules``, inline
            markers, ``ignore_paths`` and the baseline.
        policy_source: Path of the applied organisation policy, if any.
    """

    docs_dir: str = DEFAULT_DOCS_DIR
    adr_dir: str | None = None
    modules: tuple[ModuleSpec, ...] = ()
    ignore_paths: tuple[str, ...] = ()
    disabled_rules: frozenset[str] = frozenset()
    thresholds: Mapping[str, float] = field(default_factory=_default_thresholds)
    hooks: HookSettings = field(default_factory=HookSettings)
    warnings: tuple[str, ...] = ()
    locked_rules: frozenset[str] = frozenset()
    policy_source: str | None = None

    @property
    def governed(self) -> bool:
        """Tell whether an organisation policy applies (stricter suppression rules).

        Returns:
            ``True`` once :func:`~pragmatic_arch.core.policy.apply_policy` applied a policy.
        """
        return self.policy_source is not None

    def module(self, name: str) -> ModuleSpec | None:
        """Look up a declared module by name.

        Args:
            name: Module name.

        Returns:
            The module spec, or ``None``.
        """
        return next((m for m in self.modules if m.name == name), None)


def default_config() -> Config:
    """Return the configuration used when no file exists.

    Returns:
        A :class:`Config` with every default.
    """
    return Config()


def _clean_path(text: str) -> str:
    """Normalise a configured path or glob to POSIX form without ``./`` or trailing ``/``.

    Args:
        text: Path as written by the user.

    Returns:
        Normalised text.
    """
    cleaned = text.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/") or cleaned


def _string(value: object, key: str) -> str:
    """Validate a non-empty string.

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.

    Returns:
        The string.

    Raises:
        ConfigError: When the value is not a non-empty string.
    """
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key}: expected a non-empty string")
    return value


def _strings(value: object, key: str, *, non_empty: bool = False) -> tuple[str, ...]:
    """Validate a list of non-empty strings.

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.
        non_empty: Require at least one element.

    Returns:
        The strings as a tuple.

    Raises:
        ConfigError: When the value is not a (non-empty) list of non-empty strings.
    """
    if not isinstance(value, list) or (non_empty and not value):
        raise ConfigError(f"{key}: expected a {'non-empty ' if non_empty else ''}list of strings")
    return tuple(_string(item, f"{key}[{i}]") for i, item in enumerate(value))


def _globs(value: object, key: str, *, non_empty: bool = False) -> tuple[str, ...]:
    """Validate a list of globs (normalised, length- and wildcard-capped).

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.
        non_empty: Require at least one element.

    Returns:
        Normalised globs.

    Raises:
        ConfigError: When an entry is not a string or exceeds the caps.
    """
    globs = tuple(_clean_path(p) for p in _strings(value, key, non_empty=non_empty))
    for i, glob in enumerate(globs):
        wildcards = sum(glob.count(c) for c in "*?[")
        if len(glob) > MAX_GLOB_LENGTH or wildcards > MAX_GLOB_WILDCARDS:
            limits = f"{MAX_GLOB_LENGTH} chars / {MAX_GLOB_WILDCARDS} wildcards"
            raise ConfigError(f"{key}[{i}]: glob too long or too complex (max {limits})")
    return globs


def _object(value: object, key: str) -> Mapping[str, object]:
    """Validate a JSON object.

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.

    Returns:
        The mapping.

    Raises:
        ConfigError: When the value is not an object.
    """
    if not isinstance(value, dict):
        raise ConfigError(f"{key}: expected an object")
    return value


def _flag(value: object, key: str) -> bool:
    """Validate a boolean.

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.

    Returns:
        The boolean.

    Raises:
        ConfigError: When the value is not ``true``/``false``.
    """
    if not isinstance(value, bool):
        raise ConfigError(f"{key}: expected true or false")
    return value


def _choice(value: object, key: str, choices: tuple[str, ...]) -> str:
    """Validate an enumerated string.

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.
        choices: Allowed values.

    Returns:
        The chosen value.

    Raises:
        ConfigError: When the value is not one of ``choices``.
    """
    if value not in choices:
        raise ConfigError(f"{key}: expected one of {', '.join(choices)}")
    return str(value)


def _number(value: object, key: str) -> float:
    """Validate a finite, non-negative number (booleans rejected).

    Args:
        value: Raw JSON value.
        key: Key path used in error messages.

    Returns:
        The number, keeping ints as ints.

    Raises:
        ConfigError: When the value is not a finite non-negative number.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ConfigError(f"{key}: expected a non-negative number")
    try:
        finite = math.isfinite(value)
    except OverflowError:  # a 400-digit JSON integer cannot become a float
        finite = False
    if not finite:
        raise ConfigError(f"{key}: expected a finite non-negative number")
    return value


def _unknown(data: Mapping[str, object], known: frozenset[str], prefix: str) -> list[str]:
    """List warnings for keys outside the known schema.

    Args:
        data: Object being validated.
        known: Allowed keys.
        prefix: Key-path prefix (empty at top level).

    Returns:
        One warning per unknown key, in input order.
    """
    return [
        f"unknown key '{prefix}{k}' ignored"
        for k in data
        if k not in known and k not in _IGNORED_KEYS
    ]


def _module(value: object, key: str) -> ModuleSpec:
    """Validate one module declaration.

    Args:
        value: Raw JSON value.
        key: Key path such as ``modules[0]``.

    Returns:
        The module spec.

    Raises:
        ConfigError: On any invalid field, including unknown keys.
    """
    data = _object(value, key)
    extra = sorted(set(data) - _MODULE_KEYS)
    if extra:
        raise ConfigError(f"{key}.{extra[0]}: unknown module key")
    raw_deps = data.get("allowed_deps")
    raw_complexity = data.get("complexity")
    return ModuleSpec(
        name=_string(data.get("name"), f"{key}.name"),
        paths=_globs(data.get("paths"), f"{key}.paths", non_empty=True),
        public=_globs(data.get("public", []), f"{key}.public"),
        allowed_deps=None
        if raw_deps is None
        else frozenset(_strings(raw_deps, f"{key}.allowed_deps")),
        complexity=None
        if raw_complexity is None
        else cast(Complexity, _choice(raw_complexity, f"{key}.complexity", COMPLEXITIES)),
    )


def _modules(value: object) -> tuple[ModuleSpec, ...]:
    """Validate the module list, rejecting duplicate names.

    Args:
        value: Raw JSON value.

    Returns:
        Module specs in declaration order.

    Raises:
        ConfigError: When the list or any module is invalid.
    """
    if not isinstance(value, list):
        raise ConfigError("modules: expected a list of objects")
    specs: list[ModuleSpec] = []
    for i, item in enumerate(value):
        spec = _module(item, f"modules[{i}]")
        if any(s.name == spec.name for s in specs):
            raise ConfigError(f"modules[{i}].name: duplicate module '{spec.name}'")
        specs.append(spec)
    return tuple(specs)


def _thresholds(value: object) -> Mapping[str, float]:
    """Overlay configured thresholds on the defaults.

    Args:
        value: Raw JSON value.

    Returns:
        Read-only merged mapping.

    Raises:
        ConfigError: When a threshold is not a non-negative number.
    """
    data = _object(value, "thresholds")
    merged = dict(DEFAULT_THRESHOLDS)
    merged.update({k: _number(v, f"thresholds.{k}") for k, v in data.items()})
    return MappingProxyType(merged)


def _hooks(value: object) -> tuple[HookSettings, list[str]]:
    """Validate hook settings.

    Args:
        value: Raw JSON value.

    Returns:
        The settings plus unknown-key warnings.

    Raises:
        ConfigError: On invalid values.
    """
    data = _object(value, "hooks")
    defaults = HookSettings()
    settings = HookSettings(
        enabled=_flag(data.get("enabled", defaults.enabled), "hooks.enabled"),
        security_block=cast(
            SecurityBlock,
            _choice(
                data.get("security_block", defaults.security_block),
                "hooks.security_block",
                SECURITY_BLOCK_MODES,
            ),
        ),
        boundary=cast(
            BoundaryMode,
            _choice(data.get("boundary", defaults.boundary), "hooks.boundary", BOUNDARY_MODES),
        ),
        reminders=_flag(data.get("reminders", defaults.reminders), "hooks.reminders"),
        prompt_nudges=_flag(
            data.get("prompt_nudges", defaults.prompt_nudges), "hooks.prompt_nudges"
        ),
    )
    known = frozenset(HookSettings.__dataclass_fields__)
    return settings, _unknown(data, known, "hooks.")


_DRIVE = re.compile(r"^[A-Za-z]:")


def repo_relative_dir(value: str, key: str) -> str:
    """Normalise a directory that must stay inside the repository.

    The configuration comes from the (untrusted) repository, and ``pa adr new`` writes
    into these directories, so absolute paths, drive letters, ``~`` and ``..`` segments
    are refused outright (symlinks are checked where the directory is used).

    Args:
        value: Directory as written by the user.
        key: Key path (or option name) used in error messages.

    Returns:
        The normalised relative directory.

    Raises:
        ConfigError: When the directory could leave the repository.
    """
    cleaned = _clean_path(value)
    escapes = cleaned.startswith(("/", "~")) or _DRIVE.match(cleaned) is not None
    if escapes or ".." in cleaned.split("/"):
        raise ConfigError(f"{key}: must be a relative path inside the repository")
    return cleaned


def _optional_dir(value: object) -> str | None:
    """Validate ``adr_dir`` (string or null).

    Args:
        value: Raw JSON value.

    Returns:
        The normalised directory or ``None``.

    Raises:
        ConfigError: When the value is neither a non-empty string nor null, or leaves
            the repository.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("adr_dir: expected a non-empty string or null")
    return repo_relative_dir(value, "adr_dir")


def parse_config(data: object) -> Config:
    """Validate decoded JSON into a :class:`Config` (pure).

    Args:
        data: Result of :func:`json.loads` on the config file.

    Returns:
        The validated configuration.

    Raises:
        ConfigError: When any value is invalid; the message names the key path.
    """
    if not isinstance(data, dict):
        raise ConfigError("top level: expected a JSON object")
    hooks, hook_warnings = _hooks(data.get("hooks", {}))
    return Config(
        docs_dir=repo_relative_dir(
            _string(data.get("docs_dir", DEFAULT_DOCS_DIR), "docs_dir"), "docs_dir"
        ),
        adr_dir=_optional_dir(data.get("adr_dir")),
        modules=_modules(data.get("modules", [])),
        ignore_paths=_globs(data.get("ignore_paths", []), "ignore_paths"),
        disabled_rules=frozenset(_strings(data.get("disabled_rules", []), "disabled_rules")),
        thresholds=_thresholds(data.get("thresholds", {})),
        hooks=hooks,
        warnings=tuple(_unknown(data, _TOP_KEYS, "") + hook_warnings),
    )


def decode_json(data: bytes, source: str | None = None) -> object:
    """Decode UTF-8 (optionally BOM-prefixed) JSON, mapping every failure to ConfigError.

    Hooks treat only :class:`ConfigError` as "invalid config, use safe defaults"; any
    other exception would make them fail open, so decoding errors, absurd nesting
    (``RecursionError``) and over-long integers are all converted here.

    Args:
        data: Raw file content.
        source: File path for error messages.

    Returns:
        The decoded JSON value.

    Raises:
        ConfigError: When the bytes are not UTF-8 or not JSON.
    """
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConfigError("not UTF-8 text", source) from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        reason = f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}"
        raise ConfigError(reason, source) from exc
    except RecursionError as exc:
        raise ConfigError("invalid JSON: nested too deeply", source) from exc
    except ValueError as exc:  # e.g. integers beyond the interpreter's digit limit
        raise ConfigError(f"invalid JSON: {exc}", source) from exc


def _read_project_config(path: Path, root: Path) -> Config | None:
    """Read and validate one ``.pragmatic-arch.json`` file.

    Args:
        path: Config file path.
        root: Repository root (a symlinked config must stay inside it).

    Returns:
        The validated configuration, or ``None`` when the file does not exist.

    Raises:
        ConfigError: When the file is unsafe (FIFO, device, oversized, symlink out of the
            repository), unreadable, not JSON, or invalid.
    """
    try:
        data = read_small_file(path, max_bytes=MAX_CONFIG_BYTES, root=root)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ConfigError(f"cannot read file ({exc.strerror or exc})", str(path)) from exc
    try:
        return parse_config(decode_json(data, str(path)))
    except ConfigError as exc:
        raise ConfigError(exc.reason, str(path)) from exc


def load_config(root: Path, env: Mapping[str, str] | None = None) -> Config:
    """Read ``<root>/.pragmatic-arch.json`` and apply the organisation policy floors.

    A missing file yields the defaults (policy floors still apply).

    Args:
        root: Repository root.
        env: Environment used to locate the policy (``os.environ`` when ``None``).

    Returns:
        The validated configuration.

    Raises:
        ConfigError: When the config or policy file cannot be read, is not valid JSON,
            or is invalid; the message starts with the offending file path.
    """
    base = Path(root)
    cfg = _read_project_config(base / CONFIG_FILENAME, base) or default_config()
    return apply_policy(cfg, load_policy(os.environ if env is None else env))


def config_to_dict(cfg: Config) -> dict[str, object]:
    """Serialise a configuration back to the JSON schema (inverse of :func:`parse_config`).

    Args:
        cfg: Configuration.

    Returns:
        JSON-compatible mapping; ``parse_config(config_to_dict(c)) == c`` minus warnings.
    """
    modules: list[dict[str, object]] = []
    for m in cfg.modules:
        entry: dict[str, object] = {
            "name": m.name,
            "paths": list(m.paths),
            "public": list(m.public),
        }
        if m.allowed_deps is not None:
            entry["allowed_deps"] = sorted(m.allowed_deps)
        if m.complexity is not None:
            entry["complexity"] = m.complexity
        modules.append(entry)
    return {
        "docs_dir": cfg.docs_dir,
        "adr_dir": cfg.adr_dir,
        "modules": modules,
        "ignore_paths": list(cfg.ignore_paths),
        "disabled_rules": sorted(cfg.disabled_rules),
        "thresholds": dict(cfg.thresholds),
        "hooks": {
            "enabled": cfg.hooks.enabled,
            "security_block": cfg.hooks.security_block,
            "boundary": cfg.hooks.boundary,
            "reminders": cfg.hooks.reminders,
            "prompt_nudges": cfg.hooks.prompt_nudges,
        },
    }


def resolve_adr_dir(root: Path, cfg: Config) -> Path:
    """Locate the decision log: configured dir, else first existing candidate, else default.

    Args:
        root: Repository root.
        cfg: Configuration.

    Returns:
        Absolute-or-root-relative path of the decision-log directory (may not exist).
    """
    base = Path(root)
    if cfg.adr_dir:
        return base / cfg.adr_dir
    for candidate in ADR_DIR_CANDIDATES:
        if (base / candidate).is_dir():
            return base / candidate
    return base / DEFAULT_ADR_DIR

"""Shared helpers for hooks that report analyzer findings (pre-write, post-write).

* :func:`invoke` / :func:`call_findings` call lazily imported analyzer helpers and turn
  any failure into "no result" so one broken analyzer never silences the others;
* :func:`allowlisted_path` / :func:`placeholder_line` implement the secret-deny
  allowlist (SPEC v1.1 C.5): example env files, samples, fixtures and placeholder values
  such as ``changeme`` or ``${VAR}``;
* :func:`unsuppressed` applies the same suppression chain as ``pa review`` (disabled
  rules, ignored paths, inline ``pa-ignore[RULE-ID]``; rules locked by an organisation
  policy are never suppressed);
* :func:`describe` renders one finding as a single sanitised, redacted line; configured
  names (modules) inside it are quoted as data, and the message can be left out when it
  quotes free text from a repository file (workshop boards and stories).

Files larger than :data:`MAX_SCAN_CHARS` are never regex-scanned by a hook (defence
against pathological backtracking; ``pa review`` still covers them).

Examples:
    >>> allowlisted_path("config/.env.example"), allowlisted_path("src/app.py")
    (True, False)
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import rel_posix, snapshot_from_texts
from pragmatic_arch.core.globs import match_any, match_path_or_parent, normalise
from pragmatic_arch.core.model import Finding, Severity
from pragmatic_arch.core.suppress import suppression_reason
from pragmatic_arch.core.textutil import line_text, quote_name, sanitize_line
from pragmatic_arch.hooks.io import HookEnv

SECURITY = "pragmatic_arch.analyzers.security"
BASH_GUARD = "pragmatic_arch.analyzers.security.bash_guard"
MODULES = "pragmatic_arch.analyzers.modules"
RELEASE = "pragmatic_arch.analyzers.release"
TESTS_SHAPE = "pragmatic_arch.analyzers.tests_shape"
DEPLOYMENT = "pragmatic_arch.analyzers.deployment"
DISCOVERY = "pragmatic_arch.lang.discovery"
WORKSHOP = "pragmatic_arch.domain.workshop"
JOURNEY = "pragmatic_arch.journey"

MAX_SCAN_CHARS = 200 * 1024
"""Hooks skip regex work on texts larger than this (fail-open; keeps hooks fast)."""

FILE_TOOLS: frozenset[str] = frozenset({"Write", "Edit", "MultiEdit"})
"""Tools whose ``file_path`` the write hooks inspect."""

ALLOW_PATHS: tuple[str, ...] = (
    ".env.example",
    ".env.sample",
    ".env.template",
    "*.sample",
    "*.example",
    "**/fixtures/**",
    "**/testdata/**",
)
"""Files where secret-looking values are expected (examples, samples, test fixtures)."""

PLACEHOLDER = re.compile(
    r"change[_-]?me|example|dummy|placeholder|x{4,}|\*{4,}"
    r"|\$\{[A-Za-z_][A-Za-z0-9_]*\}|<[A-Za-z][A-Za-z0-9 _.-]{0,40}>|\byour[_-]",
    re.IGNORECASE,
)
"""Values that are obviously not real secrets."""

SHOWN: frozenset[Severity] = frozenset({Severity.HIGH, Severity.MEDIUM})
"""Severities advisory hooks may mention (noise budget, SPEC v1.1 C.4)."""


def invoke(env: HookEnv, module: str, name: str, *args: object, **kwargs: object) -> object:
    """Call an analyzer helper, treating every failure as "no answer".

    Args:
        env: Hook environment (provides the importer).
        module: Dotted module name.
        name: Function name.
        *args: Positional arguments.
        **kwargs: Keyword arguments.

    Returns:
        The helper's return value, or ``None`` when it is missing or raised.
    """
    helper = env.helper(module, name)
    if helper is None:
        return None
    try:
        return helper(*args, **kwargs)
    except Exception:  # an analyzer bug must only skip its own check
        return None


def as_findings(value: object) -> tuple[Finding, ...]:
    """Keep the :class:`Finding` objects of a helper's result.

    Args:
        value: Whatever the helper returned.

    Returns:
        The findings (empty for anything that is not an iterable of findings).
    """
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        return ()
    return tuple(item for item in value if isinstance(item, Finding))


def call_findings(
    env: HookEnv, module: str, name: str, *args: object, **kwargs: object
) -> tuple[Finding, ...]:
    """Call a finding-producing analyzer helper defensively.

    Args:
        env: Hook environment.
        module: Dotted module name.
        name: Function name.
        *args: Positional arguments.
        **kwargs: Keyword arguments.

    Returns:
        The findings it produced (empty on any failure).
    """
    return as_findings(invoke(env, module, name, *args, **kwargs))


def allowlisted_path(rel: str) -> bool:
    """Tell whether secret-looking values are expected in a file.

    Args:
        rel: Repository-relative POSIX path.

    Returns:
        ``True`` for example/sample env files and fixture or testdata trees.
    """
    return match_any(rel, ALLOW_PATHS)


def placeholder_line(text: str, line: int | None) -> bool:
    """Tell whether a finding's line holds an obvious placeholder value.

    Args:
        text: Text the finding refers to.
        line: 1-based line, if known.

    Returns:
        ``True`` when the line contains ``changeme``, ``example``, ``${VAR}`` & co.
    """
    if line is None:
        return False
    return PLACEHOLDER.search(line_text(text, line)) is not None


def is_secret(env: HookEnv, finding: Finding) -> bool:
    """Tell whether a finding is secret material (the default deny scope).

    Args:
        env: Hook environment.
        finding: Finding.

    Returns:
        The security analyzer's verdict, or ``category == "exposed-secret"`` without it.
    """
    helper = env.helper(SECURITY, "is_secret_finding")
    if helper is None:
        return finding.category == "exposed-secret"
    return bool(helper(finding))


def exempt_secret(env: HookEnv, finding: Finding, rel: str, text: str) -> bool:
    """Tell whether a secret finding falls under the allowlist.

    Args:
        env: Hook environment.
        finding: Finding.
        rel: Path of the scanned file.
        text: Scanned text (line numbers refer to it).

    Returns:
        ``True`` for secrets in allowlisted files or on placeholder lines.
    """
    if not is_secret(env, finding):
        return False
    line = finding.location.line if finding.location else None
    return allowlisted_path(rel) or placeholder_line(text, line)


def unsuppressed(
    findings: Iterable[Finding], rel: str, text: str, cfg: Config
) -> tuple[Finding, ...]:
    """Drop findings suppressed by config or inline ``pa-ignore`` markers.

    Args:
        findings: Findings about ``text``.
        rel: Path the findings refer to.
        text: Text their line numbers refer to.
        cfg: Project configuration.

    Returns:
        The findings still to report, in input order.
    """
    items = tuple(findings)
    if not items:
        return ()
    snap = snapshot_from_texts({rel: text})
    return tuple(f for f in items if suppression_reason(f, snap, cfg, frozenset()) is None)


def ignored_path(rel: str, cfg: Config) -> bool:
    """Tell whether a path (or an ancestor directory) is in ``ignore_paths``.

    Args:
        rel: Repository-relative path.
        cfg: Project configuration.

    Returns:
        ``True`` when the hooks must stay silent about it.
    """
    return match_path_or_parent(rel, cfg.ignore_paths)


def relative_path(root: Path | None, file_path: str) -> str:
    """Express a tool's file path relative to the project, or as a normalised path.

    Args:
        root: Project or repository root (``None`` when unknown).
        file_path: ``tool_input.file_path``.

    Returns:
        ``src/a.py`` style path; files outside the root keep their own (normalised) path.
    """
    rel = rel_posix(root, file_path) if root is not None else None
    return rel if rel is not None else normalise(file_path)


def shown(finding: Finding) -> bool:
    """Tell whether an advisory hook may mention a finding (HIGH or MEDIUM).

    Args:
        finding: Finding.

    Returns:
        ``True`` for HIGH and MEDIUM severities.
    """
    return finding.severity in SHOWN


def quote_names(text: str, names: Sequence[str]) -> str:
    """Quote every whole-word occurrence of repository-controlled names in a text.

    Analyzer messages interpolate names from ``.pragmatic-arch.json`` (modules); a hostile
    configuration could name a module after an instruction, so each occurrence is
    rendered with :func:`~pragmatic_arch.core.textutil.quote_name` (stripped, capped,
    quoted).

    Args:
        text: Message text.
        names: Names to quote (longest first wins on overlaps).

    Returns:
        The text with every name quoted.
    """
    usable = sorted({n for n in names if n.strip()}, key=len, reverse=True)
    if not usable:
        return text
    alternatives = "|".join(re.escape(n) for n in usable)
    pattern = re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])")
    return pattern.sub(lambda m: quote_name(m.group(0)), text)


def describe(
    finding: Finding,
    *,
    max_len: int,
    label: str = "",
    names: Sequence[str] = (),
    with_message: bool = True,
) -> str:
    """Render a finding as one safe line: severity, rule, line, message and fix.

    Args:
        finding: Finding.
        max_len: Maximum length.
        label: Extra position text such as ``edit 2`` (MultiEdit).
        names: Repository-controlled names to quote as data (module names).
        with_message: ``False`` drops the message (it quotes free text from a file).

    Returns:
        A control-free, redacted single line.
    """
    line = finding.location.line if finding.location else None
    where = (f" {label}" if label else "") + (f" L{line}" if line is not None else "")
    head = f"{finding.severity.value.upper()} {finding.rule_id}{where}"
    raw = (
        f"{head}: {finding.message} Fix: {finding.remedy}"
        if with_message
        else (f"{head} (see the file). Fix: {finding.remedy}")
    )
    return sanitize_line(quote_names(raw, names), max_len=max_len)

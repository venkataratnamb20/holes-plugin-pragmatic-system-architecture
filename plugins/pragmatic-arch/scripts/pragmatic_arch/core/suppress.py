"""Suppressions: inline ``pa-ignore`` comments, disabled rules, ignore paths and baselines.

A Chain of Responsibility decides whether a finding is dropped and why
(:func:`suppression_reason`): disabled rule → ignored path → inline comment → baseline.
Rules locked by an organisation policy (``Config.locked_rules``) never enter the chain:
nothing in the repository can suppress them.
Inline comments work in any language because only the marker is parsed::

    cursor.execute(sql)  # pa-ignore[SEC-SQLI-001]: input comes from an allow-list
    // pa-ignore[*]: generated code      (on the line above the finding)

Several ids may be listed, separated by commas; ids are case-insensitive.

The baseline file ``.pragmatic-arch/baseline.json`` is a JSON list of entries
``{"fingerprint", "rule_id", "path", "message"}`` (reviewable in pull requests); a plain
list of fingerprints or ``{"fingerprints": [...]}`` is also accepted when loading.

Examples:
    >>> inline_suppressed("run()  # pa-ignore[SEC-X]: ok", 1, "SEC-X")
    True
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from pragmatic_arch.core.config import Config, ConfigError, decode_json
from pragmatic_arch.core.fs import RepoSnapshot, inside_root, path_matches_any, read_small_file
from pragmatic_arch.core.model import Finding
from pragmatic_arch.core.paths import SymlinkRefusedError, atomic_write_text

BASELINE_PATH = ".pragmatic-arch/baseline.json"
"""Baseline location relative to the repository root."""
MAX_BASELINE_BYTES = 16 << 20
"""Largest baseline read (tens of thousands of entries); bigger files are refused."""

_MARKER = re.compile(r"pa-ignore\[([^\]]*)\]")
_WILDCARD = "*"


def _ids_on(line: str) -> frozenset[str]:
    """Collect upper-cased rule ids named by ``pa-ignore[...]`` markers on one line.

    Args:
        line: Source line.

    Returns:
        The ids (``*`` for all rules).
    """
    return frozenset(
        part.strip().upper()
        for match in _MARKER.finditer(line)
        for part in match.group(1).split(",")
        if part.strip()
    )


def _suppressed_in(lines: list[str], line: int, rule_id: str) -> bool:
    """Check the finding's line and the line above for a matching marker.

    Args:
        lines: File lines.
        line: 1-based finding line.
        rule_id: Rule id to look for.

    Returns:
        ``True`` when suppressed.
    """
    wanted = {rule_id.upper(), _WILDCARD}
    candidates = (lines[i - 1] for i in (line, line - 1) if 1 <= i <= len(lines))
    return any(_ids_on(text) & wanted for text in candidates)


def inline_suppressed(text: str, line: int, rule_id: str) -> bool:
    """Tell whether a ``pa-ignore`` marker on ``line`` or the line above covers a rule.

    Args:
        text: Full file content.
        line: 1-based line of the finding.
        rule_id: Rule id of the finding.

    Returns:
        ``True`` for ``pa-ignore[RULE-ID]`` (or ``pa-ignore[*]``) on either line.
    """
    return _suppressed_in(text.splitlines(), line, rule_id)


def _baseline_error(path: Path, reason: str) -> ConfigError:
    """Build a uniform baseline error.

    Args:
        path: Baseline file.
        reason: What is wrong.

    Returns:
        The error to raise.
    """
    return ConfigError(f"invalid baseline: {reason}", str(path))


def _fingerprint_of(item: object) -> str | None:
    """Extract a fingerprint from one baseline entry.

    Args:
        item: A string or an object with a ``fingerprint`` string.

    Returns:
        The fingerprint, or ``None`` when the entry has none.
    """
    if isinstance(item, str):
        return item
    value = item.get("fingerprint") if isinstance(item, dict) else None
    return value if isinstance(value, str) else None


def load_baseline(root: Path) -> frozenset[str]:
    """Load accepted finding fingerprints; a missing file means an empty baseline.

    Args:
        root: Repository root.

    Returns:
        Fingerprints to suppress.

    Raises:
        ConfigError: When the file is unsafe (FIFO, device, oversized, symlink out of the
            repository), unreadable or malformed (``--baseline ignore`` lets users
            proceed anyway).
    """
    path = Path(root) / BASELINE_PATH
    try:
        raw = read_small_file(path, max_bytes=MAX_BASELINE_BYTES, root=root)
    except FileNotFoundError:
        return frozenset()
    except OSError as exc:
        raise _baseline_error(path, str(exc)) from exc
    try:
        data = decode_json(raw)
    except ConfigError as exc:
        raise _baseline_error(path, exc.reason) from exc
    if isinstance(data, dict):
        data = data.get("fingerprints")
    if not isinstance(data, list):
        raise _baseline_error(path, "expected a list of fingerprints")
    fingerprints = [_fingerprint_of(item) for item in data]
    if any(fp is None for fp in fingerprints):
        raise _baseline_error(path, "every entry needs a fingerprint string")
    return frozenset(fp for fp in fingerprints if fp is not None)


def write_baseline(root: Path, findings: Iterable[Finding]) -> Path:
    """Write the current findings as the accepted baseline (deterministic content).

    Args:
        root: Repository root.
        findings: Findings to accept.

    Returns:
        Path of the written file.

    Raises:
        ConfigError: When ``.pragmatic-arch`` resolves outside the repository or the
            baseline is a symlink (a cloned repository must not redirect the write).
    """
    entries = {
        f.fingerprint(): {
            "fingerprint": f.fingerprint(),
            "rule_id": f.rule_id,
            "path": f.location.path if f.location else "",
            "message": f.message,
        }
        for f in findings
    }
    path = Path(root) / BASELINE_PATH
    if not inside_root(root, path.parent):
        raise _baseline_error(path, f"{path.parent.name} resolves outside the repository")
    ordered = [entries[key] for key in sorted(entries)]
    content = json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"
    try:
        return atomic_write_text(path, content, refuse_symlink=True)
    except SymlinkRefusedError as exc:
        raise _baseline_error(path, str(exc)) from exc


def _disabled(rule_id: str, patterns: frozenset[str]) -> bool:
    """Tell whether a rule id is disabled (exact id or ``fnmatch`` pattern).

    Args:
        rule_id: Rule id.
        patterns: ``Config.disabled_rules``.

    Returns:
        ``True`` when disabled.
    """
    return rule_id in patterns or any(fnmatchcase(rule_id, p) for p in patterns)


@dataclass(frozen=True)
class _Subject:
    """Everything a suppression check may need about one finding."""

    finding: Finding
    snap: RepoSnapshot
    cfg: Config
    baseline: frozenset[str]


def _is_disabled(s: _Subject) -> bool:
    """Tell whether the finding's rule is disabled."""
    return _disabled(s.finding.rule_id, s.cfg.disabled_rules)


def _is_ignored_path(s: _Subject) -> bool:
    """Tell whether the finding's path (or an ancestor) is in ``ignore_paths``."""
    location = s.finding.location
    return location is not None and path_matches_any(location.path, s.cfg.ignore_paths)


def _is_inline(s: _Subject) -> bool:
    """Tell whether a ``pa-ignore`` marker covers the finding's line."""
    location = s.finding.location
    if location is None or location.line is None:
        return False
    return inline_suppressed(s.snap.read(location.path), location.line, s.finding.rule_id)


def _is_baselined(s: _Subject) -> bool:
    """Tell whether the finding's fingerprint is in the baseline."""
    return s.finding.fingerprint() in s.baseline


_CHAIN: tuple[tuple[str, Callable[[_Subject], bool]], ...] = (
    ("disabled", _is_disabled),
    ("ignored-path", _is_ignored_path),
    ("inline", _is_inline),
    ("baseline", _is_baselined),
)


def suppression_reason(
    finding: Finding, snap: RepoSnapshot, cfg: Config, baseline: frozenset[str]
) -> str | None:
    """Explain why a finding is suppressed (Chain of Responsibility).

    Args:
        finding: Finding to test.
        snap: Snapshot used to read files for inline markers.
        cfg: Configuration (disabled rules, ignore paths).
        baseline: Accepted fingerprints.

    Returns:
        ``"disabled"``, ``"ignored-path"``, ``"inline"``, ``"baseline"`` or ``None``
        (always ``None`` for a rule locked by the organisation policy).
    """
    if _disabled(finding.rule_id, cfg.locked_rules):
        return None
    subject = _Subject(finding, snap, cfg, baseline)
    return next((reason for reason, check in _CHAIN if check(subject)), None)


def partition(
    findings: Iterable[Finding], snap: RepoSnapshot, cfg: Config, baseline: frozenset[str]
) -> tuple[tuple[Finding, ...], dict[str, int]]:
    """Split findings into kept ones and a tally of suppression reasons.

    Args:
        findings: Findings to filter.
        snap: Snapshot used to read files for inline markers.
        cfg: Configuration.
        baseline: Accepted fingerprints.

    Returns:
        ``(kept findings in input order, {reason: count})``.
    """
    kept: list[Finding] = []
    dropped: Counter[str] = Counter()
    for finding in findings:
        reason = suppression_reason(finding, snap, cfg, baseline)
        if reason is None:
            kept.append(finding)
        else:
            dropped[reason] += 1
    return tuple(kept), dict(dropped)


def apply(
    findings: Iterable[Finding], snap: RepoSnapshot, cfg: Config, baseline: frozenset[str]
) -> tuple[Finding, ...]:
    """Drop disabled, path-ignored, inline-suppressed and baselined findings.

    Args:
        findings: Findings to filter.
        snap: Snapshot used to read files for inline markers.
        cfg: Configuration.
        baseline: Accepted fingerprints.

    Returns:
        The remaining findings in input order.
    """
    return partition(findings, snap, cfg, baseline)[0]

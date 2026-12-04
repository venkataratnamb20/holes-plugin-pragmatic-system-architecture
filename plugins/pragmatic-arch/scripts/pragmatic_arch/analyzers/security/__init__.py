r"""Security analyzer (Book Step 8: "Don't forget about security").

Public surface:

* :data:`ANALYZER` - ``security`` (step 8): scans every text file of the snapshot with
  all precision tiers, then runs the repository posture checks; metrics
  ``findings_by_category``, ``files_scanned`` and ``partial`` (deadline reached);
* :func:`scan_text` - hook helper: scan one text (default H rules only), honouring inline
  ``pa-ignore[RULE-ID]`` markers;
* :func:`is_secret_finding` - tells the pre-write hook which findings are secret
  material (the only ones denied by default);
* :mod:`.bash_guard` - ``check_command`` for the PreToolUse(Bash) hook.

Rules are data (:mod:`.rules`); the Facade below wires the engine (:mod:`.engine`), the
Python AST detectors (:mod:`.python_ast`), secret detection (:mod:`.secrets`) and the
posture checks (:mod:`.posture`). The analyzer never raises: a file that breaks a
detector is skipped with an ``errors`` entry.

Examples:
    >>> [f.rule_id for f in scan_text("app.py", "app.run(debug=True)\n")]
    ['SEC-INFRA-010']
"""

from __future__ import annotations

from collections import Counter

from pragmatic_arch.analyzers.security.engine import scan
from pragmatic_arch.analyzers.security.posture import posture_findings
from pragmatic_arch.analyzers.security.rules import RULES, SECRET_RULE_IDS
from pragmatic_arch.analyzers.security.source import file_kinds
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult, Finding, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.suppress import inline_suppressed

__all__ = ["ANALYZER", "is_secret_finding", "scan_text"]

NAME = "security"
"""Analyzer name (equals the module name)."""

_SUPPRESSION_MARKER = "pa-ignore"


def scan_text(path: str, text: str, *, min_precision: str = "H") -> tuple[Finding, ...]:
    """Scan one text for security problems (used by the hooks).

    Args:
        path: Repository-relative path of the file being written (decides the rules).
        text: The text to scan (for edits: only the new text).
        min_precision: Lowest precision tier to report: ``H`` (default, safe to block),
            ``M`` or ``L``.

    Returns:
        Findings sorted by path, line and rule id; evidence never contains a secret body.

    Raises:
        ValueError: When ``min_precision`` is not ``H``, ``M`` or ``L``.

    Examples:
        >>> scan_text("README.md", "nothing to see")
        ()
    """
    findings = scan(path, text, min_precision=min_precision)
    if _SUPPRESSION_MARKER not in text:
        return findings
    return tuple(
        f
        for f in findings
        if f.location is None
        or f.location.line is None
        or not inline_suppressed(text, f.location.line, f.rule_id)
    )


def is_secret_finding(f: Finding) -> bool:
    """Tell whether a finding reports secret material (denied by ``security_block=secrets``).

    Args:
        f: A finding.

    Returns:
        ``True`` for the exposed-secret content rules (keys, tokens, passwords).

    Examples:
        >>> any(is_secret_finding(f) for f in scan_text("app.py", "x = 1"))
        False
    """
    return f.rule_id in SECRET_RULE_IDS


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Scan a repository snapshot (content rules on every file, then posture).

    Args:
        snap: Snapshot.
        cfg: Configuration (suppressions are applied by the review pipeline).
        ctx: Context (deadline and git runner).

    Returns:
        The analyzer result.
    """
    del cfg
    findings: list[Finding] = []
    errors: list[str] = []
    scanned = 0
    partial = False
    for source_file in snap.files:
        if ctx.expired():
            partial = True
            errors.append(f"deadline reached after {scanned} of {len(snap.files)} files")
            break
        if not file_kinds(source_file.path):
            continue
        try:
            findings.extend(scan(source_file.path, snap.read(source_file.path)))
        except Exception as exc:  # fail-open: never raise
            errors.append(f"{source_file.path}: {type(exc).__name__}")
            continue
        scanned += 1
    try:
        findings.extend(posture_findings(snap, ctx.git))
    except Exception as exc:  # fail-open: never raise
        errors.append(f"posture: {type(exc).__name__}")
    ordered = sort_findings(findings)
    metrics: dict[str, object] = {
        "findings_by_category": dict(sorted(Counter(f.category for f in ordered).items())),
        "files_scanned": scanned,
    }
    if partial:
        metrics["partial"] = True
    return AnalyzerResult(NAME, ordered, metrics, tuple(errors))


ANALYZER = AnalyzerSpec(
    name=NAME,
    steps=(8,),
    rules=tuple(r.rule for r in RULES),
    run=run,
    budget_s=30.0,
)
"""The security analyzer specification."""

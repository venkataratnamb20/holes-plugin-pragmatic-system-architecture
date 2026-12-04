"""Match review findings to answer-key truths and score them (reviews/R4 §1).

Pure functions over plain data: the answer keys (``evals/ground_truth/*.yaml``), the
category vocabulary (``evals/category_map.yaml``) and the JSON document printed by
``pa review --format json``. Only the loaders touch the file system.

Matching rules (R4 §1, sample README "Scoring rules"):

* Paths are POSIX and relative to the scan root. A truth anchor matches a finding path
  that is equal to it or lies below it (directory truths). ``file: null`` truths are
  repository-level and match any finding of their category.
* Anchors are the primary location plus every ``related`` location (and ``alt_paths``).
  A finding matches when its category is one of the truth's categories and an anchor is
  within the per-file line tolerance. ``line: null`` anchors are path-only. A finding
  without a line (file-level) matches any anchor in its file; a finding without a
  location matches only path-only anchors (repository-wide claims).
* Fallback: the finding's (redacted) evidence overlaps an anchor's evidence in the same
  file. Git-history truths also match on a commit SHA or branch name in the finding text.
* Recall uses maximum bipartite matching (Kuhn's augmenting paths), so one finding never
  satisfies two truths. Scored findings (not ``info``, not ``confidence: low``) are
  matched first; unscored ones may only fill truths left over.
* Precision: scored findings only. Extra hits on an already matched truth are duplicates
  (neither TP nor FP). In a closed world every other finding is a false positive; in an
  open world it is looked up in ``evals/adjudicated.yaml`` by fingerprint and counts as
  a false positive until adjudicated.
* A true-negative violation is a non-``info`` finding of a true negative's category whose
  location hits one of its anchors. The gate is zero.

Examples:
    >>> anchor_hits(Anchor("app.py", 10), "app.py", 12, 3)
    True
    >>> anchor_hits(Anchor("services/payments", None), "services/payments/src/a.ts", 4, 3)
    True
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

import yaml  # type: ignore[import-untyped, unused-ignore]

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
CATEGORY_MAP_PATH = EVALS_DIR / "category_map.yaml"
GROUND_TRUTH_DIR = EVALS_DIR / "ground_truth"
ADJUDICATED_PATH = EVALS_DIR / "adjudicated.yaml"
PLUGIN_SCRIPTS = REPO_ROOT / "plugins" / "pragmatic-arch" / "scripts"

NON_STATIC_DETECTORS = frozenset({"agent", "none"})
UNSCORED_KINDS = frozenset({"context", "positive", "signal", "posture"})
OTHER_FAMILY = "other"
_MASK = "****"
_MIN_EVIDENCE = 10
_SHA_PREFIX = 7


class HarnessError(ValueError):
    """An answer key, category map or report that the harness cannot interpret."""


class UnknownCategoryError(HarnessError):
    """A category term that resolves through neither CATEGORIES nor the category map."""


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class Family:
    """A gate family: categories scored together with R4 §1 thresholds.

    Attributes:
        name: Family name.
        categories: Real categories in the family.
        recall_high: Minimum recall over high-severity static truths.
        recall_all: Minimum recall over all static truths.
        precision: Minimum precision over scored findings of the family.
        source: Where the thresholds come from.
    """

    name: str
    categories: frozenset[str]
    recall_high: float
    recall_all: float
    precision: float
    source: str = ""


@dataclass(frozen=True)
class CategoryMap:
    """The eval category vocabulary (Registry of aliases and families).

    Attributes:
        real: Real finding categories (``pragmatic_arch.core.model.CATEGORIES``).
        design: Eval-only design categories.
        aliases: Source term to canonical category.
        oss_families: OSS coarse family to real categories.
        families: Gate families by name.
        min_items: Minimum static truths for a family to be gated.
    """

    real: frozenset[str]
    design: frozenset[str] = frozenset()
    aliases: Mapping[str, str] = field(default_factory=dict)
    oss_families: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    families: Mapping[str, Family] = field(default_factory=dict)
    min_items: int = 5

    def resolve(self, term: str) -> tuple[str, ...]:
        """Resolve a category term to canonical categories.

        Args:
            term: Category, design category, alias or OSS coarse family.

        Returns:
            One or more canonical categories.

        Raises:
            UnknownCategoryError: When the term is unknown.
        """
        if term in self.real or term in self.design:
            return (term,)
        if term in self.aliases:
            return self.resolve(self.aliases[term])
        if term in self.oss_families:
            return self.oss_families[term]
        raise UnknownCategoryError(f"unknown category term {term!r} (see category_map.yaml)")

    def family_of(self, category: str) -> str:
        """Return the gate family of a category (``other`` when none).

        Args:
            category: Canonical category.

        Returns:
            The family name.
        """
        return next(
            (name for name, fam in self.families.items() if category in fam.categories),
            OTHER_FAMILY,
        )


@dataclass(frozen=True)
class Anchor:
    """A location a finding may point to.

    Attributes:
        path: POSIX path relative to the scan root, or ``None`` (repository level).
        line: 1-based line, or ``None`` (path only).
        evidence: Text on that line, when known (evidence fallback).
    """

    path: str | None
    line: int | None = None
    evidence: str = ""


@dataclass(frozen=True)
class Truth:
    """One seeded finding of an answer key.

    Attributes:
        id: Stable id (``LB-01``).
        categories: Canonical categories any of which may match.
        anchors: Primary, related and alternative locations.
        severity: ``high``, ``medium`` or ``low``.
        expected_detector: Rule id, ``PREFIX-*`` wildcard, ``agent`` or ``none``.
        kind: ``defect`` (scored), or unscored ``signal``, ``posture``, ``context``,
            ``positive``; unscored truths still absorb matching findings as TPs.
        family: Gate family of the first category.
        commits: Commit SHAs (git-history truths).
        branch: Branch name (git-history truths).
    """

    id: str
    categories: frozenset[str]
    anchors: tuple[Anchor, ...]
    severity: str = "medium"
    expected_detector: str = "none"
    kind: str = "defect"
    family: str = OTHER_FAMILY
    commits: tuple[str, ...] = ()
    branch: str | None = None

    @property
    def scored(self) -> bool:
        """Tell whether the truth counts for recall (defects only).

        Returns:
            ``True`` for defects.
        """
        return self.kind not in UNSCORED_KINDS

    @property
    def static(self) -> bool:
        """Tell whether an analyzer is expected to find it (counts for static gates).

        Returns:
            ``True`` when ``expected_detector`` names a rule or a rule prefix.
        """
        return self.scored and self.expected_detector not in NON_STATIC_DETECTORS


@dataclass(frozen=True)
class TrueNegative:
    """Tempting code that must not be flagged.

    Attributes:
        id: Stable id.
        categories: Categories that must not be reported there.
        anchors: Locations (usually one).
    """

    id: str
    categories: frozenset[str]
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True)
class Key:
    """A parsed answer key.

    Attributes:
        project: Project name.
        world: ``closed`` (every unmatched finding is a FP) or ``open``.
        line_tolerance: Default line tolerance.
        line_tolerances: Per-file overrides.
        truths: Seeded findings, signals and context items.
        true_negatives: Things that must not be flagged.
        raw: The decoded YAML (expected stage, values, decisions ...).
    """

    project: str
    world: str
    line_tolerance: int
    line_tolerances: Mapping[str, int]
    truths: tuple[Truth, ...]
    true_negatives: tuple[TrueNegative, ...]
    raw: Mapping[str, object] = field(default_factory=dict)

    def tolerance(self, path: str | None) -> int:
        """Return the line tolerance for a file.

        Args:
            path: File path (``None`` uses the default).

        Returns:
            Allowed line distance.
        """
        return self.line_tolerances.get(path or "", self.line_tolerance)


@dataclass(frozen=True)
class ReportedFinding:
    """A finding as printed by ``pa review --format json``.

    Attributes:
        index: Position in the report (stable id within one run).
        rule_id: Rule id.
        category: Category.
        severity: Severity value.
        confidence: Confidence value.
        path: Location path or ``None``.
        line: Location line or ``None``.
        evidence: Redacted evidence.
        message: Message.
        key: Disambiguation key.
        fingerprint: Baseline fingerprint.
    """

    index: int
    rule_id: str
    category: str
    severity: str
    confidence: str = "high"
    path: str | None = None
    line: int | None = None
    evidence: str = ""
    message: str = ""
    key: str = ""
    fingerprint: str = ""

    @property
    def scored(self) -> bool:
        """Tell whether the finding counts for precision.

        Returns:
            ``False`` for ``info`` severity or ``low`` confidence.
        """
        return self.severity != "info" and self.confidence != "low"

    @property
    def text(self) -> str:
        """Return the searchable text (evidence, message and key).

        Returns:
            Joined text.
        """
        return f"{self.evidence}\n{self.message}\n{self.key}"


# --------------------------------------------------------------------------- loaders


def _real_categories() -> frozenset[str]:
    """Import ``CATEGORIES`` from the plugin package (adds its scripts dir to sys.path).

    Returns:
        The real category vocabulary.
    """
    if str(PLUGIN_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(PLUGIN_SCRIPTS))
    from pragmatic_arch.core.model import CATEGORIES  # noqa: PLC0415 - optional edge import

    return frozenset(CATEGORIES)


def _str_tuple(value: object) -> tuple[str, ...]:
    """Coerce a YAML scalar or list into a tuple of strings.

    Args:
        value: ``None``, a scalar or a list.

    Returns:
        Strings (empty for ``None``).
    """
    if value is None:
        return ()
    if isinstance(value, list | tuple):
        return tuple(str(v) for v in value)
    return (str(value),)


def parse_category_map(data: Mapping[str, object], real: Iterable[str]) -> CategoryMap:
    """Build a :class:`CategoryMap` from decoded YAML.

    Args:
        data: Decoded ``category_map.yaml``.
        real: Real finding categories.

    Returns:
        The map.

    Raises:
        HarnessError: When an alias, OSS family or gate family names an unknown category.
    """
    real_set = frozenset(real)
    design = frozenset(_str_tuple(data.get("design_categories")))
    known = real_set | design
    aliases = {str(k): str(v) for k, v in _mapping(data.get("aliases")).items()}
    oss = {str(k): _str_tuple(v) for k, v in _mapping(data.get("oss_families")).items()}
    families: dict[str, Family] = {}
    for name, spec in _mapping(data.get("families")).items():
        fam = _mapping(spec)
        families[str(name)] = Family(
            name=str(name),
            categories=frozenset(_str_tuple(fam.get("categories"))),
            recall_high=float(str(fam["recall_high"])),
            recall_all=float(str(fam["recall_all"])),
            precision=float(str(fam["precision"])),
            source=str(fam.get("source", "")),
        )
    unknown = sorted(
        {v for v in aliases.values() if v not in known}
        | {c for cats in oss.values() for c in cats if c not in known}
        | {c for f in families.values() for c in f.categories if c not in known}
    )
    if unknown:
        raise HarnessError(f"category_map.yaml names unknown categories: {', '.join(unknown)}")
    return CategoryMap(
        real=real_set,
        design=design,
        aliases=MappingProxyType(aliases),
        oss_families=MappingProxyType(oss),
        families=MappingProxyType(families),
        min_items=int(str(data.get("min_items", 5))),
    )


def load_category_map(
    path: Path = CATEGORY_MAP_PATH, real: Iterable[str] | None = None
) -> CategoryMap:
    """Load ``category_map.yaml``.

    Args:
        path: File to read.
        real: Real categories (imported from the plugin when ``None``).

    Returns:
        The map.
    """
    data = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")))
    return parse_category_map(data, _real_categories() if real is None else real)


def _mapping(value: object) -> Mapping[str, object]:
    """Return a decoded YAML mapping (empty for ``None``).

    Args:
        value: Decoded YAML.

    Returns:
        The mapping.

    Raises:
        HarnessError: When the value is neither a mapping nor ``None``.
    """
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise HarnessError(f"expected a mapping, got {type(value).__name__}")
    return value


def _norm_path(path: object) -> str | None:
    """Normalise an answer-key or report path to POSIX without ``./``.

    Args:
        path: Path value or ``None``.

    Returns:
        Normalised path, or ``None``.
    """
    if path is None or path == "":
        return None
    text = str(path).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/") or None


def _line(value: object) -> int | None:
    """Parse an optional line number.

    Args:
        value: YAML value.

    Returns:
        The line, or ``None``.
    """
    return None if value is None else int(str(value))


def _anchors(item: Mapping[str, object]) -> tuple[Anchor, ...]:
    """Collect the primary, related and alternative anchors of an item.

    Args:
        item: Decoded truth or true negative.

    Returns:
        Anchors (primary first).
    """
    anchors = [
        Anchor(_norm_path(item.get("file")), _line(item.get("line")), str(item.get("evidence", "")))
    ]
    for rel in item.get("related") or ():  # type: ignore[attr-defined]
        rel_map = _mapping(rel)
        anchors.append(
            Anchor(
                _norm_path(rel_map.get("file")),
                _line(rel_map.get("line")),
                str(rel_map.get("evidence", "")),
            )
        )
    anchors.extend(Anchor(_norm_path(p)) for p in _str_tuple(item.get("alt_paths")))
    return tuple(anchors)


def _categories(item: Mapping[str, object], cmap: CategoryMap, where: str) -> frozenset[str]:
    """Resolve the ``category`` field (string or list) of an item.

    Args:
        item: Decoded item.
        cmap: Category map.
        where: Item description for errors.

    Returns:
        Canonical categories (may be empty for context items).

    Raises:
        UnknownCategoryError: When a term is unknown.
    """
    out: list[str] = []
    for term in _str_tuple(item.get("category")):
        try:
            out.extend(cmap.resolve(term))
        except UnknownCategoryError as exc:
            raise UnknownCategoryError(f"{where}: {exc}") from exc
    return frozenset(out)


def _first_category(item: Mapping[str, object], cmap: CategoryMap) -> str | None:
    """Return the first canonical category of an item (drives its family).

    Args:
        item: Decoded item.
        cmap: Category map.

    Returns:
        The category or ``None``.
    """
    terms = _str_tuple(item.get("category"))
    return cmap.resolve(terms[0])[0] if terms else None


def _truth(item: Mapping[str, object], cmap: CategoryMap, project: str, kind: str) -> Truth:
    """Parse one truth.

    Args:
        item: Decoded finding, signal or OSS item.
        cmap: Category map.
        project: Project name (errors).
        kind: Default kind (``defect`` or ``signal``).

    Returns:
        The truth.

    Raises:
        HarnessError: When the id is missing.
    """
    if "id" not in item:
        raise HarnessError(f"{project}: truth without id: {dict(item)!r}")
    ident = str(item["id"])
    cats = _categories(item, cmap, f"{project}/{ident}")
    first = _first_category(item, cmap)
    branch = item.get("branch")
    real_kind = str(item.get("kind", kind))
    if item.get("scored") is False and real_kind not in UNSCORED_KINDS:
        real_kind = "signal"
    return Truth(
        id=ident,
        categories=cats,
        anchors=_anchors(item),
        severity=str(item.get("severity", "medium")),
        expected_detector=str(item.get("expected_detector", "none")),
        kind=real_kind,
        family=cmap.family_of(first) if first else OTHER_FAMILY,
        commits=_str_tuple(item.get("commits")),
        branch=None if branch is None else str(branch),
    )


def parse_key(data: Mapping[str, object], cmap: CategoryMap) -> Key:
    """Build a :class:`Key` from a decoded answer key.

    Args:
        data: Decoded ``evals/ground_truth/<project>.yaml``.
        cmap: Category map.

    Returns:
        The key.

    Raises:
        HarnessError: On an invalid world, duplicate ids or unknown categories.
    """
    project = str(data.get("project", "?"))
    world = str(data.get("world", "closed"))
    if world not in {"closed", "open"}:
        raise HarnessError(f"{project}: world must be closed or open, got {world!r}")
    truths = tuple(
        [_truth(_mapping(i), cmap, project, "defect") for i in _list(data.get("findings"))]
        + [_truth(_mapping(i), cmap, project, "signal") for i in _list(data.get("signals"))]
    )
    tns = tuple(
        TrueNegative(
            id=str(_mapping(i)["id"]),
            categories=_categories(_mapping(i), cmap, f"{project}/{_mapping(i)['id']}"),
            anchors=_anchors(_mapping(i)),
        )
        for i in _list(data.get("true_negatives"))
    )
    ids = [t.id for t in truths] + [t.id for t in tns]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise HarnessError(f"{project}: duplicate ids {', '.join(dupes)}")
    tolerances = {
        str(_norm_path(k)): int(str(v)) for k, v in _mapping(data.get("line_tolerances")).items()
    }
    return Key(
        project=project,
        world=world,
        line_tolerance=int(str(data.get("line_tolerance", 3))),
        line_tolerances=MappingProxyType(tolerances),
        truths=truths,
        true_negatives=tns,
        raw=MappingProxyType(dict(data)),
    )


def _list(value: object) -> list[object]:
    """Return a decoded YAML list (empty for ``None``).

    Args:
        value: Decoded YAML.

    Returns:
        The list.

    Raises:
        HarnessError: When the value is not a list.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise HarnessError(f"expected a list, got {type(value).__name__}")
    return value


def load_key(path: Path, cmap: CategoryMap) -> Key:
    """Load an answer key file.

    Args:
        path: ``evals/ground_truth/<project>.yaml``.
        cmap: Category map.

    Returns:
        The key.
    """
    return parse_key(_mapping(yaml.safe_load(path.read_text(encoding="utf-8"))), cmap)


def load_adjudicated(path: Path = ADJUDICATED_PATH) -> Mapping[str, str]:
    """Load reviewer verdicts for open-world findings.

    The file holds ``entries: [{project, fingerprint, verdict: tp|fp, reviewer, note}]``.

    Args:
        path: ``evals/adjudicated.yaml`` (missing file → no verdicts).

    Returns:
        ``{"<project>:<fingerprint>": verdict}``.

    Raises:
        HarnessError: On an invalid verdict.
    """
    if not path.exists():
        return {}
    data = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")))
    out: dict[str, str] = {}
    for raw in _list(data.get("entries")):
        entry = _mapping(raw)
        verdict = str(entry.get("verdict", ""))
        if verdict not in {"tp", "fp"}:
            raise HarnessError(f"adjudicated.yaml: verdict must be tp or fp, got {verdict!r}")
        out[f"{entry['project']}:{entry['fingerprint']}"] = verdict
    return MappingProxyType(out)


def findings_from_report(document: Mapping[str, object]) -> tuple[ReportedFinding, ...]:
    """Extract findings from ``pa review --format json`` output.

    Accepts the CLI envelope (``{"result": {...}}``) or the bare report.

    Args:
        document: Decoded JSON.

    Returns:
        Findings in report order.

    Raises:
        HarnessError: When the document has no ``results`` list.
    """
    report = _mapping(document.get("result", document))
    results = report.get("results")
    if not isinstance(results, list):
        raise HarnessError("report has no results list")
    out: list[ReportedFinding] = []
    for result in results:
        for raw in _list(_mapping(result).get("findings")):
            f = _mapping(raw)
            loc = f.get("location")
            loc_map = _mapping(loc) if loc else {}
            out.append(
                ReportedFinding(
                    index=len(out),
                    rule_id=str(f.get("rule_id", "")),
                    category=str(f.get("category", "")),
                    severity=str(f.get("severity", "")),
                    confidence=str(f.get("confidence", "high")),
                    path=_norm_path(loc_map.get("path")),
                    line=_line(loc_map.get("line")),
                    evidence=str(f.get("evidence", "")),
                    message=str(f.get("message", "")),
                    key=str(f.get("key", "")),
                    fingerprint=str(f.get("fingerprint", "")),
                )
            )
    return tuple(out)


# --------------------------------------------------------------------------- matching


def path_hits(anchor_path: str | None, path: str | None) -> bool:
    """Tell whether a finding path lies at or below an anchor path.

    Args:
        anchor_path: Anchor path (``None`` = repository level).
        path: Finding path.

    Returns:
        ``True`` on a hit.
    """
    if anchor_path is None:
        return True
    if path is None:
        return False
    return path == anchor_path or path.startswith(anchor_path + "/")


def anchor_hits(anchor: Anchor, path: str | None, line: int | None, tolerance: int) -> bool:
    """Tell whether a finding location hits an anchor.

    Args:
        anchor: Truth or true-negative anchor.
        path: Finding path (``None`` = no location).
        line: Finding line (``None`` = file level).
        tolerance: Allowed line distance.

    Returns:
        ``True`` on a hit.
    """
    if path is None:
        return anchor.line is None
    if not path_hits(anchor.path, path):
        return False
    if anchor.line is None or line is None:
        return True
    return abs(line - anchor.line) <= tolerance


def _squash(text: str) -> str:
    """Collapse whitespace.

    Args:
        text: Any text.

    Returns:
        Single-spaced, stripped text.
    """
    return " ".join(text.split())


def evidence_overlaps(anchor_evidence: str, finding_evidence: str) -> bool:
    """Compare evidence ignoring redaction masks (R4 §1 fallback).

    The longest unmasked piece of the finding evidence must occur in the anchor evidence,
    or the anchor evidence must occur in the finding evidence; pieces shorter than ten
    characters never match.

    Args:
        anchor_evidence: Text on the anchor's line.
        finding_evidence: Redacted evidence from the report.

    Returns:
        ``True`` when they overlap.
    """
    anchor_text = _squash(anchor_evidence)
    finding_text = _squash(finding_evidence)
    if len(anchor_text) < _MIN_EVIDENCE or len(finding_text) < _MIN_EVIDENCE:
        return False
    if anchor_text in finding_text:
        return True
    piece = max((_squash(p) for p in finding_text.split(_MASK)), key=len)
    return len(piece) >= _MIN_EVIDENCE and piece in anchor_text


def git_hits(truth: Truth, finding: ReportedFinding) -> bool:
    """Tell whether a finding cites a truth's commit or branch.

    Args:
        truth: Git-history truth.
        finding: Finding.

    Returns:
        ``True`` when a commit prefix or the branch name appears in the finding text.
    """
    text = finding.text
    if truth.branch and truth.branch in text:
        return True
    return any(len(c) >= _SHA_PREFIX and c[:_SHA_PREFIX] in text for c in truth.commits)


def compatible(truth: Truth, finding: ReportedFinding, key: Key) -> bool:
    """Tell whether a finding may satisfy a truth.

    Args:
        truth: Truth.
        finding: Finding.
        key: Answer key (line tolerances).

    Returns:
        ``True`` when category and location (or evidence/git fallback) agree.
    """
    if finding.category not in truth.categories:
        return False
    tol = key.tolerance(finding.path)
    if any(anchor_hits(a, finding.path, finding.line, tol) for a in truth.anchors):
        return True
    if any(
        a.evidence and a.path == finding.path and evidence_overlaps(a.evidence, finding.evidence)
        for a in truth.anchors
    ):
        return True
    return bool(truth.commits or truth.branch) and git_hits(truth, finding)


def max_bipartite(
    edges: Mapping[int, Sequence[int]], taken: Mapping[int, int] | None = None
) -> dict[int, int]:
    """Maximum bipartite matching by augmenting paths (Kuhn), deterministic.

    Args:
        edges: Left node → candidate right nodes (in preference order).
        taken: Existing ``right → left`` pairs that may be re-routed.

    Returns:
        ``{left: right}`` pairs of a maximum matching.

    Examples:
        >>> max_bipartite({0: [0, 1], 1: [0]})
        {0: 1, 1: 0}
    """
    owner: dict[int, int] = dict(taken or {})

    def augment(left: int, seen: set[int]) -> bool:
        for right in edges.get(left, ()):
            if right in seen:
                continue
            seen.add(right)
            if right not in owner or augment(owner[right], seen):
                owner[right] = left
                return True
        return False

    for left in sorted(edges):
        if left not in owner.values():
            augment(left, set())
    return {left: right for right, left in sorted(owner.items())}


def match(key: Key, findings: Sequence[ReportedFinding]) -> dict[str, ReportedFinding]:
    """Match truths to findings: scored findings first, unscored ones fill the rest.

    Args:
        key: Answer key.
        findings: Reported findings.

    Returns:
        ``{truth id: matched finding}``.
    """
    by_index = {f.index: f for f in findings}
    truths = key.truths

    def edges(pool: Iterable[ReportedFinding], open_truths: Iterable[int]) -> dict[int, list[int]]:
        pool = tuple(pool)
        return {t: [f.index for f in pool if compatible(truths[t], f, key)] for t in open_truths}

    scored = [f for f in findings if f.scored]
    first = max_bipartite(edges(scored, range(len(truths))))
    rest = [t for t in range(len(truths)) if t not in first]
    second = max_bipartite(edges((f for f in findings if not f.scored), rest))
    pairs = {**first, **second}
    return {truths[t].id: by_index[i] for t, i in sorted(pairs.items())}


def tn_violations(
    key: Key, findings: Sequence[ReportedFinding]
) -> tuple[tuple[str, ReportedFinding], ...]:
    """Find non-info findings that hit a true negative.

    Args:
        key: Answer key.
        findings: Reported findings.

    Returns:
        ``(true-negative id, finding)`` pairs.
    """
    out = []
    for tn in key.true_negatives:
        for f in findings:
            if f.severity == "info" or f.category not in tn.categories:
                continue
            tol = key.tolerance(f.path)
            if any(anchor_hits(a, f.path, f.line, tol) for a in tn.anchors):
                out.append((tn.id, f))
    return tuple(out)


# --------------------------------------------------------------------------- scoring


@dataclass(frozen=True)
class Verdict:
    """How one reported finding was classified.

    Attributes:
        finding: The finding.
        status: ``tp``, ``duplicate``, ``fp``, ``adjudicated-tp``, ``adjudicated-fp``,
            ``unadjudicated`` or ``excluded`` (info / low confidence, not matched).
        truth: Matched truth id (``tp``/``duplicate``), else ``""``.
    """

    finding: ReportedFinding
    status: str
    truth: str = ""

    @property
    def counts_tp(self) -> bool:
        """Tell whether the verdict adds a true positive to precision.

        Returns:
            ``True`` for ``tp`` and ``adjudicated-tp`` on scored findings.
        """
        return self.finding.scored and self.status in {"tp", "adjudicated-tp"}

    @property
    def counts_fp(self) -> bool:
        """Tell whether the verdict adds a false positive to precision.

        Returns:
            ``True`` for ``fp``, ``adjudicated-fp`` and ``unadjudicated``.
        """
        return self.status in {"fp", "adjudicated-fp", "unadjudicated"}


@dataclass(frozen=True)
class ProjectScore:
    """Scores of one review against one answer key.

    Attributes:
        key: The answer key.
        matched: Truth id → matched finding.
        verdicts: One verdict per reported finding.
        violations: True-negative violations.
    """

    key: Key
    matched: Mapping[str, ReportedFinding]
    verdicts: tuple[Verdict, ...]
    violations: tuple[tuple[str, ReportedFinding], ...]

    @property
    def missed(self) -> tuple[Truth, ...]:
        """Return scored truths without a match.

        Returns:
            Missed truths in key order.
        """
        return tuple(t for t in self.key.truths if t.scored and t.id not in self.matched)


def classify(
    key: Key,
    findings: Sequence[ReportedFinding],
    matched: Mapping[str, ReportedFinding],
    adjudicated: Mapping[str, str],
) -> tuple[Verdict, ...]:
    """Classify every finding for precision.

    Args:
        key: Answer key.
        findings: Reported findings.
        matched: Result of :func:`match`.
        adjudicated: Verdicts from :func:`load_adjudicated`.

    Returns:
        One verdict per finding, in report order.
    """
    owner = {f.index: tid for tid, f in matched.items()}
    out = []
    for f in findings:
        if f.index in owner:
            out.append(Verdict(f, "tp", owner[f.index]))
            continue
        dup = next((t.id for t in key.truths if compatible(t, f, key)), "")
        if dup:
            out.append(Verdict(f, "duplicate", dup))
        elif not f.scored:
            out.append(Verdict(f, "excluded"))
        elif key.world == "closed":
            out.append(Verdict(f, "fp"))
        else:
            verdict = adjudicated.get(f"{key.project}:{f.fingerprint}")
            status = {"tp": "adjudicated-tp", "fp": "adjudicated-fp"}.get(
                verdict or "", "unadjudicated"
            )
            out.append(Verdict(f, status))
    return tuple(out)


def score_project(
    key: Key, findings: Sequence[ReportedFinding], adjudicated: Mapping[str, str] | None = None
) -> ProjectScore:
    """Score one review against its answer key.

    Args:
        key: Answer key.
        findings: Reported findings.
        adjudicated: Open-world verdicts.

    Returns:
        The project score.
    """
    matched = match(key, findings)
    verdicts = classify(key, findings, matched, adjudicated or {})
    return ProjectScore(key, MappingProxyType(matched), verdicts, tn_violations(key, findings))


@dataclass(frozen=True)
class FamilyScore:
    """Aggregated counts for one gate family across projects.

    Attributes:
        name: Family name.
        static_total: Static (analyzer-expected) truths.
        static_matched: Of those, matched.
        static_high_total: High-severity static truths.
        static_high_matched: Of those, matched.
        all_total: All scored truths (static, agent and none).
        all_matched: Of those, matched.
        tp: True positives among scored findings.
        fp: False positives among scored findings.
        duplicates: Duplicate hits.
    """

    name: str
    static_total: int = 0
    static_matched: int = 0
    static_high_total: int = 0
    static_high_matched: int = 0
    all_total: int = 0
    all_matched: int = 0
    tp: int = 0
    fp: int = 0
    duplicates: int = 0

    @property
    def recall_all(self) -> float | None:
        """Static recall over all severities (``None`` without truths).

        Returns:
            Recall or ``None``.
        """
        return _ratio(self.static_matched, self.static_total)

    @property
    def recall_high(self) -> float | None:
        """Static recall over high-severity truths (``None`` without truths).

        Returns:
            Recall or ``None``.
        """
        return _ratio(self.static_high_matched, self.static_high_total)

    @property
    def coverage(self) -> float | None:
        """Recall over every scored truth, agent-only ones included.

        Returns:
            Recall or ``None``.
        """
        return _ratio(self.all_matched, self.all_total)

    @property
    def precision(self) -> float | None:
        """Precision over scored findings (``None`` without any).

        Returns:
            Precision or ``None``.
        """
        return _ratio(self.tp, self.tp + self.fp)


def _ratio(num: int, den: int) -> float | None:
    """Return ``num / den`` or ``None`` when ``den`` is zero.

    Args:
        num: Numerator.
        den: Denominator.

    Returns:
        The ratio or ``None``.
    """
    return None if den == 0 else num / den


def family_scores(scores: Iterable[ProjectScore], cmap: CategoryMap) -> dict[str, FamilyScore]:
    """Aggregate recall and precision per family across projects.

    Args:
        scores: Project scores.
        cmap: Category map.

    Returns:
        ``{family: FamilyScore}`` including ``other`` when used.
    """
    acc: dict[str, dict[str, int]] = {}

    def bump(family: str, **counts: int) -> None:
        row = acc.setdefault(family, {})
        for name, value in counts.items():
            row[name] = row.get(name, 0) + value

    for score in scores:
        for t in score.key.truths:
            if not t.scored:
                continue
            hit = int(t.id in score.matched)
            bump(t.family, all_total=1, all_matched=hit)
            if t.static:
                bump(t.family, static_total=1, static_matched=hit)
                if t.severity == "high":
                    bump(t.family, static_high_total=1, static_high_matched=hit)
        for v in score.verdicts:
            family = cmap.family_of(v.finding.category)
            bump(
                family,
                tp=int(v.counts_tp),
                fp=int(v.counts_fp),
                duplicates=int(v.status == "duplicate" and v.finding.scored),
            )
    return {name: FamilyScore(name, **acc[name]) for name in sorted(acc)}


_PREFIX = re.compile(r"^([A-Z]+)-")
ANALYZER_PREFIXES: Mapping[str, str] = MappingProxyType(
    {
        "MOD": "modules",
        "DB": "database",
        "MSG": "messaging",
        "DEP": "deployment",
        "REL": "release",
        "TST": "tests_shape",
        "HIS": "history",
        "SEC": "security",
        "DOM": "domain_model",
        "HOL": "holism",
    }
)
"""Rule-id prefix → analyzer module (SPEC §4.1 naming)."""


def detector_analyzer(expected_detector: str) -> str | None:
    """Return the analyzer expected to emit a rule (``None`` for agent/none/unknown).

    Args:
        expected_detector: ``RULE-ID``, ``PREFIX-*``, ``agent`` or ``none``.

    Returns:
        Analyzer module name, or ``None``.

    Examples:
        >>> detector_analyzer("SEC-*")
        'security'
    """
    found = _PREFIX.match(expected_detector)
    return ANALYZER_PREFIXES.get(found.group(1)) if found else None


def detector_matches(expected_detector: str, rule_id: str) -> bool:
    """Tell whether a rule id satisfies an expected detector (exact or wildcard).

    Args:
        expected_detector: ``RULE-ID`` or ``PREFIX-*``.
        rule_id: Reported rule id.

    Returns:
        ``True`` when it matches.
    """
    if expected_detector.endswith("*"):
        return rule_id.startswith(expected_detector[:-1])
    return rule_id == expected_detector

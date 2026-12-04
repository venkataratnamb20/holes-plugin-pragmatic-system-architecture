"""The ``tests_shape`` analyzer: test counts, shape, recommended shape and test pitfalls.

Book Step 6 (Focus on testing), as a Pipeline over one snapshot:

1. gather repository inputs (module map or deployable units, the testing and domain
   blocks, runner/test-project hints, production database technologies);
2. scan: classify every candidate test file, count its cases, attribute it to a module,
   collect retry/skip/order markers and fake infrastructure; count source files per
   module and look for HTTP API routes;
3. judge: the app-level shape against the recommended one (API-centric → diamond;
   legacy → inverted acceptable; module complexity → per module), E2E scope against
   the business-critical processes, untested modules. Below ``test_min_cases`` the shape
   is ``insufficient-data`` and never judged (no ``TST-INVERTED``); a suite that small
   with no unit or integration tests gets an INFO ``TST-NONE`` "too few tests" note.

Thresholds are plugin defaults (``added``): the book gives orderings, not percentages.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.globs import literal_prefix
from pragmatic_arch.core.metrics import ShapeMetrics, TierCounts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context

from .classify import NOT_TEST, Hints, Verdict, classify, family_of, is_candidate, words
from .inputs import (
    DocInputs,
    RepoHints,
    bulk_import_subject,
    collect_hints,
    deployable_units,
    doc_inputs,
    is_testish,
    production_databases,
    repo_age_years,
)
from .pitfalls import pitfalls
from .rules import RULES, TST_INVERTED, TST_NONE, TST_SHAPE_MISMATCH
from .shape import (
    COMPLEX,
    CRUD,
    Mix,
    Recommendation,
    case_titles,
    composition,
    judge_module,
    process_coverage,
    recommended_shape,
    shape_of,
)
from .signals import BUCKETS, E2E, INTEGRATION, NOT_A_TEST, RUNNER_CONFIG, UNIT

NAME = "tests_shape"
APP_LEVEL = "app-level"
"""Per-module key for tests that belong to no module."""

THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {
        "test_min_cases": 10,
        "test_hourglass_factor": 1.5,
        "test_module_min_cases": 5,
        "test_unit_share_floor": 0.25,
        "test_module_min_files": 3,
        "test_e2e_per_process": 3,
        "test_legacy_age_years": 5,
        "test_legacy_unit_share": 0.2,
        "test_greenfield_age_years": 1,
        "test_distributed_units": 3,
    }
)
"""Plugin-default thresholds (overridable under ``thresholds`` in the project config)."""

CODE_LANGUAGES = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "ruby", "php"}
)
"""Languages whose files count as source code for the missing-tests checks."""

UI_EXTENSIONS = (".tsx", ".jsx", ".vue", ".svelte", ".cshtml", ".razor", ".html")
"""Files that reveal a user interface (an API-centric codebase has none)."""

_OPENAPI = re.compile(r"(?:^|/)(?:openapi|swagger)[\w.-]*\.(?:ya?ml|json)$", re.IGNORECASE)
_ROUTES = re.compile(
    r"@(?:app|router|api|bp|blueprint)\.(?:get|post|put|patch|delete|route)\s*\("
    r"|@(?:Get|Post|Put|Delete|Patch|Request)Mapping\b|@RestController\b|\[ApiController\]"
    r"|\bMap(?:Get|Post|Put|Delete|Patch)\s*\("
    r"|\b(?:app|router)\.(?:get|post|put|patch|delete)\s*\(\s*['\"`/]"
)
_GENERIC = frozenset(
    {
        "app", "api", "core", "common", "shared", "src", "lib", "libs", "main", "test", "tests",
        "web", "server", "client", "utils", "util", "domain", "infrastructure", "application",
        "service", "services", "module", "modules", "model", "models",
    }
)  # fmt: skip
_IMPORTS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "python": re.compile(r"^[ \t]*(?:from[ \t]+(\.*[\w.]+)[ \t]+import|import[ \t]+([\w.]+))",
                             re.MULTILINE),
        "js": re.compile(r"""(?:\bfrom|\brequire\(|\bimport\()\s*['"]([^'"\n]{1,200})['"]"""),
        "java": re.compile(r"^[ \t]*import[ \t]+(?:static[ \t]+)?([\w.]+)", re.MULTILINE),
        "csharp": re.compile(r"^[ \t]*using[ \t]+(?:static[ \t]+)?([\w.]+)[ \t]*;", re.MULTILINE),
    }
)  # fmt: skip
_MAX_IMPORTS = 200


@dataclass(frozen=True)
class ScannedFile:
    """One test file found by the scan.

    Attributes:
        path: Repository-relative path.
        verdict: Its classification.
        module: Owning module (or :data:`APP_LEVEL`).
        titles: Test names/titles (kept for E2E files only).
    """

    path: str
    verdict: Verdict
    module: str
    titles: str = ""


@dataclass
class _Scan:
    """Mutable accumulator of one scan (local to :func:`_scan`)."""

    tests: list[ScannedFile] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    sources: Counter[str] = field(default_factory=Counter)
    roots: dict[str, str] = field(default_factory=dict)
    code_files: int = 0
    api: bool = False
    has_ui: bool = False
    deployables: int = 0
    partial: bool = False


@dataclass(frozen=True)
class _Profile:
    """Repository facts the recommendation depends on.

    Attributes:
        legacy: Legacy code (declared, or old and nearly without unit tests).
        greenfield: Young repository whose history does not start with imported code.
        api_centric: HTTP API without a user interface.
        distributed: Several deployable units.
        imported: Subject of a root commit that imported existing code in bulk.
    """

    legacy: bool
    greenfield: bool
    api_centric: bool
    distributed: bool
    imported: str | None = None


def _threshold(cfg: Config, key: str) -> float:
    """Read a threshold: project configuration over the plugin default.

    Args:
        cfg: Configuration.
        key: Name declared in :data:`THRESHOLDS`.

    Returns:
        The value.
    """
    return float(cfg.thresholds.get(key, THRESHOLDS[key]))


def _units(snap: RepoSnapshot, ctx: Context, errors: list[str]) -> ModuleMap:
    """Return the module map, falling back to deployable directories.

    Args:
        snap: Snapshot.
        ctx: Context (facts).
        errors: Error sink.

    Returns:
        Modules to attribute tests to (possibly empty).
    """
    try:
        found = ctx.facts.module_map()
    except Exception as exc:  # facts are shared; one failure must not sink this analyzer
        errors.append(f"module map unavailable: {type(exc).__name__}: {exc}")
        found = ModuleMap()
    return found if found.modules else deployable_units(snap)


@dataclass(frozen=True)
class ModuleName:
    """Words that identify a module in paths and imports.

    Attributes:
        name: Module name.
        words: Words of the name's last path segment (``Chapter-1/Contracts`` → contracts).
        root: Literal directory prefix of the module (tie-breaker between equal names).
    """

    name: str
    words: tuple[str, ...]
    root: str


def _name_tokens(units: ModuleMap) -> tuple[ModuleName, ...]:
    """Identify modules by name words, longest first, generic-only names dropped.

    Args:
        units: Module map.

    Returns:
        Module names usable for token attribution.
    """
    found = []
    for name, patterns in units.modules.items():
        ws = words(name.rsplit("/", 1)[-1])
        if ws and not set(ws) <= _GENERIC:
            found.append(ModuleName(name, ws, literal_prefix(patterns[0]) if patterns else ""))
    return tuple(sorted(found, key=lambda m: (-len(m.words), m.name)))


def _position(items: Sequence[str], seq: Sequence[str]) -> int:
    """Return where ``seq`` first occurs contiguously in ``items``.

    Args:
        items: Words.
        seq: Words to find.

    Returns:
        Index of the first occurrence, or -1.
    """
    size = len(seq)
    return next(
        (i for i in range(len(items) - size + 1) if tuple(items[i : i + size]) == tuple(seq)), -1
    )


def _shared_depth(path: str, root: str) -> int:
    """Count the leading directory segments two paths share.

    Args:
        path: A path.
        root: A module root.

    Returns:
        Number of equal leading segments.
    """
    depth = 0
    for left, right in zip(path.split("/"), root.split("/"), strict=False):
        if left != right:
            break
        depth += 1
    return depth


def _token_owner(ws: Sequence[str], names: Sequence[ModuleName], path: str) -> str | None:
    """Find the module whose name appears in a word sequence.

    Ranking: longer names first; then the module whose root shares more leading
    directories with the test file (one module of that name per chapter, service or
    app); then the name that appears first (``IntegrationTests/Reports/NewPasses...`` is
    about Reports, the module folder comes before the feature folder).

    Args:
        ws: Words of a path or import.
        names: Module names.
        path: The test file (for the tie-breaks).

    Returns:
        The module, or ``None`` when absent or still ambiguous.
    """
    ranked = sorted(
        ((-len(m.words), -_shared_depth(path, m.root), pos), m.name)
        for m in names
        if (pos := _position(ws, m.words)) >= 0
    )
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][1]


def _import_targets(family: str, text: str, path: str) -> list[str]:
    """Extract imported names as path-like strings.

    Args:
        family: Language family.
        text: File content.
        path: Importing file.

    Returns:
        Targets (relative JS imports resolved; Python dotted names as paths).
    """
    pattern = _IMPORTS.get(family)
    if pattern is None:
        return []
    folder = posixpath.dirname(path)
    out: list[str] = []
    for match in pattern.finditer(text):
        raw = next(g for g in match.groups() if g)
        if family == "python":
            dotted = raw.lstrip(".")
            base = folder if raw.startswith(".") else ""
            target = posixpath.join(base, dotted.replace(".", "/"))
            out.extend((target, f"src/{target}"))
        elif family == "js" and raw.startswith("."):
            out.append(posixpath.normpath(posixpath.join(folder, raw)))
        else:
            out.append(raw)
        if len(out) >= _MAX_IMPORTS:
            break
    return out


def attribute(
    path: str,
    text: str,
    units: ModuleMap,
    names: Sequence[ModuleName],
) -> str:
    """Attribute a test file to a module: location, then name tokens, then imports.

    Args:
        path: Test file path.
        text: Its content.
        units: Module map.
        names: Module name words (see :func:`_name_tokens`).

    Returns:
        Module name or :data:`APP_LEVEL`.
    """
    owner = units.module_of(path) or _token_owner(words(path), names, path)
    if owner:
        return owner
    votes: Counter[str] = Counter()
    for target in _import_targets(family_of(path) or "", text, path):
        hit = units.module_of(target) or _token_owner(words(target), names, path)
        if hit:
            votes[hit] += 1
    ranked = votes.most_common(2)
    if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        return ranked[0][0]
    return APP_LEVEL


def _worth_reading(path: str, family: str, hints: RepoHints) -> tuple[bool, Hints]:
    """Decide cheaply (path only) whether a file may hold tests.

    Args:
        path: Repository-relative path.
        family: Language family.
        hints: Repository hints.

    Returns:
        ``(read it?, its hints)``.
    """
    hint = hints.for_path(path)
    if hint.declared or hint.test_location:
        return True, hint
    if family == "csharp":
        return is_testish(path) or "test" in path.lower(), hint
    return is_candidate(path, family), hint


def _repo_traits(snap: RepoSnapshot, scan: _Scan) -> None:
    """Record name-only repository traits (UI files, OpenAPI specs, deployable services).

    Args:
        snap: Snapshot.
        scan: Accumulator (mutated).
    """
    scan.deployables = len(deployable_units(snap).modules)
    for entry in snap.files:
        path = entry.path
        if is_testish(path):
            continue
        scan.has_ui = scan.has_ui or path.endswith(UI_EXTENSIONS)
        scan.api = scan.api or bool(_OPENAPI.search(path))


def _scan(snap: RepoSnapshot, units: ModuleMap, ctx: Context) -> _Scan:
    """Walk the snapshot once (streaming), honouring the deadline.

    Args:
        snap: Snapshot.
        units: Module map (or deployable units).
        ctx: Context (deadline).

    Returns:
        The accumulated scan.
    """
    scan = _Scan()
    _repo_traits(snap, scan)
    hints = collect_hints(snap)
    prod_dbs = production_databases(snap)
    names = _name_tokens(units)
    for entry in snap.files:
        if ctx.expired():
            scan.partial = True
            break
        path = entry.path
        family = family_of(path)
        verdict = NOT_TEST
        if family is not None:
            read, hint = _worth_reading(path, family, hints)
            if read:
                verdict = classify(path, snap.read(path), hint)
        if verdict.label != NOT_A_TEST or RUNNER_CONFIG.search(path):
            text = snap.read(path)
            scan.findings.extend(pitfalls(path, text, prod_dbs=prod_dbs, label=verdict.label))
            if verdict.label != NOT_A_TEST:
                titles = " ".join(case_titles(text)) if verdict.label == E2E else ""
                module = attribute(path, text, units, names)
                scan.tests.append(ScannedFile(path, verdict, module, titles))
                continue
        if entry.language in CODE_LANGUAGES and not is_testish(path):
            _count_source(snap, scan, units, path)
    return scan


def _count_source(snap: RepoSnapshot, scan: _Scan, units: ModuleMap, path: str) -> None:
    """Count a source file per module and look for HTTP routes (API-centric signal).

    Args:
        snap: Snapshot.
        scan: Accumulator (mutated).
        units: Module map.
        path: Source file path.
    """
    scan.code_files += 1
    located = units.locate(path)
    if located:
        scan.sources[located[0]] += 1
        scan.roots.setdefault(located[0], located[1])
    if not scan.has_ui and not scan.api:
        scan.api = bool(_ROUTES.search(snap.read(path)))


def _tally(tests: Iterable[ScannedFile]) -> tuple[Counter[str], dict[str, Counter[str]]]:
    """Sum cases per label, overall and per module.

    Args:
        tests: Scanned test files.

    Returns:
        ``(overall counts, per-module counts)``.
    """
    overall: Counter[str] = Counter()
    per_module: dict[str, Counter[str]] = {}
    for test in tests:
        overall[test.verdict.label] += test.verdict.cases
        per_module.setdefault(test.module, Counter())[test.verdict.label] += test.verdict.cases
    return overall, per_module


def _mix(counts: Mapping[str, int]) -> Mix:
    """Project label counts onto the three shape tiers.

    Args:
        counts: Cases per label.

    Returns:
        The tier mix.
    """
    return Mix(counts.get(UNIT, 0), counts.get(INTEGRATION, 0), counts.get(E2E, 0))


def _tier_counts(counts: Mapping[str, int]) -> TierCounts:
    """Project label counts onto the metric contract.

    Args:
        counts: Cases per label.

    Returns:
        ``{unit, integration, e2e, other}``.
    """
    unit, integration, e2e = _mix(counts)
    other = sum(counts.get(b, 0) for b in BUCKETS)
    return {"unit": unit, "integration": integration, "e2e": e2e, "other": other}


def _anchor(paths: Sequence[str]) -> str | None:
    """Pick a location for an aggregate finding: the file, or the common directory.

    Args:
        paths: Paths involved.

    Returns:
        A path, or ``None`` for repository-level findings.
    """
    if len(paths) == 1:
        return paths[0]
    if not paths:
        return None
    common = posixpath.commonpath([posixpath.dirname(p) or "." for p in paths])
    return None if common in {"", "."} else common


def _flat(name: str) -> str:
    """Normalise a module or context name for matching (``User Access`` → ``useraccess``).

    Args:
        name: Name.

    Returns:
        Lowercase alphanumerics.
    """
    return "".join(words(name))


def _complexities(units: ModuleMap, docs: DocInputs) -> dict[str, str]:
    """Module complexity from the config/module map, else from the domain block.

    Args:
        units: Module map.
        docs: Artifact facts.

    Returns:
        Module name to complexity (known ones only).
    """
    recorded = {_flat(name): level for name, level in docs.complexity.items()}
    out = {}
    for name in units.modules:
        level = units.complexity.get(name) or recorded.get(_flat(name))
        if level == CRUD or level in COMPLEX:
            out[name] = level
    return out


def _profile(
    ctx: Context, docs: DocInputs, counts: Mapping[str, int], scan: _Scan, th: Mapping[str, float]
) -> _Profile:
    """Derive legacy, greenfield, API-centric and distributed flags.

    Args:
        ctx: Context (git, clock).
        docs: Artifact facts.
        counts: Cases per label.
        scan: Scan result.
        th: Thresholds.

    Returns:
        The profile.
    """
    age = repo_age_years(ctx.git, ctx.now)
    mix = _mix(counts)
    total = sum(mix)
    unit_share = mix.unit / total if total else 0.0
    old = age is not None and age >= th["test_legacy_age_years"]
    inferred = old and unit_share < th["test_legacy_unit_share"]
    legacy = docs.legacy if docs.legacy is not None else inferred
    young = age is not None and age < th["test_greenfield_age_years"]
    # A young history that starts by importing existing code is not new code.
    imported = bulk_import_subject(ctx.git) if young else None
    distributed = scan.deployables >= th["test_distributed_units"]
    api = scan.api and not scan.has_ui
    return _Profile(legacy, young and imported is None, api, distributed, imported)


@dataclass(frozen=True)
class _Judging:
    """Everything the judgement step needs (Parameter Object).

    Attributes:
        counts: Cases per label.
        per_module: Cases per label per module.
        shape: App-level shape label.
        rec: Recommended app-level shape.
        profile: Repository profile.
        docs: Artifact facts.
        scan: Scan result.
        th: Thresholds.
        complexity: Known module complexities.
        units: Module map.
    """

    counts: Mapping[str, int]
    per_module: Mapping[str, Mapping[str, int]]
    shape: str
    rec: Recommendation
    profile: _Profile
    docs: DocInputs
    scan: _Scan
    th: Mapping[str, float]
    complexity: Mapping[str, str]
    units: ModuleMap

    @property
    def mix(self) -> Mix:
        """Return the app-level tier mix.

        Returns:
            Unit, integration and E2E cases.
        """
        return _mix(self.counts)

    def paths(self, label: str) -> list[str]:
        """List test files with a label.

        Args:
            label: Classification label.

        Returns:
            Paths in scan order.
        """
        return [t.path for t in self.scan.tests if t.verdict.label == label]


def _module_judgements(j: _Judging) -> tuple[list[Finding], dict[str, dict[str, object]]]:
    """Judge each module's mix against its complexity (book: per-module shapes).

    Args:
        j: Judging inputs.

    Returns:
        ``(findings, module verdict metrics)``.
    """
    findings: list[Finding] = []
    verdicts: dict[str, dict[str, object]] = {}
    for name in sorted(set(j.per_module) - {APP_LEVEL}):
        mix = _mix(j.per_module[name])
        level = j.complexity.get(name)
        judged = judge_module(
            level, mix,
            min_cases=int(j.th["test_module_min_cases"]),
            unit_share_floor=j.th["test_unit_share_floor"],
        )  # fmt: skip
        target = None if level is None else ("diamond" if level == CRUD else "pyramid")
        verdicts[name] = {
            "complexity": level,
            "shape": composition(*mix),
            "recommended": target,
            "verdict": judged.verdict,
        }
        if judged.verdict == "mismatch":
            findings.append(
                TST_SHAPE_MISMATCH.at(
                    j.scan.roots.get(name),
                    key=name,
                    message=f"Module '{name}' ({level}) has {mix.unit} unit, "
                    f"{mix.integration} integration and {mix.e2e} E2E test cases: "
                    f"{judged.problem}; a {target} fits it.",
                    severity=judged.severity,
                )
            )
    return findings, verdicts


def _untested_modules(j: _Judging) -> list[Finding]:
    """Report modules with source code but no tests while other modules have tests.

    Args:
        j: Judging inputs.

    Returns:
        ``TST-NONE`` findings (medium severity).
    """
    tested = {m for m, c in j.per_module.items() if m != APP_LEVEL and sum(_mix(c)) > 0}
    if not tested:
        return []
    sources = j.scan.sources
    return [
        TST_NONE.at(
            j.scan.roots[name],
            key=name,
            message=f"Module '{name}' has {sources[name]} source files and no tests, "
            "while other modules are tested.",
            severity=Severity.MEDIUM,
        )
        for name in sorted(j.units.modules)
        if name not in tested and sources[name] >= j.th["test_module_min_files"]
    ]


def _too_few(j: _Judging) -> Finding | None:
    """Note a suite below the minimum sample that has no unit or integration tests at all.

    Below the sample the shape is ``insufficient-data`` and is never called inverted (the
    test-reviewer agent's rule); only the missing lower layers are worth an INFO note.

    Args:
        j: Judging inputs.

    Returns:
        An INFO ``TST-NONE`` (missing-tests) finding, or ``None`` when unit or integration
        tests exist.
    """
    u, i, e = j.mix
    if u or i:
        return None
    cases = "case" if e == 1 else "cases"
    return TST_NONE.at(
        None,
        key="too-few-to-judge",
        message=f"Too few tests to judge the test shape: {e} E2E test {cases} and no unit or "
        f"integration tests (a shape needs at least {int(j.th['test_min_cases'])} cases).",
        severity=Severity.INFO,
    )


def _inverted(j: _Judging) -> Finding | None:
    """Report an inverted pyramid (book: legacy safety net, otherwise a smell).

    Only judged at or above the minimum sample (see :func:`_too_few`).

    Args:
        j: Judging inputs.

    Returns:
        The finding, or ``None``.
    """
    u, i, e = j.mix
    if composition(u, i, e) != "inverted":
        return None
    note, severity = "", Severity.MEDIUM
    if j.profile.legacy:
        note, severity = " Acceptable as a temporary safety net in legacy code.", Severity.INFO
    elif j.profile.imported:
        note = (
            f" History starts with a bulk import of existing code ({j.profile.imported!r}), "
            "so this is not new code: as in legacy code, an E2E safety net is acceptable "
            "while refactoring, but plan the move toward a pyramid or diamond."
        )
    elif j.profile.greenfield:
        note = (
            " The repository is under a year old: if this is new code, E2E-first rarely "
            "gets the lower layers later."
        )
    return TST_INVERTED.at(
        _anchor(j.paths(E2E)),
        message=f"{e} E2E vs {i} integration vs {u} unit test cases: inverted pyramid.{note}",
        severity=severity,
    )


def _mismatch(key: str, problem: str, severity: Severity, path: str | None = None) -> Finding:
    """Build an application-level shape mismatch.

    Args:
        key: Stable disambiguator (kept out of the message so counts may change).
        problem: What is wrong.
        severity: Severity.
        path: Location, if any.

    Returns:
        The finding.
    """
    return TST_SHAPE_MISMATCH.at(
        path, key=key, message=f"Test shape: {problem}.", severity=severity
    )


def _mix_mismatches(j: _Judging) -> list[Finding]:
    """Compare the app-level shape with the recommendation (first matching rule wins).

    Args:
        j: Judging inputs.

    Returns:
        At most one finding.
    """
    u, i, e = j.mix
    if j.profile.legacy:
        return []
    table = (
        (j.shape == "hourglass", "hourglass", Severity.LOW,
         f"{u} unit and {e} E2E but only {i} integration test cases (missing middle)"),
        (j.rec.shape == "diamond" and j.shape == "unit-only", "unit-only", Severity.MEDIUM,
         f"{u} unit test cases and no integration tests in API-centric code: parts pass "
         "alone but may fail together"),
        (j.rec.shape == "pyramid" and j.shape == "integration-only", "integration-only",
         Severity.LOW,
         f"{i} integration test cases and no unit tests: code structure tends to decay"),
    )  # fmt: skip
    return [_mismatch(key, problem, sev) for hit, key, sev, problem in table if hit][:1]


def _app_findings(j: _Judging) -> list[Finding]:
    """Judge the application-level shape (book: shape per application or module).

    Args:
        j: Judging inputs.

    Returns:
        Findings.
    """
    if sum(j.mix) == 0:
        files = j.scan.code_files
        if not files:
            return []
        return [
            TST_NONE.at(None, message=f"No automated tests were found for {files} source files.")
        ]
    if sum(j.mix) < j.th["test_min_cases"]:
        few = _too_few(j)
        return [few] if few else []
    inverted = _inverted(j)
    return [inverted] if inverted else _mix_mismatches(j)


def _scope_findings(j: _Judging) -> list[Finding]:
    """Compare the E2E count with the business-critical processes (book: E2E = smoke).

    Args:
        j: Judging inputs.

    Returns:
        A low-severity mismatch when E2E far exceeds the critical-process list.
    """
    listed = len(j.docs.critical_processes)
    e2e = j.mix.e2e
    if not listed or e2e <= j.th["test_e2e_per_process"] * listed:
        return []
    problem = (f"{e2e} E2E test cases for {listed} business-critical processes; keep E2E "
               "to smoke tests of those processes")  # fmt: skip
    return [_mismatch("e2e-scope", problem, Severity.LOW, _anchor(j.paths(E2E)))]


def _metrics(j: _Judging, verdicts: Mapping[str, Mapping[str, object]]) -> ShapeMetrics:
    """Assemble the metrics (SPEC section 4.5 keys plus documented extras).

    Args:
        j: Judging inputs.
        verdicts: Module verdicts.

    Returns:
        The metrics mapping.
    """
    tests = j.scan.tests
    metrics: dict[str, object] = {
        "shape": j.shape,
        "counts": _tier_counts(j.counts),
        "per_module": {m: _tier_counts(c) for m, c in sorted(j.per_module.items())},
        "recommended_shape": j.rec.shape,
        "recommended_reason": j.rec.reason,
        "separate": {b: j.counts.get(b, 0) for b in BUCKETS},
        "test_files": len(tests),
        "low_confidence_files": sorted(t.path for t in tests if t.verdict.tier == 4)[:20],
        "module_verdicts": {m: dict(v) for m, v in sorted(verdicts.items())},
        "profile": {
            "legacy": j.profile.legacy,
            "greenfield": j.profile.greenfield,
            "api_centric": j.profile.api_centric,
            "distributed": j.profile.distributed,
        },
    }
    if j.docs.critical_processes:
        e2e = {t.path: t.titles for t in tests if t.verdict.label == E2E}
        coverage = process_coverage(j.docs.critical_processes, e2e)
        metrics["critical_processes_covered"] = {
            "total": len(j.docs.critical_processes),
            "covered": coverage["covered"],
            "missing": coverage["missing"],
        }
    if j.scan.partial:
        metrics["partial"] = True
    return metrics  # type: ignore[return-value]


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Analyse the test suite of a repository.

    Args:
        snap: Repository snapshot.
        cfg: Configuration (thresholds, docs directory).
        ctx: Context (module map facts, git, clock, deadline).

    Returns:
        Findings and :class:`~pragmatic_arch.core.metrics.ShapeMetrics` (plus
        ``recommended_shape``, ``recommended_reason``, ``critical_processes_covered``,
        ``separate``, ``test_files``, ``low_confidence_files``, ``module_verdicts`` and
        ``profile``).
    """
    th = {key: _threshold(cfg, key) for key in THRESHOLDS}
    errors: list[str] = []
    units = _units(snap, ctx, errors)
    docs = doc_inputs(snap, cfg.docs_dir)
    scan = _scan(snap, units, ctx)
    counts, per_module = _tally(scan.tests)
    for name in units.modules:
        per_module.setdefault(name, Counter())
    mix = _mix(counts)
    profile = _profile(ctx, docs, counts, scan, th)
    complexity = _complexities(units, docs)
    rec = recommended_shape(
        target=docs.target_shape,
        legacy=profile.legacy,
        complexities=complexity.values(),
        api_centric=profile.api_centric,
        distributed=profile.distributed,
    )
    shape = shape_of(*mix, min_cases=int(th["test_min_cases"]), wide=th["test_hourglass_factor"])
    j = _Judging(counts, per_module, shape, rec, profile, docs, scan, th, complexity, units)
    module_findings, verdicts = _module_judgements(j)
    findings = [
        *scan.findings,
        *_app_findings(j),
        *module_findings,
        *_untested_modules(j),
        *_scope_findings(j),
    ]
    if scan.partial:
        errors.append("stopped at the deadline; results are partial")
    return AnalyzerResult(NAME, sort_findings(findings), dict(_metrics(j, verdicts)), tuple(errors))


ANALYZER = AnalyzerSpec(
    name=NAME,
    steps=(6,),
    rules=RULES,
    run=run,
    budget_s=15.0,
    thresholds=THRESHOLDS,
)
"""The ``tests_shape`` analyzer (Book Step 6)."""

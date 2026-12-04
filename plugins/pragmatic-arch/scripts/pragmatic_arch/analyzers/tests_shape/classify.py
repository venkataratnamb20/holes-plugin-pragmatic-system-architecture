r"""Test discovery, case counting and four-tier classification (pure functions).

Book Step 6 judges the *shape* of a test suite (pyramid, diamond, inverted), so every
test file gets one label. The tiers, highest first, are:

1. explicit markers: pytest marks, JUnit ``@Tag``/``@Category``, xUnit/NUnit/MSTest
   categories, ``@tag`` titles in JS, Maven Failsafe ``*IT`` names, Gradle
   ``integrationTest`` source sets, runner configuration (``hints.declared``);
2. path and project tokens (``tests/e2e``, ``Ordering.UnitTests``) and the file's own
   leading description ("Smoke tests ...");
3. imports and content (browser drivers → e2e; Testcontainers, test hosts, database
   drivers, in-memory stand-ins → integration; mocking libraries → unit), weighted;
   ties go to the heavier label because one real browser or database dominates;
4. default: unit, low confidence.

Architecture, performance and contract tests are recognised first and kept out of the
shape. Everything here is a pure function of ``(path, text, hints)``; the hook helper
:func:`classify_test_file` needs no repository walk.

Examples:
    >>> classify_test_file("tests/unit/test_price.py", "def test_total():\\n    pass\\n")
    'unit'
    >>> classify_test_file("src/app.py", "print(1)")
    'not-a-test'
"""

from __future__ import annotations

import ast
import re
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.model import Confidence

from .signals import (
    ARCHITECTURE,
    ARTILLERY,
    BUCKET_SIGNALS,
    CONTENT_SIGNALS,
    E2E,
    EXTENSION_FAMILY,
    FAKE_TECHS,
    HEADER_PHRASE,
    HEADER_WORDS,
    HEAVINESS,
    INTEGRATION,
    MARKER_PATTERNS,
    MARKER_WORDS,
    NOT_A_TEST,
    PERFORMANCE,
    UNIT,
    WEAK_DIR_WORDS,
)

HEADER_CHARS = 1500
"""How much of a file's beginning is searched for a self-description."""

_PARTS = re.compile(r"[A-Za-z0-9]+")
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_PY_TEST_DEF = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+test\w*[ \t]*\(", re.MULTILINE)
_JS_CASE = re.compile(
    r"(?<![\w.$])(?:[fx]?it|test)(?:\.(?:only|skip|todo|concurrent|fails|failing|each))*\s*[(`]"
)
_JVM_CASE = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b")
_CS_CASE = re.compile(
    r"[\[,]\s*(?:Fact|Theory|Test|TestCase|TestMethod|DataTestMethod|SkippableFact"
    r"|SkippableTheory|RetryFact|RetryTheory)\s*[\](,]"
)
_GHERKIN_CASE = re.compile(r"^[ \t]*Scenario(?:[ \t]+(?:Outline|Template))?[ \t]*:", re.MULTILINE)
_GHERKIN_TAG = re.compile(r"^[ \t]*@([\w-]{1,40})", re.MULTILINE)
_JS_TEST_NAME = re.compile(r"[._-](?:test|spec|cy|e2e)(?:-spec)?\.[cm]?[jt]sx?$")
_TS_DECLARATION = re.compile(r"\.d\.[cm]?ts$")
_JVM_TEST_NAME = re.compile(r"(?:Tests?|IT|ITCase)\.(?:java|kt)$")
_FAILSAFE_NAME = re.compile(r"(?:IT|ITCase)\.(?:java|kt)$")
_JVM_TEST_DIRS = ("src/test/", "src/integrationTest/", "src/it/", "src/e2e/")
_PY_TEST_DIRS = frozenset({"tests", "test", "testing"})
_JS_TEST_DIRS = frozenset({"__tests__", "__test__", "test", "tests", "spec", "specs", "e2e"})
_PERF_WORDS = frozenset({"load", "perf", "performance", "stress", "locust", "loadtest"})
_K6 = re.compile(r"(?<![a-z0-9])k6(?![a-z0-9])")
_TEST_WORDS = frozenset({"test", "tests", "spec", "specs"})
_E2E_WORDS = frozenset({"smoke", "acceptance", "cypress", "playwright", "selenium", "webdriver"})
_E2E_SEQUENCES = (("e", "2", "e"), ("end", "2", "end"), ("end", "to", "end"))
_E2E_TEST_PREFIXES = frozenset({"ui", "browser", "system"})
_ARCH_WORDS = frozenset({"arch", "architecture", "archunit"})


@dataclass(frozen=True)
class Hints:
    """Repository-level evidence about one file (computed by the analyzer, not the hook).

    Attributes:
        declared: Tier-1 label from runner configuration (Playwright ``testDir``...).
        signals: Extra tier-3 evidence ``(label, weight, name)`` from the enclosing test
            project or ``conftest.py`` (e.g. a ``.csproj`` referencing a test host).
        test_location: The file sits in a known test project (C# test ``.csproj``).
    """

    declared: str | None = None
    signals: tuple[tuple[str, int, str], ...] = ()
    test_location: bool = False


NO_HINTS = Hints()
"""Hints of a file seen in isolation (hooks)."""


@dataclass(frozen=True)
class Verdict:
    """Classification of one file.

    Attributes:
        label: One of :data:`~.signals.LABELS`.
        cases: Number of test cases (parametrised Python cases expanded; one per
            performance script).
        tier: Deciding tier 1..4 (0 for buckets and non-tests).
        confidence: How reliable the label is.
        evidence: Short human-readable reason.
        subtype: Optional refinement (``ui-unit``, ``slice``).
    """

    label: str
    cases: int = 0
    tier: int = 0
    confidence: Confidence = "low"
    evidence: str = ""
    subtype: str = ""


NOT_TEST = Verdict(NOT_A_TEST)
"""Verdict for files that are not tests."""


def words(segment: str) -> tuple[str, ...]:
    """Split a path segment or identifier into lowercase words (digits kept apart).

    Args:
        segment: Text such as ``Ordering.UnitTests`` or ``app.e2e-spec``.

    Returns:
        Lowercase words.

    Examples:
        >>> words("Ordering.UnitTests")
        ('ordering', 'unit', 'tests')
        >>> words("E2ETests")
        ('e', '2', 'e', 'tests')
    """
    return tuple(w.lower() for part in _PARTS.findall(segment) for w in _CAMEL.findall(part))


def _has_sequence(items: Sequence[str], seq: Sequence[str]) -> bool:
    """Tell whether ``seq`` occurs contiguously in ``items``.

    Args:
        items: Word sequence.
        seq: Sub-sequence to find.

    Returns:
        ``True`` when found.
    """
    size = len(seq)
    return any(tuple(items[i : i + size]) == tuple(seq) for i in range(len(items) - size + 1))


def family_of(path: str) -> str | None:
    """Return the language family of a path from its extension.

    Args:
        path: Repository-relative path.

    Returns:
        Family name, or ``None`` for files no test framework uses.
    """
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return EXTENSION_FAMILY.get(name[dot:].lower()) if dot > 0 else None


def _split(path: str) -> tuple[tuple[str, ...], str]:
    """Split a path into directory segments and base name.

    Args:
        path: POSIX path.

    Returns:
        ``(directories, base name)``.
    """
    parts = tuple(p for p in path.replace("\\", "/").split("/") if p)
    return parts[:-1], parts[-1] if parts else ""


def _perf_path(path: str) -> bool:
    """Tell whether a path looks like a load-test location (cheap, name-only).

    Args:
        path: POSIX path.

    Returns:
        ``True`` when a performance word appears in the path.
    """
    return not _PERF_WORDS.isdisjoint(words(path)) or bool(_K6.search(path.lower()))


def _py_candidate(path: str) -> bool:
    """Python test location: ``test_*.py``/``*_test.py``, test dirs, locust files.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when the file may hold tests.
    """
    dirs, name = _split(path)
    lower = name.lower()
    if lower == "conftest.py":
        return False
    named = lower.startswith(("test", "locustfile")) or lower.endswith(("_test.py", "_tests.py"))
    return named or not _PY_TEST_DIRS.isdisjoint(dirs) or _perf_path(path)


def _js_candidate(path: str) -> bool:
    """JS/TS test location: ``*.test.*``, ``*.spec.*``, ``*.cy.*``, test dirs, k6 paths.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when the file may hold tests.
    """
    dirs, name = _split(path)
    lower = name.lower()
    if _TS_DECLARATION.search(lower):
        return False
    in_dir = not _JS_TEST_DIRS.isdisjoint(dirs) or "cypress" in dirs
    return bool(_JS_TEST_NAME.search(lower)) or in_dir or _perf_path(path)


def _jvm_candidate(path: str) -> bool:
    """Java/Kotlin test location: test source sets, ``*Test(s)``/``*IT`` names, Gatling.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when the file may hold tests.
    """
    name = _split(path)[1]
    located = any(marker in path for marker in _JVM_TEST_DIRS)
    return located or bool(_JVM_TEST_NAME.search(name)) or _simulation(path)


def _simulation(path: str) -> bool:
    """Gatling simulation class name (``*Simulation.scala``).

    Args:
        path: POSIX path.

    Returns:
        ``True`` for simulation files.
    """
    return _split(path)[1].split(".")[0].endswith("Simulation")


def _yaml_candidate(path: str) -> bool:
    """Artillery scenario location.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when the YAML file may be a load-test scenario.
    """
    return "artillery" in path.lower() or _perf_path(path)


_CANDIDATE: Mapping[str, Callable[[str], bool]] = MappingProxyType(
    {
        "python": _py_candidate,
        "js": _js_candidate,
        "java": _jvm_candidate,
        "scala": _simulation,
        "yaml": _yaml_candidate,
    }
)
"""Per-family discovery strategies; other families (C#, Gherkin, JMeter) let content decide."""


def is_candidate(path: str, family: str) -> bool:
    """Tell whether a path *may* hold tests (name/location only; content decides).

    Args:
        path: POSIX path.
        family: Its language family.

    Returns:
        ``True`` when the file should be inspected.
    """
    strategy = _CANDIDATE.get(family)
    return strategy(path) if strategy else True


def _py_param_factor(decorators: Iterable[ast.expr]) -> int:
    """Multiply the case counts of ``pytest.mark.parametrize`` decorators.

    Args:
        decorators: Decorator expressions of a function or class.

    Returns:
        Product of literal argument-value list lengths (1 when not a literal).
    """
    factor = 1
    for dec in decorators:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name != "parametrize":
            continue
        values = dec.args[1] if len(dec.args) > 1 else None
        for keyword in dec.keywords:
            if keyword.arg == "argvalues":
                values = keyword.value
        if isinstance(values, (ast.List, ast.Tuple)):
            factor *= max(1, len(values.elts))
    return factor


def _py_body_cases(body: Sequence[ast.stmt], factor: int) -> int:
    """Count collected test functions in a module or class body.

    Args:
        body: Statements.
        factor: Parametrisation factor inherited from enclosing classes.

    Returns:
        Number of test cases.
    """
    total = 0
    for node in body:
        if isinstance(node, ast.ClassDef):
            total += _py_body_cases(node.body, factor * _py_param_factor(node.decorator_list))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test"
        ):
            total += factor * _py_param_factor(node.decorator_list)
    return total


def _py_cases(text: str) -> int:
    """Count Python test cases, expanding literal ``parametrize`` tables.

    Args:
        text: Module source.

    Returns:
        Case count (regex fallback when the source does not parse).
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return len(_PY_TEST_DEF.findall(text))
    return _py_body_cases(tree.body, 1)


def count_cases(family: str, text: str) -> int:
    """Count test cases in a file (the primary metric of the shape).

    Args:
        family: Language family.
        text: File content.

    Returns:
        Number of cases (0 for unsupported families).
    """
    if family == "python":
        return _py_cases(text)
    pattern = {
        "js": _JS_CASE,
        "java": _JVM_CASE,
        "csharp": _CS_CASE,
        "gherkin": _GHERKIN_CASE,
    }.get(family)
    return len(pattern.findall(text)) if pattern else 0


def _marker_word(raw: str) -> str | None:
    """Map a raw marker/tag/category text to a label.

    Args:
        raw: Marker text (``integration``, ``IntegrationTests.class``, ``end_to_end``).

    Returns:
        Label, or ``None`` when no word is recognised.
    """
    flat = re.sub(r"[^a-z0-9]", "", raw.lower())
    if flat in MARKER_WORDS:
        return MARKER_WORDS[flat]
    found = [MARKER_WORDS[w] for w in words(raw) if w in MARKER_WORDS]
    return max(found, key=HEAVINESS.__getitem__) if found else None


def _markers(family: str, text: str, path: str) -> tuple[str, str] | None:
    """Tier 1: explicit markers, tags, categories and test-source conventions.

    Args:
        family: Language family.
        text: File content.
        path: POSIX path.

    Returns:
        ``(label, evidence)`` or ``None``.
    """
    if family == "java" and (_FAILSAFE_NAME.search(path) or "src/integrationTest/" in path):
        return INTEGRATION, "integration-test source convention"
    patterns = MARKER_PATTERNS.get(family, ())
    if family == "gherkin":
        patterns = (_GHERKIN_TAG,)
    tally: Counter[str] = Counter()
    for pattern in patterns:
        for match in pattern.finditer(text):
            label = _marker_word(match.group(1))
            if label:
                tally[label] += 1
    if not tally:
        return None
    label = max(tally, key=lambda k: (tally[k], HEAVINESS[k]))
    return label, f"explicit {label} marker"


def _segment_label(segment: str, *, is_dir: bool) -> str | None:
    """Tier 2: the label a single path segment declares.

    Args:
        segment: Directory name or file stem.
        is_dir: ``True`` for directories (ambiguous short names count only there).

    Returns:
        Label or ``None``.
    """
    ws = words(segment)
    wset = frozenset(ws)
    has_test = not _TEST_WORDS.isdisjoint(wset)
    if (
        any(_has_sequence(ws, seq) for seq in _E2E_SEQUENCES)
        or not _E2E_WORDS.isdisjoint(wset)
        or (is_dir and not {"journey", "journeys"}.isdisjoint(wset))
        or (is_dir and has_test and not _E2E_TEST_PREFIXES.isdisjoint(wset))
    ):
        return E2E
    flat = "".join(ws)
    if not is_dir:
        dotted = {p.lower() for p in segment.split(".")[1:]}
        if "integration" in dotted or "int" in dotted:
            return INTEGRATION
        return UNIT if "unit" in dotted else None
    if "integration" in wset or flat in {"int", "it", "integ"}:
        return INTEGRATION
    return UNIT if "unit" in wset else None


def _path_label(path: str) -> tuple[str, str] | None:
    """Tier 2: label declared by the deepest directory, else by the file name.

    Args:
        path: POSIX path.

    Returns:
        ``(label, evidence)`` or ``None``.
    """
    dirs, name = _split(path)
    for segment in reversed(dirs):
        label = _segment_label(segment, is_dir=True)
        if label:
            return label, f"path segment '{segment}'"
    stem = name.rsplit(".", 1)[0]
    label = _segment_label(stem, is_dir=False)
    return (label, f"file name '{name}'") if label else None


def header(text: str) -> str:
    """Return the leading comment block and docstring of a file (lowercase, bounded).

    Args:
        text: File content.

    Returns:
        The header text, or ``""``.
    """
    rest = text[:HEADER_CHARS].lstrip("\ufeff \t\r\n")
    collected = []
    while rest:
        line, _, after = rest.partition("\n")
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "//", "/*", "*")):
            break
        if stripped:
            collected.append(stripped)
        rest = after
    body = rest.lstrip()
    for quote in ('"""', "'''"):
        if body.startswith(quote):
            end = body.find(quote, 3)
            collected.append(body[3 : end if end > 0 else None])
            break
    return "\n".join(collected).lower()


def _header_label(text: str) -> tuple[str, str] | None:
    """Tier 2: the file describes itself ("Smoke tests ...", "Integration tests for ...").

    Args:
        text: File content.

    Returns:
        ``(label, evidence)`` or ``None``.
    """
    match = HEADER_PHRASE.search(header(text))
    if not match:
        return None
    return HEADER_WORDS[match.group(1)], f"described as '{match.group(0)}'"


def _content_label(
    family: str, text: str, dirs: Sequence[str], hints: Hints
) -> tuple[str, str, str] | None:
    """Tier 3: weighted import/content evidence.

    Args:
        family: Language family.
        text: File content.
        dirs: Directory segments of the path.
        hints: Project-level evidence.

    Returns:
        ``(label, evidence, subtype)`` or ``None`` when there is no evidence.
    """
    weights: Counter[str] = Counter()
    names: dict[str, list[str]] = {}
    subtypes: dict[str, str] = {}

    def add(label: str, weight: int, name: str, subtype: str = "") -> None:
        weights[label] += weight
        names.setdefault(label, [])
        if name not in names[label]:
            names[label].append(name)
        if subtype:
            subtypes[label] = subtype

    for signal in CONTENT_SIGNALS:
        if signal.applies(family) and signal.pattern.search(text):
            add(signal.label, signal.weight, signal.name, signal.subtype)
    for fake in FAKE_TECHS:
        if (not fake.families or family in fake.families) and fake.pattern.search(text):
            add(INTEGRATION, 2, fake.name)
    for segment in dirs:
        for word in frozenset(words(segment)):
            if word in WEAK_DIR_WORDS:
                label, weight = WEAK_DIR_WORDS[word]
                add(label, weight, f"directory '{segment}'")
    for label, weight, name in hints.signals:
        add(label, weight, name)
    if not weights:
        return None
    label = max(weights, key=lambda k: (weights[k], HEAVINESS[k]))
    return label, ", ".join(names[label]), subtypes.get(label, "")


def _arch_segment(segment: str, *, is_dir: bool) -> bool:
    """Tell whether a path segment names an architecture-test location.

    Args:
        segment: Directory name or file stem.
        is_dir: ``True`` for directories.

    Returns:
        ``True`` for ``ArchTests``, ``ArchitectureTests``, ``tests/architecture`` style names.
    """
    ws = frozenset(words(segment))
    if not _TEST_WORDS.isdisjoint(ws) and not _ARCH_WORDS.isdisjoint(ws):
        return True
    return is_dir and len(ws) == 1 and ws <= {"architecture", "archunit"}


def _bucket(family: str, text: str, path: str) -> tuple[str, str] | None:
    """Recognise architecture, performance and contract tests (kept out of the shape).

    Args:
        family: Language family.
        text: File content.
        path: POSIX path.

    Returns:
        ``(label, evidence)`` or ``None``.
    """
    if family == "jmeter":
        return PERFORMANCE, "JMeter plan"
    if family == "yaml":
        return (PERFORMANCE, "Artillery scenario") if ARTILLERY.search(text) else None
    for signal in BUCKET_SIGNALS:
        if signal.applies(family) and signal.pattern.search(text):
            return signal.label, signal.name
    dirs, name = _split(path)
    for segment, is_dir in (*((d, True) for d in dirs), (name.split(".")[0], False)):
        if _arch_segment(segment, is_dir=is_dir):
            return ARCHITECTURE, f"path segment '{segment}'"
    return None


def _tier_verdict(path: str, text: str, family: str, hints: Hints, cases: int) -> Verdict:
    """Apply the four tiers in order (Chain of Responsibility: first answer wins).

    Args:
        path: POSIX path.
        text: File content.
        family: Language family.
        hints: Repository-level evidence.
        cases: Number of test cases in the file.

    Returns:
        The verdict.
    """
    declared = (hints.declared, "declared by runner configuration") if hints.declared else None
    chain: tuple[tuple[int, Confidence, Callable[[], tuple[str, ...] | None]], ...] = (
        (1, "high", lambda: declared),
        (1, "high", lambda: _markers(family, text, path)),
        (2, "high", lambda: _path_label(path)),
        (2, "medium", lambda: _header_label(text)),
        (3, "medium", lambda: _content_label(family, text, _split(path)[0], hints)),
    )
    for tier, confidence, step in chain:
        found = step()
        if found:
            subtype = found[2] if len(found) > 2 else ""
            return Verdict(found[0], cases, tier, confidence, found[1], subtype)
    default = E2E if family == "gherkin" else UNIT
    return Verdict(default, cases, 4, "low", "no marker, path or import evidence")


def classify(path: str, text: str, hints: Hints = NO_HINTS) -> Verdict:
    """Classify one file (discovery, counting and the four tiers).

    Args:
        path: Repository-relative POSIX path.
        text: File content.
        hints: Repository-level evidence (empty for hooks).

    Returns:
        The verdict; ``label == "not-a-test"`` for files that hold no test case.
    """
    family = family_of(path)
    if family is None or not (is_candidate(path, family) or hints.test_location or hints.declared):
        return NOT_TEST
    bucket = _bucket(family, text, path)
    if bucket and bucket[0] == PERFORMANCE:
        return Verdict(PERFORMANCE, 1, 0, "high", bucket[1])
    cases = count_cases(family, text)
    if cases == 0:
        return NOT_TEST
    if bucket:
        return Verdict(bucket[0], cases, 0, "high", bucket[1])
    return _tier_verdict(path, text, family, hints, cases)


def classify_test_file(path: str, text: str) -> str:
    """Classify a file in isolation (hook helper; pure and fast).

    Args:
        path: Repository-relative POSIX path.
        text: File content.

    Returns:
        ``unit``, ``integration``, ``e2e``, ``architecture``, ``performance``,
        ``contract`` or ``not-a-test``.
    """
    return classify(path, text).label

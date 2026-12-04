"""Repository-level inputs of the test-shape analyzer (pure functions over a snapshot).

* :func:`doc_inputs` reads the cross-step data contract (SPEC v1.1 section D): the
  ``testing`` block (critical processes, target shape, legacy flag) and the ``domain``
  block / ``context-map.json`` (critical processes, bounded-context complexity).
* :func:`collect_hints` turns runner configuration (Playwright ``testDir``, Cypress
  ``specPattern``, named Jest/Vitest configs), .NET test projects and ``conftest.py``
  fixtures into per-file :class:`~.classify.Hints`.
* :func:`production_databases` lists the database technologies production uses, so an
  in-memory SQLite/H2 is only called a fake when production runs something else.
* :func:`deployable_units` is the module fallback (directories with a Dockerfile and a
  build manifest) when no module map is declared or discovered.
* :func:`repo_age_years` dates the repository (legacy / greenfield heuristics) and
  :func:`bulk_import_subject` spots history that starts by importing existing code (a young
  repository is then not new code).
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from pragmatic_arch.core.artifacts import CONTEXT_MAP_FILENAME, parse_blocks
from pragmatic_arch.core.config import COMPLEXITIES
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import GitError, GitRunner
from pragmatic_arch.core.globs import compile_glob

from .classify import NO_HINTS, Hints, words
from .signals import (
    CONTENT_SIGNALS,
    E2E,
    FAKE_TECHS,
    INTEGRATION,
    MARKER_WORDS,
    PROD_DB_PATTERNS,
    UNIT,
)

SECONDS_PER_YEAR = 365.25 * 24 * 3600

_TESTISH = frozenset({"test", "tests", "spec", "specs", "fixtures", "testdata", "e2e", "mocks"})
_PLAYWRIGHT = re.compile(r"(?:^|/)playwright(?:\.[\w-]+)*\.config\.[cm]?[jt]s$")
_CYPRESS = re.compile(r"(?:^|/)cypress(?:\.[\w-]+)*\.config\.[cm]?[jt]s$")
_RUNNER = re.compile(r"(?:^|/)(?:jest|vitest)[.-]([\w-]+?)[.-](?:config\.)?[cm]?[jt]s(?:on)?$")
_TEST_DIR = re.compile(r"""\btestDir\s*:\s*['"]([^'"\n]{1,200})['"]""")
_SPEC_PATTERN = re.compile(r"""\bspecPattern\s*:\s*['"]([^'"\n]{1,200})['"]""")
_GLOB_LISTS = re.compile(r"""\b(?:testMatch|include|roots)['"]?\s*:\s*\[([^\]]{1,600})\]""")
_STRING = re.compile(r"""['"]([^'"\n]{1,200})['"]""")
_BRACES = re.compile(r"\{([^{}]{1,100})\}")
_CSPROJ_TEST = re.compile(
    r"""Include="(?:xunit|NUnit|MSTest|TUnit|Microsoft\.NET\.Test\.Sdk|NBomber)[\w.-]*"|"""
    r"""<IsTestProject>\s*true""",
    re.IGNORECASE,
)
_CSPROJ_SIGNALS: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    (INTEGRATION, 2, re.compile(
        r'Include="(?:Microsoft\.AspNetCore\.Mvc\.Testing|Microsoft\.AspNetCore\.TestHost'
        r'|Testcontainers[\w.]*|Aspire\.Hosting\.Testing|Respawn|Alba)"')),
    (E2E, 3, re.compile(r'Include="(?:Microsoft\.Playwright[\w.]*|Selenium[\w.]*)"')),
    (UNIT, 1, re.compile(r'Include="(?:Moq|NSubstitute|FakeItEasy)"')),
)  # fmt: skip
_MANIFEST = re.compile(
    r"(?:^|/)(?:requirements[\w.-]*\.txt|pyproject\.toml|Pipfile|setup\.py|setup\.cfg"
    r"|package\.json|[\w.-]+\.csproj|Directory\.Packages\.props|pom\.xml"
    r"|build\.gradle(?:\.kts)?|(?:docker-)?compose[\w.-]*\.ya?ml|appsettings[\w.-]*\.json"
    r"|application[\w.-]*\.(?:ya?ml|properties)|\.env\.example|settings\.py|alembic\.ini"
    r"|go\.mod|Gemfile|AppHost\.cs)$"
)
_BUILD_MANIFEST = re.compile(
    r"^(?:package\.json|pyproject\.toml|requirements\.txt|setup\.py|pom\.xml"
    r"|build\.gradle(?:\.kts)?|[\w.-]+\.csproj|go\.mod|Gemfile)$"
)


@dataclass(frozen=True)
class DocInputs:
    """Facts recorded in the architecture artifacts.

    Attributes:
        critical_processes: Business-critical processes (E2E/smoke scope).
        target_shape: ``target_shape`` of the testing block, if any.
        legacy: Explicit legacy flag of the testing block, if any.
        complexity: Bounded-context name to complexity (domain block).
    """

    critical_processes: tuple[str, ...] = ()
    target_shape: str | None = None
    legacy: bool | None = None
    complexity: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


def _strings(value: object) -> list[str]:
    """Keep the non-empty strings of a JSON list.

    Args:
        value: Decoded JSON value.

    Returns:
        Stripped strings (empty for non-lists).
    """
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _objects(value: object) -> list[Mapping[str, object]]:
    """Keep the JSON objects of a JSON list.

    Args:
        value: Decoded JSON value.

    Returns:
        Objects (empty for non-lists).
    """
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _blocks(snap: RepoSnapshot, docs_dir: str) -> list[tuple[str, Mapping[str, object]]]:
    """Collect valid ``(kind, data)`` blocks from the docs directory of a snapshot.

    Args:
        snap: Repository snapshot.
        docs_dir: Artifacts directory.

    Returns:
        Blocks in path order (``context-map.json`` read as a ``domain`` block).
    """
    prefix = docs_dir.strip("/") + "/"
    found: list[tuple[str, Mapping[str, object]]] = []
    for entry in snap.files:
        if not entry.path.startswith(prefix):
            continue
        if entry.path.rsplit("/", 1)[-1] == CONTEXT_MAP_FILENAME:
            try:
                data = json.loads(snap.read(entry.path))
            except ValueError:
                continue
            if isinstance(data, dict):
                found.append(("domain", data))
        elif entry.language == "markdown":
            text = snap.read(entry.path)
            found.extend((b.kind, b.data) for b in parse_blocks(text) if b.data is not None)
    return found


def doc_inputs(snap: RepoSnapshot, docs_dir: str) -> DocInputs:
    """Read the testing and domain blocks (book: critical processes agreed with business).

    Args:
        snap: Repository snapshot.
        docs_dir: Artifacts directory (``Config.docs_dir``).

    Returns:
        The recorded facts (defaults when nothing is recorded).
    """
    processes: list[str] = []
    complexity: dict[str, str] = {}
    target: str | None = None
    legacy: bool | None = None
    for kind, data in _blocks(snap, docs_dir):
        if kind == "testing":
            processes.extend(_strings(data.get("critical_processes")))
            shape = data.get("target_shape")
            target = shape if isinstance(shape, str) and target is None else target
            flag = data.get("legacy")
            legacy = flag if isinstance(flag, bool) and legacy is None else legacy
        elif kind == "domain":
            for item in _objects(data.get("processes")):
                name = item.get("name")
                if isinstance(name, str) and item.get("criticality") == "critical":
                    processes.append(name.strip())
            for item in _objects(data.get("contexts")):
                name, level = item.get("name"), item.get("complexity")
                if isinstance(name, str) and level in COMPLEXITIES:
                    complexity.setdefault(name, str(level))
    unique = tuple(dict.fromkeys(p for p in processes if p))
    return DocInputs(unique, target, legacy, MappingProxyType(complexity))


def _expand_braces(pattern: str) -> list[str]:
    """Expand one level of ``{a,b}`` alternatives (globs in JS runner configs).

    Args:
        pattern: Glob.

    Returns:
        Expanded globs (at most 16).
    """
    match = _BRACES.search(pattern)
    if not match:
        return [pattern]
    head, tail = pattern[: match.start()], pattern[match.end() :]
    options = match.group(1).split(",")[:16]
    return [head + option + tail for option in options]


def _relative_glob(config_dir: str, raw: str) -> str:
    """Make a runner-config path or glob repository-relative.

    Args:
        config_dir: Directory of the configuration file ("" for the root).
        raw: Path or glob as written (``./e2e``, ``<rootDir>/test/**``).

    Returns:
        Repository-relative POSIX glob.
    """
    text = raw.replace("<rootDir>", ".").strip()
    joined = posixpath.normpath(posixpath.join(config_dir or ".", text))
    return joined.lstrip("./") if joined not in {".", ""} else ""


@dataclass(frozen=True)
class RepoHints:
    """Per-directory classification evidence derived from repository configuration.

    Attributes:
        declared: ``(glob regex, label)`` pairs from runner configuration (tier 1).
        dir_signals: Directory prefix to tier-3 evidence for files below it.
        test_dirs: Directories of .NET test projects (their ``.cs`` files are tests).
    """

    declared: tuple[tuple[re.Pattern[str], str], ...] = ()
    dir_signals: Mapping[str, tuple[tuple[str, int, str], ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    test_dirs: frozenset[str] = frozenset()

    def for_path(self, path: str) -> Hints:
        """Return the hints for one file.

        Args:
            path: Repository-relative path.

        Returns:
            Declared label, inherited evidence and test-project membership.
        """
        declared = next((label for regex, label in self.declared if regex.match(path)), None)
        ancestors = _ancestors(path)
        signals = tuple(s for d in ancestors for s in self.dir_signals.get(d, ()))
        located = any(d in self.test_dirs for d in ancestors)
        if declared is None and not signals and not located:
            return NO_HINTS
        return Hints(declared, signals, located)


def _ancestors(path: str) -> tuple[str, ...]:
    """List the directories containing a path, root ("") first.

    Args:
        path: POSIX path.

    Returns:
        Ancestor directories.
    """
    parts = path.split("/")[:-1]
    return ("", *("/".join(parts[: i + 1]) for i in range(len(parts))))


def _declared_globs(path: str, text: str) -> list[tuple[str, str]]:
    """Extract ``(glob, label)`` pairs from one runner configuration file.

    Args:
        path: Configuration path.
        text: Its content.

    Returns:
        Repository-relative globs and the label they declare.
    """
    config_dir = posixpath.dirname(path)
    if _PLAYWRIGHT.search(path):
        dirs = (_relative_glob(config_dir, m.group(1)) for m in _TEST_DIR.finditer(text))
        return [(f"{d}/**", E2E) for d in dirs if d]
    if _CYPRESS.search(path):
        return [(_relative_glob(config_dir, m.group(1)), E2E) for m in _SPEC_PATTERN.finditer(text)]
    runner = _RUNNER.search(path)
    label = MARKER_WORDS.get(runner.group(1).replace("-", "").lower()) if runner else None
    if label is None:
        return []
    pairs = []
    for listing in _GLOB_LISTS.finditer(text):
        for item in _STRING.finditer(listing.group(1)):
            glob = _relative_glob(config_dir, item.group(1))
            pairs.append((glob if "*" in glob else f"{glob}/**", label))
    return pairs


def _csproj_signals(text: str) -> tuple[tuple[str, int, str], ...]:
    """Read project-level evidence from a .NET test project file.

    Args:
        text: ``.csproj`` content.

    Returns:
        ``(label, weight, name)`` tuples.
    """
    return tuple(
        (label, weight, "test project references")
        for label, weight, pattern in _CSPROJ_SIGNALS
        if pattern.search(text)
    )


def _conftest_signals(text: str) -> tuple[tuple[str, int, str], ...]:
    """Read fixture-level evidence from a ``conftest.py`` (indirect, so weight 1).

    Args:
        text: ``conftest.py`` content.

    Returns:
        ``(label, 1, name)`` tuples, one per label.
    """
    labels = {s.label for s in CONTENT_SIGNALS if s.applies("python") and s.pattern.search(text)}
    if any(not f.families or "python" in f.families for f in FAKE_TECHS if f.pattern.search(text)):
        labels.add(INTEGRATION)
    return tuple((label, 1, "conftest fixtures") for label in sorted(labels))


def collect_hints(snap: RepoSnapshot) -> RepoHints:
    """Derive classification hints from runner configs, test projects and fixtures.

    Args:
        snap: Repository snapshot.

    Returns:
        The hints.
    """
    declared: list[tuple[re.Pattern[str], str]] = []
    dir_signals: dict[str, tuple[tuple[str, int, str], ...]] = {}
    test_dirs: set[str] = set()
    for entry in snap.files:
        path = entry.path
        name = path.rsplit("/", 1)[-1]
        folder = posixpath.dirname(path)
        if name.endswith(".csproj") or name == "Directory.Build.props":
            text = snap.read(path)
            if _CSPROJ_TEST.search(text):
                test_dirs.add(folder)
                signals = _csproj_signals(text)
                if signals:
                    dir_signals[folder] = dir_signals.get(folder, ()) + signals
        elif name == "conftest.py":
            signals = _conftest_signals(snap.read(path))
            if signals:
                dir_signals[folder] = dir_signals.get(folder, ()) + signals
        elif _PLAYWRIGHT.search(path) or _CYPRESS.search(path) or _RUNNER.search(path):
            for glob, label in _declared_globs(path, snap.read(path)):
                for expanded in _expand_braces(glob.lstrip("/")):
                    if expanded and not expanded.startswith("**"):
                        declared.append((compile_glob(expanded, anchored=True), label))
    return RepoHints(tuple(declared), MappingProxyType(dir_signals), frozenset(test_dirs))


def is_testish(path: str) -> bool:
    """Tell whether a path lies in test, fixture or mock territory.

    Args:
        path: POSIX path.

    Returns:
        ``True`` when a directory word marks it as test material.
    """
    return any(not _TESTISH.isdisjoint(words(part)) for part in path.split("/")[:-1])


def production_databases(snap: RepoSnapshot) -> frozenset[str]:
    """List database technologies named by production manifests and compose files.

    Args:
        snap: Repository snapshot.

    Returns:
        Technologies such as ``postgres``, ``sqlite`` or ``mongodb``.
    """
    found: set[str] = set()
    for entry in snap.files:
        if not _MANIFEST.search(entry.path) or is_testish(entry.path):
            continue
        text = snap.read(entry.path)
        found.update(name for name, pattern in PROD_DB_PATTERNS.items() if pattern.search(text))
    return frozenset(found)


def deployable_units(snap: RepoSnapshot) -> ModuleMap:
    """Fallback modules: non-root directories holding a Dockerfile and a build manifest.

    Args:
        snap: Repository snapshot.

    Returns:
        A module map (empty when nothing qualifies).
    """
    dockerfiles: set[str] = set()
    manifests: set[str] = set()
    for entry in snap.files:
        folder, _, name = entry.path.rpartition("/")
        if name == "Dockerfile" or name.startswith("Dockerfile."):
            dockerfiles.add(folder)
        elif _BUILD_MANIFEST.match(name):
            manifests.add(folder)
    roots = sorted(d for d in dockerfiles & manifests if d and not is_testish(d + "/x"))
    tails = [r.rsplit("/", 1)[-1] for r in roots]
    names = {r: (t if tails.count(t) == 1 else r) for r, t in zip(roots, tails, strict=True)}
    return ModuleMap(MappingProxyType({names[r]: (r,) for r in roots}))


def repo_age_years(git: GitRunner | None, now: datetime) -> float | None:
    """Age of the repository from its root commit(s).

    Args:
        git: Git runner, or ``None``.
        now: Injected clock.

    Returns:
        Years since the oldest root commit, or ``None`` without usable history.
    """
    if git is None:
        return None
    try:
        out = git(["log", "--max-parents=0", "--format=%ct", "HEAD"])
    except GitError:
        return None
    stamps = [int(token) for token in out.split() if token.isdigit()]
    if not stamps:
        return None
    return max(0.0, (now.timestamp() - min(stamps)) / SECONDS_PER_YEAR)


_BULK_IMPORT = re.compile(
    r"(?i)\b(?:import(?:ed|ing|s)?|migrat(?:e|ed|es|ing|ion)|legacy|port(?:ed|ing)\s+from"
    r"|mov(?:e|ed|ing)\s+(?:from|over)|cop(?:y|ied)\s+from|code\s+drop)\b"
)


def bulk_import_subject(git: GitRunner | None) -> str | None:
    """Name a root commit that brought existing code in at once ("Import X from the old server").

    History that starts with such a commit makes a young repository look like new code
    although the code is older (plugin heuristic: the root commit's subject).

    Args:
        git: Git runner, or ``None``.

    Returns:
        The stripped subject of the first matching root commit, or ``None``.
    """
    if git is None:
        return None
    try:
        out = git(["log", "--max-parents=0", "--format=%s", "HEAD"])
    except GitError:
        return None
    return next((line.strip() for line in out.splitlines() if _BULK_IMPORT.search(line)), None)

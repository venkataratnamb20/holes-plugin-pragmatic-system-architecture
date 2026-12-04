r"""Scanner vocabulary shared by every security check: one prepared source text and hits.

A :class:`Source` is built once per scanned text (:func:`make_source`) and handed to
every check. It carries the text split into lines, an ASCII-lowercased copy for cheap
needle prefiltering, the *kinds* of the file (``python``, ``js``, ``ci``, ``env``...) that
decide which rules apply, and the *path context* (``test``, ``fixture``, ``example``,
``dev``, ``docs``, ``allowlist``) that lowers the confidence of noisy rules.

Checks never build findings themselves; they yield :class:`Hit` records that the engine
turns into findings through ``Rule.at`` (so evidence is always redacted in one place).

Book Step 8: the scanner reports *where* a vulnerability lives; the context below keeps
example and test material from drowning real problems.

Examples:
    >>> src = make_source("app/config.py", "DEBUG = True\n")
    >>> sorted(src.kinds), src.line(1)
    (['python'], 'DEBUG = True')
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from pragmatic_arch.core.fs import detect_language
from pragmatic_arch.core.globs import normalise
from pragmatic_arch.core.model import Severity

Precision = Literal["H", "M", "L"]
"""Rule precision tier: H blocks in hooks, M warns, L is report-only."""

PRECISIONS: tuple[Precision, ...] = ("H", "M", "L")
"""Every precision tier, most precise first."""

PRECISION_RANK: dict[str, int] = {"H": 3, "M": 2, "L": 1}
"""Numeric rank per precision tier (higher is more precise)."""

MAX_LINE_CHARS = 4000
"""Regexes never see more than this many characters at once (ReDoS defence)."""

WINDOW_OVERLAP = 256
"""Overlap between consecutive windows of an over-long line."""

MAX_WINDOWS = 64
"""Windows examined per over-long line; the rest of a minified line is ignored."""

MAX_SCAN_CHARS = 2_000_000
"""Texts are truncated to this many characters before scanning."""

_LANGUAGE_KINDS: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "javascript": ("js",),
    "typescript": ("js",),
    "java": ("java",),
    "kotlin": ("kotlin", "java"),
    "csharp": ("csharp",),
    "go": ("go",),
    "ruby": ("ruby",),
    "php": ("php",),
    "sql": ("sql",),
    "yaml": ("yaml",),
    "json": ("json",),
    "xml": ("xml",),
    "hcl": ("hcl",),
    "dockerfile": ("dockerfile",),
    "shell": ("shell",),
    "toml": ("config",),
    "markdown": ("docs",),
}
_EXTENSION_KINDS: dict[str, tuple[str, ...]] = {
    ".html": ("html",),
    ".htm": ("html",),
    ".jinja": ("html",),
    ".jinja2": ("html",),
    ".j2": ("html",),
    ".njk": ("html",),
    ".hbs": ("html",),
    ".ejs": ("html",),
    ".cshtml": ("html", "csharp"),
    ".razor": ("html", "csharp"),
    ".jsp": ("html", "java"),
    ".erb": ("html",),
    ".twig": ("html",),
    ".mustache": ("html",),
    ".vue": ("html", "js"),
    ".svelte": ("html", "js"),
    ".properties": ("config",),
    ".ini": ("config",),
    ".cfg": ("config",),
    ".conf": ("config",),
    ".bicep": ("bicep",),
    ".prisma": ("prisma",),
    ".rst": ("docs",),
}
_LOCKFILES = frozenset(
    {
        "package-lock.json",
        "npm-shrinkwrap.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lock",
        "poetry.lock",
        "pipfile.lock",
        "uv.lock",
        "pdm.lock",
        "composer.lock",
        "gemfile.lock",
        "cargo.lock",
        "go.sum",
        "packages.lock.json",
    }
)
_GENERATED = re.compile(r"\.(?:min\.(?:js|css)|map|svg|lock)$")
_REQUIREMENTS = re.compile(r"^(?:requirements|constraints)[\w.-]*\.(?:txt|in)$|\.pip$")
_ENV_FILE = re.compile(r"^\.env(?:\.[\w.-]+)?$|\.env$")
_CI_FILES = frozenset(
    {
        ".gitlab-ci.yml",
        "jenkinsfile",
        "bitbucket-pipelines.yml",
        ".travis.yml",
        "cloudbuild.yaml",
        "cloudbuild.yml",
        ".drone.yml",
        "appveyor.yml",
    }
)
_COMPOSE = re.compile(r"^(?:docker-)?compose[\w.-]*\.ya?ml$")
_PACKAGE_CONFIG = frozenset({".npmrc", ".yarnrc", ".yarnrc.yml", "pip.conf", "pip.ini", ".pypirc"})

_TEST_DIRS = frozenset({"test", "tests", "__tests__", "spec", "specs", "testing", "e2e"})
_TEST_FILE = re.compile(
    r"^(?:test_.*\.py|.*_test\.(?:py|go)|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?"
    r"|.*tests?\.(?:java|kt|cs))$"
)
_FIXTURE_DIRS = frozenset(
    {"fixtures", "fixture", "testdata", "test-data", "__fixtures__", "mocks", "__mocks__", "stubs"}
)
_ALLOWLIST_DIRS = frozenset({"fixtures", "testdata"})
_EXAMPLE_DIRS = frozenset({"examples", "example", "samples", "sample", "demo", "demos"})
_EXAMPLE_NAME = re.compile(
    r"\.(?:example|sample|template|tmpl|dist|defaults)$|^(?:example|sample)\.|\.(?:example|sample)\."
)
_DEV_DIRS = frozenset({".devcontainer", "dev", "local"})
_DEV_NAME = re.compile(
    r"^(?:dev|development|local|local_settings|settings_dev|settings_local)\.\w+$"
    r"|[._-](?:dev|development|local)\."
)

_COMMENT_PREFIXES: dict[str, tuple[str, ...]] = {
    "python": ("#",),
    "yaml": ("#",),
    "shell": ("#",),
    "dockerfile": ("#",),
    "env": ("#",),
    "requirements": ("#",),
    "config": ("#", ";"),
    "hcl": ("#", "//", "/*", "*"),
    "js": ("//", "/*", "*"),
    "java": ("//", "/*", "*"),
    "csharp": ("//", "/*", "*"),
    "go": ("//", "/*", "*"),
    "sql": ("--", "/*"),
    "html": ("<!--", "{#", "@*"),
    "prisma": ("//",),
    "bicep": ("//",),
}


def file_kinds(path: str) -> frozenset[str]:
    """Classify a file into the kinds rules are written for (total function).

    Args:
        path: Repository-relative (or absolute) path in POSIX or Windows form.

    Returns:
        Kinds such as ``{"python"}`` or ``{"yaml", "ci"}``; lockfiles, minified bundles
        and source maps get no kind (never scanned); unknown text files get ``{"text"}``.

    Examples:
        >>> sorted(file_kinds(".github/workflows/ci.yml"))
        ['ci', 'yaml']
    """
    rel = normalise(path)
    name = rel.rsplit("/", 1)[-1].lower()
    if name in _LOCKFILES or _GENERATED.search(name):
        return frozenset()
    kinds = set(_LANGUAGE_KINDS.get(detect_language(rel), ()))
    suffix = name[name.rfind(".") :] if "." in name else ""
    kinds.update(_EXTENSION_KINDS.get(suffix, ()))
    if _REQUIREMENTS.search(name):
        kinds.add("requirements")
    if _ENV_FILE.search(name):
        kinds.update(("env", "config"))
    if name in _PACKAGE_CONFIG:
        kinds.add("config")
    lowered = "/" + rel.lower()
    in_workflows = "/.github/workflows/" in lowered and "yaml" in kinds
    circle = lowered.endswith("/.circleci/config.yml")
    if in_workflows or circle or name in _CI_FILES or name.startswith("azure-pipelines"):
        kinds.add("ci")
    if _COMPOSE.match(name):
        kinds.add("compose")
    if name in {"makefile", "gnumakefile"}:
        kinds.add("shell")
    return frozenset(kinds or {"text"})


def path_context(path: str) -> frozenset[str]:
    """Describe where a file sits: tests, fixtures, examples, dev setups or docs.

    ``allowlist`` marks the secret-deny allowlist of SPEC v1.1 section C.5
    (``.env.example``, ``*.sample``, ``**/fixtures/**``, ``**/testdata/**``).

    Args:
        path: Repository-relative path.

    Returns:
        Zero or more of ``test``, ``fixture``, ``example``, ``dev``, ``docs``,
        ``allowlist``.

    Examples:
        >>> sorted(path_context("tests/fixtures/keys.py"))
        ['allowlist', 'fixture', 'test']
    """
    parts = normalise(path).lower().split("/")
    name, dirs = parts[-1], frozenset(parts[:-1])
    context: set[str] = set()
    if dirs & _TEST_DIRS or _TEST_FILE.match(name):
        context.add("test")
    if dirs & _FIXTURE_DIRS:
        context.add("fixture")
    if dirs & _EXAMPLE_DIRS or _EXAMPLE_NAME.search(name):
        context.add("example")
    if dirs & _DEV_DIRS or _DEV_NAME.search(name) or _COMPOSE.match(name):
        context.add("dev")
    if dirs & {"docs", "doc"} or name.endswith((".md", ".rst", ".markdown", ".mdx")):
        context.add("docs")
    if dirs & _ALLOWLIST_DIRS or name == ".env.example" or name.endswith(".sample"):
        context.add("allowlist")
    return frozenset(context)


_ASCII_LOWER = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def ascii_lower(text: str) -> str:
    r"""Lowercase text without ever changing its length (offsets stay aligned).

    Args:
        text: Any text.

    Returns:
        ``text.lower()`` when that preserves the length, else an ASCII-only lowering.

    Examples:
        >>> len(ascii_lower("\u0130x")) == len("\u0130x")
        True
    """
    lowered = text.lower()
    if len(lowered) == len(text):
        return lowered
    return text.translate(_ASCII_LOWER)


@dataclass(frozen=True)
class Source:
    r"""One text prepared for scanning.

    Attributes:
        path: Normalised POSIX path (used in findings).
        text: Text (truncated to :data:`MAX_SCAN_CHARS`).
        lower: ASCII-lowercased ``text`` with identical offsets.
        lines: ``text`` split on ``\n`` (a trailing ``\r`` is removed per line).
        kinds: File kinds from :func:`file_kinds`.
        context: Path context from :func:`path_context`.
        starts: Offset of the first character of each line.
    """

    path: str
    text: str
    lower: str
    lines: tuple[str, ...]
    kinds: frozenset[str]
    context: frozenset[str]
    starts: tuple[int, ...] = field(repr=False)

    def line(self, number: int) -> str:
        """Return one 1-based line (empty when out of range).

        Args:
            number: 1-based line number.

        Returns:
            The line text.
        """
        return self.lines[number - 1] if 1 <= number <= len(self.lines) else ""

    def line_at(self, offset: int) -> int:
        """Map a character offset to its 1-based line number.

        Args:
            offset: Offset into :attr:`text` (negative offsets map to line 1).

        Returns:
            The line number.
        """
        return bisect.bisect_right(self.starts, max(offset, 0))

    def has_any(self, needles: tuple[str, ...]) -> bool:
        """Tell whether any lowercase needle occurs in the text.

        Args:
            needles: Lowercase substrings.

        Returns:
            ``True`` when one occurs (or ``needles`` is empty).
        """
        return not needles or any(needle in self.lower for needle in needles)

    def lines_with(self, needles: tuple[str, ...]) -> list[int]:
        """List the lines containing any needle, each once, in ascending order.

        Each needle is located with ``str.find`` and the search resumes at the next
        line, so the cost is proportional to the number of matching lines.

        Args:
            needles: Lowercase substrings (empty means every line).

        Returns:
            Sorted 1-based line numbers.
        """
        if not needles:
            return list(range(1, len(self.lines) + 1))
        found: set[int] = set()
        for needle in needles:
            index = self.lower.find(needle)
            while index != -1:
                number = self.line_at(index)
                found.add(number)
                if number >= len(self.starts):
                    break
                index = self.lower.find(needle, self.starts[number])
        return sorted(found)

    def is_comment(self, number: int) -> bool:
        """Tell whether a line is a whole-line comment in any of the file's kinds.

        Args:
            number: 1-based line number.

        Returns:
            ``True`` for comment-only lines.
        """
        stripped = self.line(number).lstrip()
        prefixes = tuple(p for kind in self.kinds for p in _COMMENT_PREFIXES.get(kind, ()))
        return bool(prefixes) and stripped.startswith(prefixes)


def make_source(path: str, text: str) -> Source:
    """Prepare a text for scanning.

    Args:
        path: File path (repository-relative preferred).
        text: File content.

    Returns:
        The prepared source.
    """
    body = text[:MAX_SCAN_CHARS]
    raw_lines = body.split("\n")
    lines = tuple(line.removesuffix("\r") for line in raw_lines)
    starts = [0]
    for raw in raw_lines[:-1]:
        starts.append(starts[-1] + len(raw) + 1)
    rel = normalise(path)
    return Source(
        path=rel,
        text=body,
        lower=ascii_lower(body),
        lines=lines,
        kinds=file_kinds(rel),
        context=path_context(rel),
        starts=tuple(starts),
    )


def windows(line: str) -> Iterator[tuple[int, str]]:
    """Cut an over-long line into overlapping, bounded windows.

    Args:
        line: One line of text.

    Yields:
        ``(offset, window)`` pairs; a short line is a single window at offset 0.

    Examples:
        >>> [offset for offset, _ in windows("x" * 9000)]
        [0, 3744, 7488]
    """
    if len(line) <= MAX_LINE_CHARS:
        yield 0, line
        return
    step = MAX_LINE_CHARS - WINDOW_OVERLAP
    for start in range(0, min(len(line), MAX_WINDOWS * step), step):
        yield start, line[start : start + MAX_LINE_CHARS]


SNIPPET_CHARS = 240
"""Lines up to this length are used whole as evidence."""

MASK_MARGIN = 600
"""Characters around a match that are masked before a snippet is cut from a long line."""


def evidence_window(line: str, span: tuple[int, int]) -> tuple[str, tuple[int, int]]:
    """Bound the region of a long line that is masked and shown as evidence.

    The region extends :data:`MASK_MARGIN` characters on both sides of the match, so any
    secret short enough to be recognised lies wholly inside it whenever it reaches the
    snippet that is finally cut (secrets are at most a few hundred characters long).

    Args:
        line: The full line.
        span: Match offsets within the line.

    Returns:
        ``(region, span relative to the region)``.
    """
    if len(line) <= SNIPPET_CHARS:
        return line, span
    left = max(0, span[0] - MASK_MARGIN)
    region = line[left : max(span[1], span[0]) + MASK_MARGIN]
    return region, (span[0] - left, max(span[1], span[0]) - left)


def snippet(line: str, span: tuple[int, int] = (0, 0)) -> str:
    """Cut a readable evidence snippet around a match (whole line when short).

    Args:
        line: The (already masked) line or region.
        span: Match offsets within ``line``.

    Returns:
        The stripped line, or about 240 characters around the match.
    """
    if len(line) <= SNIPPET_CHARS:
        return line.strip()
    start, end = span
    return line[max(0, start - 80) : max(end, start) + 160].strip()


@dataclass(frozen=True)
class Hit:
    """One raw match produced by a check, before it becomes a finding.

    Attributes:
        rule_id: Id of the rule that matched.
        line: 1-based line number.
        span: ``(start, end)`` of the match within the line; the engine cuts the
            evidence around it after masking secrets on the whole line.
        key: Disambiguator for several hits of one rule in one file.
        message: Specific message replacing the rule's default one.
        severity: Severity replacing the rule's default one.
        precision: Precision of this particular hit (defaults to the rule's).
    """

    rule_id: str
    line: int
    span: tuple[int, int] = (0, 0)
    key: str = ""
    message: str | None = None
    severity: Severity | None = None
    precision: Precision | None = None

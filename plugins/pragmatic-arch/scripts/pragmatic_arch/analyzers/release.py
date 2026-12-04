"""Release analyzer (Book Step 5): pipelines, automation level, rollout strategy, migrations, flags.

What it reports:

* ``REL-NO-CI`` when a repository with source code has no CI/CD configuration at all
  (GitHub Actions, GitLab CI, Azure Pipelines, Jenkins, CircleCI, Bitbucket Pipelines,
  Argo CD and a few other hosted CI systems are recognised).
* ``REL-RED-BUILD-ALLOWED`` when a test job or step may fail without failing the build
  (``continue-on-error: true``, ``allow_failure: true``, ``continueOnError: true`` or a test
  command followed by ``|| true``).
* ``REL-CI-NO-TESTS`` (plugin addition) when pipelines exist, the repository has tests,
  but no pipeline appears to run them.
* ``REL-BREAKING-MIGRATION`` for one-step, backward-incompatible schema changes (drop,
  rename, retype, tighten to NOT NULL) in raw SQL (incl. Flyway, Prisma, Liquibase SQL),
  Alembic, Django, Rails, EF Core / FluentMigrator, Knex / Sequelize / TypeORM / Laravel and
  Liquibase XML/YAML changelogs. Down/rollback sections and comments are ignored.
* ``REL-STALE-FLAG`` (plugin threshold ``stale_flag_days``) for feature-flag keys that have
  lived in the code longer than the threshold.

Metrics (``core.metrics.ReleaseMetrics``): ``ci_systems``, ``deploy_strategy`` (``basic``,
``rolling``, ``blue-green``, ``canary`` or ``None``), ``automation``
(``continuous-deployment``, ``continuous-delivery``, ``manual`` or ``unknown``) with
``automation_evidence`` (``path:line`` strings), and ``partial`` when the deadline hit.

Hook helper: :func:`lint_migration` is pure and fast, and returns nothing for paths that
are not migrations (Book Step 5, parallel change / expand-contract).

The detectors are data-driven registries of regular expressions (Strategy + Registry);
YAML is read line by line with indentation blocks, never parsed, so the analyzer stays
stdlib-only and tolerant of templated files.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import MappingProxyType

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import Commit, GitError, GitRunner
from pragmatic_arch.core.globs import normalise
from pragmatic_arch.core.metrics import ReleaseMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import evidence_at, line_index, tokens

__all__ = [
    "ANALYZER",
    "AUTOMATION_LEVELS",
    "BREAKING_MIGRATION",
    "CI_NO_TESTS",
    "NO_CI",
    "RED_BUILD",
    "STALE_FLAG",
    "STRATEGIES",
    "Automation",
    "CiFile",
    "MigrationOp",
    "StrategyDetection",
    "ci_system",
    "classify_automation",
    "detect_deploy_strategy",
    "flag_references",
    "is_migration_path",
    "is_test_path",
    "lint_migration",
    "migration_ops",
    "pipeline_automation",
    "red_build_findings",
    "run",
    "split_actions",
    "stale_flag_findings",
]

# --------------------------------------------------------------------------- rules

NO_CI = Rule(
    "REL-NO-CI",
    "no-ci",
    Severity.MEDIUM,
    5,
    "No CI/CD pipeline configuration was found, so builds, tests and deploys rely on "
    "people running them by hand.",
    "Add a pipeline that builds and tests every push to the trunk and keep it green; "
    "then automate deployment step by step (continuous deploys to staging first, then "
    "continuous delivery or deployment to production).",
)
BREAKING_MIGRATION = Rule(
    "REL-BREAKING-MIGRATION",
    "breaking-migration",
    Severity.HIGH,
    5,
    "A migration makes a backward-incompatible schema change in a single step.",
    "Ship it as a parallel change (expand/contract) so neighbouring versions stay "
    "compatible: expand first, move writes and reads, and contract only when no running "
    "version needs the old shape; back up before the irreversible step and plan a rollback "
    "for each step.",
)
STALE_FLAG = Rule(
    "REL-STALE-FLAG",
    "stale-feature-flag",
    Severity.LOW,
    5,
    "A feature flag has stayed in the code past the cleanup threshold.",
    "Keep a flag register with an owner and a removal date for every flag; once a flag is "
    "fully rolled out or abandoned, delete it together with the dead code path.",
    confidence="medium",
    added=True,
)
RED_BUILD = Rule(
    "REL-RED-BUILD-ALLOWED",
    "no-ci",
    Severity.MEDIUM,
    5,
    "A CI test job is allowed to fail without failing the build.",
    "Let failing tests fail the pipeline: remove continue-on-error/allow_failure (or the "
    "'|| true') from test jobs, and have whoever sees the build red fix it right away so "
    "the trunk always stays deployable.",
)
CI_NO_TESTS = Rule(
    "REL-CI-NO-TESTS",
    "no-ci",
    Severity.MEDIUM,
    6,
    "CI pipelines exist and the repository has tests, but no pipeline appears to run them.",
    "Run the unit and integration tests on every push and pull request (shift-left) so a "
    "change cannot reach a deploy without passing them.",
    confidence="medium",
    added=True,
)

DEFAULT_STALE_FLAG_DAYS = 90.0
"""Plugin default for ``stale_flag_days`` (the book gives no number)."""

AUTOMATION_LEVELS: tuple[str, ...] = (
    "continuous-deployment",
    "continuous-delivery",
    "manual",
    "unknown",
)
"""Values of the ``automation`` metric, most automated first."""

STRATEGIES: tuple[str, ...] = ("basic", "rolling", "blue-green", "canary")
"""Values of the ``deploy_strategy`` metric, least to most sophisticated."""

_CD, _DELIVERY, _STAGING = "continuous-deployment", "continuous-delivery", "staging"
_MAX_EVIDENCE = 12
_MAX_PICKAXE = 25
_SECONDS_PER_DAY = 86_400

_CODE_LANGUAGES = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "ruby", "php"}
)

# --------------------------------------------------------------------------- paths

_TEST_DIRS = frozenset(
    {
        "test",
        "tests",
        "__tests__",
        "spec",
        "specs",
        "e2e",
        "fixtures",
        "fixture",
        "__fixtures__",
        "testdata",
        "test-data",
        "testing",
    }
)
_TEST_NAME = re.compile(
    r"(?:^test_[^/]*\.py$|_test\.\w+$|\.(?:test|spec)\.\w+$|Tests?\.(?:cs|java|kt)$"
    r"|_spec\.rb$|IT\.java$)"
)


def is_test_path(path: str) -> bool:
    """Tell whether a path belongs to tests or test fixtures.

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` for files under test/fixture directories (including .NET ``*.Tests``
        projects) and for test-named files.

    Examples:
        >>> is_test_path("tests/unit/test_a.py"), is_test_path("src/app.py")
        (True, False)
    """
    parts = normalise(path).split("/")
    for segment in parts[:-1]:
        lowered = segment.lower()
        if lowered in _TEST_DIRS or lowered.endswith(("tests", ".test")):
            return True
    return bool(_TEST_NAME.search(parts[-1]))


_MIGRATION_DIRS = frozenset({"migrations", "migration", "migrate", "changelog", "changelogs"})
_MIGRATION_EXTENSIONS = frozenset(
    {
        ".sql",
        ".py",
        ".rb",
        ".cs",
        ".js",
        ".ts",
        ".mjs",
        ".cjs",
        ".php",
        ".xml",
        ".yaml",
        ".yml",
        ".json",
    }
)
_FLYWAY_VERSIONED = re.compile(r"^V\d[\w.]*__\w[^/]*\.sql$")
_NOT_A_MIGRATION = re.compile(
    r"(?:\.Designer\.cs|ModelSnapshot\.cs|^__init__\.py|^env\.py|(?:^|[._])down\.sql"
    r"|^U\d[\w.]*__\w[^/]*\.sql)$",
    re.IGNORECASE,
)


def is_migration_path(path: str) -> bool:
    """Tell whether a path looks like a schema migration (and is not a test fixture).

    Recognises ``migrations/``, ``migration/``, ``db/migrate/``, ``alembic/``, EF Core
    ``Migrations/`` (without designer/snapshot files), Prisma ``migrations/*/migration.sql``,
    Flyway ``V*__*.sql``, and Liquibase changelogs; skips down/undo scripts.

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` when :func:`lint_migration` should inspect the file.

    Examples:
        >>> is_migration_path("db/migrate/20240101_drop.rb"), is_migration_path("app.py")
        (True, False)
    """
    rel = normalise(path)
    parts = rel.split("/")
    name = parts[-1]
    suffix = name[name.rfind(".") :].lower() if "." in name else ""
    if suffix not in _MIGRATION_EXTENSIONS or _NOT_A_MIGRATION.search(name):
        return False
    if is_test_path(rel):
        return False
    if _FLYWAY_VERSIONED.match(name):
        return True
    dirs = {segment.lower() for segment in parts[:-1]}
    if dirs & _MIGRATION_DIRS or "alembic" in dirs:
        return True
    return suffix in {".xml", ".yaml", ".yml", ".json", ".sql"} and "changelog" in name.lower()


# --------------------------------------------------------------------------- text prep


def _blank(chars: list[str], start: int, end: int) -> None:
    """Replace a region with spaces, keeping newlines so offsets and lines survive.

    Args:
        chars: Text as a mutable character list (modified in place).
        start: First offset to blank.
        end: Offset after the last character to blank.
    """
    for i in range(max(start, 0), min(end, len(chars))):
        if chars[i] != "\n":
            chars[i] = " "


def _match_end(text: str, start: int, opener: str, closer: str, limit: int = 200_000) -> int:
    """Find the end of a balanced ``opener``/``closer`` region.

    Args:
        text: Text to scan.
        start: Offset from which the first ``opener`` is searched.
        opener: Opening character such as ``{`` or ``(``.
        closer: Matching closing character.
        limit: Maximum number of characters to scan.

    Returns:
        Offset just after the matching closer, or the scan limit / end of text when the
        region never closes.
    """
    first = text.find(opener, start, start + limit)
    if first < 0:
        return min(len(text), start + limit)
    depth = 0
    stop = min(len(text), first + limit)
    # A regex jumps between brackets, so long bracket-free stretches cost nothing.
    for bracket in _BRACKET_PAIRS[opener + closer].finditer(text, first, stop):
        depth += 1 if bracket.group() == opener else -1
        if depth == 0:
            return bracket.end()
    return stop


_BRACKET_PAIRS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {"{}": re.compile(r"[{}]"), "()": re.compile(r"[()]"), "[]": re.compile(r"[\[\]]")}
)


def _indent_block_end(text: str, line_start: int, indent: int) -> int:
    """Return where an indentation block ends (first later line indented at most ``indent``).

    Args:
        text: Full text.
        line_start: Offset of the block's header line.
        indent: Indentation width of the header line.

    Returns:
        Offset of the first line that closes the block, or ``len(text)``.
    """
    pos = text.find("\n", line_start)
    while pos != -1:
        nxt = text.find("\n", pos + 1)
        line = text[pos + 1 : nxt if nxt != -1 else len(text)]
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            return pos + 1
        pos = nxt
    return len(text)


_COMMENTS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "sql": re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL),
        "python": re.compile(r"(?m)^[ \t]*#[^\n]*"),
        "ruby": re.compile(r"(?m)^[ \t]*#[^\n]*"),
        "yaml": re.compile(r"(?m)^[ \t]*#[^\n]*"),
        "brace": re.compile(r"(?m)^[ \t]*(?://|#)[^\n]*|/\*.*?\*/", re.DOTALL),
        "xml": re.compile(r"<!--.*?-->", re.DOTALL),
        "json": re.compile(r"(?!x)x"),
    }
)
_SQL_DOWN = re.compile(
    r"(?im)^[ \t]*--[ \t]*(?:\+goose[ \t]+down|\+migrate[ \t]+down|migrate:down|//@undo)\b"
)
_PY_DOWN = re.compile(r"(?m)^(?P<ind>[ \t]*)def[ \t]+downgrade\b")
_PY_REVERSE_SQL = re.compile(r"\breverse_sql\s*=\s*")
_RB_DOWN = re.compile(r"(?m)^(?P<ind>[ \t]*)def[ \t]+(?:self\.)?down\b")
_BRACE_DOWN = re.compile(
    r"\bexports\.down\b|\bdown\s*:|\bfunction\s+down\s*\(|\basync\s+down\s*\("
    r"|\bvoid\s+Down\s*\(|\bdown\s*\([^)\n]*\)\s*(?::\s*[\w<>\[\], ]+)?\s*\{"
)
_XML_ROLLBACK = re.compile(r"<rollback\b.*?(?:/>|</rollback\s*>)", re.DOTALL | re.IGNORECASE)
_YAML_ROLLBACK = re.compile(r"(?m)^(?P<ind>[ \t]*)(?:-[ \t]*)?rollback[ \t]*:")
_JSON_ROLLBACK = re.compile(r"\"rollback\"\s*:\s*")


def _value_end(text: str, pos: int) -> int:
    """Return the end of a literal value starting at ``pos`` (string, list or call).

    Args:
        text: Source text.
        pos: Offset where the value begins.

    Returns:
        Offset just after the value.
    """
    head = text[pos : pos + 3]
    if head in ('"""', "'''"):
        close = text.find(head, pos + 3)
        return len(text) if close < 0 else close + 3
    char = text[pos : pos + 1]
    if char in ("[", "("):
        return _match_end(text, pos, char, "]" if char == "[" else ")")
    if char in ('"', "'"):
        close = text.find(char, pos + 1)
        line_end = text.find("\n", pos)
        candidates = [c for c in (close + 1 if close >= 0 else -1, line_end) if c >= 0]
        return min(candidates) if candidates else len(text)
    line_end = text.find("\n", pos)
    return len(text) if line_end < 0 else line_end


def _regions(
    matches: Iterable[re.Match[str]], end_of: Callable[[re.Match[str]], int]
) -> Iterator[tuple[int, int]]:
    """Turn region starts into ``(start, end)`` pairs, skipping starts already covered.

    Skipping nested or overlapping starts keeps the scan linear even when a file holds
    thousands of unterminated blocks.

    Args:
        matches: Region-start matches in text order.
        end_of: Computes where the region opened by a match ends.

    Yields:
        Non-overlapping ``(start, end)`` offsets.
    """
    covered = -1
    for match in matches:
        if match.start() >= covered:
            covered = max(end_of(match), match.end())
            yield match.start(), covered


def _sql_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield the down section of a SQL migration (goose, sql-migrate, dbmate, MyBatis).

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    down = _SQL_DOWN.search(text)
    if down:
        yield down.start(), len(text)


def _python_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield Alembic ``downgrade`` bodies and Django ``reverse_sql`` values.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    yield from _regions(
        _PY_DOWN.finditer(text), lambda m: _indent_block_end(text, m.start(), len(m["ind"]))
    )
    yield from _regions(_PY_REVERSE_SQL.finditer(text), lambda m: _value_end(text, m.end()))


def _ruby_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield Rails ``def down`` bodies.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    yield from _regions(_RB_DOWN.finditer(text), lambda m: _ruby_end(text, m))


def _ruby_end(text: str, match: re.Match[str]) -> int:
    """Return the end of a Ruby method opened by ``match`` (its ``end`` at the same indent).

    Args:
        text: Comment-blanked text.
        match: ``def down`` match with an ``ind`` group.

    Returns:
        Offset after ``end``, or ``len(text)`` when it is missing.
    """
    close = re.compile(rf"(?m)^{re.escape(match['ind'])}end\b").search(text, match.end())
    return close.end() if close else len(text)


def _brace_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield ``down`` method bodies of EF Core, Knex, Sequelize, TypeORM and Laravel.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    yield from _regions(_BRACE_DOWN.finditer(text), lambda m: _match_end(text, m.start(), "{", "}"))


def _xml_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield Liquibase XML ``<rollback>`` elements.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    for match in _XML_ROLLBACK.finditer(text):
        yield match.start(), match.end()


def _yaml_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield Liquibase YAML ``rollback:`` blocks.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    yield from _regions(
        _YAML_ROLLBACK.finditer(text), lambda m: _indent_block_end(text, m.start(), len(m["ind"]))
    )


def _json_down(text: str) -> Iterator[tuple[int, int]]:
    """Yield Liquibase JSON ``"rollback"`` values.

    Args:
        text: Comment-blanked text.

    Yields:
        ``(start, end)`` offsets.
    """
    yield from _regions(_JSON_ROLLBACK.finditer(text), lambda m: _json_value_end(text, m.end()))


def _json_value_end(text: str, pos: int) -> int:
    """Return the end of the JSON object or array starting at ``pos``.

    Args:
        text: Changelog text.
        pos: Offset of the value.

    Returns:
        Offset after the balanced value (or the scan limit).
    """
    opener = "[" if text[pos : pos + 1] == "[" else "{"
    return _match_end(text, pos, opener, "]" if opener == "[" else "}")


_DOWN_FINDERS: Mapping[str, Callable[[str], Iterator[tuple[int, int]]]] = MappingProxyType(
    {
        "sql": _sql_down,
        "python": _python_down,
        "ruby": _ruby_down,
        "brace": _brace_down,
        "xml": _xml_down,
        "yaml": _yaml_down,
        "json": _json_down,
    }
)
"""Down/rollback region finder per dialect family (Registry)."""


_FAMILIES: Mapping[str, str] = MappingProxyType(
    {
        ".sql": "sql",
        ".py": "python",
        ".rb": "ruby",
        ".cs": "brace",
        ".js": "brace",
        ".ts": "brace",
        ".mjs": "brace",
        ".cjs": "brace",
        ".php": "brace",
        ".xml": "xml",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
    }
)


def _family(path: str) -> str:
    """Return the dialect family of a migration path.

    Args:
        path: Migration path (already accepted by :func:`is_migration_path`).

    Returns:
        A key of :data:`_COMMENTS`.
    """
    name = path.rsplit("/", 1)[-1]
    return _FAMILIES[name[name.rfind(".") :].lower()]


def _prepare(family: str, text: str) -> str:
    """Blank comments and down/rollback sections, preserving every offset.

    Args:
        family: Dialect family.
        text: Original migration text.

    Returns:
        Text of the same length where ignored regions are spaces.
    """
    chars = list(text)
    for match in _COMMENTS[family].finditer(text):
        _blank(chars, match.start(), match.end())
    # SQL down markers (``-- +goose Down``) are comments themselves: search the original.
    source = text if family == "sql" else "".join(chars)
    for start, end in _DOWN_FINDERS[family](source):
        _blank(chars, start, end)
    return "".join(chars)


# --------------------------------------------------------------------------- SQL


@dataclass(frozen=True)
class MigrationOp:
    """One backward-incompatible operation found in a migration.

    Attributes:
        kind: ``drop-column``, ``drop-table``, ``rename-column``, ``rename-table``,
            ``change-type``, ``set-not-null``, ``add-not-null`` or ``alter-field``.
        offset: Character offset of the operation in the migration text.
        target: Best-effort ``table.column`` (or table) name, ``?`` when unknown.
    """

    kind: str
    offset: int
    target: str


_IDENT = r"""(?:"[^"\n]{1,128}"|`[^`\n]{1,128}`|\[[^\]\n]{1,128}\]|[A-Za-z_][\w$#]*)"""
_QIDENT = rf"{_IDENT}(?:\s*\.\s*{_IDENT}){{0,2}}"
_I = re.IGNORECASE
_CREATE_TABLE = re.compile(
    rf"\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+"
    rf"(?:IF\s+NOT\s+EXISTS\s+)?(?P<table>{_QIDENT})",
    _I,
)
_ALTER_TABLE = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(?P<table>{_QIDENT})", _I
)
_DROP_TABLE = re.compile(rf"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?P<table>{_QIDENT})", _I)
_RENAME_TABLE_STMT = re.compile(rf"\bRENAME\s+TABLE\s+(?P<table>{_QIDENT})\s+TO\b", _I)
_SP_RENAME = re.compile(r"\bsp_rename\b(?P<args>[^\n;]{0,300})", _I)
_STATEMENT_STOP = (
    r";|\n[ \t]*\n|\n[ \t]*(?:CREATE|INSERT|UPDATE|DELETE|GO|EXEC|EXECUTE|COMMIT|BEGIN|SELECT"
    r"|DECLARE|PRINT|ALTER[ \t]+(?:TABLE|INDEX|VIEW|SEQUENCE|TYPE|DATABASE|SCHEMA)"
    r"|DROP[ \t]+(?:TABLE|INDEX|VIEW|SEQUENCE|TYPE|SCHEMA|PROCEDURE|FUNCTION|TRIGGER))\b"
)
_SQL_STOP = re.compile(_STATEMENT_STOP, _I)
_TRIPLE_QUOTES = r'"""' + "|" + r"'''"
_HOST_STOPS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        quote: re.compile(f"{_STATEMENT_STOP}|{re.escape(quote) if quote else _TRIPLE_QUOTES}", _I)
        for quote in ("'", '"', "`", "")
    }
)
"""Statement terminators for SQL embedded in a string opened by the given quote."""
_MAX_STATEMENT = 4000

_A_DROP = re.compile(rf"DROP\s+(?P<column>COLUMN\s+)?(?:IF\s+EXISTS\s+)?(?P<name>{_IDENT})", _I)
_A_RENAME_TABLE = re.compile(r"RENAME\s+(?:TO|AS)\b", _I)
_A_RENAME_COLUMN = re.compile(rf"RENAME\s+(?:COLUMN\s+)?(?P<name>{_IDENT})\s+TO\s+{_IDENT}", _I)
_A_ALTER = re.compile(
    rf"ALTER\s+(?P<column>COLUMN\s+)?(?P<name>{_IDENT})\s+(?P<rest>\S.*)", _I | re.S
)
_A_MODIFY = re.compile(rf"MODIFY\s+(?:COLUMN\s+)?\(?\s*(?P<name>{_IDENT})", _I)
_A_CHANGE = re.compile(rf"CHANGE\s+(?:COLUMN\s+)?(?P<name>{_IDENT})\s+(?P<new>{_IDENT})", _I)
_A_ADD = re.compile(
    rf"ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>{_IDENT})(?P<rest>.*)", _I | re.S
)
_SET_TYPE = re.compile(r"(?:SET\s+DATA\s+)?TYPE\b", _I)
_SET_NOT_NULL = re.compile(r"SET\s+NOT\s+NULL\b", _I)
_OTHER_ALTER = re.compile(r"(?:SET|DROP|ADD|RESTART|RESET|OPTIONS)\b", _I)
_NOT_NULL = re.compile(r"\bNOT\s+NULL\b", _I)
_HAS_DEFAULT = re.compile(
    r"\b(?:DEFAULT|GENERATED|IDENTITY|AUTO_INCREMENT|AUTOINCREMENT|(?:BIG|SMALL)?SERIAL)\b", _I
)
_NOT_COLUMNS = frozenset(
    {
        "constraint",
        "default",
        "not",
        "index",
        "key",
        "primary",
        "foreign",
        "check",
        "partition",
        "identity",
        "expression",
        "period",
        "system",
        "row",
        "unique",
        "fulltext",
        "spatial",
        "column",
        "if",
        "trigger",
    }
)


def _clean_ident(raw: str) -> str:
    """Strip quoting and whitespace from a (possibly qualified) SQL identifier.

    Args:
        raw: Identifier as written, e.g. ``"Sales"."Orders"`` or ``[dbo].[T]``.

    Returns:
        ``Sales.Orders`` style text.
    """
    return re.sub(r"""[\s"`\[\]]""", "", raw)


def _base_name(raw: str) -> str:
    """Return the lowercase last segment of an identifier (``s.T`` → ``t``).

    Args:
        raw: Identifier as written.

    Returns:
        Normalised table name used to compare CREATE and ALTER targets.
    """
    return _clean_ident(raw).rsplit(".", 1)[-1].lower()


def split_actions(body: str) -> list[tuple[int, str]]:
    """Split an ``ALTER TABLE`` body into its comma-separated actions.

    Commas inside parentheses (``NUMERIC(8, 2)``) or quotes do not split.

    Args:
        body: Text after ``ALTER TABLE <name>``.

    Returns:
        ``(offset within body, action text)`` pairs covering the whole body.

    Examples:
        >>> [a.strip() for _, a in split_actions(" ADD a NUMERIC(8, 2), DROP b")]
        ['ADD a NUMERIC(8, 2)', 'DROP b']
    """
    parts: list[tuple[int, str]] = []
    depth, start, quote = 0, 0, ""
    for i, char in enumerate(body):
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append((start, body[start:i]))
            start = i + 1
    parts.append((start, body[start:]))
    return parts


def _alter_kind(match: re.Match[str]) -> str | None:
    """Classify an ``ALTER [COLUMN] x ...`` action.

    Args:
        match: Match of ``_A_ALTER``.

    Returns:
        ``change-type``, ``set-not-null`` or ``None`` for compatible changes.
    """
    rest = match["rest"]
    if _SET_TYPE.match(rest):
        return "change-type"
    if _SET_NOT_NULL.match(rest):
        return "set-not-null"
    if _OTHER_ALTER.match(rest) or not match["column"]:
        return None
    return "change-type"  # T-SQL: ALTER COLUMN x <new definition>


ActionClassifier = Callable[[str, bool], "tuple[str, str] | None"]
"""``(action text, table created in this migration) -> (kind, column) | None``."""


def _rename_table_action(action: str, _new_table: bool) -> tuple[str, str] | None:
    """Classify ``RENAME TO``/``RENAME AS``.

    Args:
        action: Action text.
        _new_table: Unused.

    Returns:
        ``("rename-table", "")`` or ``None``.
    """
    return ("rename-table", "") if _A_RENAME_TABLE.match(action) else None


def _drop_or_rename_action(action: str, _new_table: bool) -> tuple[str, str] | None:
    """Classify ``DROP [COLUMN] x`` and ``RENAME [COLUMN] x TO y``.

    Args:
        action: Action text.
        _new_table: Unused.

    Returns:
        ``(kind, column)`` or ``None`` (constraints, defaults and indexes are ignored).
    """
    for regex, kind in ((_A_DROP, "drop-column"), (_A_RENAME_COLUMN, "rename-column")):
        found = regex.match(action)
        if found and (found.groupdict().get("column") or found["name"].lower() not in _NOT_COLUMNS):
            return kind, found["name"]
    return None


def _alter_action(action: str, _new_table: bool) -> tuple[str, str] | None:
    """Classify ``ALTER [COLUMN] x ...``.

    Args:
        action: Action text.
        _new_table: Unused.

    Returns:
        ``(kind, column)`` or ``None`` for compatible changes.
    """
    altered = _A_ALTER.match(action)
    kind = _alter_kind(altered) if altered else None
    return (kind, altered["name"]) if kind and altered else None


def _modify_or_change_action(action: str, _new_table: bool) -> tuple[str, str] | None:
    """Classify MySQL/Oracle ``MODIFY`` and MySQL ``CHANGE old new``.

    Args:
        action: Action text.
        _new_table: Unused.

    Returns:
        ``(kind, column)`` or ``None``.
    """
    modified = _A_MODIFY.match(action)
    if modified:
        return "change-type", modified["name"]
    changed = _A_CHANGE.match(action)
    if not changed:
        return None
    same = _base_name(changed["name"]) == _base_name(changed["new"])
    return ("change-type" if same else "rename-column"), changed["name"]


def _add_action(action: str, new_table: bool) -> tuple[str, str] | None:
    """Classify ``ADD [COLUMN] x ... NOT NULL`` without a default on an existing table.

    Args:
        action: Action text.
        new_table: ``True`` when the table is created in the same migration.

    Returns:
        ``("add-not-null", column)`` or ``None``.
    """
    added = _A_ADD.match(action)
    if (
        added is None
        or new_table
        or added["name"].lower() in _NOT_COLUMNS
        or not _NOT_NULL.search(added["rest"])
        or _HAS_DEFAULT.search(added["rest"])
    ):
        return None
    return "add-not-null", added["name"]


_ACTIONS: tuple[ActionClassifier, ...] = (
    _rename_table_action,
    _drop_or_rename_action,
    _alter_action,
    _modify_or_change_action,
    _add_action,
)
"""ALTER TABLE action classifiers, tried in order (Chain of Responsibility)."""


def _action_op(action: str, table: str, created: frozenset[str]) -> tuple[str, str] | None:
    """Classify one ALTER TABLE action.

    Args:
        action: Action text without leading whitespace.
        table: Table name (cleaned).
        created: Base names of tables created in the same migration.

    Returns:
        ``(kind, target)`` for a breaking action, else ``None``.
    """
    new_table = _base_name(table) in created
    for classify in _ACTIONS:
        found = classify(action, new_table)
        if found:
            kind, column = found
            return kind, f"{table}.{_clean_ident(column)}" if column else table
    return None


def _statement_end(text: str, start: int, stop: re.Pattern[str]) -> int:
    """Find where the SQL statement starting before ``start`` ends.

    Args:
        text: Prepared text.
        start: Offset just after the statement head.
        stop: Terminator pattern (SQL files vs SQL embedded in host-language strings).

    Returns:
        End offset (bounded by :data:`_MAX_STATEMENT`).
    """
    limit = min(len(text), start + _MAX_STATEMENT)
    found = stop.search(text, start, limit)
    return found.start() if found else limit


def _opening_quote(text: str, pos: int) -> str:
    """Return the quote that opens the host-language string holding SQL at ``pos``.

    Args:
        text: Prepared text.
        pos: Offset of the SQL statement.

    Returns:
        The nearest quote character before ``pos`` on the same line, or ``""`` when the
        string started on an earlier line (triple-quoted or raw strings).
    """
    head = text[text.rfind("\n", 0, pos) + 1 : pos]
    found = max(head.rfind(quote) for quote in "'\"`")
    return head[found] if found >= 0 else ""


def _sql_ops(text: str, *, embedded: bool) -> Iterator[MigrationOp]:
    """Yield breaking operations from SQL text.

    Args:
        text: Prepared (comment- and down-blanked) text.
        embedded: ``True`` when SQL lives in host-language strings (the string's closing
            quote also ends a statement).

    Yields:
        Operations in text order per statement type.
    """
    created = frozenset(_base_name(m["table"]) for m in _CREATE_TABLE.finditer(text))
    covered = -1  # statements never overlap: skip heads inside the previous body
    for match in _ALTER_TABLE.finditer(text):
        if match.start() < covered:
            continue
        table = _clean_ident(match["table"])
        stop = _HOST_STOPS[_opening_quote(text, match.start())] if embedded else _SQL_STOP
        covered = _statement_end(text, match.end(), stop)
        body = text[match.end() : covered]
        for offset, action in split_actions(body):
            stripped = action.lstrip()
            op = _action_op(stripped, table, created)
            if op:
                at = match.end() + offset + len(action) - len(stripped)
                yield MigrationOp(op[0], at, op[1])
    for match in _DROP_TABLE.finditer(text):
        if _base_name(match["table"]) not in created:
            yield MigrationOp("drop-table", match.start(), _clean_ident(match["table"]))
    for match in _RENAME_TABLE_STMT.finditer(text):
        yield MigrationOp("rename-table", match.start(), _clean_ident(match["table"]))
    for match in _SP_RENAME.finditer(text):
        kind = "rename-column" if "column" in match["args"].lower() else "rename-table"
        first = _POSITIONAL_ARG.search(match["args"])
        yield MigrationOp(kind, match.start(), first["s"] if first and first["s"] else "?")


# --------------------------------------------------------------------------- frameworks

_NAMED_ARG = re.compile(
    r"""\b(?P<k>table_?[nN]ame|table|model_name|name|column_?[nN]ame|old_name|oldName"""
    r"""|oldColumnName|oldTableName)["']?\s*[:=]\s*["']?(?P<v>[^"'\s,)>/]{1,100})"""
)
_POSITIONAL_ARG = re.compile(r"""["'](?P<s>[^"'\n]{1,100})["']|(?<![\w:]):(?P<y>[A-Za-z_]\w*)""")


def _target(args: str) -> str:
    """Extract a ``table.column`` style target from call arguments.

    Args:
        args: Argument text of a migration call.

    Returns:
        Named ``table``/``column`` values when present, else the first two literals,
        else ``?``.
    """
    named: dict[str, str] = {}
    for match in _NAMED_ARG.finditer(args):
        named.setdefault(match["k"].lower(), match["v"])
    table_keys = ("table", "tablename", "table_name", "model_name", "oldtablename")
    column_keys = ("columnname", "column_name", "name", "old_name", "oldname", "oldcolumnname")
    table = next((named[k] for k in table_keys if k in named), "")
    column = next((named[k] for k in column_keys if k in named), "")
    if table or column:
        return ".".join(part for part in (table, column) if part)
    literals = [m["s"] or m["y"] for m in _POSITIONAL_ARG.finditer(args)][:2]
    return ".".join(literals) or "?"


def _args(text: str, pos: int) -> tuple[str, int]:
    """Return the argument text of a call whose name ends at ``pos``.

    Args:
        text: Prepared text.
        pos: Offset after the call name.

    Returns:
        ``(arguments, end offset)``: text inside balanced parentheses when a ``(``
        follows, else the rest of the line.
    """
    j = pos
    while j < len(text) and text[j] in " \t":
        j += 1
    if text[j : j + 1] == "(":
        end = _match_end(text, j, "(", ")", limit=2000)
        return text[j + 1 : max(j + 1, end - 1)], end
    line_end = text.find("\n", pos)
    end = line_end if line_end >= 0 else len(text)
    return text[pos:end], end


_LIQUIBASE_END = re.compile(r">|\}|\n[ \t]*-\s")


def _liquibase_args(text: str, pos: int) -> tuple[str, int]:
    """Return the attributes of one Liquibase change (up to its tag, object or list end).

    Args:
        text: Prepared changelog text.
        pos: Offset after the change name.

    Returns:
        ``(attributes, end offset)``, at most 400 characters of attribute text.
    """
    window = text[pos : pos + 400]
    end = _LIQUIBASE_END.search(window, 1)
    args = window[: end.start()] if end else window
    return args, pos + len(args)


def _always(kind: str) -> Callable[[str], str | None]:
    """Build a classifier that always returns ``kind``.

    Args:
        kind: Operation kind.

    Returns:
        Classifier ignoring its arguments.
    """
    return lambda _args: kind


def _alembic_alter(args: str) -> str | None:
    """Classify ``op.alter_column`` arguments.

    Args:
        args: Call arguments.

    Returns:
        Kind or ``None`` for compatible changes (e.g. ``nullable=True``).
    """
    if re.search(r"\bnew_column_name\s*=", args):
        return "rename-column"
    if re.search(r"\btype_\s*=", args):
        return "change-type"
    if re.search(r"\bnullable\s*=\s*False\b", args) and "server_default" not in args:
        return "set-not-null"
    return None


def _add_column(args: str) -> str | None:
    """Classify Alembic ``add_column`` / Rails ``add_column`` arguments.

    Args:
        args: Call arguments.

    Returns:
        ``add-not-null`` for a NOT NULL column without a default, else ``None``.
    """
    not_null = re.search(r"\bnullable\s*=\s*False\b|\bnull:\s*false\b", args)
    safe = re.search(
        r"\bserver_default\s*=|\bdefault:|\bprimary_key\s*=\s*True|\bComputed\(|\bIdentity\(",
        args,
    )
    return "add-not-null" if not_null and not safe else None


def _rails_null(args: str) -> str | None:
    """Classify Rails ``change_column_null`` arguments.

    Args:
        args: Call arguments.

    Returns:
        ``set-not-null`` when the column becomes non-nullable.
    """
    return "set-not-null" if re.search(r"\bfalse\b", args) else None


def _ef_alter(args: str) -> str | None:
    """Classify EF Core ``AlterColumn`` arguments (compares new vs old type/nullability).

    Args:
        args: Call arguments.

    Returns:
        ``change-type``, ``set-not-null`` or ``None``.
    """
    new_type = re.search(r'\btype:\s*"(?P<t>[^"]*)"', args)
    old_type = re.search(r'\boldType:\s*"(?P<t>[^"]*)"', args)
    if new_type and old_type and new_type["t"].lower() != old_type["t"].lower():
        return "change-type"
    tightened = re.search(r"\bnullable:\s*false\b", args) and re.search(
        r"\boldNullable:\s*true\b", args
    )
    if tightened and not re.search(r"\bdefaultValue(?:Sql)?:", args):
        return "set-not-null"
    return None


def _ef_add(args: str) -> str | None:
    """Classify EF Core ``AddColumn`` arguments.

    Args:
        args: Call arguments.

    Returns:
        ``add-not-null`` for ``nullable: false`` without any default, else ``None``.
    """
    not_null = re.search(r"\bnullable:\s*false\b", args)
    safe = re.search(r"\bdefaultValue(?:Sql)?:|\bcomputedColumnSql:", args)
    return "add-not-null" if not_null and not safe else None


_OP_KINDS: Mapping[str, Callable[[str], str | None]] = MappingProxyType(
    {
        # Alembic
        "drop_column": _always("drop-column"),
        "drop_table": _always("drop-table"),
        "rename_table": _always("rename-table"),
        "alter_column": _alembic_alter,
        "add_column": _add_column,
        # Django
        "RemoveField": _always("drop-column"),
        "DeleteModel": _always("drop-table"),
        "RenameField": _always("rename-column"),
        "RenameModel": _always("rename-table"),
        "AlterField": _always("alter-field"),
        # Rails
        "remove_column": _always("drop-column"),
        "remove_columns": _always("drop-column"),
        "rename_column": _always("rename-column"),
        "change_column": _always("change-type"),
        "change_column_null": _rails_null,
        "remove": _always("drop-column"),
        "rename": _always("rename-column"),
        # EF Core and FluentMigrator
        "DropColumn": _always("drop-column"),
        "DropTable": _always("drop-table"),
        "RenameColumn": _always("rename-column"),
        "RenameTable": _always("rename-table"),
        "AlterColumn": _ef_alter,
        "AddColumn": _ef_add,
        "Delete.Column": _always("drop-column"),
        "Delete.Table": _always("drop-table"),
        "Rename.Column": _always("rename-column"),
        "Rename.Table": _always("rename-table"),
        "Alter.Column": _always("change-type"),
        # Knex, Sequelize, TypeORM, Laravel and Liquibase
        "dropColumn": _always("drop-column"),
        "dropColumns": _always("drop-column"),
        "removeColumn": _always("drop-column"),
        "renameColumn": _always("rename-column"),
        "changeColumn": _always("change-type"),
        "dropTable": _always("drop-table"),
        "dropTableIfExists": _always("drop-table"),
        "renameTable": _always("rename-table"),
        "Schema::drop": _always("drop-table"),
        "Schema::dropIfExists": _always("drop-table"),
        "Schema::rename": _always("rename-table"),
        "change": _always("change-type"),
        "alter": _always("change-type"),
        "modifyDataType": _always("change-type"),
        "addNotNullConstraint": _always("set-not-null"),
    }
)

_CALL = r"(?=\s*\()"
_FRAMEWORK_CALLS: Mapping[str, tuple[re.Pattern[str], ...]] = MappingProxyType(
    {
        "python": (
            re.compile(
                r"\b(?:op|batch_op)\.(?P<op>drop_column|drop_table|rename_table|alter_column"
                rf"|add_column){_CALL}"
            ),
            re.compile(
                rf"\bmigrations\.(?P<op>RemoveField|DeleteModel|RenameField|RenameModel|AlterField){_CALL}"
            ),
        ),
        "ruby": (
            re.compile(
                r"(?m)(?:^|[\s;(])(?:t\.(?P<top>remove|rename)|(?P<op>remove_columns?|drop_table"
                r"|rename_column|rename_table|change_column_null|change_column|add_column))\b"
                r"(?![?!:])"
            ),
        ),
        "brace": (
            re.compile(
                r"\.(?P<op>DropColumn|DropTable|RenameColumn|RenameTable|AlterColumn|AddColumn)"
                rf"\s*(?:<[^<>()\n]*(?:<[^<>()\n]*>)?[^<>()\n]*>)?{_CALL}"
            ),
            re.compile(
                rf"\b(?P<op>Delete\.Column|Delete\.Table|Rename\.Column|Rename\.Table|Alter\.Column){_CALL}"
            ),
            re.compile(
                r"(?:\.|->)(?P<op>dropColumns?|removeColumn|renameColumn|changeColumn|dropTable"
                rf"|dropTableIfExists|renameTable){_CALL}"
            ),
            re.compile(rf"\b(?P<op>Schema::(?:drop|dropIfExists|rename)){_CALL}"),
            re.compile(r"(?:->|\.)(?P<op>change|alter)\s*\(\s*\)"),
        ),
        "liquibase": (
            re.compile(
                r"(?:<|[\"'\s-])(?P<op>dropColumn|dropTable|renameColumn|renameTable|modifyDataType"
                r"|addNotNullConstraint)\b"
            ),
        ),
    }
)


def _framework_ops(family: str, text: str) -> Iterator[MigrationOp]:
    """Yield breaking operations expressed through a migration framework's API.

    Args:
        family: Dialect family.
        text: Prepared text.

    Yields:
        Operations found by the family's call patterns.
    """
    key = "liquibase" if family in ("xml", "yaml", "json") else family
    read_args = _liquibase_args if key == "liquibase" else _args
    for regex in _FRAMEWORK_CALLS.get(key, ()):
        covered = -1  # migration calls never nest: skip matches inside earlier arguments
        for match in regex.finditer(text):
            if match.start() < covered:
                continue
            name = match.groupdict().get("top") or match["op"]
            start = match.start("top") if match.groupdict().get("top") else match.start("op")
            args, covered = read_args(text, match.end())
            kind = _OP_KINDS[name](args)
            if kind:
                yield MigrationOp(kind, start, _target(args))


def migration_ops(path: str, text: str) -> tuple[MigrationOp, ...]:
    """Find backward-incompatible operations in one migration file.

    Args:
        path: Migration path (its extension selects the dialect family).
        text: File content.

    Returns:
        Operations sorted by offset (empty for non-migration paths).
    """
    if not is_migration_path(path):
        return ()
    family = _family(normalise(path))
    prepared = _prepare(family, text)
    found = [*_sql_ops(prepared, embedded=family != "sql")]
    if family != "sql":
        found.extend(_framework_ops(family, prepared))
    unique = {(op.offset, op.kind): op for op in found}
    return tuple(sorted(unique.values(), key=lambda op: (op.offset, op.kind)))


_KIND_TEXT: Mapping[str, tuple[Severity, str, str]] = MappingProxyType(
    {
        "drop-column": (
            Severity.HIGH,
            "drops column {t}",
            "Drop it as a parallel change over about three releases: make the column "
            "optional and stop writing it, then remove every read, and only then back up and "
            "drop it. Give each step a rollback plan.",
        ),
        "drop-table": (
            Severity.HIGH,
            "drops table {t}",
            "Retire it as a parallel change: stop writing, then stop reading in a release "
            "of its own, and drop the table (after a backup) only once no running version "
            "uses it. Give each step a rollback plan.",
        ),
        "rename-column": (
            Severity.HIGH,
            "renames column {t}",
            "Rename through a parallel change (expand/contract): add the new column, write "
            "to both and backfill, switch reads, and drop the old column in a later release "
            "(about four releases, like moving a column). Back up before the final drop.",
        ),
        "rename-table": (
            Severity.HIGH,
            "renames table {t}",
            "Rename through a parallel change (expand/contract): create the new table (or a "
            "view), write to both and backfill, switch reads, and remove the old name in a "
            "later release. Back up before the final drop.",
        ),
        "change-type": (
            Severity.MEDIUM,
            "changes the type of {t}",
            "Change the type as a parallel change over about three releases: add a new "
            "optional column of the new type and write to it while reading both, migrate "
            "the data and make it required, then drop the old column.",
        ),
        "set-not-null": (
            Severity.MEDIUM,
            "makes {t} NOT NULL",
            "Tighten in a later release: first make every running version write the value "
            "and backfill existing rows, then enforce NOT NULL once no version can insert "
            "without it.",
        ),
        "add-not-null": (
            Severity.MEDIUM,
            "adds NOT NULL column {t} without a default",
            "Add the column as nullable (or with a database default) first, backfill it and "
            "update every writer, and enforce NOT NULL only in a later release.",
        ),
        "alter-field": (
            Severity.LOW,
            "alters field {t}, which may change its type or nullability",
            "If this changes the type or tightens nullability, split it into a parallel "
            "change (new column, dual writes, data migration, then drop the old one) so the "
            "previous version keeps working.",
        ),
    }
)
_KIND_RULES: Mapping[str, Rule] = MappingProxyType(
    {kind: replace(BREAKING_MIGRATION, remedy=text[2]) for kind, text in _KIND_TEXT.items()}
)


def lint_migration(path: str, text: str) -> tuple[Finding, ...]:
    """Lint one migration for one-step breaking changes (pure; used by the post-write hook).

    Book Step 5 (parallel change): while two versions run side by side during a deploy or
    a rollback, the older one must keep working against the new schema.

    Args:
        path: Repository-relative path of the migration.
        text: Its content.

    Returns:
        ``REL-BREAKING-MIGRATION`` findings (empty for non-migration paths).

    Examples:
        >>> [f.severity.value for f in lint_migration(
        ...     "migrations/002.sql", "ALTER TABLE t DROP COLUMN c;")]
        ['high']
    """
    ops = migration_ops(path, text)
    if not ops:
        return ()
    rel = normalise(path)
    line_of = line_index(text)
    lines = text.split("\n")  # split once: evidence for thousands of ops stays linear
    findings = []
    for op in ops:
        severity, verb, _ = _KIND_TEXT[op.kind]
        line = line_of(op.offset)
        message = (
            f"This migration {verb.format(t=op.target)} in one step, which breaks the "
            "version still running during a deploy or rollback."
        )
        findings.append(
            _KIND_RULES[op.kind].at(
                rel,
                line,
                evidence=lines[line - 1],
                key=f"{op.kind}:{op.target}",
                message=message,
                severity=severity,
            )
        )
    return tuple(findings)


# --------------------------------------------------------------------------- CI files


@dataclass(frozen=True)
class CiFile:
    """A pipeline definition.

    Attributes:
        system: CI/CD system name (``github-actions``, ``gitlab-ci`` ...).
        path: Repository-relative path.
    """

    system: str
    path: str


_CI_EXACT: Mapping[str, str] = MappingProxyType(
    {
        ".circleci/config.yml": "circleci",
        ".circleci/config.yaml": "circleci",
        "bitbucket-pipelines.yml": "bitbucket-pipelines",
        ".travis.yml": "travis-ci",
        ".drone.yml": "drone",
        ".woodpecker.yml": "woodpecker",
        "cloudbuild.yaml": "google-cloud-build",
        "cloudbuild.yml": "google-cloud-build",
        "buildspec.yml": "aws-codebuild",
        "buildspec.yaml": "aws-codebuild",
    }
)
_CI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github-actions", re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")),
    ("gitlab-ci", re.compile(r"(?:^|/)[^/]*\.gitlab-ci\.ya?ml$|^\.gitlab/ci/.+\.ya?ml$")),
    (
        "azure-pipelines",
        re.compile(
            r"(?:^|/)azure-pipelines[^/]*\.ya?ml$|^\.(?:azure-pipelines|azuredevops)/.+\.ya?ml$"
        ),
    ),
    ("jenkins", re.compile(r"(?:^|/)Jenkinsfile(?:\.[^/]+)?$|\.jenkinsfile$")),
    ("buildkite", re.compile(r"^\.buildkite/.+\.ya?ml$")),
    ("woodpecker", re.compile(r"^\.woodpecker/.+\.ya?ml$")),
    ("teamcity", re.compile(r"^\.teamcity/.+")),
)
# ReDoS: in MULTILINE patterns use ``[ \t]*`` for same-line space; ``^\s*`` spans newlines
# and is quadratic on runs of blank lines (an uninterruptible stall on a blank-ish file).
_ARGO_API = re.compile(r"(?m)^[ \t]*apiVersion:[ \t]*[\"']?argoproj\.io/")
_ARGO_KIND = re.compile(
    r"(?m)^[ \t]*kind:[ \t]*[\"']?(?:Application|ApplicationSet)[\"']?[ \t\r]*$"
)


def ci_system(path: str) -> str | None:
    """Name the CI/CD system a path configures, if any.

    Args:
        path: Repository-relative path.

    Returns:
        System name or ``None``.

    Examples:
        >>> ci_system(".github/workflows/ci.yml"), ci_system("src/app.py")
        ('github-actions', None)
    """
    rel = normalise(path)
    if rel in _CI_EXACT:
        return _CI_EXACT[rel]
    return next((system for system, regex in _CI_PATTERNS if regex.search(rel)), None)


def _is_argo_application(text: str) -> bool:
    """Tell whether a manifest is an Argo CD ``Application``/``ApplicationSet``.

    Args:
        text: YAML text.

    Returns:
        ``True`` for Argo CD application manifests (not Argo Rollouts).
    """
    return bool(_ARGO_API.search(text) and _ARGO_KIND.search(text))


# --------------------------------------------------------------------------- YAML-ish blocks


def _indent(line: str) -> int:
    """Return the number of leading spaces.

    Args:
        line: One line.

    Returns:
        Indentation width.
    """
    return len(line) - len(line.lstrip(" "))


def _is_content(line: str) -> bool:
    """Tell whether a line carries content (not blank, not a comment).

    Args:
        line: One line.

    Returns:
        ``True`` for content lines.
    """
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith(("#", "//"))


def _block_end(lines: Sequence[str], idx: int) -> int:
    """Return the index after the indentation block headed by ``lines[idx]``.

    Args:
        lines: All lines.
        idx: Header index.

    Returns:
        Index of the first later content line indented at most like the header.
    """
    base = _indent(lines[idx])
    for j in range(idx + 1, len(lines)):
        if _is_content(lines[j]) and _indent(lines[j]) <= base:
            return j
    return len(lines)


def _children(lines: Sequence[str], idx: int, end: int) -> list[int]:
    """Return the indices of the direct children of ``lines[idx]``.

    Args:
        lines: All lines.
        idx: Parent index.
        end: Index after the parent's block.

    Returns:
        Indices of content lines at the first child indentation.
    """
    out: list[int] = []
    child: int | None = None
    for j in range(idx + 1, end):
        if not _is_content(lines[j]):
            continue
        child = _indent(lines[j]) if child is None else child
        if _indent(lines[j]) == child:
            out.append(j)
    return out


def _key(line: str) -> str:
    """Return the mapping key of a YAML line (``  deploy-prod:`` → ``deploy-prod``).

    Args:
        line: One line.

    Returns:
        Key text without quotes (or the stripped line when there is no colon).
    """
    return line.strip().split(":", 1)[0].strip().strip("'\"")


_GITLAB_RESERVED = frozenset(
    {
        "stages",
        "variables",
        "include",
        "default",
        "workflow",
        "image",
        "services",
        "before_script",
        "after_script",
        "cache",
        "types",
    }
)
_TOP_KEY = re.compile(r"^[\w.\"'-][^:#]*:")


def _units(system: str, lines: Sequence[str]) -> list[tuple[int, int]]:
    """Split a pipeline into units (jobs) whose deploy behaviour is judged separately.

    GitHub Actions jobs and GitLab CI jobs are separate units; other systems are judged
    as one unit (their approval gates usually live outside the deploy job itself).

    Args:
        system: CI system.
        lines: File lines.

    Returns:
        ``(start, end)`` line-index ranges.
    """
    whole = [(0, len(lines))]
    if system == "github-actions":
        jobs = next((i for i, line in enumerate(lines) if line.rstrip() == "jobs:"), None)
        if jobs is None:
            return whole
        end = _block_end(lines, jobs)
        return [(c, _block_end(lines, c)) for c in _children(lines, jobs, end)] or whole
    if system == "gitlab-ci":
        units = [
            (i, _block_end(lines, i))
            for i, line in enumerate(lines)
            if _TOP_KEY.match(line)
            and not _key(line).startswith(".")
            and _key(line) not in _GITLAB_RESERVED
        ]
        return units or whole
    return whole


# --------------------------------------------------------------------------- automation

_DEPLOY_WORDS = frozenset(
    {"deploy", "deploys", "deployment", "deployments", "deploying", "rollout", "promote"}
)
_NAME_LINE = re.compile(
    r"^\s*(?:-\s*)?(?:name|displayName|stage|deployment|job)\s*:\s*(?P<v>.+)$"
    r"|\bstage\s*\(\s*[\"'](?P<stage>[^\"']+)"
)
_ENV_LINE = re.compile(r"^\s*(?:-\s*)?environment\s*:\s*(?P<v>[^#]*)")
_ENV_NAME = re.compile(r"^\s*(?:-\s*)?name\s*:\s*(?P<v>[^#]+)")
_BITBUCKET_ENV = re.compile(r"^\s*(?:-\s*)?deployment\s*:\s*(?P<v>[^#]*)")
_DEPLOY_COMMAND = re.compile(
    r"(?i)\b(?:kubectl\s+(?:apply|set\s+image|rollout\s+restart|replace)|helm\s+(?:upgrade|install)"
    r"|terraform\s+apply|pulumi\s+up|cdk\s+deploy|gcloud\s+(?:run\s+deploy|app\s+deploy"
    r"|functions\s+deploy)|aws\s+(?:ecs\s+update-service|deploy\s+create-deployment"
    r"|lambda\s+update-function-code|cloudformation\s+deploy)"
    r"|(?:sam|serverless|sls|eb|fly|flyctl|vercel|netlify|firebase|wrangler|kamal|azd|fastapi"
    r"|cap)\s+(?:deploy|up)\b|cf\s+push|argocd\s+app\s+sync|ansible-playbook"
    r"|docker\s+stack\s+deploy|skaffold\s+run|az\s+(?:webapp|functionapp|containerapp"
    r"|staticwebapp)\s+(?:deploy|up|update)|azure/webapps-deploy|azure/k8s-deploy"
    r"|amazon-ecs-deploy-task-definition|deploy-cloudrun|AzureWebApp@|AzureRmWebAppDeployment@"
    r"|AzureFunctionApp@|KubernetesManifest@|HelmDeploy@|AzureContainerApps@"
    r"|(?:make|npm\s+run|yarn|pnpm(?:\s+run)?)\s+deploy\b|deploy[\w.-]*\.(?:sh|ps1|py)\b)"
)
_NOT_A_RELEASE = re.compile(r"(?i)pages|\bdocs?\b|documentation|storybook")
_PROD = re.compile(r"(?i)(?<![a-z])(?:prod|production|prd|live)(?![a-z])")
_STAGE_ENV = re.compile(
    r"(?i)(?<![a-z])(?:staging|stage|stg|preprod|qa|test|testing|dev|development|uat|preview"
    r"|sandbox|review|demo|integration)(?![a-z])"
)
_GATE = re.compile(
    r"(?im)^[ \t]*(?:-[ \t]*)?(?:when[ \t]*:[ \t]*manual|type[ \t]*:[ \t]*approval"
    r"|trigger[ \t]*:[ \t]*manual)\b|\bManualValidation@|^[ \t]*input[ \t]*(?:\(|\{|message[ \t]*:)"
)
_UNIT_DELIVERY = re.compile(
    r"\$CI_PIPELINE_SOURCE\s*==\s*[\"']schedule|\$CI_COMMIT_TAG\b"
    r"|^[ \t]*only[ \t]*:[ \t]*\[?[ \t]*tags\b",
    re.MULTILINE,
)
_FILE_DELIVERY: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "azure-pipelines": re.compile(r"(?m)^schedules\s*:"),
        "jenkins": re.compile(r"\bcron\s*\(|\bcron\s+[\"']|\bparameterizedCron\b"),
        "circleci": re.compile(r"(?m)^[ \t]*(?:-[ \t]*)?schedule[ \t]*:"),
    }
)
_NO_AUTO_TRIGGER = re.compile(r"(?m)^trigger\s*:\s*none\b")
_ARGO_AUTOMATED = re.compile(r"(?m)^[ \t]*automated[ \t]*:")
_GITHUB_ON = re.compile(r"""^["']?(?:on|true)["']?\s*:(?P<v>.*)$""")
_GITHUB_DELIVERY = frozenset({"workflow_dispatch", "schedule", "release", "repository_dispatch"})
_TRUNK = re.compile(r"""(?<![\w/.*-])["']?(?:main|master|trunk|\*\*?)["']?(?![\w/.*-])""")
_COMPOSE_UP = re.compile(r"docker[ -]compose\b[^\n]*\bup\b|systemctl\s+(?:re)?start\b")


@dataclass(frozen=True)
class Automation:
    """How one pipeline unit (or Argo CD application) gets to an environment.

    Attributes:
        level: ``continuous-deployment``, ``continuous-delivery`` or ``staging``.
        evidence: ``path:line label: snippet`` strings.
        basic: ``path:line`` when the unit deploys with a stop-and-start command.
    """

    level: str
    evidence: tuple[str, ...]
    basic: str = ""


@dataclass(frozen=True)
class _Doc:
    """A pipeline being classified.

    Attributes:
        path: File path.
        system: CI system.
        lines: File lines.
    """

    path: str
    system: str
    lines: tuple[str, ...]

    def evidence(self, idx: int, label: str) -> str:
        """Format one evidence entry.

        Args:
            idx: 0-based line index.
            label: What the line shows.

        Returns:
            ``path:line label: snippet``.
        """
        snippet = evidence_at(self.lines[idx], 1, max_len=100)
        return f"{self.path}:{idx + 1} {label}: {snippet}"

    def line_at(self, start: int, body: str, offset: int) -> int:
        """Convert an offset inside ``body`` (lines from ``start``) to a line index.

        Args:
            start: Index of the body's first line.
            body: Joined lines.
            offset: Offset inside ``body``.

        Returns:
            0-based line index.
        """
        return start + body.count("\n", 0, offset)


def _push_is_trunk(lines: Sequence[str], idx: int) -> bool:
    """Tell whether a GitHub ``push`` trigger fires for trunk commits.

    Args:
        lines: Workflow lines.
        idx: Index of the ``push:`` line.

    Returns:
        ``True`` for a bare push or a branch filter naming main/master/trunk or a
        wildcard; ``False`` for tag-only pushes or other branches.
    """
    keys = {_key(lines[c]): c for c in _children(lines, idx, _block_end(lines, idx))}
    if "branches" in keys:
        start = keys["branches"]
        branch_lines = [lines[start].split(":", 1)[1], *lines[start + 1 : _block_end(lines, start)]]
        return bool(_TRUNK.search("\n".join(branch_lines)))
    return "tags" not in keys


def _github_triggers(lines: Sequence[str]) -> tuple[int | None, int | None]:
    """Find the automatic (trunk push) and human/scheduled triggers of a workflow.

    Args:
        lines: Workflow lines.

    Returns:
        ``(auto line index, delivery line index)``, each ``None`` when absent.
    """
    on = next(((i, m) for i, line in enumerate(lines) if (m := _GITHUB_ON.match(line))), None)
    if on is None:
        return None, None
    idx, match = on
    inline = match["v"].strip()
    if inline and not inline.startswith("#"):
        names = set(re.findall(r"[\w-]+", inline))
        return (idx if "push" in names else None), (idx if names & _GITHUB_DELIVERY else None)
    auto: int | None = None
    delivery: int | None = None
    for child in _children(lines, idx, _block_end(lines, idx)):
        name = _key(lines[child])
        if name == "push" and _push_is_trunk(lines, child):
            auto = child if auto is None else auto
        elif name == "push" or name in _GITHUB_DELIVERY:
            delivery = child if delivery is None else delivery
    return auto, delivery


def _deploy_line(lines: Sequence[str], start: int, end: int) -> int | None:
    """Find the line of a unit that shows it deploys (commands first, then names).

    Args:
        lines: File lines.
        start: First line index of the unit (its key line for jobs).
        end: Index after the unit.

    Returns:
        Index of the deploy signal, or ``None``.
    """
    candidates = [i for i in range(start, end) if _is_content(lines[i])]
    candidates = [i for i in candidates if not _NOT_A_RELEASE.search(lines[i])]
    command = next((i for i in candidates if _DEPLOY_COMMAND.search(lines[i])), None)
    if command is not None:
        return command
    for i in candidates:
        name = _NAME_LINE.search(lines[i])
        key = _key(lines[i]).lstrip("- ")
        value = (name["v"] or name["stage"]) if name else ""
        words = set(tokens(value)) | set(tokens(key))
        if words & _DEPLOY_WORDS or key == "deployment" or _ENV_LINE.match(lines[i]):
            return i
    return None


def _environment(doc: _Doc, start: int, end: int) -> str:
    """Classify the environments a unit targets.

    Args:
        doc: Pipeline.
        start: First line index of the unit.
        end: Index after the unit.

    Returns:
        ``prod``, ``staging`` (only non-production names) or ``unknown``.
    """
    names: list[str] = []
    lines = doc.lines
    env_line = _BITBUCKET_ENV if doc.system == "bitbucket-pipelines" else _ENV_LINE
    for i in range(start, end):
        env = env_line.match(lines[i])
        if not env:
            continue
        value = env["v"].strip()
        nested = _ENV_NAME.match(lines[i + 1]) if not value and i + 1 < end else None
        names.append(nested["v"] if nested else value)
    if any(_PROD.search(n) for n in names):
        return "prod"
    return _STAGING if names and all(_STAGE_ENV.search(n) for n in names) else "unknown"


def _file_triggers(doc: _Doc) -> tuple[int | None, int | None]:
    """Return the automatic and human/scheduled trigger lines of a pipeline file.

    Args:
        doc: Pipeline.

    Returns:
        ``(auto, delivery)`` line indices; ``auto`` is ``-1`` where the system runs the
        pipeline on every push by default (scheduled pipelines count as delivery).
    """
    if doc.system == "github-actions":
        return _github_triggers(doc.lines)
    text = "\n".join(doc.lines)
    delivery_regex = _FILE_DELIVERY.get(doc.system)
    found = delivery_regex.search(text) if delivery_regex else None
    delivery = text.count("\n", 0, found.start()) if found else None
    no_auto = _NO_AUTO_TRIGGER.search(text) if doc.system == "azure-pipelines" else None
    if no_auto:
        return None, text.count("\n", 0, no_auto.start())
    return (None, delivery) if delivery is not None else (-1, None)


def _trigger_decision(
    doc: _Doc, deploy: int, gate: int | None, triggers: tuple[int | None, int | None]
) -> tuple[str, tuple[str, ...]] | None:
    """Decide deployment vs delivery for a deploying unit (Book Step 5, D4).

    Args:
        doc: Pipeline.
        deploy: Index of the deploy line.
        gate: Index of a manual gate inside the unit, if any.
        triggers: File-level ``(auto, delivery)`` trigger lines (``auto == -1``: implicit).

    Returns:
        ``(level, evidence)`` or ``None`` when nothing triggers the unit.
    """
    deploys = doc.evidence(deploy, "deploys")
    auto, delivery = triggers
    if gate is not None:
        return _DELIVERY, (doc.evidence(gate, "manual gate"), deploys)
    if auto is not None and auto >= 0:
        return _CD, (doc.evidence(auto, "automatic trigger"), deploys)
    if auto is not None:
        return _CD, (doc.evidence(deploy, "deploys on every pipeline run"),)
    if delivery is not None:
        return _DELIVERY, (doc.evidence(delivery, "manual or scheduled trigger"), deploys)
    return None


def _unit_automation(
    doc: _Doc, unit: tuple[int, int], triggers: tuple[int | None, int | None]
) -> Automation | None:
    """Classify one pipeline unit.

    Args:
        doc: Pipeline.
        unit: ``(start, end)`` line range.
        triggers: File-level ``(auto, delivery)`` trigger lines.

    Returns:
        The unit's automation, or ``None`` when it does not deploy.
    """
    start, end = unit
    deploy = _deploy_line(doc.lines, start, end)
    if deploy is None:
        return None
    body = "\n".join(doc.lines[start:end])
    compose = _COMPOSE_UP.search(body)
    basic = f"{doc.path}:{doc.line_at(start, body, compose.start()) + 1}" if compose else ""
    if _environment(doc, start, end) == _STAGING:
        return Automation(_STAGING, (doc.evidence(deploy, "deploys to staging"),), basic)
    gate = _GATE.search(body) or (
        _UNIT_DELIVERY.search(body) if doc.system == "gitlab-ci" else None
    )
    gate_idx = doc.line_at(start, body, gate.start()) if gate else None
    decided = _trigger_decision(doc, deploy, gate_idx, triggers)
    return Automation(decided[0], decided[1], basic) if decided else None


def pipeline_automation(ci: CiFile, text: str) -> tuple[Automation, ...]:
    """Classify every deploying unit of one pipeline (or Argo CD application).

    Args:
        ci: The pipeline file.
        text: Its content.

    Returns:
        One :class:`Automation` per deploying unit.
    """
    doc = _Doc(ci.path, ci.system, tuple(text.splitlines()))
    if not doc.lines:
        return ()
    if ci.system == "argo-cd":
        automated = _ARGO_AUTOMATED.search(text)
        if automated:
            idx = text.count("\n", 0, automated.start())
            return (Automation(_CD, (doc.evidence(idx, "Argo CD auto-sync"),)),)
        kind = next((i for i, line in enumerate(doc.lines) if _ARGO_KIND.match(line)), 0)
        return (Automation(_DELIVERY, (doc.evidence(kind, "Argo CD manual sync"),)),)
    triggers = _file_triggers(doc)
    found = (_unit_automation(doc, u, triggers) for u in _units(ci.system, doc.lines))
    return tuple(a for a in found if a is not None)


def classify_automation(
    automations: Iterable[Automation], ci_paths: Sequence[str], deploy_scripts: Sequence[str]
) -> tuple[str, list[str]]:
    """Combine per-unit results into the repository's automation level (Book Step 5, D4).

    Args:
        automations: Results of :func:`pipeline_automation`.
        ci_paths: Every build pipeline path.
        deploy_scripts: Hand-run deploy scripts found in the repository.

    Returns:
        ``(level, evidence)`` where level is one of :data:`AUTOMATION_LEVELS`.

    Examples:
        >>> classify_automation([], [], [])
        ('unknown', [])
    """
    found = list(automations)
    staging = [e for a in found if a.level == _STAGING for e in a.evidence]
    for level in (_CD, _DELIVERY):
        evidence = [e for a in found if a.level == level for e in a.evidence]
        if evidence:
            return level, (evidence + staging)[:_MAX_EVIDENCE]
    if ci_paths or deploy_scripts:
        notes = [f"{p}: no production deploy step" for p in ci_paths]
        notes += [f"{p}: deploy script run by hand" for p in deploy_scripts]
        return "manual", (staging + notes)[:_MAX_EVIDENCE]
    return "unknown", []


_DEPLOY_SCRIPT = re.compile(
    r"(?i)(?:^|/)(?:deploy[\w.-]*\.(?:sh|bash|ps1|cmd|bat|py)|fabfile\.py|Capfile)$"
)


# --------------------------------------------------------------------------- strategy


@dataclass(frozen=True)
class _StrategyPattern:
    """One deploy-strategy signal.

    Attributes:
        strategy: Strategy it shows (overridden by a ``s`` group value when present).
        regex: Signal.
        requires: Another pattern the same file must contain, if any.
    """

    strategy: str
    regex: re.Pattern[str]
    requires: re.Pattern[str] | None = None


_ROLLOUT = re.compile(r"(?m)^kind:[ \t]*Rollout\b")
_AZURE_DEPLOYMENT_JOB = re.compile(r"(?m)^[ \t]*-[ \t]*deployment[ \t]*:")
_STRATEGY_PATTERNS: tuple[_StrategyPattern, ...] = (
    _StrategyPattern("canary", re.compile(r"(?m)^[ \t]*canary[ \t]*:"), _ROLLOUT),
    _StrategyPattern("blue-green", re.compile(r"(?m)^[ \t]*blueGreen[ \t]*:"), _ROLLOUT),
    _StrategyPattern(
        "canary", re.compile(r"(?m)^kind:[ \t]*Canary\b"), re.compile(r"flagger\.app")
    ),
    _StrategyPattern("canary", re.compile(r"(?m)^kind:[ \t]*TrafficSplit\b")),
    _StrategyPattern("canary", re.compile(r"nginx\.ingress\.kubernetes\.io/canary")),
    _StrategyPattern(
        "canary",
        re.compile(r"(?m)^[ \t]*(?:-[ \t]*)?weight:[ \t]*(?:[1-9]|[1-9][0-9])[ \t\r]*$"),
        re.compile(r"(?m)^kind:[ \t]*VirtualService\b"),
    ),
    _StrategyPattern("canary", re.compile(r"CodeDeployDefault\.\w*(?:Canary|Linear)")),
    _StrategyPattern("basic", re.compile(r"CodeDeployDefault\.\w*AllAtOnce\b")),
    _StrategyPattern("rolling", re.compile(r"CodeDeployDefault\.(?:OneAtATime|HalfAtATime)\b")),
    _StrategyPattern("blue-green", re.compile(r"\bBLUE_GREEN\b")),
    _StrategyPattern(
        "basic",
        re.compile(
            r"DeploymentPolicy\W{1,6}(?P<s>AllAtOnce|RollingWithAdditionalBatch|Rolling|Immutable"
            r"|TrafficSplitting)\b"
        ),
    ),
    _StrategyPattern(
        "blue-green",
        re.compile(
            r"(?i)\bslot[-_]?name\s*[:=]|\bslot\s+swap\b|swap\s+slots|Microsoft\.Web/sites/slots"
            r"|azurerm_\w*web_app_slot|\beb\s+swap\b|--no-traffic\b"
        ),
    ),
    _StrategyPattern("canary", re.compile(r"update-traffic\b[^\n]*=\s*[1-9][0-9]?(?![0-9])")),
    _StrategyPattern(
        "basic",
        re.compile(
            r"(?m)^[ \t]*strategy:[ \t]*(?:\{[ \t]*type:|\n[ \t]+type:)[ \t]*[\"']?"
            r"(?P<s>Recreate|RollingUpdate)\b"
        ),
    ),
    _StrategyPattern(
        "rolling",
        re.compile(r"(?m)^kind:[ \t]*Deployment[ \t\r]*$"),
        re.compile(r"(?m)^apiVersion:[ \t]*apps/"),
    ),
    _StrategyPattern(
        "basic", re.compile(r"(?m)^[ \t]*runOnce[ \t]*:[ \t\r]*$"), _AZURE_DEPLOYMENT_JOB
    ),
    _StrategyPattern(
        "rolling", re.compile(r"(?m)^[ \t]*rolling[ \t]*:[ \t\r]*$"), _AZURE_DEPLOYMENT_JOB
    ),
    _StrategyPattern(
        "canary", re.compile(r"(?m)^[ \t]*canary[ \t]*:[ \t\r]*$"), _AZURE_DEPLOYMENT_JOB
    ),
)
_STRATEGY_VALUES: Mapping[str, str] = MappingProxyType(
    {
        "allatonce": "basic",
        "recreate": "basic",
        "rolling": "rolling",
        "rollingwithadditionalbatch": "rolling",
        "rollingupdate": "rolling",
        "immutable": "blue-green",
        "trafficsplitting": "canary",
    }
)
_STRATEGY_NEEDLES = (
    "anary",
    "lueGreen",
    "BLUE_GREEN",
    "TrafficSplit",
    "weight",
    "CodeDeployDefault",
    "DeploymentPolicy",
    "lot",
    "swap",
    "no-traffic",
    "update-traffic",
    "strategy",
    "Deployment",
    "runOnce",
    "rolling",
)
_INFRA_LANGUAGES = frozenset({"yaml", "json", "hcl", "other", "shell", "xml"})


@dataclass(frozen=True)
class StrategyDetection:
    """Deploy strategy inferred from manifests and pipelines (Book Step 5, D3).

    Attributes:
        strategy: The most sophisticated strategy seen, or ``None``.
        evidence: ``path:line strategy`` entries, in file order.
    """

    strategy: str | None
    evidence: tuple[str, ...]


def _strategy_hits(path: str, text: str) -> Iterator[tuple[str, str]]:
    """Yield ``(strategy, evidence)`` signals of one file.

    Args:
        path: File path.
        text: File content.

    Yields:
        One entry per matching pattern occurrence.
    """
    if not any(needle in text for needle in _STRATEGY_NEEDLES):
        return
    line_of = line_index(text)
    for pattern in _STRATEGY_PATTERNS:
        if pattern.requires is not None and not pattern.requires.search(text):
            continue
        for match in pattern.regex.finditer(text):
            value = match.groupdict().get("s")
            strategy = _STRATEGY_VALUES[value.lower()] if value else pattern.strategy
            text_at = match.group(0)
            line = line_of(match.start() + len(text_at) - len(text_at.lstrip()))
            yield strategy, f"{path}:{line} {strategy}"


def _pick_strategy(evidence: Iterable[str]) -> str | None:
    """Pick the most sophisticated strategy named in evidence entries.

    Args:
        evidence: ``path:line strategy`` entries.

    Returns:
        A value of :data:`STRATEGIES` or ``None``.
    """
    seen = {entry.rsplit(" ", 1)[-1] for entry in evidence}
    return next((s for s in reversed(STRATEGIES) if s in seen), None)


def detect_deploy_strategy(snap: RepoSnapshot, extra: Iterable[str] = ()) -> StrategyDetection:
    """Infer the deploy strategy from manifests, Helm values, IaC and pipelines.

    Args:
        snap: Repository snapshot.
        extra: Additional ``path:line strategy`` evidence (e.g. compose-based deploy jobs).

    Returns:
        The detection.
    """
    evidence = [
        entry
        for f in snap.files
        if f.language in _INFRA_LANGUAGES and not is_test_path(f.path)
        for _, entry in _strategy_hits(f.path, snap.read(f.path))
    ]
    evidence.extend(extra)
    return StrategyDetection(_pick_strategy(evidence), tuple(evidence))


# --------------------------------------------------------------------------- CI findings

_RED_BUILD = re.compile(
    r"(?im)^[ \t]*(?:-[ \t]*)?(?:continue-on-error|allow_failure|continueOnError)[ \t]*:[ \t]*"
    r"[\"']?true\b"
)
_OR_TRUE = re.compile(
    r"(?i)(?<![\w-])(?:pytest|npm\s+(?:run\s+)?test|yarn\s+test|jest|vitest|mocha|go\s+test|dotnet\s+test"
    r"|cargo\s+test|rspec|phpunit|tox|mvn\b[^\n|]*\btest|gradlew?\b[^\n|]*\btest)\b[^\n]*"
    r"\|\|\s*(?:true|exit\s+0|:)\s*[\"']?\s*$",
    re.MULTILINE,
)
_TEST_WORDS = frozenset(
    {
        "test",
        "tests",
        "testing",
        "spec",
        "specs",
        "pytest",
        "jest",
        "vitest",
        "mocha",
        "rspec",
        "phpunit",
        "tox",
        "nox",
        "playwright",
        "cypress",
        "unittest",
        "unittests",
    }
)
_DELEGATES = re.compile(
    r"(?i)(?<![\w-])(?:make|just|task|nuke|bazel|earthly|dagger|gradlew?|mvnw?|mvn"
    r"|build\.(?:sh|ps1|cmd|cake))(?![\w-])"
)


def _mentions_tests(text: str) -> bool:
    """Tell whether text mentions test words (``RunAllIntegrationTests`` counts).

    Args:
        text: Pipeline lines.

    Returns:
        ``True`` when any line names a test word.
    """
    return any(set(tokens(line)) & _TEST_WORDS for line in text.splitlines() if _is_content(line))


def _enclosing_block(lines: Sequence[str], idx: int) -> tuple[int, int]:
    """Return the step or job block a key line belongs to.

    Args:
        lines: File lines.
        idx: Index of a key line (e.g. ``continue-on-error: true``).

    Returns:
        ``(parent index, end index)``; the whole file when there is no parent.
    """
    own = _indent(lines[idx])
    parent = next(
        (j for j in range(idx - 1, -1, -1) if _is_content(lines[j]) and _indent(lines[j]) < own),
        None,
    )
    if parent is None:
        return 0, len(lines)
    return parent, _block_end(lines, parent)


def red_build_findings(path: str, text: str) -> list[Finding]:
    """Find test jobs or steps allowed to fail (Book Step 5, pitfall 15).

    Args:
        path: Pipeline path.
        text: Pipeline content.

    Returns:
        ``REL-RED-BUILD-ALLOWED`` findings.
    """
    lines = text.splitlines()
    out: list[Finding] = []
    for match in _RED_BUILD.finditer(text):
        idx = text.count("\n", 0, match.start())
        start, end = _enclosing_block(lines, idx)
        if _mentions_tests("\n".join(lines[start:end])):
            header = lines[start].strip() if start != idx else ""
            out.append(RED_BUILD.at(path, idx + 1, evidence=lines[idx], key=header))
    for match in _OR_TRUE.finditer(text):
        idx = text.count("\n", 0, match.start())
        out.append(
            RED_BUILD.at(
                path,
                idx + 1,
                evidence=lines[idx],
                key="|| true",
                message="A CI test command ends in '|| true', so failing tests never fail it.",
            )
        )
    return out


def _runs_tests(ci: CiFile, text: str) -> bool:
    """Tell whether a pipeline appears to run tests (generous, to stay precise).

    Args:
        ci: Pipeline file.
        text: Its content.

    Returns:
        ``True`` when the file or its commands mention tests or delegate to a build tool.
    """
    return (
        bool(set(tokens(ci.path)) & _TEST_WORDS)
        or _mentions_tests(text)
        or bool(_DELEGATES.search(text))
    )


# --------------------------------------------------------------------------- flags

_FLAG_CALL = re.compile(
    # The lookbehind starts a receiver only at an identifier boundary; without it the
    # optional receiver re-scans every suffix of a long identifier (quadratic on minified JS).
    r"(?<![\w$])(?:(?P<recv>[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*){0,4})\??\.)?"
    r"(?P<fn>is_enabled|isEnabled|IsEnabled|IsEnabledAsync|is_feature_enabled|isFeatureEnabled"
    r"|variation|boolVariation|bool_variation|BoolVariation|stringVariation|string_variation"
    r"|StringVariation|getBooleanValue|get_boolean_value|GetBooleanValue|GetBooleanValueAsync"
    r"|getBooleanDetails|isOn|is_on|IsOn|getTreatment|get_treatment|flag_is_active"
    r"|switch_is_active)\s*\(\s*(?:\w+\s*,\s*)?(?P<q>[\"'`])(?P<key>[A-Za-z0-9][\w.:/-]{1,99})(?P=q)"
)
_FLAG_STRONG = re.compile(
    r"\[FeatureGate\(\s*\"(?P<key>[A-Za-z0-9][\w.:/-]{1,99})\""
    r"|\bFlipper(?:\.enabled\?\(\s*|\[\s*)(?::|[\"'])(?P<key2>[A-Za-z0-9][\w.:/-]{1,99})"
)
_STRONG_FUNCTIONS = frozenset(
    {
        "is_feature_enabled",
        "isFeatureEnabled",
        "boolVariation",
        "bool_variation",
        "BoolVariation",
        "stringVariation",
        "string_variation",
        "StringVariation",
        "getBooleanValue",
        "get_boolean_value",
        "GetBooleanValue",
        "GetBooleanValueAsync",
        "getBooleanDetails",
        "flag_is_active",
        "switch_is_active",
    }
)
_FLAG_RECEIVERS = frozenset(
    {
        "flag",
        "flags",
        "feature",
        "features",
        "toggle",
        "toggles",
        "unleash",
        "launchdarkly",
        "ld",
        "flagsmith",
        "openfeature",
        "growthbook",
        "configcat",
        "split",
        "gate",
        "gates",
        "experiment",
        "experiments",
        "waffle",
        "optimizely",
        "statsig",
    }
)
_FLAG_MANIFEST = re.compile(
    r"(?:^|/)(?:package\.json|requirements[^/]*\.txt|pyproject\.toml|Pipfile|setup\.cfg|setup\.py"
    r"|[^/]+\.csproj|Directory\.Packages\.props|packages\.config|pom\.xml|build\.gradle(?:\.kts)?"
    r"|Gemfile|go\.mod|composer\.json)$"
)
_FLAG_SDK = re.compile(
    r"(?i)launchdarkly|unleash|flagsmith|openfeature|open-feature|featuremanagement|configcat"
    r"|growthbook|splitio|togglz|ff4j|django-waffle|flipper|flipt|featurehub|optimizely|statsig"
)
_FLAG_NEEDLES = (
    "nabled",
    "ariation",
    "_active",
    "Value",
    "isOn",
    "is_on",
    "IsOn",
    "reatment",
    "Feature",
    "Flipper",
)


def _flag_sdk_present(snap: RepoSnapshot) -> bool:
    """Tell whether a dependency manifest declares a feature-flag SDK.

    Args:
        snap: Repository snapshot.

    Returns:
        ``True`` when any manifest names a known flag library.
    """
    return any(
        _FLAG_SDK.search(snap.read(f.path)) for f in snap.files if _FLAG_MANIFEST.search(f.path)
    )


def _file_flags(text: str, sdk: bool) -> Iterator[tuple[str, int]]:
    """Yield ``(key, offset)`` for flag evaluations in one source file.

    Args:
        text: Source text.
        sdk: Whether a flag SDK is declared (generic calls are then trusted).

    Yields:
        Flag keys with their offsets.
    """
    if not any(needle in text for needle in _FLAG_NEEDLES):
        return
    for match in _FLAG_CALL.finditer(text):
        receiver = set(tokens(match["recv"] or ""))
        if sdk or match["fn"] in _STRONG_FUNCTIONS or receiver & _FLAG_RECEIVERS:
            yield match["key"], match.start("fn")
    for match in _FLAG_STRONG.finditer(text):
        yield match["key"] or match["key2"], match.start()


def flag_references(snap: RepoSnapshot) -> dict[str, list[tuple[str, int]]]:
    """Index feature-flag keys evaluated in non-test source files (Book Step 5, pitfall 9).

    Args:
        snap: Repository snapshot.

    Returns:
        Flag key to ``(path, line)`` references, keys and references sorted.
    """
    sdk = _flag_sdk_present(snap)
    refs: dict[str, list[tuple[str, int]]] = {}
    for f in snap.files:
        if f.language not in _CODE_LANGUAGES or is_test_path(f.path):
            continue
        text = snap.read(f.path)
        hits = list(_file_flags(text, sdk))
        line_of = line_index(text) if hits else None
        for key, offset in hits:
            refs.setdefault(key, []).append((f.path, line_of(offset) if line_of else 1))
    return {key: sorted(set(found)) for key, found in sorted(refs.items())}


def _pickaxe_first(git: GitRunner, key: str, paths: Sequence[str]) -> int | None:
    """Return when a flag key first entered the history of its files (``git log -S``).

    Args:
        git: Git runner.
        key: Flag key.
        paths: Files referencing it.

    Returns:
        Unix time of the oldest commit adding or removing the key, or ``None`` when the
        key is not in committed history.

    Raises:
        GitError: When git fails.
    """
    out = git(
        [
            "log",
            f"-S{key}",
            "--format=%at",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--",
            *paths,
        ]
    )
    stamps = [int(word) for word in out.split() if word.isdigit()]
    return min(stamps) if stamps else None


def _flag_age(
    key: str, paths: Sequence[str], commits: Sequence[Commit], cutoff: int, git: GitRunner | None
) -> int | None:
    """Date a flag key: first appearance of its files in history, refined with pickaxe.

    When none of the referencing files changed since the cutoff, the key has provably been
    there that long; otherwise ``git log -S`` (when a runner is available) dates the key
    itself, and without it the files' first appearance in history is the estimate.

    Args:
        key: Flag key.
        paths: Files referencing the key.
        commits: Shared history (``ctx.facts.commits()``).
        cutoff: Unix time before which a flag counts as stale.
        git: Git runner for the pickaxe refinement, or ``None``.

    Returns:
        Unix time of the first appearance, or ``None`` when the key cannot be dated.
    """
    wanted = frozenset(paths)
    touches = [c.timestamp for c in commits if any(ch.path in wanted for ch in c.files)]
    if touches and max(touches) <= cutoff:
        return min(touches)
    if git is not None:
        try:
            return _pickaxe_first(git, key, paths)
        except GitError:
            pass
    return min(touches) if touches else None


def stale_flag_findings(
    refs: Mapping[str, Sequence[tuple[str, int]]],
    snap: RepoSnapshot,
    ctx: Context,
    days: float,
) -> tuple[list[Finding], bool]:
    """Report flags older than ``days`` (plugin default threshold; Book Step 5, pitfall 9).

    Args:
        refs: Output of :func:`flag_references`.
        snap: Snapshot (for evidence lines).
        ctx: Context (clock, git, facts, deadline).
        days: Staleness threshold in days.

    Returns:
        ``(findings, partial)``; ``partial`` is ``True`` when the deadline stopped the check.
    """
    now = ctx.now.timestamp()
    cutoff = int(now - days * _SECONDS_PER_DAY)
    commits = ctx.facts.commits()
    out: list[Finding] = []
    for count, (key, places) in enumerate(refs.items()):
        if ctx.expired():
            return out, True
        paths = sorted({p for p, _ in places})
        first_seen = _flag_age(
            key, paths, commits, cutoff, ctx.git if count < _MAX_PICKAXE else None
        )
        if first_seen is None or first_seen > cutoff:
            continue
        path, line = places[0]
        elapsed = int((now - first_seen) // _SECONDS_PER_DAY)
        first = datetime.fromtimestamp(first_seen, tz=timezone.utc).date().isoformat()
        out.append(
            STALE_FLAG.at(
                path,
                line,
                evidence=evidence_at(snap.read(path), line),
                key=key,
                message=(
                    f"Feature flag '{key}' has been in the code for about {elapsed} days (first "
                    f"seen {first}, {len(paths)} file(s)), past the {days:g}-day cleanup "
                    "threshold."
                ),
            )
        )
    return out, False


# --------------------------------------------------------------------------- run


@dataclass(frozen=True)
class _Pipelines:
    """Everything learned from pipeline and Argo CD files.

    Attributes:
        files: Pipelines found.
        texts: Their contents.
        findings: Red-build and test-wiring findings.
        automations: Per-unit automation results.
    """

    files: tuple[CiFile, ...]
    texts: Mapping[str, str]
    findings: tuple[Finding, ...]
    automations: tuple[Automation, ...]


def _discover(snap: RepoSnapshot) -> tuple[CiFile, ...]:
    """List pipelines and Argo CD applications.

    Args:
        snap: Repository snapshot.

    Returns:
        Pipeline files in path order.
    """
    found: list[CiFile] = []
    for f in snap.files:
        system = ci_system(f.path)
        if system:
            found.append(CiFile(system, f.path))
        elif f.language == "yaml" and _is_argo_application(snap.read(f.path)):
            found.append(CiFile("argo-cd", f.path))
    return tuple(found)


def _has_tests(snap: RepoSnapshot) -> bool:
    """Tell whether the repository contains test source files.

    Args:
        snap: Repository snapshot.

    Returns:
        ``True`` when any code file is a test file.
    """
    return any(f.language in _CODE_LANGUAGES and is_test_path(f.path) for f in snap.files)


def _pipelines(snap: RepoSnapshot) -> _Pipelines:
    """Read pipelines, classify automation and find pipeline findings.

    Args:
        snap: Repository snapshot.

    Returns:
        The pipeline facts.
    """
    files = _discover(snap)
    texts = {ci.path: snap.read(ci.path) for ci in files}
    findings: list[Finding] = []
    for ci in files:
        if ci.system != "argo-cd":
            findings.extend(red_build_findings(ci.path, texts[ci.path]))
    builders = [ci for ci in files if ci.system != "argo-cd"]
    if (
        builders
        and not any(_runs_tests(ci, texts[ci.path]) for ci in builders)
        and _has_tests(snap)
    ):
        findings.append(CI_NO_TESTS.at(builders[0].path, None, key="ci-no-tests"))
    automations = tuple(a for ci in files for a in pipeline_automation(ci, texts[ci.path]))
    return _Pipelines(files, MappingProxyType(texts), tuple(findings), automations)


def _has_code(snap: RepoSnapshot) -> bool:
    """Tell whether the repository has application source code.

    Args:
        snap: Repository snapshot.

    Returns:
        ``True`` when any non-test code file exists.
    """
    return any(f.language in _CODE_LANGUAGES and not is_test_path(f.path) for f in snap.files)


def _migration_findings(snap: RepoSnapshot, ctx: Context) -> tuple[list[Finding], bool]:
    """Lint every migration in the snapshot.

    Args:
        snap: Repository snapshot.
        ctx: Context (deadline).

    Returns:
        ``(findings, partial)``.
    """
    out: list[Finding] = []
    for f in snap.files:
        if not is_migration_path(f.path):
            continue
        if ctx.expired():
            return out, True
        out.extend(lint_migration(f.path, snap.read(f.path)))
    return out, False


def _deploy_scripts(snap: RepoSnapshot) -> list[str]:
    """Find hand-run deploy scripts (``deploy.sh``, ``fabfile.py``, Makefile ``deploy:``).

    Args:
        snap: Repository snapshot.

    Returns:
        Their paths.
    """
    found = [f.path for f in snap.files if _DEPLOY_SCRIPT.search(f.path)]
    found += [
        f.path
        for f in snap.files
        if f.path.rsplit("/", 1)[-1] == "Makefile"
        and re.search(r"(?m)^deploy[\w-]*[ \t]*:", snap.read(f.path))
    ]
    return sorted(found)


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Analyze release readiness (Book Step 5).

    Args:
        snap: Repository snapshot.
        cfg: Configuration (``stale_flag_days`` threshold).
        ctx: Context (clock, git, facts, deadline).

    Returns:
        Findings sorted by path, line and rule, plus :class:`ReleaseMetrics`.
    """
    errors: list[str] = []
    pipes = _pipelines(snap)
    findings = list(pipes.findings)
    if not pipes.files and _has_code(snap):
        findings.append(NO_CI.at(None, key="no-ci"))
    basic = [f"{a.basic} basic" for a in pipes.automations if a.basic]
    partial = ctx.expired()
    strategy = StrategyDetection(None, ()) if partial else detect_deploy_strategy(snap, basic)
    level, evidence = classify_automation(
        pipes.automations,
        [ci.path for ci in pipes.files if ci.system != "argo-cd"],
        _deploy_scripts(snap),
    )
    if not partial:
        migrations, partial = _migration_findings(snap, ctx)
        findings.extend(migrations)
    if not partial:
        partial = _flag_phase(snap, cfg, ctx, findings, errors)
    if partial:
        errors.append("deadline reached: release results are partial")
    metrics: ReleaseMetrics = {
        "ci_systems": sorted({ci.system for ci in pipes.files}),
        "deploy_strategy": strategy.strategy,
        "automation": level,
        "automation_evidence": evidence,
    }
    if partial:
        metrics["partial"] = True
    return AnalyzerResult("release", sort_findings(findings), dict(metrics), tuple(errors))


def _flag_phase(
    snap: RepoSnapshot, cfg: Config, ctx: Context, findings: list[Finding], errors: list[str]
) -> bool:
    """Run the stale-flag check, appending to ``findings``/``errors``.

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context.
        findings: Finding sink.
        errors: Error sink.

    Returns:
        ``True`` when the deadline cut the check short.
    """
    if ctx.expired():
        return True
    refs = flag_references(snap)
    if not refs:
        return False
    if ctx.git is None and not ctx.facts.commits():
        errors.append("git history unavailable: stale feature flags were not checked")
        return False
    days = float(cfg.thresholds.get("stale_flag_days", DEFAULT_STALE_FLAG_DAYS))
    stale, partial = stale_flag_findings(refs, snap, ctx, days)
    findings.extend(stale)
    return partial


ANALYZER = AnalyzerSpec(
    name="release",
    steps=(5,),
    rules=(NO_CI, BREAKING_MIGRATION, STALE_FLAG, RED_BUILD, CI_NO_TESTS),
    run=run,
    thresholds=MappingProxyType({"stale_flag_days": DEFAULT_STALE_FLAG_DAYS}),
)
"""Registry entry for the release analyzer."""

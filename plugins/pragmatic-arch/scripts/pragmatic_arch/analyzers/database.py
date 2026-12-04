"""Database ownership analyzer (Book Steps 4 and 7): shared tables, cross-module SQL, shared DBs.

The book's data rules for a modular monolith are: split data logically from day one (a
schema per module, a connection string per module), let cross-module data flow only through
public APIs or events, and never let several deployment units share one database (the
distributed-monolith smell). This analyzer collects evidence for those rules:

* **Declarations** (Strategy + Registry, :data:`TABLE_STRATEGIES`): SQL ``CREATE TABLE`` /
  ``CREATE SCHEMA`` (in ``.sql`` files and in SQL string literals), SQLAlchemy / SQLModel /
  Alembic, Django models, JPA ``@Entity``/``@Table``, EF Core (``DbSet<>``, ``ToTable``,
  ``[Table]``, migrations, ``HasDefaultSchema``), TypeORM / Sequelize / Knex / Drizzle,
  Prisma ``model`` blocks and GORM ``TableName()``.
* **References**: table names in raw SQL (string literals and ``.sql`` files: ``FROM``,
  ``JOIN``, ``INTO``, ``UPDATE``, ``REFERENCES``) and ORM foreign keys.
* **Connections**: database URLs and ADO.NET connection strings in config and code, compose
  services (YAML anchors resolved), Kubernetes workloads (including ``secretKeyRef``), and DB
  clients built in shared libraries that several deployables depend on. Secrets are never
  echoed: identities keep only scheme, host, port and database name, evidence is redacted.

Owners are modules (``ctx.facts.module_map()``, else directories named like a declared
schema), else deployables (when there are at least two), else nobody. Tables declared only
in unowned files (one central migrations folder) get an *inferred* owner: the owner whose
name matches the table, else the only owner writing it.

Rules: ``DB-SHARED-TABLE``, ``DB-CROSS-MODULE-QUERY``, ``DB-SHARED-CONNECTION`` (category
``shared-database``) and ``DB-NO-SCHEMA-PER-MODULE`` (info). Severity is HIGH when the
sharing crosses deployment units and MEDIUM inside one unit (a module boundary leak).

Examples:
    >>> [r.name for r in sql_table_refs("SELECT * FROM loans.loans JOIN catalog.tools t")]
    ['loans', 'tools']
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import PurePosixPath

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot, SourceFile
from pragmatic_arch.core.metrics import DatabaseMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import line_index, line_text, tokens

__all__ = [
    "ANALYZER",
    "RULES",
    "TABLE_STRATEGIES",
    "ConnRef",
    "Deployable",
    "Literal",
    "SchemaDecl",
    "TableDecl",
    "TableRef",
    "compose_services",
    "connection_identities",
    "extract_declarations",
    "extract_references",
    "infer_deployables",
    "is_test_path",
    "k8s_workloads",
    "name_tokens",
    "normalise_connection",
    "singular",
    "snake_case",
    "sql_table_refs",
    "string_literals",
]

# --- rules (data) ----------------------------------------------------------------------------

SHARED_TABLE = Rule(
    "DB-SHARED-TABLE",
    "shared-database",
    Severity.HIGH,
    4,
    "The same table is declared or mapped by more than one module or service.",
    "Give the table one owner; other modules read it through the owner's public API or "
    "react to its events. Keep a schema per module so the boundary stays visible "
    "(Book Step 4: data isolation; Step 7: schema per module).",
)
CROSS_QUERY = Rule(
    "DB-CROSS-MODULE-QUERY",
    "shared-database",
    Severity.MEDIUM,
    4,
    "Raw SQL in one module reads or writes a table owned by another module.",
    "Replace the query with a call to the owning module's public API (or a read model fed "
    "by its events). Cross-schema access needs an explicit schema name and should be rare "
    "(Book Step 4: modules never reach into each other's data).",
    confidence="medium",
)
SHARED_CONNECTION = Rule(
    "DB-SHARED-CONNECTION",
    "shared-database",
    Severity.HIGH,
    4,
    "Several deployment units use the same database.",
    "Give each deployment unit its own database (or at least its own schema and "
    "credentials) and move cross-unit data exchange to APIs or events; a database shared "
    "by services makes them a distributed monolith (Book Step 4: microservices).",
)
NO_SCHEMA = Rule(
    "DB-NO-SCHEMA-PER-MODULE",
    "shared-database",
    Severity.INFO,
    7,
    "Modules keep their tables in one shared schema instead of a schema per module.",
    "Start each module with its own schema and its own connection-string key (all pointing "
    "at one database at first) so a later split is a configuration change "
    "(Book Step 7, Stage 1: schema per module).",
)
RULES: tuple[Rule, ...] = (SHARED_TABLE, CROSS_QUERY, SHARED_CONNECTION, NO_SCHEMA)
"""Every rule this analyzer can report."""

UNOWNED = "(unowned)"
"""Owner key used in ``tables_by_owner`` for tables declared outside any owner."""

_INFRA_TABLES = frozenset(
    {
        "schema_migrations",
        "migrations",
        "alembic_version",
        "django_migrations",
        "flyway_schema_history",
        "__efmigrationshistory",
        "knex_migrations",
        "knex_migrations_lock",
        "outbox",
        "outbox_messages",
        "outboxmessages",
        "inbox",
        "inbox_messages",
        "inboxmessages",
        "processed_messages",
        "integrationeventlog",
        "databasechangelog",
        "databasechangeloglock",
        "sequelizemeta",
    }
)
"""Bookkeeping tables every module or service legitimately has its own copy of."""

# --- lexer -------------------------------------------------------------------------------------

_PY_TOKENS = re.compile(
    r"""(?P<c>\#[^\n]*)
      | [rRbBuUfF]{0,2}(?P<s>\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''
                           |"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')""",
    re.VERBOSE | re.DOTALL,
)
_C_TOKENS = re.compile(
    r"""(?P<c>//[^\n]*|/\*.*?\*/)
      | [@$]?(?P<s>\"\"\"(?:\\.|[^\\])*?\"\"\"|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'
               |`(?:\\.|[^`\\])*`)""",
    re.VERBOSE | re.DOTALL,
)
_CODE_LANGUAGES = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "php", "ruby"}
)
_HASH_LANGUAGES = frozenset({"python", "ruby"})


@dataclass(frozen=True)
class Literal:
    """One string literal of a source file.

    Attributes:
        value: Text between the quotes (escapes kept as written).
        offset: Offset of the first character of ``value`` in the file.
        line: 1-based line of that first character.
    """

    value: str
    offset: int
    line: int


def _tokens_for(language: str) -> re.Pattern[str] | None:
    """Pick the comment/string tokenizer of a language family.

    Args:
        language: Language from :func:`pragmatic_arch.core.fs.detect_language`.

    Returns:
        The tokenizer, or ``None`` for non-code languages.
    """
    if language not in _CODE_LANGUAGES:
        return None
    return _PY_TOKENS if language in _HASH_LANGUAGES else _C_TOKENS


def _quote_width(raw: str) -> int:
    """Return how many quote characters open (and close) a literal.

    Args:
        raw: The literal including its quotes.

    Returns:
        3 for triple-quoted literals, else 1.
    """
    return 3 if raw[:3] in ('"""', "'''") and len(raw) >= 6 else 1


def string_literals(text: str, language: str) -> tuple[Literal, ...]:
    """List the string literals of a code file (comments are skipped).

    Args:
        text: File content.
        language: Language of the file.

    Returns:
        Literals in file order; empty for non-code languages.
    """
    pattern = _tokens_for(language)
    if pattern is None:
        return ()
    line_of = line_index(text)
    found = []
    for match in pattern.finditer(text):
        raw = match.group("s")
        if raw is None:
            continue
        width = _quote_width(raw)
        start = match.start("s") + width
        found.append(Literal(raw[width:-width], start, line_of(start)))
    return tuple(found)


def _mask_sql_comments(text: str) -> str:
    """Blank SQL comments while keeping offsets and line numbers.

    Args:
        text: SQL text.

    Returns:
        Same-length text without ``--`` and ``/* */`` comments.
    """
    return _SQL_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


_SQL_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)

# --- names -------------------------------------------------------------------------------------

_SNAKE_1 = re.compile(r"(.)([A-Z][a-z]+)")
_SNAKE_2 = re.compile(r"([a-z0-9])([A-Z])")
_ES_ENDINGS = ("sses", "xes", "ches", "shes", "zes")


def singular(word: str) -> str:
    """Naively singularise an English identifier word (good enough for table names).

    Args:
        word: Lowercase word.

    Returns:
        The singular form (``orders`` → ``order``, ``categories`` → ``category``).
    """
    if len(word) <= 3:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(_ES_ENDINGS):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def name_tokens(name: str) -> tuple[str, ...]:
    """Split a module, service, schema or table name into singular lowercase words.

    Args:
        name: Name such as ``Ordering.API`` or ``order_lines``.

    Returns:
        The words, singularised.
    """
    return tuple(singular(word) for word in tokens(re.sub(r"[.\-/\s]+", "_", name)))


def snake_case(name: str) -> str:
    """Convert a class name to the snake_case table name most ORMs derive from it.

    Args:
        name: Class name such as ``OrderLine``.

    Returns:
        ``order_line``.
    """
    return _SNAKE_2.sub(r"\1_\2", _SNAKE_1.sub(r"\1_\2", name)).lower()


_TEST_SEGMENTS = frozenset(
    {"test", "tests", "__tests__", "spec", "specs", "testing", "testdata", "fixtures", "e2e"}
)
_TEST_FILE = re.compile(
    r"(^test_.*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Tests?\.(java|kt|cs)$)"
)


def is_test_path(path: str) -> bool:
    """Tell whether a path belongs to tests or fixtures (excluded from ownership checks).

    Args:
        path: Repository-relative POSIX path.

    Returns:
        ``True`` for test files, test projects and fixture folders.
    """
    *dirs, name = path.split("/")
    if _TEST_FILE.search(name):
        return True
    return any(d.lower() in _TEST_SEGMENTS or d.lower().endswith("tests") for d in dirs)


# --- SQL references ------------------------------------------------------------------------

_QUOTED = r"""[`"\[]?[A-Za-z_][\w$]*[`"\]]?"""
_QNAME = rf"(?P<q>(?:{_QUOTED}\.){{0,2}}{_QUOTED})(?![\w$.])"
_SQL_REF = re.compile(rf"\b(?P<kw>FROM|JOIN|INTO|UPDATE|REFERENCES)\s+{_QNAME}", re.IGNORECASE)
_SQL_FUNCTION_OPEN = re.compile(
    r"\b(?:EXTRACT|TRIM|SUBSTRING|OVERLAY|POSITION)\s*\([^()]*$", re.IGNORECASE
)
_DELETE_BEFORE = re.compile(r"\bDELETE\s+$", re.IGNORECASE)
_SQL_KEYWORDS = frozenset(
    {
        "select",
        "set",
        "where",
        "values",
        "lateral",
        "unnest",
        "only",
        "table",
        "the",
        "a",
        "an",
        "dual",
        "generate_series",
        "json_table",
        "openjson",
    }
)
_SQL_SHAPE_UPPER = re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|MERGE|FROM|JOIN|INTO)\b")
_SQL_SHAPE_LOWER = re.compile(
    r"^\s*(?:select\s|insert\s+into\s|update\s+\S+\s+set\s|delete\s+from\s|with\s+\w+\s+as\s)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SqlRef:
    """A table named in a SQL text.

    Attributes:
        schema: Lowercase schema, if qualified.
        name: Lowercase table name.
        write: ``True`` for ``INSERT INTO``, ``UPDATE`` and ``DELETE FROM``.
        offset: Offset of the table name in the SQL text.
    """

    schema: str | None
    name: str
    write: bool
    offset: int


def _split_qualified(raw: str) -> tuple[str | None, str]:
    """Split ``[db.]schema.table`` (quotes allowed) into lowercase parts.

    Args:
        raw: Qualified name as written.

    Returns:
        ``(schema or None, table)``.
    """
    parts = [p.strip('`"[]').lower() for p in raw.split(".")]
    return (parts[-2] if len(parts) > 1 else None), parts[-1]


def sql_table_refs(sql: str) -> tuple[SqlRef, ...]:
    """Find tables referenced by a SQL text.

    Args:
        sql: SQL statement(s); comments should already be removed.

    Returns:
        References in text order (keywords, function arguments and placeholders skipped).
    """
    found = []
    for match in _SQL_REF.finditer(sql):
        kw = match.group("kw").upper()
        if kw == "FROM" and _SQL_FUNCTION_OPEN.search(sql, 0, match.start()):
            continue
        schema, name = _split_qualified(match.group("q"))
        if name in _SQL_KEYWORDS:
            continue
        write = kw in ("INTO", "UPDATE") or (
            kw == "FROM" and bool(_DELETE_BEFORE.search(sql, 0, match.start()))
        )
        found.append(SqlRef(schema, name, write, match.start("q")))
    return tuple(found)


def _looks_like_sql(value: str) -> bool:
    """Tell whether a string literal holds SQL rather than prose.

    Args:
        value: Literal content.

    Returns:
        ``True`` for upper-case SQL keywords or a statement-shaped lowercase string.
    """
    return bool(_SQL_SHAPE_UPPER.search(value) or _SQL_SHAPE_LOWER.match(value))


# --- declarations ------------------------------------------------------------------------------


@dataclass(frozen=True)
class TableDecl:
    """A table declared or mapped by a file.

    Attributes:
        name: Lowercase table name.
        schema: Lowercase schema, when declared.
        path: Declaring file.
        line: 1-based line of the declaration.
        strategy: Extraction strategy (``sql``, ``sqlalchemy``, ``django``, ``jpa`` ...).
        evidence: The declaring line.
    """

    name: str
    schema: str | None
    path: str
    line: int
    strategy: str
    evidence: str

    @property
    def key(self) -> str:
        """Return the comparison key (``schema.table`` or ``table``).

        Returns:
            The key.
        """
        return f"{self.schema}.{self.name}" if self.schema else self.name


@dataclass(frozen=True)
class SchemaDecl:
    """A schema declared by a file (``CREATE SCHEMA``, ``HasDefaultSchema`` ...).

    Attributes:
        name: Lowercase schema name.
        path: Declaring file.
        line: 1-based line.
    """

    name: str
    path: str
    line: int


@dataclass(frozen=True)
class _Raw:
    """A declaration found by a strategy, before path/evidence are attached."""

    offset: int
    name: str
    schema: str | None = None
    is_schema: bool = False
    tag: str = ""


Extractor = Callable[[str, str], Iterable[_Raw]]
"""``(path, text) -> raw declarations`` (one Strategy per ORM or dialect)."""


@dataclass(frozen=True)
class TableStrategy:
    """One way of declaring tables (Strategy pattern; see :data:`TABLE_STRATEGIES`).

    Attributes:
        name: Strategy name reported in :attr:`TableDecl.strategy`.
        languages: Languages it applies to.
        suffixes: File suffixes it applies to regardless of language.
        needles: Cheap substrings; the extractor runs only when one is present.
        extract: The extractor.
    """

    name: str
    languages: frozenset[str]
    suffixes: tuple[str, ...]
    needles: tuple[str, ...]
    extract: Extractor = field(repr=False)

    def applies(self, path: str, language: str, text: str) -> bool:
        """Tell whether the strategy should run on a file.

        Args:
            path: File path.
            language: File language.
            text: File content.

        Returns:
            ``True`` when language or suffix match and a needle is present.
        """
        relevant = language in self.languages or path.endswith(self.suffixes)
        return relevant and any(n in text for n in self.needles)


_CREATE_TABLE = re.compile(
    r"\bcreate\s+(?:or\s+replace\s+)?(?P<tmp>(?:global\s+|local\s+)?(?:temporary|temp)\s+)?"
    r"(?:unlogged\s+|virtual\s+)?table\s+(?:if\s+not\s+exists\s+)?(?!if\s)"
    rf"{_QNAME}",
    re.IGNORECASE,
)
_CREATE_SCHEMA = re.compile(
    r"\bcreate\s+schema\s+(?:if\s+not\s+exists\s+)?[`\"\[]?(?P<n>[A-Za-z_]\w*)", re.IGNORECASE
)


def _sql_raw(sql: str, base: int) -> Iterator[_Raw]:
    """Yield table and schema declarations of a SQL text.

    Args:
        sql: SQL text (comments removed).
        base: Offset of ``sql`` in its file.

    Yields:
        Raw declarations.
    """
    for match in _CREATE_TABLE.finditer(sql):
        if match.group("tmp"):
            continue
        schema, name = _split_qualified(match.group("q"))
        yield _Raw(base + match.start(), name, schema)
    for match in _CREATE_SCHEMA.finditer(sql):
        yield _Raw(base + match.start(), match.group("n").lower(), is_schema=True)


def _extract_sql(path: str, text: str) -> Iterator[_Raw]:
    """Extract declarations from a ``.sql`` file or from SQL literals of a code file.

    Args:
        path: File path.
        text: File content.

    Yields:
        Raw declarations.
    """
    if path.endswith(".sql"):
        yield from _sql_raw(_mask_sql_comments(text), 0)
        return
    language = _language_of(path)
    for lit in string_literals(text, language):
        if re.search(r"(?i)create\s+(?:table|schema)", lit.value):
            yield from _sql_raw(lit.value, lit.offset)


_SUFFIX_LANGUAGE = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".java": "java",
    ".kt": "kotlin",
    ".cs": "csharp",
    ".go": "go",
    ".rb": "ruby",
    ".php": "php",
}


def _language_of(path: str) -> str:
    """Return the code language of a path from its suffix.

    Args:
        path: File path.

    Returns:
        Language name, or ``other``.
    """
    return _SUFFIX_LANGUAGE.get(PurePosixPath(path).suffix.lower(), "other")


_SA_TABLENAME = re.compile(r"__tablename__\s*(?::\s*\w+\s*)?=\s*[\"'](?P<n>\w+)[\"']")
_SA_SCHEMA_ARG = re.compile(r"[\"']schema[\"']\s*:\s*[\"'](?P<s>\w+)[\"']")
_SA_KW_SCHEMA = re.compile(r"\bschema\s*=\s*[\"'](?P<s>\w+)[\"']")
_SA_METADATA = re.compile(r"\bMetaData\(\s*schema\s*=\s*[\"'](?P<s>\w+)[\"']")
_SA_TABLE_CALL = re.compile(r"\b(?:Table|op\.create_table)\(\s*[\"'](?P<n>\w+)[\"']")
_SQLMODEL = re.compile(r"^class\s+(?P<n>\w+)\([^)]*SQLModel[^)]*table\s*=\s*True", re.MULTILINE)
_NEXT_CLASS = re.compile(r"^\S", re.MULTILINE)


def _class_body(text: str, start: int) -> str:
    """Return the text from ``start`` up to the next top-level statement.

    Args:
        text: File content.
        start: Offset inside a class header line.

    Returns:
        The class body (header line included).
    """
    eol = text.find("\n", start)
    if eol < 0:
        return text[start:]
    nxt = _NEXT_CLASS.search(text, eol + 1)
    return text[start : nxt.start() if nxt else len(text)]


def _call_region(text: str, start: int) -> str:
    """Return the text of a call starting at ``start`` up to its balancing parenthesis.

    Args:
        text: File content.
        start: Offset of the call's opening parenthesis or before it.

    Returns:
        The call text (capped at 4,000 characters when unbalanced).
    """
    depth = 0
    for index in range(text.find("(", start), min(len(text), start + 4000)):
        char = text[index]
        depth += (char == "(") - (char == ")")
        if depth == 0:
            return text[start : index + 1]
    return text[start : start + 4000]


def _extract_sqlalchemy(_path: str, text: str) -> Iterator[_Raw]:
    """Extract SQLAlchemy, SQLModel and Alembic table declarations.

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations.
    """
    default = _SA_METADATA.search(text)
    default_schema = default.group("s").lower() if default else None
    for match in _SA_TABLENAME.finditer(text):
        body = _class_body(text, match.start())
        arg = _SA_SCHEMA_ARG.search(body)
        schema = arg.group("s").lower() if arg else default_schema
        yield _Raw(match.start(), match.group("n").lower(), schema)
    for match in _SQLMODEL.finditer(text):
        if "__tablename__" not in _class_body(text, match.start()):
            yield _Raw(match.start(), match.group("n").lower(), default_schema)
    for match in _SA_TABLE_CALL.finditer(text):
        arg = _SA_KW_SCHEMA.search(_call_region(text, match.start()))
        schema = arg.group("s").lower() if arg else default_schema
        yield _Raw(match.start(), match.group("n").lower(), schema)


_DJANGO_MODEL = re.compile(r"^class\s+(?P<n>\w+)\((?P<b>[^)]*\bModel\b[^)]*)\)\s*:", re.MULTILINE)
_DJANGO_DB_TABLE = re.compile(r"\bdb_table\s*=\s*(?P<q>[\"'])(?P<t>.+?)(?P=q)")
_DJANGO_ABSTRACT = re.compile(r"\babstract\s*=\s*True\b")


def _django_app(path: str) -> str:
    """Return the Django app label of a models file.

    Args:
        path: ``<app>/models.py`` or ``<app>/models/<x>.py``.

    Returns:
        The app directory name (lowercase).
    """
    parts = path.split("/")
    index = len(parts) - 2 if parts[-1] == "models.py" else len(parts) - 3
    return parts[index].lower() if index >= 0 else ""


def _extract_django(path: str, text: str) -> Iterator[_Raw]:
    """Extract Django model tables (``<app>_<model>`` unless ``Meta.db_table``).

    Args:
        path: File path.
        text: File content.

    Yields:
        Raw declarations.
    """
    if not (path.endswith("models.py") or "/models/" in path):
        return
    app = _django_app(path)
    for match in _DJANGO_MODEL.finditer(text):
        body = _class_body(text, match.start())
        if _DJANGO_ABSTRACT.search(body):
            continue
        custom = _DJANGO_DB_TABLE.search(body)
        if custom:
            schema, name = _split_qualified(custom.group("t"))
        else:
            schema, name = None, f"{app}_{match.group('n').lower()}"
        yield _Raw(match.start(), name, schema)


_JPA_ENTITY = re.compile(r"@Entity\b(?:\s*\((?P<args>[^)]*)\))?")
_JPA_TABLE = re.compile(r"@Table\s*\((?P<args>[^)]*)\)")
_JPA_CLASS = re.compile(r"\b(?:class|record)\s+(?P<n>\w+)")
_ARG_NAME = re.compile(r"\bname\s*=\s*\"(?P<v>\w+)\"")
_ARG_SCHEMA = re.compile(r"\bschema\s*=\s*\"(?P<v>\w+)\"")


def _arg(pattern: re.Pattern[str], args: str | None) -> str | None:
    """Read one annotation argument.

    Args:
        pattern: Argument pattern with a ``v`` group.
        args: Annotation argument text.

    Returns:
        The lowercase value, or ``None``.
    """
    found = pattern.search(args or "")
    return found.group("v").lower() if found else None


def _extract_jpa(_path: str, text: str) -> Iterator[_Raw]:
    """Extract JPA entity tables (``@Table`` name/schema, else snake_case class name).

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations.
    """
    for match in _JPA_ENTITY.finditer(text):
        klass = _JPA_CLASS.search(text, match.end())
        if klass is None:
            continue
        before = text[
            max(
                text.rfind("}", 0, match.start()), text.rfind(";", 0, match.start()), 0
            ) : match.start()
        ]
        table = _JPA_TABLE.search(before + text[match.end() : klass.start()])
        table_args = table.group("args") if table else None
        name = (
            _arg(_ARG_NAME, table_args)
            or _arg(_ARG_NAME, match.group("args"))
            or snake_case(klass.group("n"))
        )
        yield _Raw(match.start(), name, _arg(_ARG_SCHEMA, table_args))


_EF_DBSET = re.compile(r"\bDbSet<\s*\w+\s*>\s+(?P<n>\w+)")
_EF_TO_TABLE = re.compile(r"\bToTable\(\s*\"(?P<n>\w+)\"\s*(?:,\s*(?:schema:\s*)?\"(?P<s>\w+)\")?")
_EF_ATTRIBUTE = re.compile(r"\[Table\(\s*\"(?P<n>\w+)\"\s*(?:,\s*Schema\s*=\s*\"(?P<s>\w+)\")?")
_EF_CREATE = re.compile(
    r"\bCreateTable\(\s*name:\s*\"(?P<n>\w+)\"\s*(?:,\s*schema:\s*\"(?P<s>\w+)\")?"
)
_EF_SCHEMA = re.compile(r"\b(?:HasDefaultSchema|EnsureSchema)\(\s*(?:name:\s*)?\"(?P<n>\w+)\"")


def _extract_efcore(_path: str, text: str) -> Iterator[_Raw]:
    """Extract EF Core mappings (``DbSet<>``, ``ToTable``, ``[Table]``, migrations).

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations (schemas from ``HasDefaultSchema``/``EnsureSchema`` too).
    """
    # A DbSet only names the table when no explicit mapping exists (tag "-dbset").
    for match in _EF_DBSET.finditer(text):
        yield _Raw(match.start(), match.group("n").lower(), tag="-dbset")
    for pattern in (_EF_TO_TABLE, _EF_ATTRIBUTE, _EF_CREATE):
        for match in pattern.finditer(text):
            schema = match.group("s")
            yield _Raw(match.start(), match.group("n").lower(), schema.lower() if schema else None)
    for match in _EF_SCHEMA.finditer(text):
        yield _Raw(match.start(), match.group("n").lower(), is_schema=True)


_TYPEORM_NAMED = re.compile(r"@Entity\(\s*[\"'](?P<n>\w+)[\"']")
_TYPEORM_OPTIONS = re.compile(r"@Entity\(\s*\{(?P<o>[^}]*)\}")
_TYPEORM_BARE = re.compile(r"@Entity\b(?:\(\s*\))?(?!\s*\()")
_OPT_NAME = re.compile(r"\b(?:name|tableName)\s*:\s*[\"'](?P<v>\w+)[\"']")
_OPT_SCHEMA = re.compile(r"\bschema\s*:\s*[\"'](?P<v>\w+)[\"']")
_JS_CLASS = re.compile(r"\bclass\s+(?P<n>\w+)")
_JS_CALLS = re.compile(
    r"(?:\.define\(\s*|\btableName\s*:\s*|\b(?:pg|mysql|sqlite)Table\(\s*"
    r"|(?:withSchema\(\s*[\"'](?P<s>\w+)[\"']\s*\)\s*)?\.createTable(?:IfNotExists)?\(\s*)"
    r"[\"'](?P<n>\w+)[\"']"
)


def _extract_js_orm(_path: str, text: str) -> Iterator[_Raw]:
    """Extract TypeORM, Sequelize, Knex and Drizzle table declarations.

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations.
    """
    for match in _TYPEORM_NAMED.finditer(text):
        yield _Raw(match.start(), match.group("n").lower())
    for match in _TYPEORM_OPTIONS.finditer(text):
        options = match.group("o")
        name = _arg(_OPT_NAME, options)
        klass = _JS_CLASS.search(text, match.end())
        if name is None and klass is not None:
            name = snake_case(klass.group("n"))
        if name:
            yield _Raw(match.start(), name, _arg(_OPT_SCHEMA, options))
    for match in _TYPEORM_BARE.finditer(text):
        klass = _JS_CLASS.search(text, match.end())
        if klass is not None:
            yield _Raw(match.start(), snake_case(klass.group("n")))
    for match in _JS_CALLS.finditer(text):
        schema = match.group("s")
        yield _Raw(match.start(), match.group("n").lower(), schema.lower() if schema else None)


_PRISMA_MODEL = re.compile(r"^model\s+(?P<n>\w+)\s*\{(?P<b>.*?)^\}", re.MULTILINE | re.DOTALL)
_PRISMA_MAP = re.compile(r"@@map\(\s*\"(?P<v>\w+)\"\s*\)")
_PRISMA_SCHEMA = re.compile(r"@@schema\(\s*\"(?P<v>\w+)\"\s*\)")


def _extract_prisma(_path: str, text: str) -> Iterator[_Raw]:
    """Extract Prisma models (``@@map`` / ``@@schema`` honoured).

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations.
    """
    for match in _PRISMA_MODEL.finditer(text):
        body = match.group("b")
        name = _arg(_PRISMA_MAP, body) or match.group("n").lower()
        yield _Raw(match.start(), name, _arg(_PRISMA_SCHEMA, body))


_GORM = re.compile(r"\bTableName\(\)\s*string\s*\{\s*return\s*\"(?P<n>\w+)\"")


def _extract_gorm(_path: str, text: str) -> Iterator[_Raw]:
    """Extract GORM ``TableName()`` overrides.

    Args:
        _path: File path (unused).
        text: File content.

    Yields:
        Raw declarations.
    """
    for match in _GORM.finditer(text):
        yield _Raw(match.start(), match.group("n").lower())


_CODE = frozenset(_CODE_LANGUAGES)
TABLE_STRATEGIES: tuple[TableStrategy, ...] = (
    TableStrategy("sql", _CODE | {"sql"}, (".sql",), ("CREATE", "create"), _extract_sql),
    TableStrategy(
        "sqlalchemy",
        frozenset({"python"}),
        (),
        ("__tablename__", "SQLModel", "Table(", "create_table"),
        _extract_sqlalchemy,
    ),
    TableStrategy("django", frozenset({"python"}), (), ("Model)",), _extract_django),
    TableStrategy("jpa", frozenset({"java", "kotlin"}), (), ("@Entity",), _extract_jpa),
    TableStrategy(
        "efcore",
        frozenset({"csharp"}),
        (),
        ("DbSet<", "ToTable(", "[Table(", "CreateTable(", "Schema("),
        _extract_efcore,
    ),
    TableStrategy(
        "js-orm",
        frozenset({"typescript", "javascript"}),
        (),
        ("@Entity", ".define(", "tableName", "Table(", "createTable"),
        _extract_js_orm,
    ),
    TableStrategy("prisma", frozenset(), (".prisma",), ("model ",), _extract_prisma),
    TableStrategy("gorm", frozenset({"go"}), (), ("TableName()",), _extract_gorm),
)
"""Table-declaration strategies (Registry); add one entry to support another ORM."""


def _apply_default_schema(tables: list[TableDecl], schemas: Sequence[SchemaDecl]) -> None:
    """Give EF Core tables of a file the file's ``HasDefaultSchema`` (when exactly one).

    Args:
        tables: Tables of one file (mutated in place).
        schemas: Schemas declared by the same file.
    """
    names = {s.name for s in schemas}
    if len(names) != 1:
        return
    (default,) = names
    for index, decl in enumerate(tables):
        if decl.schema is None and decl.strategy.startswith("efcore"):
            tables[index] = TableDecl(
                decl.name, default, decl.path, decl.line, decl.strategy, decl.evidence
            )


def extract_declarations(
    path: str, text: str, language: str
) -> tuple[tuple[TableDecl, ...], tuple[SchemaDecl, ...]]:
    """Run every applicable strategy on one file.

    Args:
        path: Repository-relative path.
        text: File content.
        language: File language.

    Returns:
        ``(tables, schemas)`` sorted by line; temporary tables and dynamic names skipped.
    """
    line_of = line_index(text)
    tables: list[TableDecl] = []
    schemas: list[SchemaDecl] = []
    for strategy in TABLE_STRATEGIES:
        if not strategy.applies(path, language, text):
            continue
        for raw in strategy.extract(path, text):
            line = line_of(raw.offset)
            if raw.is_schema:
                schemas.append(SchemaDecl(raw.name, path, line))
            else:
                evidence = line_text(text, line).strip()
                name = strategy.name + raw.tag
                tables.append(TableDecl(raw.name, raw.schema, path, line, name, evidence))
    if schemas:
        _apply_default_schema(tables, schemas)
    tables.sort(key=lambda d: (d.line, d.name))
    schemas.sort(key=lambda d: (d.line, d.name))
    return tuple(tables), tuple(schemas)


# --- references --------------------------------------------------------------------------------


@dataclass(frozen=True)
class TableRef:
    """A table referenced by raw SQL or an ORM foreign key.

    Attributes:
        name: Lowercase table name.
        schema: Lowercase schema, if qualified.
        path: Referencing file.
        line: 1-based line.
        write: ``True`` for writes (``INSERT``/``UPDATE``/``DELETE``).
        evidence: The referencing line.
    """

    name: str
    schema: str | None
    path: str
    line: int
    write: bool
    evidence: str


_FK = re.compile(r"\bForeignKey\(\s*[\"'](?P<t>\w+(?:\.\w+){1,2})[\"']")


def _fk_refs(text: str) -> Iterator[tuple[int, str | None, str]]:
    """Yield SQLAlchemy/Django foreign-key targets.

    Args:
        text: Python source.

    Yields:
        ``(offset, schema, table)``; Django ``app.Model`` becomes ``app_model``.
    """
    for match in _FK.finditer(text):
        parts = match.group("t").split(".")
        if len(parts) == 3:
            yield match.start("t"), parts[0].lower(), parts[1].lower()
        elif parts[1][:1].isupper():
            yield match.start("t"), None, f"{parts[0].lower()}_{parts[1].lower()}"
        else:
            yield match.start("t"), None, parts[0].lower()


def _sql_texts(text: str, language: str) -> Iterator[tuple[str, int]]:
    """Yield the SQL fragments of a file with their offsets.

    Args:
        text: File content.
        language: File language.

    Yields:
        ``(sql, offset)`` for a ``.sql`` file (whole) or each SQL-shaped literal.
    """
    if language == "sql":
        yield _mask_sql_comments(text), 0
        return
    for lit in string_literals(text, language):
        if _looks_like_sql(lit.value):
            yield lit.value, lit.offset


def extract_references(path: str, text: str, language: str) -> tuple[TableRef, ...]:
    """Find the tables a file reads or writes through raw SQL or foreign keys.

    Args:
        path: Repository-relative path.
        text: File content.
        language: File language.

    Returns:
        References in file order.
    """
    if language != "sql" and language not in _CODE_LANGUAGES:
        return ()
    line_of = line_index(text)
    found: list[tuple[int, str | None, str, bool]] = []
    for sql, base in _sql_texts(text, language):
        found.extend((base + r.offset, r.schema, r.name, r.write) for r in sql_table_refs(sql))
    if language == "python" and "ForeignKey(" in text:
        found.extend((offset, schema, name, False) for offset, schema, name in _fk_refs(text))
    found.sort(key=lambda item: item[0])
    refs = []
    for offset, schema, name, write in found:
        line = line_of(offset)
        refs.append(TableRef(name, schema, path, line, write, line_text(text, line).strip()))
    return tuple(refs)


# --- connections -------------------------------------------------------------------------------

_URL = re.compile(
    r"\b(?P<scheme>postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|sqlserver|mssql|oracle"
    r"|cockroachdb|jdbc:[a-z0-9]+(?::[a-z0-9]+)?)://(?P<rest>[^\s\"'<>`,]+)",
    re.IGNORECASE,
)
_ADO_HOST = re.compile(r"(?i)\b(?:server|host|data source|addr|address)\s*=\s*(?P<v>[^;\"'\n]+)")
_ADO_DB = re.compile(r"(?i)\b(?:database|initial catalog|dbname)\s*=\s*(?P<v>[^;\"'\n]+)")
_ADO_PORT = re.compile(r"(?i)\bport\s*=\s*(?P<v>\d+)")
_JDBC_DB = re.compile(r"(?i)\b(?:databaseName|database)=(?P<v>[^;&]+)")
_PLACEHOLDER = re.compile(r"[${}%<>]")


def _host_db_from_url(rest: str) -> tuple[str, str]:
    """Split the part after ``://`` into host and database (credentials dropped).

    Args:
        rest: URL remainder.

    Returns:
        ``(host[:port], database)``; database may be empty.
    """
    authority_path = rest.split("?", 1)[0]
    authority, _, path = authority_path.partition("/")
    host = authority.rpartition("@")[2]
    host, _, params = host.partition(";")
    database = path.split(";", 1)[0].split("/", 1)[0]
    if not database and params:
        found = _JDBC_DB.search(params)
        database = found.group("v") if found else ""
    return host.lower(), database


def normalise_connection(raw: str) -> str | None:
    """Reduce a database URL or ADO.NET connection string to a secret-free identity.

    Args:
        raw: A URL (``postgres://user:pw@host:5432/db``) or keyword form
            (``Host=h;Port=5432;Database=db;Password=...``).

    The database family is deliberately left out: the same server and database written
    as a URL in one place and as an ADO.NET string in another is still one database.

    Returns:
        ``host[:port]/database`` (lowercase), or ``None`` when no database name can be read
        or it is a placeholder.

    Examples:
        >>> normalise_connection("postgres://app:s3cret@DB:5432/shop?ssl=true")
        'db:5432/shop'
    """
    url = _URL.search(raw)
    if url:
        host, database = _host_db_from_url(url.group("rest"))
    else:
        host_match, db_match = _ADO_HOST.search(raw), _ADO_DB.search(raw)
        if not (host_match and db_match):
            return None
        host = host_match.group("v").strip().lower().replace(",", ":")
        port = _ADO_PORT.search(raw)
        if port and ":" not in host:
            host = f"{host}:{port.group('v')}"
        database = db_match.group("v").strip()
    if not database or _PLACEHOLDER.search(database):
        return None
    host = "*" if not host or _PLACEHOLDER.search(host) else host
    return f"{host}/{database.lower()}"


@dataclass(frozen=True)
class ConnRef:
    """One place where a database is configured.

    Attributes:
        identity: Secret-free database identity (see :func:`normalise_connection`) or
            ``k8s-secret:<secret>/<key>`` for Kubernetes secret references.
        path: File.
        line: 1-based line.
        deployable: Deployment unit the reference belongs to, if known.
    """

    identity: str
    path: str
    line: int
    deployable: str | None


_CONN_NEEDLES = ("://", "atabase=", "atabase =", "nitial Catalog", "nitial catalog")


def connection_identities(text: str) -> tuple[tuple[int, str], ...]:
    """Find database connection strings in any text, line by line.

    Args:
        text: File content.

    Returns:
        ``(line, identity)`` pairs (one per line at most).
    """
    if not any(needle in text for needle in _CONN_NEEDLES):
        return ()
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        identity = normalise_connection(line)
        if identity:
            found.append((number, identity))
    return tuple(found)


_DB_ENV_NAME = re.compile(r"(?i)(db|database|datasource|connection|postgres|mysql|mongo|sql)")
_ENV_NAME = re.compile(r"^\s*-\s*name:\s*[\"']?(?P<n>[\w.-]+)")
_SECRET_INLINE = re.compile(r"secretKeyRef:\s*\{(?P<b>[^}]*)\}|secretKeyRef:\s*$", re.MULTILINE)
_KV_NAME = re.compile(r"\bname:\s*[\"']?(?P<v>[\w.-]+)")
_KV_KEY = re.compile(r"\bkey:\s*[\"']?(?P<v>[\w.-]+)")


def _secret_refs(lines: Sequence[str]) -> Iterator[tuple[int, str]]:
    """Yield ``secretKeyRef`` identities of database-looking environment variables.

    Args:
        lines: Lines of one YAML document.

    Yields:
        ``(line number within lines, k8s-secret identity)``.
    """
    env_name = ""
    for index, line in enumerate(lines):
        named = _ENV_NAME.match(line)
        if named:
            env_name = named.group("n")
        if "secretKeyRef" not in line or not _DB_ENV_NAME.search(env_name):
            continue
        block = line.split("secretKeyRef", 1)[1] + " " + " ".join(lines[index + 1 : index + 3])
        name, key = _KV_NAME.search(block), _KV_KEY.search(block)
        if name and key:
            yield index + 1, f"k8s-secret:{name.group('v')}/{key.group('v')}"


# --- compose / k8s -----------------------------------------------------------------------------

_YAML_KEY = re.compile(r"^(?P<i>\s*)(?P<k>[\w.\-]+)\s*:\s*(?P<v>.*)$")
_ANCHOR = re.compile(r"&(?P<a>[\w-]+)")
_ALIAS = re.compile(r"\*(?P<a>[\w-]+)")


def _indent(line: str) -> int:
    """Return the indentation width of a line.

    Args:
        line: Line text.

    Returns:
        Number of leading spaces.
    """
    return len(line) - len(line.lstrip(" "))


def _block_end(lines: Sequence[str], start: int) -> int:
    """Return the index after the block nested under ``lines[start]``.

    Args:
        lines: File lines.
        start: Index of the block's key line.

    Returns:
        Exclusive end index.
    """
    base = _indent(lines[start])
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line.strip() and not line.lstrip().startswith("#") and _indent(line) <= base:
            break
        end += 1
    return end


def _anchors(lines: Sequence[str]) -> dict[str, range]:
    """Index YAML anchors to the line ranges they cover.

    Args:
        lines: File lines.

    Returns:
        Anchor name to line-index range (the anchored line and its nested block).
    """
    found = {}
    for index, line in enumerate(lines):
        for match in _ANCHOR.finditer(line.split("#", 1)[0]):
            found[match.group("a")] = range(index, _block_end(lines, index))
    return found


@dataclass(frozen=True)
class ComposeService:
    """One docker-compose service.

    Attributes:
        name: Service name.
        build_root: Directory its image is built from (``None`` for image-only services).
        lines: 1-based lines that belong to it (aliases of anchors resolved).
    """

    name: str
    build_root: str | None
    lines: frozenset[int]


_BUILD_INLINE = re.compile(r"\bbuild:\s*(?P<v>.*)$")
# ReDoS: ``[ \t]`` keeps the match on one line; ``^\s*`` is quadratic on blank-line runs (and
# ``build:\s*`` used to capture the next line, mistaking ``dockerfile: X`` for a directory).
_BUILD_LINE = re.compile(r"^[ \t]*build:[ \t]*(?P<v>.*)$", re.MULTILINE)
_CONTEXT = re.compile(r"\bcontext:\s*[\"']?(?P<v>[^,\s}\"']+)")
_DOCKERFILE = re.compile(r"\bdockerfile:\s*[\"']?(?P<v>[^,\s}\"']+)")


def _clean_dir(raw: str, base: str) -> str:
    """Normalise a compose build directory relative to the compose file.

    Args:
        raw: Directory as written (``./services/a``, ``.``).
        base: Directory of the compose file.

    Returns:
        Repository-relative POSIX directory (``""`` for the root).
    """
    parts: list[str] = [p for p in base.split("/") if p]
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def _build_root(block: str, base: str) -> str | None:
    """Read a service's build directory from its block text.

    Args:
        block: Service block text.
        base: Directory of the compose file.

    Returns:
        The build directory, or ``None`` for image-only services.
    """
    build = _BUILD_INLINE.search(block.split("\n", 1)[0]) or _BUILD_LINE.search(block)
    if build is None:
        return None
    dockerfile = _DOCKERFILE.search(block)
    context = _CONTEXT.search(block)
    inline = build.group("v").strip().strip("\"'")
    root = context.group("v") if context else (inline if inline and inline[0] not in "{&" else ".")
    root = _clean_dir(root, base)
    if dockerfile and "/" in dockerfile.group("v"):
        return _clean_dir(str(PurePosixPath(dockerfile.group("v")).parent), root)
    return root


def compose_services(text: str, base: str = "") -> tuple[ComposeService, ...]:
    """Parse the ``services:`` section of a docker-compose file (indentation based).

    Args:
        text: Compose file content.
        base: Directory of the compose file (for relative build contexts).

    Returns:
        Services in file order; empty when the file has no ``services:`` key.
    """
    lines = text.splitlines()
    top = next((i for i, line in enumerate(lines) if line.rstrip() == "services:"), None)
    if top is None:
        return ()
    anchors = _anchors(lines)
    end = _block_end(lines, top)
    services = []
    child = next((_indent(lines[i]) for i in range(top + 1, end) if lines[i].strip()), 0)
    for index in range(top + 1, end):
        match = _YAML_KEY.match(lines[index])
        if not match or _indent(lines[index]) != child or lines[index].lstrip().startswith("#"):
            continue
        stop = _block_end(lines, index)
        own = set(range(index, stop))
        for line_index_ in range(index, stop):
            for alias in _ALIAS.finditer(lines[line_index_].split("#", 1)[0]):
                own.update(anchors.get(alias.group("a"), ()))
        block = "\n".join(lines[index:stop])
        services.append(
            ComposeService(
                match.group("k"),
                _build_root(block, base),
                frozenset(i + 1 for i in own),
            )
        )
    return tuple(services)


@dataclass(frozen=True)
class Workload:
    """A Kubernetes workload document.

    Attributes:
        name: ``metadata.name``.
        kind: ``Deployment``, ``StatefulSet`` ...
        first: First 1-based line of the document.
        last: Last 1-based line of the document.
    """

    name: str
    kind: str
    first: int
    last: int


_K8S_KIND = re.compile(
    r"^kind:[ \t]*(?P<k>Deployment|StatefulSet|DaemonSet|Job|CronJob|Rollout|DeploymentConfig)"
    r"[ \t\r]*$",
    re.MULTILINE,
)
_K8S_NAME = re.compile(
    r"^metadata:[ \t]*\r?\n(?:[ \t]+.*\n)*?[ \t]+name:[ \t]*[\"']?(?P<n>[\w.-]+)", re.MULTILINE
)
_DOC_SPLIT = re.compile(r"^---[ \t\r]*$", re.MULTILINE)


def k8s_workloads(text: str) -> tuple[Workload, ...]:
    """Find Kubernetes workloads in a (multi-document) manifest.

    Args:
        text: YAML content.

    Returns:
        Workloads with their document line spans.
    """
    found = []
    start = 0
    line = 1
    for doc_end in [*(m.start() for m in _DOC_SPLIT.finditer(text)), len(text)]:
        doc = text[start:doc_end]
        kind, name = _K8S_KIND.search(doc), _K8S_NAME.search(doc)
        last = line + doc.rstrip("\n").count("\n")
        if kind and name:
            found.append(Workload(name.group("n"), kind.group("k"), line, last))
        line += doc.count("\n")
        start = doc_end
    return tuple(found)


# --- deployables -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Deployable:
    """A deployment unit.

    Attributes:
        name: Unit name (compose service, workload, directory or project name).
        root: Directory holding its code (``""`` = whole repo), or ``None`` when unknown.
    """

    name: str
    root: str | None


_DOCKERFILE_NAME = re.compile(r"^(?:docker|container)file(?:[._-].*)?$|\.dockerfile$", re.I)
_RUNNABLE_PROJECT = re.compile(r"Sdk=\"Microsoft\.NET\.Sdk\.(?:Web|Worker)\"")
_COMPOSE_NAME = re.compile(r"^(?:docker-)?compose(?:[._-].*)?\.ya?ml$")


def _dir(path: str) -> str:
    """Return the parent directory of a repository path (``""`` for the root).

    Args:
        path: File path.

    Returns:
        Parent directory.
    """
    parent = str(PurePosixPath(path).parent)
    return "" if parent == "." else parent


def _inside(path: str, root: str) -> bool:
    """Tell whether a path lies in a directory (``""`` contains everything).

    Args:
        path: File or directory path.
        root: Directory.

    Returns:
        ``True`` when ``path`` is ``root`` or below it.
    """
    return root in ("", path) or path.startswith(root + "/")


def _is_compose(path: str) -> bool:
    """Tell whether a path is a docker-compose file.

    Args:
        path: File path.

    Returns:
        ``True`` for ``docker-compose*.yml`` / ``compose*.yaml``.
    """
    return bool(_COMPOSE_NAME.match(PurePosixPath(path).name))


_GENERIC_DIRS = frozenset(
    {"src", "source", "app", "docker", "deploy", "build", "code", "main", "service", "services"}
)


def _unit_name(root: str, units: Mapping[str, Deployable]) -> str:
    """Name a Dockerfile unit after its directory (generic names like ``Src`` skipped).

    Args:
        root: Directory of the Dockerfile.
        units: Units named so far (a clash with another root falls back to the path).

    Returns:
        A unit name unique among ``units`` for this root.
    """
    parts = [p for p in root.split("/") if p]
    name = next((p for p in reversed(parts) if p.lower() not in _GENERIC_DIRS), "") or "app"
    known = units.get(name)
    clash = known is not None and known.root not in (None, root)
    return root if clash and root else name


def _add(units: dict[str, Deployable], unit: Deployable) -> None:
    """Merge a deployable into the inventory.

    Two entries are one unit when they share a root, or share a name while one of them
    has no root yet (a k8s workload and the Dockerfile that builds it).

    Args:
        units: Inventory keyed by name (mutated).
        unit: Candidate.
    """
    for name, known in units.items():
        same_root = unit.root is not None and known.root == unit.root
        if same_root or (name == unit.name and None in (known.root, unit.root)):
            if known.root is None and unit.root is not None:
                units[name] = Deployable(name, unit.root)
            return
    name = unit.name if unit.name not in units else unit.root or unit.name
    units[name] = Deployable(name, unit.root)


_INFRA_IMAGE = re.compile(
    r"^[ \t]*FROM[ \t]+(?:--\S+[ \t]+)*\S*?(?:postgres|mysql|mariadb|mssql|sqlserver|mongo|redis"
    r"|rabbitmq|kafka|elasticsearch|nats|localstack|azure-sql-edge)\S*",
    re.IGNORECASE | re.MULTILINE,
)
_FROM = re.compile(r"^[ \t]*FROM[ \t]", re.IGNORECASE | re.MULTILINE)
_HELPER_UNIT = re.compile(r"(?i)migrat|seed|flyway|liquibase|dbup|db-?init")


def _is_app_image(dockerfile: str) -> bool:
    """Tell whether a Dockerfile builds an application rather than a database or broker.

    Args:
        dockerfile: Dockerfile content.

    Returns:
        ``False`` when the final stage starts from a database or broker image.
    """
    stages = [m.start() for m in _FROM.finditer(dockerfile)]
    return not stages or not _INFRA_IMAGE.match(dockerfile, stages[-1])


def _is_helper(unit: Deployable) -> bool:
    """Tell whether a unit is a schema-migration or seeding job (not an application).

    Args:
        unit: Candidate unit.

    Returns:
        ``True`` for migrators, seeders and similar one-off database jobs.
    """
    return bool(_HELPER_UNIT.search(unit.name) or _HELPER_UNIT.search(unit.root or ""))


def _dockerfile_of(snap: RepoSnapshot, root: str) -> str:
    """Read the Dockerfile of a build directory (empty when absent).

    Args:
        snap: Repository snapshot.
        root: Build directory.

    Returns:
        Dockerfile content.
    """
    path = f"{root}/Dockerfile" if root else "Dockerfile"
    return snap.read(path) if snap.has(path) else ""


def _compose_units(snap: RepoSnapshot, units: dict[str, Deployable]) -> set[str]:
    """Add compose-built application services to the inventory.

    Args:
        snap: Repository snapshot.
        units: Inventory (mutated).

    Returns:
        Build roots skipped as infrastructure or helper jobs.
    """
    skipped: set[str] = set()
    for file in snap.files:
        if not _is_compose(file.path):
            continue
        for service in compose_services(snap.read(file.path), _dir(file.path)):
            root = service.build_root
            if root is None:
                continue
            unit = Deployable(service.name, root)
            if _is_helper(unit) or not _is_app_image(_dockerfile_of(snap, root)):
                skipped.add(root)
            else:
                _add(units, unit)
    return skipped


def _docker_units(snap: RepoSnapshot, units: dict[str, Deployable], skipped: set[str]) -> list[str]:
    """Add Dockerfile-built application units to the inventory.

    Args:
        snap: Repository snapshot.
        units: Inventory (mutated).
        skipped: Build roots already known to be infrastructure.

    Returns:
        Every Dockerfile directory (for folding nested project units).
    """
    roots = []
    for file in snap.files:
        if not _DOCKERFILE_NAME.search(PurePosixPath(file.path).name) or is_test_path(file.path):
            continue
        root = _dir(file.path)
        roots.append(root)
        unit = Deployable(_unit_name(root, units), root)
        if root not in skipped and _is_app_image(snap.read(file.path)) and not _is_helper(unit):
            _add(units, unit)
    return roots


def infer_deployables(snap: RepoSnapshot) -> tuple[Deployable, ...]:
    """Infer deployment units from compose builds, Dockerfiles, k8s workloads and .NET apps.

    Compose service names win over directory names. Database or broker images and
    migration/seeding jobs are infrastructure, not units. Project-file units
    (``Sdk.Web``/``Sdk.Worker``) inside a Dockerfile's directory are folded into it.

    Args:
        snap: Repository snapshot.

    Returns:
        Units sorted by name.
    """
    units: dict[str, Deployable] = {}
    docker_roots = _docker_units(snap, units, _compose_units(snap, units))
    for file in snap.files:
        if file.language == "yaml" and not _is_compose(file.path):
            text = snap.read(file.path)
            for workload in k8s_workloads(text) if "kind:" in text else ():
                _add(units, Deployable(workload.name, None))
        elif file.path.endswith(".csproj") and not is_test_path(file.path):
            root = _dir(file.path)
            nested = any(_inside(root, d) for d in docker_roots)
            if not nested and _RUNNABLE_PROJECT.search(snap.read(file.path)):
                _add(units, Deployable(PurePosixPath(file.path).stem, root))
    return tuple(sorted(units.values(), key=lambda u: u.name))


def _deployables_from_results(ctx: Context) -> tuple[Deployable, ...] | None:
    """Reuse the deployment analyzer's inventory when it already ran.

    Args:
        ctx: Analyzer context.

    Returns:
        Units, or ``None`` when no usable deployment result exists.
    """
    result = ctx.results.get("deployment")
    raw = result.metrics.get("deployables") if result else None
    if not isinstance(raw, list) or not raw:
        return None
    units: dict[str, Deployable] = {}
    for item in raw:
        if not isinstance(item, Mapping) or not isinstance(item.get("name"), str):
            continue
        path = item.get("path")
        root = None
        if isinstance(path, str) and (
            _DOCKERFILE_NAME.search(PurePosixPath(path).name) or path.endswith(".csproj")
        ):
            root = _dir(path)
        _add(units, Deployable(str(item["name"]), root))
    return tuple(sorted(units.values(), key=lambda u: u.name)) or None


# --- scanning ----------------------------------------------------------------------------------

_DB_CLIENT = re.compile(
    r"\bnew\s+(?:Pool|PrismaClient|DataSource|Sequelize|MongoClient|NpgsqlConnection"
    r"|NpgsqlDataSourceBuilder|SqlConnection|MySqlConnection|HikariDataSource)\s*[(<]"
    r"|\b(?:createPool|createConnection|create_engine|create_async_engine|create_pool"
    r"|UseNpgsql|UseSqlServer|UseMySql|UseOracle|DriverManager\.getConnection|gorm\.Open"
    r"|sql\.Open|pgxpool\.New|mongoose\.connect)\s*\("
    r"|\b(?:psycopg2?|pymysql|asyncpg|mysql\.connector)\.connect\s*\("
)
_MANIFESTS = (
    "package.json",
    "pyproject.toml",
    "setup.py",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "go.mod",
)
_PACKAGE_NAME = re.compile(r"\"name\"\s*:\s*\"(?P<n>[^\"]+)\"")
_CHECK_EVERY = 64


@dataclass(frozen=True)
class _Client:
    """A database client constructed in code."""

    path: str
    line: int
    evidence: str


@dataclass
class _Scan:
    """Everything one pass over the repository collected (mutable accumulator)."""

    tables: list[TableDecl] = field(default_factory=list)
    schemas: list[SchemaDecl] = field(default_factory=list)
    refs: list[TableRef] = field(default_factory=list)
    clients: list[_Client] = field(default_factory=list)
    partial: bool = False


def _is_data_file(file: SourceFile) -> bool:
    """Tell whether a file can declare or reference tables.

    Args:
        file: Snapshot entry.

    Returns:
        ``True`` for code, SQL and Prisma files outside tests.
    """
    relevant = file.language in _CODE_LANGUAGES or file.language == "sql"
    return (relevant or file.path.endswith(".prisma")) and not is_test_path(file.path)


def _scan_file(scan: _Scan, file: SourceFile, text: str) -> None:
    """Collect declarations, references and client constructions of one file.

    Args:
        scan: Accumulator (mutated).
        file: Snapshot entry.
        text: File content.
    """
    tables, schemas = extract_declarations(file.path, text, file.language)
    scan.tables.extend(tables)
    scan.schemas.extend(schemas)
    scan.refs.extend(extract_references(file.path, text, file.language))
    if file.language in _CODE_LANGUAGES:
        client = _DB_CLIENT.search(text)
        if client:
            line = line_index(text)(client.start())
            scan.clients.append(_Client(file.path, line, line_text(text, line).strip()))


def _scan(snap: RepoSnapshot, ctx: Context) -> _Scan:
    """Read every data-relevant file once (stops early at the deadline).

    Args:
        snap: Repository snapshot.
        ctx: Context (deadline).

    Returns:
        The accumulated scan.
    """
    scan = _Scan()
    for index, file in enumerate(f for f in snap.files if _is_data_file(f)):
        if index % _CHECK_EVERY == 0 and ctx.expired():
            scan.partial = True
            break
        _scan_file(scan, file, snap.read(file.path))
    return scan


# --- ownership ---------------------------------------------------------------------------------

_GENERIC_SCHEMAS = frozenset(
    {"public", "dbo", "main", "app", "core", "shared", "common", "src", "lib", "api", "default"}
)


def _segment_key(name: str) -> str:
    """Normalise a directory or owner name for comparison.

    Args:
        name: Name.

    Returns:
        Lowercase name with dashes turned into underscores.
    """
    return name.lower().replace("-", "_")


@dataclass(frozen=True)
class _Owners:
    """Resolves which module or deployment unit owns a path (Chain of Responsibility).

    Attributes:
        modules: The configured or discovered module map.
        named: Normalised directory name → module name (modules and schema-named dirs).
        units: Deployment units with a known root, deepest roots first.
        use_units: Whether units act as owners (at least two units).
        ignored: Owners treated as nobody (central SQL schema projects).
    """

    modules: ModuleMap
    named: Mapping[str, str]
    units: tuple[Deployable, ...]
    use_units: bool
    ignored: frozenset[str] = frozenset()

    def unit_of(self, path: str) -> str | None:
        """Return the deployment unit whose directory holds a path.

        Args:
            path: Repository-relative path.

        Returns:
            Unit name, or ``None``.
        """
        return next((u.name for u in self.units if _inside(path, u.root or "")), None)

    def of(self, path: str) -> tuple[str, str] | None:
        """Return the owner of a path.

        Args:
            path: Repository-relative path.

        Returns:
            ``(owner, "module" | "unit")`` or ``None``.
        """
        found = self._resolve(path)
        return None if found is None or found[0] in self.ignored else found

    def _resolve(self, path: str) -> tuple[str, str] | None:
        """Walk the chain: module map, schema-named directory, deployment unit.

        Args:
            path: Repository-relative path.

        Returns:
            ``(owner, kind)`` or ``None``.
        """
        module = self.modules.module_of(path)
        if module is not None:
            return module, "module"
        for segment in reversed(path.split("/")[:-1]):
            named = self.named.get(_segment_key(segment))
            if named is not None:
                return named, "module"
        unit = self.unit_of(path) if self.use_units else None
        return (unit, "unit") if unit is not None else None


def _owners(
    module_map: ModuleMap, scan: _Scan, units: Sequence[Deployable], paths: Iterable[str]
) -> _Owners:
    """Build the owner resolver.

    Without a module map, schema names double as module names when at least two of them
    are also directory names (a schema-per-module layout such as ``migrations/<schema>/``).

    Args:
        module_map: Module map from the facts.
        scan: Scan results (declared schemas).
        units: Deployment units.
        paths: Every path of the snapshot.

    Returns:
        The resolver.
    """
    named = {_segment_key(name): name for name in module_map.modules}
    schemas = {t.schema for t in scan.tables if t.schema} | {s.name for s in scan.schemas}
    candidates = {_segment_key(s): s for s in schemas if s not in _GENERIC_SCHEMAS}
    dirs = {_segment_key(seg) for p in paths for seg in p.split("/")[:-1]}
    matched = {key: value for key, value in candidates.items() if key in dirs}
    if len(matched) >= 2 and not named:
        named.update(matched)
    rooted = sorted((u for u in units if u.root is not None), key=lambda u: -len(u.root or ""))
    return _Owners(module_map, named, tuple(rooted), len(units) >= 2)


def _schema_projects(scan: _Scan, owners: _Owners) -> frozenset[str]:
    """Find owners that are central SQL schema projects rather than business modules.

    A database project holding only ``.sql`` DDL for several schemas (one migrations
    project for every module) declares tables on the modules' behalf; counting it as an
    owner would make every module look like it shares its tables.

    Args:
        scan: Scan results.
        owners: Owner resolver.

    Returns:
        Owner names to ignore.
    """
    schemas: dict[str, set[str]] = defaultdict(set)
    non_sql: set[str] = set()
    for decl in scan.tables:
        owner = owners.of(decl.path)
        if owner is None:
            continue
        if decl.path.endswith(".sql"):
            schemas[owner[0]].add(decl.schema or "")
        else:
            non_sql.add(owner[0])
    return frozenset(
        name for name, used in schemas.items() if name not in non_sql and len(used - {""}) >= 2
    )


def _normalise_ef(scan: _Scan, owners: _Owners) -> _Scan:
    """Resolve EF Core mappings per owner.

    EF Core declares the default schema once (``HasDefaultSchema`` in the DbContext) while
    entity configurations live in other files of the same module, and a ``DbSet``
    property names a table only when no explicit ``ToTable`` mapping exists. So, per
    owner: drop ``DbSet`` names when explicit mappings exist, and give schema-less EF
    tables the owner's single declared schema.

    Args:
        scan: Scan results.
        owners: Owner resolver.

    Returns:
        A scan with normalised EF Core tables.
    """
    declared: dict[str, set[str]] = defaultdict(set)
    for schema in scan.schemas:
        owner = owners.of(schema.path)
        if owner is not None:
            declared[owner[0]].add(schema.name)
    explicit = {
        found[0]
        for decl in scan.tables
        if decl.strategy == "efcore" and (found := owners.of(decl.path)) is not None
    }
    tables = []
    for decl in scan.tables:
        owner = owners.of(decl.path)
        name = owner[0] if owner else None
        if decl.strategy == "efcore-dbset" and name in explicit:
            continue
        only = declared.get(name or "", set())
        if decl.schema is None and decl.strategy.startswith("efcore") and len(only) == 1:
            tables.append(replace(decl, schema=next(iter(only))))
        else:
            tables.append(decl)
    return replace(scan, tables=tables)


def _compose_groups(snap: RepoSnapshot, units: Sequence[Deployable]) -> list[set[str]]:
    """Group units built by the same docker-compose file.

    Args:
        snap: Repository snapshot.
        units: Deployment units.

    Returns:
        One set of unit names per compose file.
    """
    by_root = {u.root: u.name for u in units if u.root is not None}
    groups = []
    for file in snap.files:
        if _is_compose(file.path):
            services = compose_services(snap.read(file.path), _dir(file.path))
            groups.append({by_root[s.build_root] for s in services if s.build_root in by_root})
    return groups


def _systems(units: Sequence[Deployable], groups: Iterable[set[str]]) -> dict[str, str]:
    """Partition units into systems (Union-Find) so separate apps in one repo stay apart.

    Units belong together when one compose file builds them, when their roots share a
    top-level directory, when both sit directly below the root, or when one of them has
    no root or is the whole repository.

    Args:
        units: Deployment units.
        groups: Unit names built by each compose file.

    Returns:
        Unit name to system id (the name of a representative unit).
    """
    parent = {u.name: u.name for u in units}

    def find(name: str) -> str:
        """Return the representative of a unit's set (with path halving).

        Args:
            name: Unit name.

        Returns:
            Representative unit name.
        """
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    def union(a: str, b: str) -> None:
        """Merge the sets of two units.

        Args:
            a: One unit.
            b: The other unit.
        """
        parent[find(a)] = find(b)

    for group in groups:
        for left, right in combinations(sorted(group), 2):
            union(left, right)
    for one, other in combinations(units, 2):
        if _same_system(one.root, other.root):
            union(one.name, other.name)
    return {name: find(name) for name in parent}


def _same_system(a: str | None, b: str | None) -> bool:
    """Tell whether two unit roots suggest one system.

    Args:
        a: Root of one unit.
        b: Root of the other.

    Returns:
        ``True`` for a shared top-level directory, two top-level units, or an unknown or
        repository-wide root.
    """
    if not a or not b:
        return True
    pa, pb = a.split("/"), b.split("/")
    return pa[0] == pb[0] or (len(pa) == 1 and len(pb) == 1)


def _affinity(name: str, owners: Iterable[str]) -> str | None:
    """Find the single owner whose name starts with the same word as a table or schema.

    Args:
        name: Table or schema name.
        owners: Known owners.

    Returns:
        The owner, or ``None`` when none or several match.
    """
    words = name_tokens(name)
    if not words:
        return None
    hits = {o for o in owners if name_tokens(o)[:1] == words[:1]}
    return next(iter(hits)) if len(hits) == 1 else None


@dataclass(frozen=True)
class _Ownership:
    """Who owns which table and schema (declared and inferred)."""

    by_name: Mapping[str, frozenset[str]]
    by_key: Mapping[str, frozenset[str]]
    schema_owner: Mapping[str, str]
    inferred: Mapping[str, str]
    guessed_schemas: frozenset[str]
    units_of: Mapping[str, frozenset[str]]


def _declared(
    scan: _Scan, owners: _Owners
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, set[str]]]:
    """Index declared owners by table name, table key and schema.

    Args:
        scan: Scan results.
        owners: Owner resolver.

    Returns:
        ``(by_name, by_key, schema_owners)``.
    """
    by_name: dict[str, set[str]] = defaultdict(set)
    by_key: dict[str, set[str]] = defaultdict(set)
    schemas: dict[str, set[str]] = defaultdict(set)
    for decl in scan.tables:
        owner = owners.of(decl.path)
        by_name[decl.name]  # register the name even when unowned
        by_key[decl.key]
        if owner is not None:
            by_name[decl.name].add(owner[0])
            by_key[decl.key].add(owner[0])
            if decl.schema:
                schemas[decl.schema].add(owner[0])
    for schema in scan.schemas:
        owner = owners.of(schema.path)
        if owner is not None:
            schemas[schema.name].add(owner[0])
    return by_name, by_key, schemas


def _ownership(
    scan: _Scan, owners: _Owners, units: Sequence[Deployable], paths: Iterable[str]
) -> _Ownership:
    """Resolve table and schema ownership, inferring owners of centrally declared tables.

    Args:
        scan: Scan results.
        owners: Owner resolver.
        units: Deployment units (all of them are owners when there are at least two).
        paths: Every path of the snapshot (records which units each owner spans).

    Returns:
        The ownership tables.
    """
    by_name, by_key, schema_sets = _declared(scan, owners)
    units_of: dict[str, set[str]] = defaultdict(set)
    kinds: dict[str, str] = {}
    if owners.use_units:
        for deployable in units:
            kinds[deployable.name] = "unit"
            units_of[deployable.name].add(deployable.name)
    for path in paths:
        owner = owners.of(path)
        if owner is not None:
            kinds[owner[0]] = owner[1]
            unit = owners.unit_of(path)
            if unit is not None:
                units_of[owner[0]].add(unit)
    known = set(kinds) | set(owners.modules.modules)
    schema_owner = {s: next(iter(o)) for s, o in schema_sets.items() if len(o) == 1}
    all_schemas = {t.schema for t in scan.tables if t.schema} | {s.name for s in scan.schemas}
    guessed = set()
    for schema in sorted(all_schemas - set(schema_sets) - _GENERIC_SCHEMAS):
        guess = _affinity(schema, known)
        if guess is not None:
            schema_owner[schema] = guess
            guessed.add(schema)
    inferred = _infer_tables(scan, owners, by_name, schema_owner, known)
    return _Ownership(
        {k: frozenset(v) for k, v in by_name.items()},
        {k: frozenset(v) for k, v in by_key.items()},
        schema_owner,
        inferred,
        frozenset(guessed),
        {k: frozenset(v) for k, v in units_of.items()},
    )


def _infer_tables(
    scan: _Scan,
    owners: _Owners,
    by_name: Mapping[str, set[str]],
    schema_owner: Mapping[str, str],
    known: set[str],
) -> dict[str, str]:
    """Infer owners of tables declared only in unowned files.

    Candidates are the owners of the schemas the table is declared in, else the owners
    writing it, else every owner; a single candidate wins, otherwise the candidate whose
    name matches the table (``order_lines`` → ``orders``).

    Args:
        scan: Scan results.
        owners: Owner resolver.
        by_name: Declared owners per table name.
        schema_owner: Owner per schema.
        known: Every known owner.

    Returns:
        Table name to inferred owner.
    """
    writers: dict[str, set[str]] = defaultdict(set)
    for ref in scan.refs:
        owner = owners.of(ref.path)
        if ref.write and owner is not None:
            writers[ref.name].add(owner[0])
    via_schema: dict[str, set[str]] = defaultdict(set)
    for decl in scan.tables:
        if decl.schema is not None and decl.schema in schema_owner:
            via_schema[decl.name].add(schema_owner[decl.schema])
    inferred: dict[str, str] = {}
    for name in sorted({d.name for d in scan.tables} - _INFRA_TABLES):
        if by_name.get(name):
            continue
        candidates = via_schema.get(name) or writers.get(name) or known
        guess = next(iter(candidates)) if len(candidates) == 1 else _affinity(name, candidates)
        if guess is not None:
            inferred[name] = guess
    return inferred


def _ref_owner(ref: TableRef, own: _Ownership, reader: str) -> tuple[str, bool] | None:
    """Find who owns the table a reference points at.

    Args:
        ref: The reference.
        own: Ownership tables.
        reader: Owner of the referencing file.

    Returns:
        ``(owner, inferred)`` or ``None`` when unknown or ambiguous.
    """
    if ref.name in _INFRA_TABLES:
        return None
    if ref.schema and ref.schema in own.schema_owner:
        return own.schema_owner[ref.schema], ref.schema in own.guessed_schemas
    declared = own.by_key.get(f"{ref.schema}.{ref.name}") if ref.schema else None
    declared = declared or own.by_name.get(ref.name)
    if declared:
        if reader in declared or len(declared) != 1:
            return None
        return next(iter(declared)), False
    owner = own.inferred.get(ref.name)
    return (owner, True) if owner is not None else None


# --- rules -------------------------------------------------------------------------------------


def _crosses_units(own: _Ownership, owners: _Owners, path: str, owner: str) -> bool:
    """Tell whether a file's unit differs from the units holding an owner's data.

    Args:
        own: Ownership tables.
        owners: Owner resolver.
        path: Referencing file.
        owner: Owner of the referenced data.

    Returns:
        ``True`` when both units are known and differ (with at least two units).
    """
    unit = owners.unit_of(path) if owners.use_units else None
    target = own.units_of.get(owner, frozenset())
    return unit is not None and bool(target) and unit not in target


def _cross_findings(scan: _Scan, owners: _Owners, own: _Ownership) -> list[Finding]:
    """Build ``DB-CROSS-MODULE-QUERY`` findings (one per file, table and owner).

    Args:
        scan: Scan results.
        owners: Owner resolver.
        own: Ownership tables.

    Returns:
        Findings.
    """
    findings: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for ref in scan.refs:
        reader = owners.of(ref.path)
        if reader is None:
            continue
        target = _ref_owner(ref, own, reader[0])
        if target is None or target[0] == reader[0]:
            continue
        table = f"{ref.schema}.{ref.name}" if ref.schema else ref.name
        mark = (ref.path, table, target[0])
        if mark in seen:
            continue
        seen.add(mark)
        crosses = _crosses_units(own, owners, ref.path, target[0])
        verb = "writes" if ref.write else "reads"
        how = " (owner inferred)" if target[1] else ""
        findings.append(
            CROSS_QUERY.at(
                ref.path,
                ref.line,
                evidence=ref.evidence,
                key=f"{reader[0]}->{target[0]}:{table}",
                message=(
                    f"{reader[0]} {verb} table {table} owned by {target[0]}{how}"
                    + (" in another deployment unit." if crosses else ".")
                ),
                severity=Severity.HIGH if crosses else None,
            )
        )
    return findings


def _sharing(
    conns: Sequence[ConnRef], systems: Mapping[str, str]
) -> dict[tuple[str, str], list[ConnRef]]:
    """Group attributed connection references by database identity and system.

    Args:
        conns: Connection references (sorted).
        systems: Unit to system id.

    Returns:
        ``(identity, system)`` to its references, in input order.
    """
    groups: dict[tuple[str, str], list[ConnRef]] = defaultdict(list)
    for conn in conns:
        if conn.deployable is not None:
            groups[(conn.identity, systems.get(conn.deployable, ""))].append(conn)
    return groups


def _shared_units(conns: Sequence[ConnRef], systems: Mapping[str, str]) -> list[frozenset[str]]:
    """Return the unit sets that share one database identity within one system.

    Args:
        conns: Connection references.
        systems: Unit to system id.

    Returns:
        Sets of at least two units.
    """
    groups = _sharing(conns, systems).values()
    units = (frozenset(c.deployable for c in refs if c.deployable) for refs in groups)
    return [group for group in units if len(group) >= 2]


def _shared_table_findings(
    scan: _Scan, owners: _Owners, own: _Ownership, shared: Sequence[frozenset[str]]
) -> list[Finding]:
    """Build ``DB-SHARED-TABLE`` findings.

    Tables declared by owners in different deployment units count only when those units
    also share a database (separate databases may legitimately reuse table names).

    Args:
        scan: Scan results.
        owners: Owner resolver.
        own: Ownership tables.
        shared: Unit sets known to share a database.

    Returns:
        Findings.
    """
    by_key: dict[str, list[tuple[TableDecl, str]]] = defaultdict(list)
    for decl in sorted(scan.tables, key=lambda d: (d.path, d.line)):
        owner = owners.of(decl.path)
        if owner is not None and decl.name not in _INFRA_TABLES:
            by_key[decl.key].append((decl, owner[0]))
    findings = []
    for key, decls in sorted(by_key.items()):
        names = sorted({owner for _, owner in decls})
        if len(names) < 2:
            continue
        units = set().union(*(own.units_of.get(n, frozenset()) for n in names))
        crosses = len(units) >= 2
        if crosses and not any(len(units & group) >= 2 for group in shared):
            continue
        first = decls[0][0]
        findings.append(
            SHARED_TABLE.at(
                first.path,
                first.line,
                evidence=first.evidence,
                key=key,
                message=f"Table {key} is declared by {', '.join(names)}.",
                severity=None if crosses else Severity.MEDIUM,
            )
        )
    return findings


def _schema_findings(
    scan: _Scan, owners: _Owners, own: _Ownership, systems: Mapping[str, str]
) -> tuple[list[Finding], bool | None]:
    """Check schema-per-module (modules only; deployment units have their own rules).

    A schema counts as shared only between modules of one system, so separate
    applications in one repository may reuse schema names.

    Args:
        scan: Scan results.
        owners: Owner resolver.
        own: Ownership tables (units per owner).
        systems: Unit to system id.

    Returns:
        ``(findings, schema_per_module or None when not applicable)``.
    """
    per_module: dict[str, list[TableDecl]] = defaultdict(list)
    for decl in sorted(scan.tables, key=lambda d: (d.path, d.line)):
        owner = owners.of(decl.path)
        if owner is not None and owner[1] == "module" and decl.name not in _INFRA_TABLES:
            per_module[owner[0]].append(decl)
    if len(per_module) < 2:
        return [], None
    system = {
        m: min((systems.get(u, u) for u in own.units_of.get(m, ())), default="") for m in per_module
    }
    users: dict[tuple[str, str], set[str]] = defaultdict(set)
    for module, decls in per_module.items():
        for decl in decls:
            users[(system[module], decl.schema or "")].add(module)

    def bad(module: str, decl: TableDecl) -> bool:
        """Tell whether a table lacks a schema of its module's own.

        Args:
            module: Declaring module.
            decl: The table.

        Returns:
            ``True`` without a schema or with one shared by modules of the same system.
        """
        return not decl.schema or len(users[(system[module], decl.schema)]) > 1

    offenders = sorted(m for m, decls in per_module.items() if any(bad(m, d) for d in decls))
    if not offenders:
        return [], True
    first = next(d for d in per_module[offenders[0]] if bad(offenders[0], d))
    finding = NO_SCHEMA.at(
        first.path,
        first.line,
        evidence=first.evidence,
        key="schema-per-module",
        message=f"Modules without a schema of their own: {', '.join(offenders)}.",
    )
    return [finding], False


def _config_lines(snap: RepoSnapshot, file: SourceFile, owners: _Owners) -> Iterator[ConnRef]:
    """Yield connection references of one configuration or code file.

    Args:
        snap: Repository snapshot.
        file: Snapshot entry.
        owners: Owner resolver (for unit attribution).

    Yields:
        Connection references.
    """
    text = snap.read(file.path)
    if _is_compose(file.path):
        services = compose_services(text, _dir(file.path))
        for line, identity in connection_identities(text):
            for service in services:
                if service.build_root is not None and line in service.lines:
                    yield ConnRef(identity, file.path, line, service.name)
        return
    workloads = k8s_workloads(text) if file.language == "yaml" else ()
    found = list(connection_identities(text))
    if workloads:
        lines = text.splitlines()
        for workload in workloads:
            chunk = lines[workload.first - 1 : workload.last]
            found.extend((workload.first + i - 1, ident) for i, ident in _secret_refs(chunk))
    for line, identity in found:
        owner = next((w.name for w in workloads if w.first <= line <= w.last), None)
        yield ConnRef(identity, file.path, line, owner or owners.unit_of(file.path))


def _connections(snap: RepoSnapshot, owners: _Owners) -> list[ConnRef]:
    """Collect connection references from every non-test, non-doc file.

    Args:
        snap: Repository snapshot.
        owners: Owner resolver.

    Returns:
        References sorted by path and line.
    """
    conns: list[ConnRef] = []
    for file in snap.files:
        if file.language == "markdown" or is_test_path(file.path):
            continue
        conns.extend(_config_lines(snap, file, owners))
    return sorted(conns, key=lambda c: (c.path, c.line, c.identity))


def _shared_connection_findings(
    snap: RepoSnapshot, conns: Sequence[ConnRef], systems: Mapping[str, str]
) -> list[Finding]:
    """Build ``DB-SHARED-CONNECTION`` findings from configured connection strings.

    Args:
        snap: Repository snapshot (for evidence lines).
        conns: Connection references, sorted.
        systems: Unit to system id (separate apps in one repository never share).

    Returns:
        One finding per database identity used by at least two units of one system.
    """
    findings = []
    for (identity, _system), refs in sorted(_sharing(conns, systems).items()):
        units = sorted({r.deployable for r in refs if r.deployable})
        if len(units) < 2:
            continue
        first = refs[0]
        findings.append(
            SHARED_CONNECTION.at(
                first.path,
                first.line,
                evidence=line_text(snap.read(first.path), first.line),
                key=identity,
                message=f"Deployment units {', '.join(units)} all use database {identity}.",
            )
        )
    return findings


def _library_ids(snap: RepoSnapshot, path: str) -> tuple[str, frozenset[str]]:
    """Identify the library a shared file belongs to.

    Args:
        snap: Repository snapshot.
        path: Shared source file.

    Returns:
        ``(library directory, identifiers consumers would mention)``.
    """
    directory = _dir(path)
    probe = directory
    while probe:
        manifest = next(
            (f"{probe}/{m}" for m in _MANIFESTS if snap.has(f"{probe}/{m}")), None
        ) or next(
            (f.path for f in snap.files if _dir(f.path) == probe and f.path.endswith(".csproj")),
            None,
        )
        if manifest is not None:
            ids = {probe}
            name = _PACKAGE_NAME.search(snap.read(manifest)) if manifest.endswith(".json") else None
            if name:
                ids.add(name.group("n"))
            return probe, frozenset(ids)
        probe = _dir(probe)
    return directory, frozenset({directory})


_PROJECT_REFERENCE = re.compile(r"<ProjectReference\s+Include=\"(?P<p>[^\"]+)\"")


def _mentions(file: SourceFile, text: str, library: str, ids: frozenset[str]) -> bool:
    """Tell whether a manifest or Dockerfile depends on a library.

    ``.csproj`` references are resolved relative to the project (names alone are not
    unique across a repository); other files are searched for the library's identifiers.

    Args:
        file: Manifest or Dockerfile.
        text: Its content.
        library: Library directory.
        ids: Library identifiers (directory, package name).

    Returns:
        ``True`` when the file refers to the library.
    """
    if file.path.endswith(".csproj"):
        refs = (m.group("p").replace("\\", "/") for m in _PROJECT_REFERENCE.finditer(text))
        return any(_inside(_clean_dir(_dir(ref), _dir(file.path)), library) for ref in refs)
    return any(i and i in text for i in ids)


def _consumers(snap: RepoSnapshot, owners: _Owners, library: str, ids: frozenset[str]) -> list[str]:
    """List units whose manifests or Dockerfiles depend on a library.

    Args:
        snap: Repository snapshot.
        owners: Owner resolver (units with roots).
        library: Library directory.
        ids: Library identifiers.

    Returns:
        Sorted unit names.
    """
    found = set()
    for file in snap.files:
        name = PurePosixPath(file.path).name
        is_manifest = (
            name in _MANIFESTS or name.endswith(".csproj") or name.startswith("requirements")
        )
        if not (is_manifest or _DOCKERFILE_NAME.search(name)):
            continue
        unit = owners.unit_of(file.path)
        if unit is None or unit in found:
            continue
        if _mentions(file, snap.read(file.path), library, ids):
            found.add(unit)
    return sorted(found)


def _shared_client_findings(snap: RepoSnapshot, scan: _Scan, owners: _Owners) -> list[Finding]:
    """Flag DB clients built in shared libraries that several units depend on.

    Args:
        snap: Repository snapshot.
        scan: Scan results (client constructions).
        owners: Owner resolver.

    Returns:
        One finding per shared library.
    """
    if not owners.use_units or not owners.units:
        return []
    findings = []
    seen: set[str] = set()
    for client in sorted(scan.clients, key=lambda c: (c.path, c.line)):
        if owners.unit_of(client.path) is not None:
            continue
        library, ids = _library_ids(snap, client.path)
        if library in seen:
            continue
        seen.add(library)
        users = _consumers(snap, owners, library, ids)
        if len(users) >= 2:
            findings.append(
                SHARED_CONNECTION.at(
                    client.path,
                    client.line,
                    evidence=client.evidence,
                    key=f"shared-client:{library}",
                    message=(
                        f"Shared library {library or '(root)'} opens the database for "
                        f"{', '.join(users)}."
                    ),
                    severity=None,
                )
            )
    # Library consumption is read from manifests, so the evidence is indirect.
    return [replace(f, confidence="medium") for f in findings]


def _tables_by_owner(scan: _Scan, owners: _Owners, own: _Ownership) -> dict[str, list[str]]:
    """Group table keys by (declared or inferred) owner.

    Args:
        scan: Scan results.
        owners: Owner resolver.
        own: Ownership tables.

    Returns:
        Owner (or :data:`UNOWNED`) to sorted table keys.
    """
    grouped: dict[str, set[str]] = defaultdict(set)
    for decl in scan.tables:
        owner = owners.of(decl.path)
        name = owner[0] if owner else own.inferred.get(decl.name, UNOWNED)
        grouped[name].add(decl.key)
    return {owner: sorted(keys) for owner, keys in sorted(grouped.items())}


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:  # noqa: ARG001
    """Analyze database ownership (the ``database`` analyzer entry point).

    Args:
        snap: Repository snapshot.
        cfg: Configuration (thresholds are not used by this analyzer).
        ctx: Context (module map facts, deadline, deployment results).

    Returns:
        Findings sorted by location, metrics ``tables_by_owner`` and ``schema_per_module``.
    """
    errors: list[str] = []
    scan = _scan(snap, ctx)
    units = _deployables_from_results(ctx) or infer_deployables(snap)
    owners = _owners(ctx.facts.module_map(), scan, units, snap.paths)
    owners = replace(owners, ignored=_schema_projects(scan, owners))
    scan = _normalise_ef(scan, owners)
    own = _ownership(scan, owners, units, sorted(snap.paths))
    conns = _connections(snap, owners)
    systems = _systems(units, _compose_groups(snap, units))
    schema_findings, schema_ok = _schema_findings(scan, owners, own, systems)
    findings = [
        *_shared_table_findings(scan, owners, own, _shared_units(conns, systems)),
        *_cross_findings(scan, owners, own),
        *_shared_connection_findings(snap, conns, systems),
        *_shared_client_findings(snap, scan, owners),
        *schema_findings,
    ]
    metrics: DatabaseMetrics = {"tables_by_owner": _tables_by_owner(scan, owners, own)}
    if schema_ok is not None:
        metrics["schema_per_module"] = schema_ok
    if scan.partial:
        metrics["partial"] = True
        errors.append("stopped at the deadline; results are partial")
    return AnalyzerResult("database", sort_findings(findings), dict(metrics), tuple(errors))


ANALYZER = AnalyzerSpec(
    name="database",
    steps=(4, 7),
    rules=RULES,
    run=run,
    budget_s=15.0,
)
"""The ``database`` analyzer (Book Steps 4 and 7)."""

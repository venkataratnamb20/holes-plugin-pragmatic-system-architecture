"""Property tests: the ``database`` extractors never crash and never leak secrets."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.database import (
    ANALYZER,
    compose_services,
    connection_identities,
    extract_declarations,
    extract_references,
    k8s_workloads,
    normalise_connection,
    sql_table_refs,
    string_literals,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.registry import Context

LANGUAGES = ("python", "typescript", "java", "kotlin", "csharp", "go", "sql", "yaml", "other")
SQL_TOKENS = [*"abcXYZ_.()'\"`{}[];,\n ", "CREATE TABLE ", "FROM ", "JOIN ", "INTO ", "UPDATE "]
SQLISH = st.lists(st.sampled_from(SQL_TOKENS), max_size=80).map("".join)
IDENT = st.from_regex(r"[a-z][a-z0-9_]{0,10}", fullmatch=True)


@given(text=st.one_of(st.text(max_size=300), SQLISH), language=st.sampled_from(LANGUAGES))
def test_extractors_never_crash(text: str, language: str) -> None:
    path = "src/models.prisma" if language == "other" else "src/models.py"
    tables, schemas = extract_declarations(path, text, language)
    refs = extract_references(path, text, language)
    assert all(t.name and t.line >= 1 for t in tables)
    assert all(s.name for s in schemas)
    assert all(r.line >= 1 for r in refs)
    assert all(lit.line >= 1 for lit in string_literals(text, language))
    compose_services(text)
    k8s_workloads(text)
    connection_identities(text)


@given(sql=SQLISH)
def test_sql_refs_are_lowercase_unquoted_names(sql: str) -> None:
    for ref in sql_table_refs(sql):
        assert ref.name == ref.name.lower()
        assert not set('`"[]') & set(ref.name)


@given(
    user=IDENT,
    password=st.from_regex(r"[A-Za-z0-9!%*]{6,20}", fullmatch=True),
    host=IDENT,
    db=IDENT,
)
def test_connection_identities_never_contain_credentials(
    user: str, password: str, host: str, db: str
) -> None:
    # The identity is exactly host[:port]/database: nothing else can leak.
    url = normalise_connection(f"postgres://{user}:{password}@{host}:5432/{db}")
    ado = normalise_connection(f"Host={host};Database={db};Username={user};Password={password}")
    assert url == f"{host}:5432/{db}"
    assert ado == f"{host}/{db}"


@given(
    files=st.dictionaries(
        st.sampled_from(
            [
                "a/schema.sql",
                "b/repo.py",
                "docker-compose.yml",
                "k8s/x.yaml",
                "a/Dockerfile",
                "b/Dockerfile",
                "lib/db.ts",
                "lib/package.json",
            ]
        ),
        SQLISH,
        max_size=6,
    )
)
def test_analyzer_never_crashes(files: dict[str, str]) -> None:
    ctx = Context(now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    result = ANALYZER(snapshot_from_texts(files), parse_config({}), ctx)
    assert result.analyzer == "database"
    assert all(f.category == "shared-database" for f in result.findings)

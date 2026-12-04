"""Edge cases of the ``database`` analyzer (extractor corners, ownership corners)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from pragmatic_arch.analyzers.database import (
    ANALYZER,
    Deployable,
    extract_declarations,
    extract_references,
    infer_deployables,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import Context

CFG = parse_config({})


def _run(
    files: Mapping[str, str], ctx: Context, modules: Mapping[str, tuple[str, ...]] | None = None
) -> AnalyzerResult:
    if modules is not None:
        ctx = replace(ctx, facts=StaticFacts(ModuleMap(MappingProxyType(dict(modules)))))
    return ANALYZER(snapshot_from_texts(files), CFG, ctx)


def _names(path: str, text: str, language: str) -> list[tuple[str | None, str]]:
    return [(t.schema, t.name) for t in extract_declarations(path, text, language)[0]]


def test_extractor_corners() -> None:
    assert _names("m.py", 'class A(Base):\n    __tablename__ = "a"', "python") == [(None, "a")]
    assert _names("m.py", 'Table("t", metadata, schema="s"', "python") == [("s", "t")]
    sqlmodel = 'class Hero(SQLModel, table=True):\n    __tablename__ = "heroes"\n'
    assert _names("m.py", sqlmodel, "python") == [(None, "heroes")]
    assert _names("app/views.py", "class X(models.Model):\n    pass\n", "python") == []
    assert _names("A.java", "@Entity\n", "java") == []
    typeorm = "@Entity({ schema: 'crm' })\nclass LeadNote {}\n@Entity({ synchronize: false })\n"
    assert _names("e.ts", typeorm, "typescript") == [("crm", "lead_note")]
    assert _names("e.ts", "@Entity()\n", "typescript") == []
    two = 'b.HasDefaultSchema("a");\nm.EnsureSchema(name: "b");\npublic DbSet<X> Xs { get; }\n'
    assert _names("C.cs", two, "csharp") == [(None, "xs")]


def test_django_foreign_key_reference() -> None:
    refs = extract_references("loans/models.py", 'x = ForeignKey("billing.Invoice")\n', "python")
    assert [(r.schema, r.name) for r in refs] == [(None, "billing_invoice")]


def test_secret_reference_without_key_is_ignored(context: Context) -> None:
    files = {
        "a/Dockerfile": "FROM x\n",
        "b/Dockerfile": "FROM x\n",
        "k8s/a.yaml": (
            "kind: Deployment\nmetadata:\n  name: a\nspec:\n"
            "  - name: DATABASE_URL\n    valueFrom:\n      secretKeyRef: { name: db }\n"
        ),
    }
    assert _run(files, context).findings == ()


def test_named_unit_gets_root_from_later_source() -> None:
    snap = snapshot_from_texts(
        {
            "a/k8s.yaml": "kind: Deployment\nmetadata:\n  name: web\n",
            "docker-compose.yml": "services:\n  web:\n    build: ./web\n",
        }
    )
    assert infer_deployables(snap) == (Deployable("web", "web"),)


def test_ownership_corners(context: Context) -> None:
    files = {
        "src/a/schema.sql": "CREATE SCHEMA a;\n",
        "db/x.sql": "CREATE TABLE __ (id int);\n",
        "src/b/repo.py": 'x = "SELECT * FROM a.t JOIN a.t ON 1=1"\ny = "SELECT * FROM __"\n',
    }
    result = _run(files, context, {"a": ("src/a/**",), "b": ("src/b/**",)})
    assert [(f.location.line, f.key) for f in result.findings if f.location] == [(1, "b->a:a.t")]
    assert result.findings[0].message == "b reads table a.t owned by a."


def test_shared_client_corners(context: Context) -> None:
    base = {
        "services/a/Dockerfile": "FROM x\n",
        "services/b/Dockerfile": "FROM x\n",
        "services/a/src/db.ts": "const p = new Pool({});\n",
    }
    csproj = {
        **base,
        "shared/Data/Data.csproj": "<Project/>",
        "shared/Data/Db.cs": 'opts.UseNpgsql("x");\n',
        "services/a/A.csproj": '<ProjectReference Include="../../shared/Data/Data.csproj" />',
        "services/b/B.csproj": '<ProjectReference Include="../../shared/Data/Data.csproj" />',
    }
    result = _run(csproj, context)
    assert [f.key for f in result.findings] == ["shared-client:shared/Data"]
    nameless = {
        **base,
        "lib/package.json": "{}",
        "lib/src/db.js": "module.exports = createPool({});\n",
        "services/a/package.json": '{"dependencies": {"lib": "file:../../lib"}}',
    }
    assert _run(nameless, context).findings == ()
    loose = {
        **base,
        "tools/db.py": "engine = create_engine(url)\n",
        "services/a/Dockerfile": "COPY tools ./tools\n",
        "services/b/Dockerfile": "COPY tools ./tools\n",
    }
    assert [f.key for f in _run(loose, context).findings] == ["shared-client:tools"]


def test_infrastructure_images_and_helper_jobs_are_not_units() -> None:
    snap = snapshot_from_texts(
        {
            "docker-compose.yml": (
                "services:\n"
                "  db:\n    build: ./db\n"
                "  migrator:\n    build: ./tools/migrations\n"
                "  api:\n    build: ./api\n"
            ),
            "db/Dockerfile": "FROM node AS build\nFROM mcr.microsoft.com/mssql/server:2022\n",
            "tools/migrations/Dockerfile": "FROM python:3.12\n",
            "api/Dockerfile": "FROM node:20\n",
            "seed/Dockerfile": "FROM python:3.12\n",
            "cache/Dockerfile": "FROM --platform=linux/amd64 redis:7\n",
            "k8s/api.yaml": "kind: Deployment\nmetadata:\n  name: Api2\n",
            "src/Api2/Api2.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        }
    )
    assert infer_deployables(snap) == (Deployable("Api2", "src/Api2"), Deployable("api", "api"))


def test_ef_owner_schema_and_dbset_fallback(context: Context) -> None:
    files = {
        "src/a/Ctx.cs": (
            'b.HasDefaultSchema("a");\npublic DbSet<Item> Items { get; }\n'
            "public DbSet<Other> Others { get; }\n"
        ),
        "src/a/ItemConfig.cs": 'builder.ToTable("Items");\n',
        "src/b/Ctx.cs": 'b.HasDefaultSchema("b");\npublic DbSet<Thing> Things { get; }\n',
        "src/b/More.cs": "public DbSet<Extra> Extras { get; }\n",
    }
    result = _run(files, context, {"a": ("src/a/**",), "b": ("src/b/**",)})
    assert result.metrics["tables_by_owner"] == {"a": ["a.items"], "b": ["b.extras", "b.things"]}
    assert result.metrics["schema_per_module"] is True


def test_separate_systems_never_share(context: Context) -> None:
    files = {
        "chapter1/app/Dockerfile": "FROM x\n",
        "chapter2/app/Dockerfile": "FROM x\n",
        "chapter2/worker/Dockerfile": "FROM x\n",
        "chapter1/app/.env": "DATABASE_URL=postgres://db/shop\n",
        "chapter2/app/.env": "DATABASE_URL=postgres://db/shop\n",
        "chapter2/worker/.env": "DATABASE_URL=postgres://db/shop\n",
    }
    result = _run(files, context)
    assert [f.message for f in result.findings] == [
        "Deployment units chapter2, worker all use database db/shop."
    ]

"""Unit tests for repository-level inputs of the test-shape analyzer."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from pragmatic_arch.analyzers.tests_shape.classify import NO_HINTS
from pragmatic_arch.analyzers.tests_shape.inputs import (
    _expand_braces,
    _relative_glob,
    bulk_import_subject,
    collect_hints,
    deployable_units,
    doc_inputs,
    is_testish,
    production_databases,
    repo_age_years,
)
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import GitError

Snap = Callable[[Mapping[str, str]], RepoSnapshot]


def test_doc_inputs_reads_testing_and_domain_blocks(make_snapshot: Snap) -> None:
    testing = render_block(
        "testing",
        {"critical_processes": ["Place order", " ", 3], "target_shape": "diamond", "legacy": True},
    )
    second = render_block("testing", {"critical_processes": ["Pay"], "target_shape": "pyramid",
                                      "legacy": False})  # fmt: skip
    domain = render_block(
        "domain",
        {
            "processes": [
                {"name": "Place order", "criticality": "critical"},
                {"name": "Write review", "criticality": "normal"},
                {"name": 5, "criticality": "critical"},
                "junk",
            ],
            "contexts": [
                {"name": "Billing", "complexity": "complex"},
                {"name": "Catalog", "complexity": "simple"},
                {"name": "Billing", "complexity": "crud"},
            ],
        },
    )
    context_map = json.dumps({"contexts": [{"name": "Loans", "complexity": "crud"}],
                              "processes": "nope"})  # fmt: skip
    snap = make_snapshot(
        {
            "docs/architecture/testing.md": f"# T\n{testing}\n{second}",
            "docs/architecture/domain/overview.md": domain,
            "docs/architecture/domain/context-map.json": context_map,
            "docs/architecture/broken/context-map.json": "{not json",
            "docs/architecture/list/context-map.json": "[1, 2]",
            "docs/architecture/notes.txt": testing,
            "docs/architecture/release.md": render_block("release", {"strategy": "rolling"}),
            "docs/elsewhere.md": testing,
        }
    )
    docs = doc_inputs(snap, "docs/architecture")
    assert docs.critical_processes == ("Place order", "Pay")
    assert docs.target_shape == "diamond"
    assert docs.legacy is True
    assert dict(docs.complexity) == {"Billing": "complex", "Loans": "crud"}


def test_doc_inputs_defaults(make_snapshot: Snap) -> None:
    block = render_block("testing", {"critical_processes": "x", "target_shape": 3, "legacy": "y"})
    docs = doc_inputs(make_snapshot({"docs/architecture/t.md": block}), "docs/architecture/")
    assert (docs.critical_processes, docs.target_shape, docs.legacy) == ((), None, None)
    assert dict(docs.complexity) == {}


def test_brace_expansion_and_relative_globs() -> None:
    assert _expand_braces("e2e/**/*.cy.{js,ts}") == ["e2e/**/*.cy.js", "e2e/**/*.cy.ts"]
    assert _expand_braces("plain/**") == ["plain/**"]
    assert _relative_glob("frontend", "./tests") == "frontend/tests"
    assert _relative_glob("", "<rootDir>/test/int") == "test/int"
    assert _relative_glob("", ".") == ""


def test_collect_hints_from_runner_configs(make_snapshot: Snap) -> None:
    snap = make_snapshot(
        {
            "web/playwright.config.ts": "export default { testDir: './flows' }",
            "playwright.config.ts": "export default { testDir: '.' }",
            "cypress.config.ts": "e2e: { specPattern: 'cypress/journeys/**/*.cy.{js,ts}' }",
            "jest.integration.config.js": "module.exports = { testMatch: ['<rootDir>/it/**/*.ts'],"
            " roots: ['<rootDir>/api'] }",
            "jest.config.js": "module.exports = { testMatch: ['**/*.test.ts'] }",
            "vitest.e2e.config.ts": "export default { test: { include: ['**/*.ts'] } }",
        }
    )
    hints = collect_hints(snap)
    assert hints.for_path("web/flows/checkout.ts").declared == "e2e"
    assert hints.for_path("cypress/journeys/a.cy.ts").declared == "e2e"
    assert hints.for_path("it/orders.ts").declared == "integration"
    assert hints.for_path("api/deep/orders.ts").declared == "integration"
    assert hints.for_path("src/orders.ts") is NO_HINTS


def test_collect_hints_from_dotnet_projects_and_conftest(make_snapshot: Snap) -> None:
    snap = make_snapshot(
        {
            "tests/Api.Tests/Api.Tests.csproj": '<PackageReference Include="xunit.v3" />'
            '<PackageReference Include="Microsoft.AspNetCore.Mvc.Testing" />'
            '<PackageReference Include="Moq" />',
            "tests/Plain.Tests/Plain.Tests.csproj": "<IsTestProject>true</IsTestProject>",
            "src/App/App.csproj": '<PackageReference Include="Serilog" />',
            "tools/Directory.Build.props": '<PackageReference Include="NUnit" />',
            "tests/conftest.py": "from fastapi.testclient import TestClient\nimport fakeredis\n",
            "tests/unit/conftest.py": "import os\n",
            "e2e/conftest.py": "import fakeredis\n",
        }
    )
    hints = collect_hints(snap)
    api = hints.for_path("tests/Api.Tests/Orders/OrderTests.cs")
    assert api.test_location
    assert {s[0] for s in api.signals} >= {"integration", "unit"}
    plain = hints.for_path("tests/Plain.Tests/A.cs")
    assert plain.test_location
    assert hints.for_path("tools/x/A.cs").test_location
    assert hints.for_path("src/App/A.cs") is NO_HINTS
    assert hints.for_path("tests/unit/test_a.py").signals == (
        ("integration", 1, "conftest fixtures"),
    )
    assert hints.for_path("e2e/test_a.py").signals == (("integration", 1, "conftest fixtures"),)


def test_production_databases_skip_test_material(make_snapshot: Snap) -> None:
    snap = make_snapshot(
        {
            "requirements.txt": "psycopg2-binary==2.9\nredis\n",
            "docker-compose.yml": "services:\n  db:\n    image: mysql:8\n",
            "tests/requirements.txt": "mongomock\n",
            "tests/Api.Tests/Api.Tests.csproj": '<PackageReference Include="Data.Sqlite" />',
            "src/app.py": "import sqlite3\n",
        }
    )
    assert production_databases(snap) == frozenset({"postgres", "redis", "mysql"})


def test_is_testish() -> None:
    assert is_testish("tests/x/requirements.txt")
    assert is_testish("src/Ordering.UnitTests/a.cs")
    assert not is_testish("src/app/models.py")
    assert not is_testish("test_root_file.py")


def test_deployable_units(make_snapshot: Snap) -> None:
    snap = make_snapshot(
        {
            "Dockerfile": "FROM x",
            "package.json": "{}",
            "services/orders/Dockerfile": "FROM x",
            "services/orders/package.json": "{}",
            "apps/a/orders/Dockerfile.prod": "FROM x",
            "apps/a/orders/pyproject.toml": "",
            "services/pay/Dockerfile": "FROM x",
            "services/pay/go.mod": "module pay",
            "services/db/Dockerfile": "FROM postgres",
            "tests/e2e/Dockerfile": "FROM x",
            "tests/e2e/package.json": "{}",
        }
    )
    units = deployable_units(snap)
    assert dict(units.modules) == {
        "apps/a/orders": ("apps/a/orders",),
        "pay": ("services/pay",),
        "services/orders": ("services/orders",),
    }


def test_repo_age_years(fake_git: Callable[..., object]) -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    year = 365.25 * 24 * 3600
    stamp = int(now.timestamp() - 2 * year)
    assert repo_age_years(None, now) is None
    assert repo_age_years(fake_git({"log": GitError("no")}), now) is None  # type: ignore[arg-type]
    assert repo_age_years(fake_git({"log": "\n"}), now) is None  # type: ignore[arg-type]
    age = repo_age_years(fake_git({"log": f"{stamp + 99}\n{stamp}\n"}), now)  # type: ignore[arg-type]
    assert age is not None
    assert round(age, 3) == 2.0
    future = repo_age_years(fake_git({"log": f"{int(now.timestamp()) + 99}"}), now)  # type: ignore[arg-type]
    assert future == 0.0


def test_bulk_import_subject_names_a_root_commit_that_imported_existing_code(
    fake_git: Callable[..., object],
) -> None:
    assert bulk_import_subject(None) is None
    assert bulk_import_subject(fake_git({"log": GitError("no")})) is None  # type: ignore[arg-type]
    assert bulk_import_subject(fake_git({"log": "Initial commit\n"})) is None  # type: ignore[arg-type]
    for subject in (
        "Import vetdesk from the old clinic server",
        "Initial import",
        "Migrated from SVN",
        "Legacy code drop",
        "Code moved from the monorepo",
        "Ported from the PHP app",
    ):
        roots = fake_git({"log": f"Initial commit\n  {subject}  \n"})
        assert bulk_import_subject(roots) == subject  # type: ignore[arg-type]

"""Unit tests for the Java/Kotlin and C#/MSBuild import strategies."""

from __future__ import annotations

from pragmatic_arch.lang.imports import csharp, java
from pragmatic_arch.lang.imports.resolve import ParsedFile, RawImport, RepoIndex

JAVA = """package com.acme.orders;

import com.acme.billing.Invoice;
import static com.acme.billing.Rates.daily;
import com.acme.catalog.*;
import com.acme.billing.Invoice.Line;
import java.util.List;
"""


def test_java_parse_records_package_and_imports() -> None:
    parsed = java.parse("A.java", JAVA)
    assert parsed.declares == ("com.acme.orders",)
    assert [(i.target, i.line, i.kind) for i in parsed.imports] == [
        ("com.acme.billing.Invoice", 3, "import"),
        ("com.acme.billing.Rates.daily", 4, "static-import"),
        ("com.acme.catalog.*", 5, "import"),
        ("com.acme.billing.Invoice.Line", 6, "import"),
        ("java.util.List", 7, "import"),
    ]
    assert java.parse("A.java", "class A {}") == ParsedFile()
    kotlin = java.parse("A.kt", "package a\nimport b.C as D\nimport e.F\n")
    assert [i.target for i in kotlin.imports] == ["b.C", "e.F"]
    assert java.parse("A.kt", "package a\n").imports == ()


def _java_index() -> RepoIndex:
    declared = [
        ("app/src/main/java/com/acme/billing/Invoice.java", "com.acme.billing"),
        ("app/src/main/java/com/acme/billing/Rates.kt", "com.acme.billing"),
        ("app/src/main/java/com/acme/catalog/Tool.java", "com.acme.catalog"),
        ("copy/src/main/java/com/acme/catalog/Tool.java", "com.acme.catalog"),
        ("app/src/main/java/com/acme/Readme.txt", "com.acme"),
    ]
    types, packages = java.build_indexes(declared)
    return RepoIndex(frozenset(p for p, _ in declared), java_types=types, java_packages=packages)


def test_java_resolution_prefers_nearest_declaration() -> None:
    index = _java_index()
    source = "copy/src/main/java/com/acme/orders/A.java"
    edges = java.resolve_file(source, java.parse(source, JAVA), index)
    assert [e.resolved for e in edges] == [
        "app/src/main/java/com/acme/billing/Invoice.java",
        "app/src/main/java/com/acme/billing/Rates.kt",
        "copy/src/main/java/com/acme/catalog/Tool.java",
        "app/src/main/java/com/acme/billing/Invoice.java",
        None,
    ]
    assert java.resolve(index, RawImport("com.acme.billing.Invoice.*", 1, "import")) is not None
    assert java.resolve(index, RawImport("com.nope.*", 1, "import")) is None
    assert index.java_types["com.acme.Readme.txt"]


def test_java_guess_from_module_roots() -> None:
    roots = ("src/main/java/com/acme/billing", "src/main/java/com/acme/orders")
    path = "src/main/java/com/acme/orders/A.java"
    guess = java.guess
    assert guess(path, RawImport("com.acme.billing.internal.Repo", 1, "import"), roots)[1] == (
        "src/main/java/com/acme/billing/internal/Repo.java",
        "src/main/java/com/acme/billing/internal/Repo.kt",
    )
    static = RawImport("com.acme.billing.BillingApi.create", 1, "static-import")
    assert guess(path, static, roots)[1][0] == "src/main/java/com/acme/billing/BillingApi.java"
    wildcard = RawImport("com.acme.billing.*", 1, "import")
    assert guess(path, wildcard, roots)[1] == ("src/main/java/com/acme/billing/package-info.java",)
    inner = RawImport("com.acme.billing.internal.*", 1, "import")
    assert guess(path, inner, roots)[1] == (
        "src/main/java/com/acme/billing/internal/package-info.java",
    )
    assert guess(path, RawImport("org.other.X", 1, "import"), roots) == ("org.other.X", ())
    nested = ("src/main/java/com/acme/billing/sub", "src/main/java/com/acme/billing")
    found = guess(path, RawImport("com.acme.billing.sub.X", 1, "import"), nested)[1]
    assert found[0] == "src/main/java/com/acme/billing/sub/X.java"
    elsewhere = RawImport("com.acme.billing.X", 1, "import")
    assert guess("elsewhere/X.java", elsewhere, roots) == ("com.acme.billing.X", ())


CSHARP = """using System;
global using Acme.Modules.Billing.Domain;
using static Acme.Modules.Billing.Rates;
using Alias = Acme.Modules.Billing.Domain.Invoice;
using var stream = Open();
namespace Acme.Modules.Orders;
namespace Acme.Modules.Orders.Inner {
}
"""


def test_csharp_parse() -> None:
    parsed = csharp.parse("A.cs", CSHARP)
    assert parsed.declares == ("Acme.Modules.Orders", "Acme.Modules.Orders.Inner")
    assert [(i.target, i.line, i.kind) for i in parsed.imports] == [
        ("System", 1, "using"),
        ("Acme.Modules.Billing.Domain", 2, "using"),
        ("Acme.Modules.Billing.Rates", 3, "using-static"),
        ("Acme.Modules.Billing.Domain.Invoice", 4, "using-alias"),
    ]
    assert csharp.parse("A.cs", "class A {}") == ParsedFile()


def test_csharp_resolution_with_solution_scopes() -> None:
    declared = [
        ("ch1/Billing/Domain/Invoice.cs", "Acme.Modules.Billing.Domain"),
        ("ch2/Billing/Domain/Invoice.cs", "Acme.Modules.Billing.Domain"),
        ("ch2/Billing/Rates.cs", "Acme.Modules.Billing"),
    ]
    index = RepoIndex(
        frozenset(p for p, _ in declared),
        cs_namespaces=csharp.build_index(declared),
        cs_scopes=csharp.solution_dirs(["ch1/App.sln", "ch2/App.slnx", "README.md"]),
    )
    source = "ch2/Orders/A.cs"
    edges = csharp.resolve_file(source, csharp.parse(source, CSHARP), index)
    assert [e.resolved for e in edges] == [
        None,
        "ch2/Billing/Domain/Invoice.cs",
        "ch2/Billing/Rates.cs",
        "ch2/Billing/Domain/Invoice.cs",
    ]
    only_ch1 = RepoIndex(
        frozenset({"ch1/X.cs"}),
        cs_namespaces=csharp.build_index([("ch1/X.cs", "Acme.X")]),
        cs_scopes=frozenset({"ch1", "ch2"}),
    )
    assert csharp.resolve(only_ch1, RawImport("Acme.X", 1, "using"), "ch2/A.cs") is None
    assert csharp.resolve(only_ch1, RawImport("Acme.X", 1, "using"), "other/A.cs") == "ch1/X.cs"


def test_csharp_guess_maps_namespace_onto_folders() -> None:
    roots = ("src/Modules/Meetings", "Src/Passes", "src/Modules/Fitnet.Billing")
    guess = csharp.guess
    ns = RawImport("Company.App.Modules.Meetings.Domain.Users", 1, "using")
    assert guess("x.cs", ns, roots)[1] == ("src/Modules/Meetings/Domain/Users/Users.cs",)
    events = RawImport("Fitnet.Passes.IntegrationEvents", 1, "using")
    assert guess("x.cs", events, roots)[1] == ("Src/Passes/IntegrationEvents/IntegrationEvents.cs",)
    dotted = RawImport("Acme.Fitnet.Billing.Api", 1, "using")
    assert guess("x.cs", dotted, roots)[1] == ("src/Modules/Fitnet.Billing/Api/Api.cs",)
    twice = ("a/Modules/Meetings", "b/Meetings")
    found = guess("x.cs", RawImport("Co.Modules.Meetings.Domain", 1, "using"), twice)[1]
    assert found == ("a/Modules/Meetings/Domain/Domain.cs",)
    assert guess("x.cs", RawImport("Passes.Other", 1, "using"), roots) == ("Passes.Other", ())
    assert guess("x.cs", RawImport("System.Linq", 1, "using"), roots) == ("System.Linq", ())


PROJECT = """﻿<Project Sdk="Microsoft.NET.Sdk">
  <ItemGroup>
    <ProjectReference Include="..\\..\\UserAccess\\Application\\UA.Application.csproj" />
    <ProjectReference Include="$(MSBuildThisFileDirectory)\\..\\Shared\\Shared.csproj" />
    <ProjectReference Include="$(SomethingElse)\\X.csproj" />
    <ProjectReference Include="..\\**\\*.csproj" />
    <ProjectReference />
  </ItemGroup>
</Project>
"""


def test_project_references_parse_and_resolve() -> None:
    path = "src/Modules/Reg/Infra/Reg.Infra.csproj"
    parsed = csharp.parse_project(path, PROJECT.lstrip("﻿"))
    assert [(i.line, i.kind) for i in parsed.imports] == [
        (3, "project-reference"),
        (4, "project-reference"),
        (5, "project-reference"),
        (6, "project-reference"),
    ]
    files = frozenset(
        {
            "src/Modules/UserAccess/Application/UA.Application.csproj",
            "src/Modules/Reg/Shared/Shared.csproj",
        }
    )
    edges = csharp.resolve_project_file(path, parsed, RepoIndex(files))
    assert [e.resolved for e in edges] == [
        "src/Modules/UserAccess/Application/UA.Application.csproj",
        "src/Modules/Reg/Shared/Shared.csproj",
        None,
        None,
    ]
    assert csharp.guess_project(path, parsed.imports[0], ())[1] == (
        "src/Modules/UserAccess/Application/UA.Application.csproj",
    )
    assert csharp.guess_project(path, parsed.imports[2], ()) == (parsed.imports[2].target, ())


def test_project_parse_is_defused_and_tolerates_bad_xml() -> None:
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><Project><ProjectReference Include="&a;"/></Project>'
    assert csharp.parse_project("a.csproj", bomb) == ParsedFile()
    assert csharp.parse_project("a.csproj", "<Project/>") == ParsedFile()
    broken = '<Project><ProjectReference Include="a.csproj"><ProjectReference Include="b.csproj"/>'
    assert [i.target for i in csharp.parse_project("a.csproj", broken).imports] == [
        "a.csproj",
        "b.csproj",
    ]
    ns = '<p:Project xmlns:p="urn:x"><p:ProjectReference Include="c.csproj"/><!-- c --></p:Project>'
    assert [i.target for i in csharp.parse_project("a.csproj", ns).imports] == ["c.csproj"]

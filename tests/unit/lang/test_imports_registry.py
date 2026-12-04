"""Unit tests for the import Strategy registry (``extract_all``, ``guess_file``)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.lang.imports import (
    STRATEGIES,
    GuessedImport,
    extract_all,
    guess_file,
    strategy_for,
)
from pragmatic_arch.lang.imports.resolve import ParsedFile


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("a.py", "python"),
        ("a.tsx", "typescript"),
        ("a.cjs", "typescript"),
        ("A.java", "java"),
        ("A.kt", "java"),
        ("A.cs", "csharp"),
        ("A.Api.CSPROJ", "msbuild"),
        ("a.fsproj", "msbuild"),
    ],
)
def test_strategy_for_picks_by_language_and_suffix(path: str, name: str) -> None:
    strategy = strategy_for(path)
    assert strategy is not None
    assert strategy.name == name


def test_strategy_for_unknown_files() -> None:
    assert strategy_for("README.md") is None
    assert strategy_for("main.go") is None


def test_extract_all_resolves_across_languages() -> None:
    snap = snapshot_from_texts(
        {
            "app/a.py": "from app import b\nimport os\n",
            "app/b.py": "",
            "app/__init__.py": "",
            "web/x.ts": 'import y from "./y";\n',
            "web/y.ts": "export const y = 1;\n",
            "web/tsconfig.json": "{}",
            "java/A.java": "package p;\nimport q.B;\n",
            "java/B.java": "package q;\n",
            "cs/A.cs": "namespace N.A;\nusing N.B;\n",
            "cs/B.cs": "namespace N.B;\n",
            "cs/A.csproj": '<Project><ProjectReference Include="B.csproj"/></Project>',
            "cs/B.csproj": "<Project/>",
            "notes.md": "import x",
            "empty.py": "x = 1\n",
        }
    )
    edges = extract_all(snap)
    assert list(edges) == sorted(edges)
    resolved = {path: [e.resolved for e in found] for path, found in edges.items()}
    assert resolved == {
        "app/a.py": ["app/b.py", None],
        "cs/A.cs": ["cs/B.cs"],
        "cs/A.csproj": ["cs/B.csproj"],
        "java/A.java": ["java/B.java"],
        "web/x.ts": ["web/y.ts"],
    }


def test_a_crashing_parser_only_loses_its_own_file() -> None:
    def explode(path: str, text: str) -> ParsedFile:
        raise RuntimeError(path)

    python = replace(STRATEGIES[0], parse=explode)
    snap = snapshot_from_texts({"a.py": "import b\n", "x.ts": 'import "./y";\n'})
    edges = extract_all(snap, (python, *STRATEGIES[1:]))
    assert list(edges) == ["x.ts"]


def test_guess_file(monkeypatch: pytest.MonkeyPatch) -> None:
    roots = ("mods/billing",)
    found = guess_file("mods/orders/x.py", "from mods.billing.internal import y\n", roots)
    assert found[0] == GuessedImport(
        "mods.billing.internal",
        1,
        "from",
        found[0].candidates,
    )
    assert "mods/billing/internal/y.py" in found[0].candidates
    assert guess_file("README.md", "import x", roots) == ()
    import pragmatic_arch.lang.imports as registry

    monkeypatch.setattr(registry, "_safe_parse", lambda *_: None)
    assert guess_file("a.py", "import x", roots) == ()

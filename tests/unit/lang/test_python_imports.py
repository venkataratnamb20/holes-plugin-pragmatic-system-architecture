"""Unit tests for the Python import strategy."""

from __future__ import annotations

from pragmatic_arch.lang.imports import python
from pragmatic_arch.lang.imports.resolve import ParsedFile, RawImport, RepoIndex


def _kinds(text: str) -> list[tuple[str, str, int, tuple[str, ...], int]]:
    return [
        (r.target, r.kind, r.line, r.names, r.level) for r in python.parse("x.py", text).imports
    ]


def test_file_without_import_needle_is_skipped() -> None:
    assert python.parse("x.py", "x = 1\n") == ParsedFile()


def test_ast_records_absolute_relative_and_aliases() -> None:
    text = "import a.b as c, d\nfrom e import f, g\nfrom ..h import i\nfrom . import *\n"
    assert _kinds(text) == [
        ("a.b", "import", 1, (), 0),
        ("d", "import", 1, (), 0),
        ("e", "from", 2, ("f", "g"), 0),
        ("h", "relative", 3, ("i",), 2),
        ("", "relative", 4, ("*",), 1),
    ]


def test_type_checking_imports_are_type_only_and_else_branch_is_not() -> None:
    text = (
        "import typing\n"
        "if typing.TYPE_CHECKING:\n    from a import B\nelse:\n    import c\n"
        "if TYPE_CHECKING:\n    import d\n"
        "if other:\n    import e\n"
    )
    kinds = {target: kind for target, kind, *_ in _kinds(text)}
    assert kinds == {
        "typing": "import",
        "a": "type-only",
        "c": "import",
        "d": "type-only",
        "e": "import",
    }


def test_dynamic_imports_need_a_literal_absolute_name() -> None:
    text = (
        "import importlib\n"
        "importlib.import_module('pkg.mod')\n"
        "__import__('other')\n"
        "import_module(name)\n"
        "import_module('.rel', 'pkg')\n"
        "import_module(42)\n"
        "import_module()\n"
        "print('x')\n"
        "obj.method()()\n"
    )
    dynamic = [t for t, kind, *_ in _kinds(text) if kind == "dynamic"]
    assert dynamic == ["pkg.mod", "other"]


def test_private_names_from_imports_and_attributes() -> None:
    text = (
        "import billing\nimport pkg.sub\nimport lib.core as core\nfrom shop import cart\n"
        "from . import rel\nfrom x import _hidden, __dunder__\n"
        "billing._apply(1)\npkg._p\ncore._c\ncart._items\nrel._r\nbilling.__dict__\n"
        "unknown._z\nfrom y import *\n"
    )
    private = [(t, n, line, lvl) for t, kind, line, n, lvl in _kinds(text) if kind == "private"]
    assert private == [
        ("x", ("_hidden",), 6, 0),
        ("billing", ("_apply",), 7, 0),
        ("pkg", ("_p",), 8, 0),
        ("lib.core", ("_c",), 9, 0),
        ("shop.cart", ("_items",), 10, 0),
        ("rel", ("_r",), 11, 1),
    ]


def test_private_scan_skipped_without_needle() -> None:
    text = "import billing\nbilling.public()\n"
    assert all(kind != "private" for _, kind, *_ in _kinds(text))


def test_regex_fallback_on_syntax_error() -> None:
    text = "import a, b as c\nfrom .d import (e,\n  f)\nfrom g import h \\\n  , i\ndef broken(:\n"
    assert _kinds(text) == [
        ("a", "import", 1, (), 0),
        ("b", "import", 1, (), 0),
        ("d", "relative", 2, ("e",), 1),
        ("g", "from", 4, ("h",), 0),
    ]


def test_regex_fallback_for_huge_files(monkeypatch) -> None:
    monkeypatch.setattr(python, "MAX_AST_CHARS", 10)
    assert _kinds("import os\nfrom x import ,\n") == [
        ("os", "import", 1, (), 0),
        ("x", "from", 2, (), 0),
    ]


def test_regex_fallback_skips_empty_chunks() -> None:
    assert _kinds("import a, \ndef (\n") == [("a", "import", 1, (), 0)]


def test_relative_import_from_top_level_file_uses_root_package() -> None:
    index = _index("__init__.py", "a.py")
    assert _resolve(index, "a.py", "from . import Name\n") == [(".", "__init__.py", "relative")]


def test_null_bytes_fall_back_to_regex() -> None:
    assert _kinds("import a\x00\n") == [("a", "import", 1, (), 0)]


def test_source_roots() -> None:
    files = frozenset(
        {
            "toolshed/__init__.py",
            "toolshed/billing/__init__.py",
            "services/api/app/__init__.py",
            "services/api/pyproject.toml",
            "pyproject.toml",
            "__init__.py",
        }
    )
    assert python.source_roots(files) == ("", "services/api", "services/api/src", "src")


def _index(*files: str) -> RepoIndex:
    paths = frozenset(files)
    return RepoIndex(paths, python_roots=python.source_roots(paths))


def _resolve(index: RepoIndex, path: str, text: str) -> list[tuple[str, str | None, str]]:
    edges = python.resolve_file(path, python.parse(path, text), index)
    return [(e.target, e.resolved, e.kind) for e in edges]


def test_resolve_submodules_packages_and_prefix_fallback() -> None:
    index = _index(
        "toolshed/__init__.py",
        "toolshed/billing/__init__.py",
        "toolshed/billing/api.py",
        "toolshed/loans/api.py",
    )
    text = (
        "from toolshed.billing import api, Thing\n"
        "import toolshed.loans.api.deep\n"
        "import requests\n"
        "from toolshed.billing import *\n"
    )
    assert _resolve(index, "toolshed/loans/api.py", text) == [
        ("toolshed.billing.api", "toolshed/billing/api.py", "from"),
        ("toolshed.billing", "toolshed/billing/__init__.py", "from"),
        ("toolshed.loans.api.deep", "toolshed/loans/api.py", "import"),
        ("requests", None, "import"),
        ("toolshed.billing", "toolshed/billing/__init__.py", "from"),
    ]


def test_resolve_prefers_roots_enclosing_the_importer() -> None:
    index = _index(
        "svc_a/app/__init__.py",
        "svc_a/app/x.py",
        "svc_b/app/__init__.py",
        "svc_b/app/x.py",
        "svc_a/setup.py",
        "svc_b/setup.py",
    )
    assert _resolve(index, "svc_b/app/main.py", "from app import x\n") == [
        ("app.x", "svc_b/app/x.py", "from")
    ]


def test_resolve_relative_imports_and_escapes() -> None:
    index = _index("pkg/__init__.py", "pkg/a.py", "pkg/sub/b.py", "pkg/sub/__init__.py", "top.py")
    text = (
        "from . import b\n"
        "from .. import a\n"
        "from .. import top\n"
        "from ...top import x\n"
        "from .... import y\n"
        "from .missing import z\n"
    )
    assert _resolve(index, "pkg/sub/c.py", text) == [
        (".b", "pkg/sub/b.py", "relative"),
        ("..a", "pkg/a.py", "relative"),
        ("..", "pkg/__init__.py", "relative"),
        ("...top", "top.py", "relative"),
        ("....", None, "relative"),
        (".missing", "pkg/sub/__init__.py", "relative"),
    ]


def test_relative_import_of_package_itself_uses_init() -> None:
    index = _index("pkg/__init__.py", "pkg/x.py")
    edges = _resolve(index, "pkg/x.py", "from . import Name\n")
    assert edges == [(".", "pkg/__init__.py", "relative")]


def test_resolve_private_accesses() -> None:
    index = _index("billing.py", "shop/__init__.py", "shop/_cart.py")
    text = "import billing\nbilling._apply()\nfrom shop import _cart\nfrom shop import _helper\n"
    edges = [e for e in _resolve(index, "reports.py", text) if e[2] == "private"]
    assert edges == [
        ("billing._apply", "billing.py", "private"),
        ("shop._cart", "shop/_cart.py", "private"),
        ("shop._helper", "shop/__init__.py", "private"),
    ]


def test_guess_maps_dotted_names_onto_module_roots() -> None:
    roots = ("toolshed/billing", "toolshed/catalog", "src/other/pkg")
    raw = RawImport("toolshed.catalog.infrastructure.repository", 3, "from", ("Repo",))
    target, candidates = python.guess("toolshed/billing/x.py", raw, roots)
    assert target == "toolshed.catalog.infrastructure.repository"
    assert "toolshed/catalog/infrastructure/repository.py" in candidates
    assert "toolshed/catalog/infrastructure/repository/Repo.py" in candidates
    raw = RawImport("toolshed.catalog", 1, "from", ("api", "*"))
    _, candidates = python.guess("toolshed/billing/x.py", raw, roots)
    assert candidates[:3] == (
        "toolshed/catalog/api.py",
        "toolshed/catalog/api/__init__.py",
        "toolshed/catalog/api.pyi",
    )
    assert "toolshed/catalog/__init__.py" in candidates


def test_guess_needs_a_shared_prefix_and_handles_private_and_relative() -> None:
    roots = ("src/other/pkg", "mods/billing")
    assert python.guess("x.py", RawImport("other.pkg", 1, "import"), roots) == ("other.pkg", ())
    _, found = python.guess("src/a.py", RawImport("other.pkg.inner", 1, "import"), roots)
    assert found[0] == "src/other/pkg/inner.py"
    _, found = python.guess("mods/x/a.py", RawImport("billing", 1, "import"), roots)
    assert found[0] == "mods/billing.py"
    target, found = python.guess("a.py", RawImport("billing", 2, "private", ("_x",)), ("billing",))
    assert target == "billing._x"
    assert found[0] == "billing.py"
    target, found = python.guess("p/q/a.py", RawImport("b", 1, "relative", ("c",), 1), roots)
    assert target == ".b"
    assert "p/q/b/c.py" in found
    assert python.guess("a.py", RawImport("b", 1, "relative", (), 2), roots) == ("..b", ())

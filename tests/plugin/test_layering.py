"""Import layering of the ``pragmatic_arch`` package (SPEC-v1.1 §B), checked on the AST.

* ``core`` imports nothing from the package outside ``core``.
* An analyzer never imports another analyzer or ``review`` (they share data through
  ``ctx.results`` and ``ctx.facts``).
* Hooks never import ``review`` (hooks must stay fast; lazy ``journey`` imports are fine).

Function-level (lazy) imports count: the AST walk sees every import statement.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest
from pa_plugin_helpers import PACKAGE

ROOT = "pragmatic_arch"


def modules() -> Iterator[tuple[str, Path]]:
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE.parent).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts.pop()
        yield ".".join(parts), path


def imports(module: str, path: Path) -> set[str]:
    """Return every absolute module name imported by a file (relative ones resolved)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                target = ".".join([*base, node.module] if node.module else base)
            else:
                target = node.module or ""
            found.add(target)
            # `from pragmatic_arch import review` imports a sub-module by name
            found.update(f"{target}.{alias.name}" for alias in node.names)
    return {name for name in found if name == ROOT or name.startswith(ROOT + ".")}


def _within(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _analyzer_of(module: str) -> str | None:
    parts = module.split(".")
    return parts[2] if len(parts) > 2 and parts[1] == "analyzers" else None


ALL = list(modules())


def test_package_has_the_expected_layers() -> None:
    names = {m for m, _ in ALL}
    assert {"pragmatic_arch.core.model", "pragmatic_arch.review"} <= names


@pytest.mark.parametrize(("module", "path"), [m for m in ALL if _within(m[0], f"{ROOT}.core")])
def test_core_imports_only_core(module: str, path: Path) -> None:
    bad = {n for n in imports(module, path) if n != ROOT and not _within(n, f"{ROOT}.core")}
    assert not bad, f"{module} imports {sorted(bad)}"


@pytest.mark.parametrize(
    ("module", "path"),
    [m for m in ALL if _analyzer_of(m[0])],
    ids=[m for m, _ in ALL if _analyzer_of(m)],
)
def test_analyzers_do_not_import_each_other_or_review(module: str, path: Path) -> None:
    own = _analyzer_of(module)
    bad = set()
    for name in imports(module, path):
        other = _analyzer_of(name)
        if other and other != own:
            bad.add(name)
        if _within(name, f"{ROOT}.review"):
            bad.add(name)
    assert not bad, f"{module} imports {sorted(bad)}"


@pytest.mark.parametrize(("module", "path"), [m for m in ALL if _within(m[0], f"{ROOT}.hooks")])
def test_hooks_never_import_review(module: str, path: Path) -> None:
    bad = {n for n in imports(module, path) if _within(n, f"{ROOT}.review")}
    assert not bad, f"{module} imports {sorted(bad)}"


def test_import_resolution_examples(tmp_path: Path) -> None:
    pkg = tmp_path / "pragmatic_arch" / "hooks"
    pkg.mkdir(parents=True)
    src = pkg / "x.py"
    src.write_text(
        "from .. import review\nfrom ..core import model\nimport pragmatic_arch.journey\n"
        "def f():\n    from pragmatic_arch.analyzers import modules\n",
        encoding="utf-8",
    )
    got = imports("pragmatic_arch.hooks.x", src)
    assert "pragmatic_arch.review" in got
    assert "pragmatic_arch.core.model" in got
    assert "pragmatic_arch.journey" in got
    assert "pragmatic_arch.analyzers.modules" in got

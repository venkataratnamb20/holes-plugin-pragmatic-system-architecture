"""Unit tests for pragmatic_arch.facts_impl.LazyFacts."""

from __future__ import annotations

import types
from collections.abc import Callable
from datetime import datetime

import pytest

from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import Facts, ImportEdge, ModuleMap
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.gitio import Commit, GitError
from pragmatic_arch.facts_impl import DISCOVERY_MODULE, IMPORTS_MODULE, LazyFacts

SNAP = snapshot_from_texts({"src/billing/api.py": "import catalog\n"})
CFG = parse_config({"modules": [{"name": "billing", "paths": ["src/billing/**"]}]})
EDGE = ImportEdge("src/billing/api.py", "catalog", 1, "import", None)


def _lang(discovery: object = None, imports: object = None) -> Callable[[str], types.ModuleType]:
    calls: list[str] = []

    def import_module(name: str) -> types.ModuleType:
        calls.append(name)
        value = {DISCOVERY_MODULE: discovery, IMPORTS_MODULE: imports}.get(name)
        if value is None:
            raise ModuleNotFoundError(f"No module named {name!r}", name="pragmatic_arch.lang")
        if isinstance(value, BaseException):
            raise value
        module = types.ModuleType(name)
        module.discover_modules = lambda *_: value  # type: ignore[attr-defined]
        module.extract_all = lambda *_: value  # type: ignore[attr-defined]
        return module

    import_module.calls = calls  # type: ignore[attr-defined]
    return import_module


def test_uses_lang_modules_and_memoises(fixed_now: datetime) -> None:
    discovered = ModuleMap({"billing": ("src/billing",)})
    importer = _lang(discovered, {"src/billing/api.py": (EDGE,)})
    facts: Facts = LazyFacts(SNAP, CFG, None, now=fixed_now, import_module=importer)
    assert facts.module_map() is discovered
    assert facts.module_map() is discovered
    assert facts.imports() == {"src/billing/api.py": (EDGE,)}
    facts.imports()
    assert facts.commits() == ()
    assert importer.calls == [DISCOVERY_MODULE, IMPORTS_MODULE]  # type: ignore[attr-defined]


def test_falls_back_silently_when_lang_is_not_built(fixed_now: datetime) -> None:
    facts = LazyFacts(SNAP, CFG, None, now=fixed_now, import_module=_lang())
    assert dict(facts.module_map().modules) == {"billing": ("src/billing/**",)}
    assert facts.imports() == {}
    assert facts.errors == ()


@pytest.mark.parametrize(
    ("discovery", "imports", "fragments"),
    [
        (
            RuntimeError("bad"),
            ValueError("worse"),
            ["lang.discovery failed: RuntimeError: bad", "lang.imports failed: ValueError: worse"],
        ),
        (
            "not a map",
            ["not", "a", "mapping"],
            ["returned str, not ModuleMap", "returned list, not a mapping"],
        ),
        (
            ModuleNotFoundError("No module named 'yaml'", name="yaml"),
            None,
            ["pragmatic_arch.lang.discovery: ModuleNotFoundError"],
        ),
    ],
)
def test_failures_fall_back_and_are_recorded(
    fixed_now: datetime, discovery: object, imports: object, fragments: list[str]
) -> None:
    facts = LazyFacts(SNAP, CFG, None, now=fixed_now, import_module=_lang(discovery, imports))
    assert dict(facts.module_map().modules) == {"billing": ("src/billing/**",)}
    assert facts.imports() == {}
    for fragment in fragments:
        assert any(fragment in e for e in facts.errors), facts.errors


def test_commits_come_from_one_git_log_over_365_days(
    fixed_now: datetime, fake_git_history: Callable[..., object]
) -> None:
    recent = Commit("a" * 40, "Ada", "a@x", int(fixed_now.timestamp()) - 86_400, "s", (), ())
    old = Commit("b" * 40, "Ada", "a@x", int(fixed_now.timestamp()) - 400 * 86_400, "s", (), ())
    calls: list[tuple[str, ...]] = []
    serve = fake_git_history(commits=[recent, old])

    def run(args: object) -> str:
        calls.append(tuple(args))  # type: ignore[arg-type]
        return serve(args)  # type: ignore[operator, no-any-return]

    facts = LazyFacts(SNAP, CFG, run, now=fixed_now, import_module=_lang())
    assert facts.commits() == (recent,)
    assert facts.commits() == (recent,)
    assert len(calls) == 1


def test_git_failures_are_recorded(fixed_now: datetime) -> None:
    def broken(args: object) -> str:
        raise GitError("boom")

    facts = LazyFacts(SNAP, CFG, broken, now=fixed_now, import_module=_lang())
    assert facts.commits() == ()
    assert facts.errors == ("git log failed: boom",)

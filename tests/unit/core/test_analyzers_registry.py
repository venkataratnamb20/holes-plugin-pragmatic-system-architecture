"""Unit tests for pragmatic_arch.analyzers (the analyzer registry)."""

from __future__ import annotations

import dataclasses
import importlib
import types
from collections.abc import Callable

import pytest

from pragmatic_arch import analyzers
from pragmatic_arch.analyzers import (
    ANALYZER_MODULES,
    RegistryError,
    load_analyzers,
    load_analyzers_with_errors,
    normalise_name,
    strict_from_env,
)
from pragmatic_arch.core.model import AnalyzerResult, Severity
from pragmatic_arch.core.registry import AnalyzerSpec
from pragmatic_arch.core.rules import Rule


def _rule(rule_id: str) -> Rule:
    return Rule(rule_id, "tech-debt", Severity.LOW, 7, "m", "r")


def _spec(name: str, *rule_ids: str, requires: tuple[str, ...] = ()) -> AnalyzerSpec:
    return AnalyzerSpec(
        name,
        (7,),
        tuple(_rule(r) for r in rule_ids),
        lambda *_: AnalyzerResult(name, (), {}),
        requires=requires,
    )


def _importer(table: dict[str, object]) -> Callable[[str], types.ModuleType]:
    def import_module(dotted: str) -> types.ModuleType:
        short = dotted.rsplit(".", 1)[-1]
        value = table.get(short)
        if value is None:
            raise ModuleNotFoundError(f"No module named {dotted!r}", name=dotted)
        if isinstance(value, BaseException):
            raise value
        module = types.ModuleType(dotted)
        if value != "no-attr":
            module.ANALYZER = value  # type: ignore[attr-defined]
        return module

    return import_module


def _load(
    table: dict[str, object], names: list[str] | None = None, *, strict: bool = False
) -> tuple[list[str], tuple[str, ...]]:
    found, errors = load_analyzers_with_errors(names, import_module=_importer(table), strict=strict)
    return [a.name for a in found], errors


def test_analyzer_modules_match_spec_order() -> None:
    assert ANALYZER_MODULES == (
        "modules", "database", "messaging", "deployment", "release",
        "tests_shape", "history", "security", "domain_model", "holism",
    )  # fmt: skip


def test_missing_target_modules_are_skipped_with_a_note() -> None:
    names, errors = _load({"modules": _spec("modules"), "history": _spec("history")})
    assert names == ["modules", "history"]
    assert len(errors) == len(ANALYZER_MODULES) - 2
    assert errors[0].startswith("database: not available")


def test_missing_dependency_inside_an_analyzer_is_an_error_not_a_skip() -> None:
    broken = ModuleNotFoundError("No module named 'yaml'", name="yaml")
    names, errors = _load({"modules": broken}, ["modules"])
    assert names == []
    assert errors == ("modules: failed to import (ModuleNotFoundError: No module named 'yaml')",)


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (RuntimeError("boom"), "failed to import (RuntimeError: boom)"),
        (ImportError("cannot import name 'x'"), "failed to import (ImportError"),
        ("no-attr", "ANALYZER must be an AnalyzerSpec (got NoneType)"),
        (object(), "ANALYZER must be an AnalyzerSpec (got object)"),
        (_spec("other"), "ANALYZER.name is 'other', expected 'modules'"),
    ],
)
def test_contract_violations_become_errors(value: object, fragment: str) -> None:
    names, errors = _load({"modules": value}, ["modules"])
    assert names == []
    (error,) = errors
    assert error.startswith("modules: ")
    assert fragment in error


def test_selected_names_aliases_dedup_and_unknown() -> None:
    table = {"tests_shape": _spec("tests_shape"), "modules": _spec("modules")}
    names, errors = _load(table, ["tests-shape", "modules", "tests_shape", "bogus"])
    assert names == ["modules", "tests_shape"]
    choices = ", ".join(ANALYZER_MODULES)
    assert errors == (f"bogus: unknown analyzer (choose from {choices})",)


def test_requires_are_loaded_and_ordered_first() -> None:
    table = {
        "deployment": _spec("deployment", requires=("database", "modules")),
        "database": _spec("database", requires=("modules",)),
        "modules": _spec("modules"),
        "holism": _spec("holism"),
    }
    expected = ["modules", "database", "deployment", "holism"]
    assert _load(table, ["deployment", "holism"])[0] == expected
    assert _load(table)[0] == expected


def test_unavailable_prerequisites_and_cycles_are_reported() -> None:
    table = {
        "deployment": _spec("deployment", requires=("history",)),
        "modules": _spec("modules", requires=("database",)),
        "database": _spec("database", requires=("modules",)),
        "holism": _spec("holism", requires=("holism",)),
    }
    names, errors = _load(table, ["deployment", "modules", "holism"])
    assert names == ["deployment", "holism", "modules", "database"]
    assert "deployment: requires history, which is unavailable" in errors
    assert "requires cycle between: modules, database" in errors


def test_duplicate_rule_ids_drop_the_later_analyzer() -> None:
    table = {
        "modules": _spec("modules", "MOD-CYCLE"),
        "database": _spec("database", "MOD-CYCLE"),
        "holism": _spec("holism", "HOL-GAP", "HOL-GAP"),
    }
    names, errors = _load(table, ["modules", "database", "holism"])
    assert names == ["modules"]
    assert "database: rule id MOD-CYCLE is already defined by modules" in errors
    assert "holism: rule id HOL-GAP is already defined by holism" in errors


def test_strict_mode_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RegistryError, match="database: not available"):
        _load({"modules": _spec("modules")}, ["modules", "database"], strict=True)
    assert _load({"modules": _spec("modules")}, ["modules"], strict=True) == (["modules"], ())
    monkeypatch.setenv("PRAGMATIC_ARCH_STRICT_REGISTRY", "1")
    monkeypatch.setattr(analyzers, "_import", _importer({}))
    with pytest.raises(RegistryError):
        load_analyzers(["modules"])


def test_load_analyzers_returns_only_analyzers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PRAGMATIC_ARCH_STRICT_REGISTRY", raising=False)
    monkeypatch.setattr(analyzers, "_import", _importer({"modules": _spec("modules")}))
    assert [a.name for a in load_analyzers()] == ["modules"]
    assert load_analyzers(["holism"]) == ()


def test_real_import_of_missing_module_is_reported() -> None:
    message = analyzers._load_one("zz_not_real", importlib.import_module)
    assert isinstance(message, str)
    assert message.startswith("zz_not_real: not available")


def test_helpers() -> None:
    assert normalise_name(" Tests-Shape ") == "tests_shape"
    assert strict_from_env({"PRAGMATIC_ARCH_STRICT_REGISTRY": "yes"})
    assert not strict_from_env({})


def test_spec_helpers(context: object) -> None:
    spec = dataclasses.replace(_spec("modules", "MOD-A"), thresholds={"depth": 3.0})
    assert spec.rule("MOD-A").id == "MOD-A"
    with pytest.raises(KeyError):
        spec.rule("MOD-B")
    assert spec.step == 7
    assert dataclasses.replace(spec, steps=()).step == 0

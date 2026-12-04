"""Unit tests for pragmatic_arch.analyzers (the analyzer registry)."""

from __future__ import annotations

import importlib
import types
from collections.abc import Callable

import pytest

from pragmatic_arch import analyzers
from pragmatic_arch.analyzers import (
    ANALYZER_MODULES,
    load_analyzers,
    load_analyzers_with_errors,
    normalise_name,
)
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import SimpleAnalyzer


def _analyzer(name: str) -> SimpleAnalyzer:
    return SimpleAnalyzer(name, 7, lambda *_: AnalyzerResult(name, (), {}))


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


def test_analyzer_modules_match_spec_order() -> None:
    assert ANALYZER_MODULES == (
        "modules",
        "database",
        "messaging",
        "deployment",
        "release",
        "tests_shape",
        "history",
        "security",
        "domain_model",
        "holism",
    )


def test_load_all_skips_missing_modules_with_errors() -> None:
    table = {"modules": _analyzer("modules"), "history": _analyzer("history")}
    found, errors = load_analyzers_with_errors(import_module=_importer(table))
    assert [a.name for a in found] == ["modules", "history"]
    assert len(errors) == len(ANALYZER_MODULES) - 2
    assert errors[0].startswith("database: not available")


def test_load_selected_names_with_aliases_dedup_and_unknown() -> None:
    table = {"tests_shape": _analyzer("tests_shape"), "modules": _analyzer("modules")}
    found, errors = load_analyzers_with_errors(
        ["tests-shape", "modules", "tests_shape", "bogus"], import_module=_importer(table)
    )
    assert [a.name for a in found] == ["tests_shape", "modules"]
    assert errors == ("bogus: unknown analyzer (choose from " + ", ".join(ANALYZER_MODULES) + ")",)


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (RuntimeError("boom"), "failed to import (RuntimeError: boom)"),
        (SyntaxError("bad syntax"), "failed to import (SyntaxError"),
        ("no-attr", "has no ANALYZER"),
        (object(), "ANALYZER must have name, step and be callable"),
    ],
)
def test_broken_modules_become_errors(value: object, fragment: str) -> None:
    found, errors = load_analyzers_with_errors(
        ["modules"], import_module=_importer({"modules": value})
    )
    assert found == ()
    (error,) = errors
    assert error.startswith("modules: ")
    assert fragment in error


def test_import_error_inside_existing_module_is_reported() -> None:
    error = ImportError("cannot import name 'x' from 'pragmatic_arch.core.fs'")
    _, errors = load_analyzers_with_errors(["modules"], import_module=_importer({"modules": error}))
    assert "not available" in errors[0]


def test_load_analyzers_returns_only_analyzers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analyzers, "_import", _importer({"modules": _analyzer("modules")}))
    assert [a.name for a in load_analyzers()] == ["modules"]
    assert load_analyzers(["holism"]) == ()


def test_real_import_of_missing_module_is_reported() -> None:
    message = analyzers._load_one("zz_not_real", importlib.import_module)
    assert isinstance(message, str)
    assert message.startswith("zz_not_real: not available")


def test_normalise_name() -> None:
    assert normalise_name(" Tests-Shape ") == "tests_shape"

"""Unit tests for pragmatic_arch.review (the review Facade/Pipeline)."""

from __future__ import annotations

import json
import os
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import analyzers as registry
from pragmatic_arch import review
from pragmatic_arch.core.config import ConfigError, default_config, parse_config
from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Report, Severity
from pragmatic_arch.core.registry import AnalyzerSpec, Context, SimpleAnalyzer

MakeRepo = Callable[..., Path]


def _finding(
    path: str, line: int, rule: str = "MOD-CYCLE", severity: Severity = Severity.HIGH
) -> Finding:
    return Finding(
        rule,
        "cyclic-dependency",
        severity,
        f"Problem in {path}.",
        "Fix it.",
        7,
        Location(path, line),
        evidence=f"line {line}",
    )


def _static(
    name: str,
    *findings: Finding,
    metrics: dict[str, object] | None = None,
    errors: tuple[str, ...] = (),
) -> SimpleAnalyzer:
    return SimpleAnalyzer(name, 7, lambda *_: AnalyzerResult(name, findings, metrics or {}, errors))


def _crashing(name: str) -> SimpleAnalyzer:
    def run(*_: object) -> AnalyzerResult:
        raise RuntimeError("password=hunter2hunter2 exploded")

    return SimpleAnalyzer(name, 7, run)


def _no_modules(name: str) -> types.ModuleType:
    raise ModuleNotFoundError(f"No module named {name!r}", name=name)


@pytest.fixture
def repo(make_repo: MakeRepo) -> Path:
    return make_repo(
        {
            "src/a.py": "x = 1\nimport b  # pa-ignore[MOD-CYCLE]: accepted\n",
            "src/b.py": "x = 1\nimport a\n",
        }
    )


def _ticks(*values: float) -> Callable[[], float]:
    it: Iterator[float] = iter(values)
    return lambda: next(it)


def test_run_review_orders_suppresses_and_counts(repo: Path, context: Context) -> None:
    baselined = _finding("src/b.py", 9, rule="MOD-OTHER")
    analyzers = [
        _static(
            "modules",
            _finding("src/b.py", 2),
            _finding("src/a.py", 2),
            baselined,
            _finding("src/b.py", 1, rule="MOD-EARLY", severity=Severity.LOW),
            metrics={"module_count": 2},
        ),
        _static("history", errors=("git is not available",)),
    ]
    report = review.run_review(
        repo,
        default_config(),
        context,
        analyzers,
        review.ReviewOptions(
            baseline=frozenset({baselined.fingerprint()}),
            write_cache=False,
            import_module=_no_modules,
        ),
    )
    assert report.root == repo.resolve().as_posix()
    assert report.generated_at == "2026-01-15T12:00:00+00:00"
    modules = report.result("modules")
    assert modules is not None
    assert [(f.location.path, f.location.line) for f in modules.findings if f.location] == [
        ("src/b.py", 1),
        ("src/b.py", 2),
    ]
    assert report.suppressed == 2
    assert report.metrics("modules") == {"module_count": 2}
    meta = report.result("review")
    assert meta is not None
    assert meta.metrics["files"] == 2
    assert meta.metrics["suppressed_by"] == {"baseline": 1, "inline": 1}
    assert report.errors == ("history: git is not available",)
    assert report.stage is None
    assert report.journey is None


def test_crashing_and_invalid_analyzers_become_redacted_errors(
    repo: Path, context: Context
) -> None:
    bogus = SimpleAnalyzer("bogus", 1, lambda *_: {"not": "a result"})  # type: ignore[arg-type,return-value]
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_crashing("boom"), bogus, _static("ok")],
        review.ReviewOptions(write_cache=False, import_module=_no_modules),
    )
    assert [r.analyzer for r in report.results] == ["boom", "bogus", "ok", "review"]
    (boom_error,) = report.result("boom").errors  # type: ignore[union-attr]
    assert boom_error.startswith("analyzer crashed: RuntimeError:")
    assert "hunter2hunter2" not in boom_error
    assert report.result("bogus").errors == (  # type: ignore[union-attr]
        "analyzer returned dict instead of AnalyzerResult",
    )


def test_slow_analyzers_are_reported(repo: Path, context: Context) -> None:
    cfg = parse_config({"thresholds": {"analyzer_budget_s": 1}})
    report = review.run_review(
        repo,
        cfg,
        context,
        [_static("slow"), _static("fast")],
        review.ReviewOptions(
            write_cache=False, import_module=_no_modules, clock=_ticks(0.0, 2.5, 10.0, 10.1)
        ),
    )
    assert report.result("slow").errors == ("slow: took 2.5 s (budget 1 s)",)  # type: ignore[union-attr]
    assert report.result("fast").errors == ()  # type: ignore[union-attr]
    assert report.metrics("review")["timings_s"] == {"slow": 2.5, "fast": 0.1}


def test_default_analyzers_come_from_the_registry(
    repo: Path, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = types.ModuleType("pragmatic_arch.analyzers.holism")
    module.ANALYZER = _static("holism")  # type: ignore[attr-defined]

    def fake_import(name: str) -> types.ModuleType:
        if name.endswith(".holism"):
            return module
        raise ModuleNotFoundError(name, name=name)

    monkeypatch.setattr(registry, "_import", fake_import)
    report = review.run_review(
        repo,
        default_config(),
        context,
        None,
        review.ReviewOptions(write_cache=False, import_module=_no_modules),
    )
    assert [r.analyzer for r in report.results] == ["holism", "review"]
    assert any(e.startswith("review: modules: not available") for e in report.errors)


@dataclass(frozen=True)
class _Stage:
    stage: int
    label: str


def _feature_modules(stage: object, journey: object) -> Callable[[str], types.ModuleType]:
    def import_module(name: str) -> types.ModuleType:
        value = {"pragmatic_arch.stage": stage, "pragmatic_arch.journey": journey}[name]
        if isinstance(value, BaseException):
            raise value
        assert isinstance(value, types.ModuleType)
        return value

    return import_module


def _module_with(attr: str, fn: Callable[..., object]) -> types.ModuleType:
    module = types.ModuleType(attr)
    setattr(module, attr, fn)
    return module


def test_stage_and_journey_are_attached_as_mappings(repo: Path, context: Context) -> None:
    seen: list[object] = []

    def assess(report: Report, cfg: object) -> _Stage:
        seen.append(report)
        return _Stage(2, "Maintainability")

    def status(root: Path, cfg: object) -> dict[str, object]:
        seen.append(root)
        return {"next_step": 1, "steps": []}

    importer = _feature_modules(_module_with("assess", assess), _module_with("status", status))
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(write_cache=False, import_module=importer),
    )
    assert report.stage == {"stage": 2, "label": "Maintainability"}
    assert report.journey == {"next_step": 1, "steps": []}
    assert isinstance(seen[0], Report)
    assert seen[1] == repo


@pytest.mark.parametrize(
    ("stage", "fragment"),
    [
        (
            ImportError("cannot import name 'x'", name="pragmatic_arch.core.foo"),
            "stage unavailable",
        ),
        (RuntimeError("bad module"), "stage failed: RuntimeError: bad module"),
        ("raise-in-assess", "stage failed: ValueError: no metrics"),
        ("returns-list", "stage returned list instead of a mapping"),
    ],
)
def test_stage_problems_are_recorded_not_raised(
    repo: Path, context: Context, stage: object, fragment: str
) -> None:
    def assess_raises(*_: object) -> object:
        raise ValueError("no metrics")

    if stage == "raise-in-assess":
        stage = _module_with("assess", assess_raises)
    elif stage == "returns-list":
        stage = _module_with("assess", lambda *_: [1, 2])
    missing = ModuleNotFoundError(
        "No module named 'pragmatic_arch.journey'", name="pragmatic_arch.journey"
    )
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(write_cache=False, import_module=_feature_modules(stage, missing)),
    )
    assert report.stage is None
    assert report.journey is None
    meta = report.result("review")
    assert meta is not None
    assert any(fragment in e for e in meta.errors), meta.errors
    assert not any("journey" in e for e in meta.errors)


def test_review_caches_outside_the_repository(repo: Path, context: Context, tmp_path: Path) -> None:
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")}
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(import_module=_no_modules, env=env),
    )
    cache = review.cache_path(repo, env)
    assert cache.is_relative_to(tmp_path / "data")
    assert not (repo / ".pragmatic-arch").exists()
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert data["root"] == report.root
    assert data["schema_version"] == 1
    assert data["summary"]["total"] == 0
    review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(import_module=_no_modules),
    )
    assert review.cache_path(repo, os.environ).exists()
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    assert review.save_cache(repo, report, {"PRAGMATIC_ARCH_HOME": str(blocker)}) is None


def test_analyzers_see_prior_results_deadline_and_lazy_facts(repo: Path, context: Context) -> None:
    seen: dict[str, object] = {}

    def first(snap: object, cfg: object, ctx: Context) -> AnalyzerResult:
        seen["first_results"] = dict(ctx.results)
        seen["deadline"] = ctx.deadline
        seen["modules"] = dict(ctx.facts.module_map().modules)
        return AnalyzerResult("misnamed", (), {"tables": 2})

    def second(snap: object, cfg: object, ctx: Context) -> AnalyzerResult:
        seen["second_results"] = dict(ctx.results)
        return AnalyzerResult("deployment", (), {})

    cfg = parse_config({"modules": [{"name": "a", "paths": ["src/**"]}]})
    specs = [
        AnalyzerSpec("database", (4,), (), first, budget_s=3.0),
        AnalyzerSpec("deployment", (4,), (), second, requires=("database",)),
    ]
    report = review.run_review(
        repo,
        cfg,
        context,
        specs,
        review.ReviewOptions(
            write_cache=False, import_module=_no_modules, clock=_ticks(100.0, 101.0, 102.0, 103.0)
        ),
    )
    assert seen["first_results"] == {}
    assert seen["deadline"] == 103.0
    assert seen["modules"] == {"a": ("src/**",)}
    assert seen["second_results"] == {"database": AnalyzerResult("database", (), {"tables": 2})}
    assert report.metrics("review")["order"] == ["database", "deployment"]


def test_needs_git_analyzers_are_skipped_without_git(repo: Path, context: Context) -> None:
    spec = AnalyzerSpec(
        "history", (7,), (), lambda *_: AnalyzerResult("history", (), {}), needs_git=True
    )
    report = review.run_review(
        repo,
        default_config(),
        context,
        [spec],
        review.ReviewOptions(write_cache=False, import_module=_no_modules),
    )
    assert report.result("history").errors == ("skipped: needs a git repository",)  # type: ignore[union-attr]


def test_facts_problems_are_reported_and_static_facts_can_be_kept(
    repo: Path, context: Context
) -> None:
    def broken_lang(name: str) -> types.ModuleType:
        if name.startswith("pragmatic_arch.lang"):
            raise RuntimeError("parser exploded")
        raise ModuleNotFoundError(name, name=name)

    def reads_facts(snap: object, cfg: object, ctx: Context) -> AnalyzerResult:
        ctx.facts.imports()
        return AnalyzerResult("modules", (), {"facts": type(ctx.facts).__name__})

    spec = AnalyzerSpec("modules", (7,), (), reads_facts)
    report = review.run_review(
        repo,
        default_config(),
        context,
        [spec],
        review.ReviewOptions(write_cache=False, import_module=broken_lang),
    )
    assert any(
        e.startswith("review: facts: pragmatic_arch.lang.imports failed") for e in report.errors
    )
    static = review.run_review(
        repo,
        default_config(),
        context,
        [spec],
        review.ReviewOptions(write_cache=False, lazy_facts=False, import_module=_no_modules),
    )
    assert static.metrics("modules") == {"facts": "StaticFacts"}


def test_write_outputs(tmp_path: Path) -> None:
    report = Report("/r", "t", "v", (AnalyzerResult("a", (_finding("x.py", 1),), {}),))
    md, js = review.write_outputs(tmp_path / "out" / "nested", report)
    assert md.name == "architecture-review.md"
    assert "# Architecture review" in md.read_text(encoding="utf-8")
    assert json.loads(js.read_text(encoding="utf-8"))["summary"]["total"] == 1


@pytest.mark.parametrize(
    ("fail_on", "expected"),
    [("none", 0), ("high", 0), ("medium", 1), ("low", 1)],
)
def test_exit_status(fail_on: str, expected: int) -> None:
    report = Report(
        "/r", "t", "v", (AnalyzerResult("a", (_finding("x.py", 1, severity=Severity.MEDIUM),), {}),)
    )
    assert review.exit_status(report, fail_on) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1767225600", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00Z", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T02:00:00+02:00", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00", datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ],
)
def test_parse_now(raw: str, expected: datetime) -> None:
    assert review.parse_now(raw) == expected


def test_parse_now_rejects_garbage() -> None:
    with pytest.raises(ConfigError, match="PRAGMATIC_ARCH_NOW"):
        review.parse_now("yesterday")


def test_make_context_uses_git_only_inside_repositories(
    git_repo: Callable[..., Path], tmp_path: Path
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    ctx = review.make_context(root, {"PRAGMATIC_ARCH_NOW": "1767225600"})
    assert ctx.git is not None
    assert ctx.now == datetime(2026, 1, 1, tzinfo=timezone.utc)
    plain = tmp_path / "plain"
    plain.mkdir()
    ctx = review.make_context(plain, {})
    assert ctx.git is None
    assert ctx.now.tzinfo is not None


def test_truncated_snapshots_and_unlistable_roots_are_noted(
    repo: Path, context: Context, tmp_path: Path
) -> None:
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(
            write_cache=False,
            import_module=_no_modules,
            max_files=1,
            notes=("security: not available",),
        ),
    )
    meta = report.result("review")
    assert meta is not None
    assert meta.errors == ("security: not available", "snapshot truncated at 1 files")
    assert meta.metrics["truncated"] is True
    missing = review.run_review(
        tmp_path / "missing",
        default_config(),
        context,
        [],
        review.ReviewOptions(write_cache=False, import_module=_no_modules),
    )
    assert missing.errors[0].startswith("review: cannot list .")


def test_incomplete_analyzers_are_recorded_in_the_meta_metrics(
    repo: Path, context: Context
) -> None:
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_crashing("boom"), _static("history", errors=("skipped: needs a git repository",))],
        review.ReviewOptions(
            write_cache=False,
            import_module=_no_modules,
            max_files=1,
            load_errors=("modules: failed to import (SyntaxError: bad)",),
        ),
    )
    meta = report.metrics("review")
    assert meta["crashed"] == ["boom"]
    assert meta["load_failures"] == ["modules: failed to import (SyntaxError: bad)"]
    crash, *others = meta["incomplete"]  # type: ignore[misc]
    assert crash.startswith("boom: analyzer crashed: RuntimeError: password=")
    assert "hunt" not in crash  # generic secrets are fully masked, not prefix-kept
    assert others == [
        "history: skipped: needs a git repository",
        "modules: failed to import (SyntaxError: bad)",
        "snapshot: truncated at 1 files",
    ]
    assert "modules: failed to import (SyntaxError: bad)" in report.result("review").errors  # type: ignore[union-attr]
    assert "Stage:" not in review.summary_text(report, Path("/o/architecture-review.md"))
    report = replace(report, stage={"stage": 2, "label": None})
    text = review.summary_text(report, Path("/o/architecture-review.md"))
    assert "Stage: 2\n" in text
    assert "Top findings: none" in text
    line = review.incomplete_line(report)
    assert line is not None
    assert line.startswith("pa: 4 analyzers incomplete: boom (analyzer crashed")
    assert review.incomplete_line(Report("/r", "t", "v", ())) is None


@pytest.mark.parametrize(
    ("metrics", "fail_on", "expected"),
    [
        ({"crashed": ["boom"]}, "none", 0),
        ({"crashed": ["boom"]}, "high", 3),
        ({"load_failures": ["x: not available"]}, "low", 3),
        ({"incomplete": ["history: skipped"]}, "high", 0),
        ({"incomplete": ["history: skipped"]}, "medium", 1),
    ],
)
def test_exit_status_3_when_an_analyzer_crashed_or_failed_to_load(
    metrics: dict[str, object], fail_on: str, expected: int
) -> None:
    report = Report(
        "/r",
        "t",
        "v",
        (
            AnalyzerResult("a", (_finding("x.py", 1, severity=Severity.MEDIUM),), {}),
            AnalyzerResult("review", (), metrics),
        ),
    )
    assert review.exit_status(report, fail_on) == expected


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_cache_is_private_and_reports_are_shared(
    repo: Path, context: Context, tmp_path: Path
) -> None:
    import stat

    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")}
    old = os.umask(0o022)
    try:
        report = review.run_review(
            repo,
            default_config(),
            context,
            [_static("ok")],
            review.ReviewOptions(import_module=_no_modules, env=env),
        )
        md, js = review.write_outputs(tmp_path / "out", report)
    finally:
        os.umask(old)
    cache = review.cache_path(repo, env)
    assert stat.S_IMODE(cache.stat().st_mode) == 0o600
    assert stat.S_IMODE(cache.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(md.stat().st_mode) == stat.S_IMODE(js.stat().st_mode) == 0o644

"""Unit tests for pragmatic_arch.review (the review Facade/Pipeline)."""

from __future__ import annotations

import json
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import analyzers as registry
from pragmatic_arch import review
from pragmatic_arch.core.config import ConfigError, default_config, parse_config
from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Report, Severity
from pragmatic_arch.core.registry import Context, SimpleAnalyzer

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


def test_review_writes_cache_and_ignores_write_errors(repo: Path, context: Context) -> None:
    report = review.run_review(
        repo,
        default_config(),
        context,
        [_static("ok")],
        review.ReviewOptions(import_module=_no_modules),
    )
    cache = repo / review.CACHE_PATH
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert data["root"] == report.root
    assert data["summary"]["total"] == 0
    blocked = repo / "blocked"
    blocked.mkdir()
    (blocked / ".pragmatic-arch").write_text("not a dir", encoding="utf-8")
    assert review.save_cache(blocked, report) is None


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

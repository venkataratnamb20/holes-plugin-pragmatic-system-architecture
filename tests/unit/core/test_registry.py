"""Unit tests for pragmatic_arch.core.registry."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pragmatic_arch.core.config import default_config
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import Analyzer, Context, SimpleAnalyzer


def test_simple_analyzer_delegates_to_function(tmp_path: Path, context: Context) -> None:
    seen: list[object] = []

    def run(snap: RepoSnapshot, cfg: object, ctx: Context) -> AnalyzerResult:
        seen.extend([snap, cfg, ctx])
        return AnalyzerResult("demo", (), {"files": len(snap.files)})

    analyzer: Analyzer = SimpleAnalyzer("demo", 4, run)
    snap = RepoSnapshot(tmp_path, ())
    cfg = default_config()
    assert analyzer(snap, cfg, context) == AnalyzerResult("demo", (), {"files": 0})
    assert seen == [snap, cfg, context]
    assert (analyzer.name, analyzer.step) == ("demo", 4)


def test_context_carries_injected_clock(fixed_now: datetime) -> None:
    ctx = Context(git=None, now=fixed_now)
    assert ctx.now.tzinfo is not None
    assert ctx.git is None

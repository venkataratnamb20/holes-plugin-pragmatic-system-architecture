"""Unit tests for pragmatic_arch.core.registry."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import MappingProxyType

import pytest

from pragmatic_arch.core.config import default_config, parse_config
from pragmatic_arch.core.facts import EMPTY_FACTS
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import Analyzer, AnalyzerSpec, Context, SimpleAnalyzer


def test_context_defaults(fixed_now: datetime) -> None:
    ctx = Context(now=fixed_now)
    assert ctx.git is None
    assert ctx.facts is EMPTY_FACTS
    assert ctx.results == {}
    assert isinstance(ctx.results, MappingProxyType)
    assert ctx.deadline is None
    assert not ctx.expired()


def test_context_deadline_uses_injected_clock(fixed_now: datetime) -> None:
    ticks = iter([5.0, 10.0])
    ctx = Context(now=fixed_now, deadline=10.0, clock=lambda: next(ticks))
    assert not ctx.expired()
    assert ctx.expired()


def test_simple_analyzer_wraps_a_function(tmp_path: Path, context: Context) -> None:
    seen: list[object] = []

    def run(snap: RepoSnapshot, cfg: object, ctx: Context) -> AnalyzerResult:
        seen.extend([snap, cfg, ctx])
        return AnalyzerResult("demo", (), {"files": len(snap.files)})

    analyzer: Analyzer = SimpleAnalyzer("demo", 4, run)
    assert isinstance(analyzer, AnalyzerSpec)
    snap = RepoSnapshot(tmp_path, ())
    cfg = default_config()
    assert analyzer(snap, cfg, context) == AnalyzerResult("demo", (), {"files": 0})
    assert seen == [snap, cfg, context]
    assert (analyzer.name, analyzer.step, analyzer.steps, analyzer.rules) == ("demo", 4, (4,), ())


def test_threshold_prefers_config_over_spec_default() -> None:
    spec = AnalyzerSpec(
        "deployment",
        (4,),
        (),
        lambda *_: AnalyzerResult("x", (), {}),
        thresholds={"fan_out": 5.0, "sync_chain_depth": 9.0},
    )
    assert spec.threshold(default_config(), "fan_out") == 5.0
    assert spec.threshold(default_config(), "sync_chain_depth") == 3
    assert spec.threshold(parse_config({"thresholds": {"fan_out": 7}}), "fan_out") == 7
    with pytest.raises(KeyError):
        spec.threshold(default_config(), "nope")

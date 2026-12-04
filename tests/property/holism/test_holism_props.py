"""Property tests for ``holism``: never crashes, metric contract, ADR invariant."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.holism import ANALYZER, AREAS
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.registry import Context

CTX = Context(now=datetime(2026, 1, 15, tzinfo=timezone.utc))

SEGMENTS = st.sampled_from(
    [
        "src", "docs", "doc", "adr", "decisions", ".github", "workflows", "tests", "k8s",
        "infra", "Dockerfile", "README.md", "ci.yml", "app.py", "package.json",
        "requirements.txt", "0001-x.md", "main.tf", "compose.yml", "CHANGELOG.md",
        "dependabot.yml", "Program.cs", "x.test.ts", "grafana", "ArchitectureDecisionLog",
    ]
)  # fmt: skip
PATHS = st.lists(SEGMENTS, min_size=1, max_size=4).map("/".join)
TREES = st.dictionaries(PATHS, st.text(max_size=200), max_size=25)


@given(TREES)
def test_never_crashes_and_reports_every_area(files: dict[str, str]) -> None:
    result = ANALYZER(snapshot_from_texts(files), parse_config({}), CTX)
    areas = result.metrics["areas"]
    assert isinstance(areas, dict)
    assert tuple(areas) == AREAS
    for area in areas.values():
        assert isinstance(area["present"], bool)
        assert area["present"] == bool(area["evidence"])
    gaps = {f.key for f in result.findings if f.rule_id == "HOL-GAP"}
    assert gaps == {a for a in AREAS if not areas[a]["present"]} - {
        f.key for f in result.findings if f.rule_id == "HOL-NO-ADR"
    }


@given(TREES)
def test_no_adr_never_fires_when_a_record_exists(files: dict[str, str]) -> None:
    tree = {**files, "docs/adr/0001-record-architecture-decisions.md": "# 1. Record\n"}
    result = ANALYZER(snapshot_from_texts(tree), parse_config({}), CTX)
    assert not [f for f in result.findings if f.rule_id == "HOL-NO-ADR"]

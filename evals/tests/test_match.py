"""Unit tests for the eval matcher (R4 §1 matching rules)."""

from __future__ import annotations

from pathlib import Path

import pytest

from evals.match import (
    Anchor,
    CategoryMap,
    Family,
    HarnessError,
    Key,
    ReportedFinding,
    TrueNegative,
    Truth,
    UnknownCategoryError,
    anchor_hits,
    detector_analyzer,
    detector_matches,
    evidence_overlaps,
    family_scores,
    findings_from_report,
    load_adjudicated,
    load_category_map,
    load_key,
    match,
    max_bipartite,
    parse_category_map,
    parse_key,
    score_project,
    tn_violations,
)

REAL = frozenset(
    {
        "sql-injection",
        "xss",
        "exposed-secret",
        "cyclic-dependency",
        "boundary-violation",
        "no-ci",
        "missing-tests",
        "long-lived-branch",
        "hotspot",
        "shared-database",
        "holism-gap",
    }
)
CMAP_DATA = {
    "aliases": {"exposed-passwords": "exposed-secret", "hot-spot": "hotspot"},
    "design_categories": ["sla-target"],
    "oss_families": {"modularity": ["boundary-violation", "cyclic-dependency"]},
    "families": {
        "injection": {
            "categories": ["sql-injection", "xss"],
            "recall_high": 0.9,
            "recall_all": 0.85,
            "precision": 0.85,
        },
        "structure": {
            "categories": ["cyclic-dependency", "boundary-violation", "shared-database"],
            "recall_high": 0.9,
            "recall_all": 0.9,
            "precision": 0.9,
        },
    },
}


@pytest.fixture
def cmap() -> CategoryMap:
    return parse_category_map(CMAP_DATA, REAL)


def finding(
    index: int, category: str, path: str | None, line: int | None, **kw: str
) -> ReportedFinding:
    return ReportedFinding(
        index=index,
        rule_id=kw.pop("rule_id", "SEC-X"),
        category=category,
        severity=kw.pop("severity", "high"),
        confidence=kw.pop("confidence", "high"),
        path=path,
        line=line,
        evidence=kw.pop("evidence", ""),
        message=kw.pop("message", ""),
        fingerprint=kw.pop("fingerprint", f"fp{index}"),
    )


def key_of(
    truths: list[Truth], tns: list[TrueNegative] | None = None, world: str = "closed"
) -> Key:
    return Key("demo", world, 3, {}, tuple(truths), tuple(tns or ()))


# ------------------------------------------------------------------ category map


def test_resolve_alias_design_and_oss_family(cmap: CategoryMap) -> None:
    assert cmap.resolve("exposed-passwords") == ("exposed-secret",)
    assert cmap.resolve("sla-target") == ("sla-target",)
    assert cmap.resolve("modularity") == ("boundary-violation", "cyclic-dependency")


def test_unknown_term_is_a_harness_error(cmap: CategoryMap) -> None:
    with pytest.raises(UnknownCategoryError):
        cmap.resolve("made-up")


def test_map_naming_unknown_category_is_rejected() -> None:
    with pytest.raises(HarnessError, match="unknown categories"):
        parse_category_map({"aliases": {"x": "nope"}}, REAL)


def test_family_of_unlisted_category_is_other(cmap: CategoryMap) -> None:
    assert cmap.family_of("xss") == "injection"
    assert cmap.family_of("holism-gap") == "other"


def test_real_category_map_loads_against_the_plugin() -> None:
    real = load_category_map()
    assert "exposed-secret" in real.real
    assert real.min_items == 5
    assert set(real.families) >= {"exposed-secret", "injection", "structure"}


def test_every_real_category_has_a_coarse_oss_family() -> None:
    cmap = load_category_map()
    covered = {c for cats in cmap.oss_families.values() for c in cats}
    assert cmap.real - covered == {"config"}
    assert "domain-discovery" in cmap.resolve("domain")


def test_every_ground_truth_key_resolves() -> None:
    real = load_category_map()
    keys = sorted(Path(__file__).resolve().parents[1].joinpath("ground_truth").glob("*.yaml"))
    assert len(keys) == 9
    for path in keys:
        key = load_key(path, real)
        assert key.truths, path.name


# ------------------------------------------------------------------ anchors


@pytest.mark.parametrize(
    ("anchor", "path", "line", "expected"),
    [
        (Anchor("a.py", 10), "a.py", 13, True),
        (Anchor("a.py", 10), "a.py", 14, False),
        (Anchor("a.py", 10), "b.py", 10, False),
        (Anchor("a.py", 10), "a.py", None, True),  # file-level finding
        (Anchor("a.py", None), "a.py", 99, True),  # path-only truth
        (Anchor("svc", None), "svc/x/y.ts", 3, True),  # directory truth
        (Anchor("svc", None), "svc2/y.ts", 3, False),
        (Anchor(None, None), "anything.py", 1, True),  # repository level
        (Anchor("a.py", None), None, None, True),  # location-less vs path-only
        (Anchor("a.py", 3), None, None, False),  # location-less vs line truth
    ],
)
def test_anchor_hits(anchor: Anchor, path: str | None, line: int | None, expected: bool) -> None:
    assert anchor_hits(anchor, path, line, 3) is expected


def test_evidence_overlap_ignores_redaction_masks() -> None:
    line = 'DB_PASSWORD = "Wh1skers&Paws2019"'
    assert evidence_overlaps(line, 'DB_PASSWORD = "Wh1s****"')
    assert evidence_overlaps("short", "short") is False
    assert evidence_overlaps(line, "something entirely different") is False


def test_per_file_line_tolerance() -> None:
    key = Key("p", "closed", 3, {"BRIEF.md": 1}, (), ())
    assert key.tolerance("BRIEF.md") == 1
    assert key.tolerance("x.py") == 3


# ------------------------------------------------------------------ matching


def test_related_anchor_matches() -> None:
    t = Truth("T1", frozenset({"cyclic-dependency"}), (Anchor("a.py", 1), Anchor("b.py", 50)))
    got = match(key_of([t]), [finding(0, "cyclic-dependency", "b.py", 52)])
    assert got["T1"].index == 0


def test_category_must_match() -> None:
    t = Truth("T1", frozenset({"xss"}), (Anchor("a.py", 1),))
    assert match(key_of([t]), [finding(0, "sql-injection", "a.py", 1)]) == {}


def test_bipartite_one_finding_cannot_satisfy_two_truths() -> None:
    t1 = Truth("T1", frozenset({"xss"}), (Anchor("a.py", 10),))
    t2 = Truth("T2", frozenset({"xss"}), (Anchor("a.py", 12),))
    got = match(key_of([t1, t2]), [finding(0, "xss", "a.py", 11)])
    assert len(got) == 1


def test_bipartite_reroutes_to_maximise_recall() -> None:
    assert max_bipartite({0: [0, 1], 1: [0]}) == {0: 1, 1: 0}
    assert max_bipartite({0: [], 1: [2]}) == {1: 2}


def test_scored_findings_win_over_unscored() -> None:
    t = Truth("T1", frozenset({"xss"}), (Anchor("a.py", 10),))
    info = finding(0, "xss", "a.py", 10, severity="info")
    real = finding(1, "xss", "a.py", 10)
    assert match(key_of([t]), [info, real])["T1"].index == 1


def test_unscored_finding_can_fill_a_missed_truth() -> None:
    t = Truth("T1", frozenset({"xss"}), (Anchor("a.py", 10),))
    low = finding(0, "xss", "a.py", 10, confidence="low")
    assert match(key_of([t]), [low])["T1"].index == 0


def test_git_history_truth_matches_commit_or_branch() -> None:
    t = Truth(
        "H",
        frozenset({"long-lived-branch"}),
        (Anchor("migrations/003_a.sql", None),),
        commits=("82c6544abc",),
        branch="feature/online-booking",
    )
    by_branch = finding(0, "long-lived-branch", None, None, message="feature/online-booking 61d")
    by_sha = finding(1, "long-lived-branch", "x", None, evidence="merged 82c6544")
    unrelated = finding(2, "long-lived-branch", "x", None, evidence="other branch")
    assert match(key_of([t]), [by_branch])["H"].index == 0
    assert match(key_of([t]), [by_sha])["H"].index == 1
    assert match(key_of([t]), [unrelated]) == {}


def test_evidence_fallback_needs_same_file() -> None:
    t = Truth("S", frozenset({"exposed-secret"}), (Anchor("c.py", 6, 'PW = "Wh1skers&Paws2019"'),))
    moved = finding(0, "exposed-secret", "c.py", 40, evidence='PW = "Wh1s****"')
    other = finding(1, "exposed-secret", "d.py", 6, evidence='PW = "Wh1s****"')
    assert match(key_of([t]), [moved])["S"].index == 0
    assert match(key_of([t]), [other]) == {}


# ------------------------------------------------------------------ precision


def test_closed_world_classification() -> None:
    t = Truth("T1", frozenset({"xss"}), (Anchor("a.py", 10),), severity="high")
    found = [
        finding(0, "xss", "a.py", 10),  # tp
        finding(1, "xss", "a.py", 11),  # duplicate
        finding(2, "xss", "z.py", 1),  # fp
        finding(3, "holism-gap", None, None, severity="info"),  # excluded
    ]
    score = score_project(key_of([t]), found)
    assert [v.status for v in score.verdicts] == ["tp", "duplicate", "fp", "excluded"]
    assert [v.counts_tp for v in score.verdicts] == [True, False, False, False]
    assert [v.counts_fp for v in score.verdicts] == [False, False, True, False]
    assert score.missed == ()


def test_open_world_uses_adjudication() -> None:
    found = [
        finding(0, "xss", "z.py", 1, fingerprint="aaa"),
        finding(1, "xss", "z.py", 9, fingerprint="bbb"),
        finding(2, "xss", "z.py", 20, fingerprint="ccc"),
    ]
    verdicts = {"demo:aaa": "tp", "demo:bbb": "fp"}
    score = score_project(key_of([], world="open"), found, verdicts)
    assert [v.status for v in score.verdicts] == [
        "adjudicated-tp",
        "adjudicated-fp",
        "unadjudicated",
    ]


def test_true_negative_violation_and_info_exemption() -> None:
    tn = TrueNegative("TN1", frozenset({"sql-injection"}), (Anchor("db.py", 26),))
    repo_tn = TrueNegative("TN2", frozenset({"no-ci"}), (Anchor(".github/workflows/ci.yml"),))
    key = key_of([], [tn, repo_tn])
    found = [
        finding(0, "sql-injection", "db.py", 27),
        finding(1, "sql-injection", "db.py", 27, severity="info"),
        finding(2, "no-ci", None, None, severity="medium"),
        finding(3, "xss", "db.py", 26),
    ]
    got = [(tid, f.index) for tid, f in tn_violations(key, found)]
    assert got == [("TN1", 0), ("TN2", 2)]


def test_family_scores_split_static_high_and_agent() -> None:
    cmap = parse_category_map(CMAP_DATA, REAL)
    truths = [
        Truth("A", frozenset({"xss"}), (Anchor("a.py", 1),), "high", "SEC-*", family="injection"),
        Truth("B", frozenset({"xss"}), (Anchor("b.py", 1),), "low", "SEC-*", family="injection"),
        Truth("C", frozenset({"xss"}), (Anchor("c.py", 1),), "high", "agent", family="injection"),
        Truth("S", frozenset({"hotspot"}), (Anchor("h.py"),), kind="signal"),
    ]
    found = [finding(0, "xss", "a.py", 1), finding(1, "xss", "q.py", 1)]
    fam = family_scores([score_project(key_of(truths), found)], cmap)["injection"]
    assert (fam.static_total, fam.static_matched) == (2, 1)
    assert (fam.static_high_total, fam.static_high_matched) == (1, 1)
    assert (fam.all_total, fam.all_matched) == (3, 1)
    assert (fam.tp, fam.fp) == (1, 1)
    assert fam.recall_all == 0.5
    assert fam.recall_high == 1.0
    assert fam.precision == 0.5
    assert fam.coverage == pytest.approx(1 / 3)


# ------------------------------------------------------------------ loaders


def test_parse_key_rejects_bad_world_and_duplicates(cmap: CategoryMap) -> None:
    with pytest.raises(HarnessError, match="world"):
        parse_key({"project": "p", "world": "half"}, cmap)
    dup = {"id": "X", "category": "xss", "file": "a.py", "line": 1}
    with pytest.raises(HarnessError, match="duplicate"):
        parse_key({"project": "p", "findings": [dup, dup]}, cmap)


def test_parse_key_with_lists_signals_and_alt_paths(cmap: CategoryMap) -> None:
    data = {
        "project": "p",
        "world": "open",
        "findings": [
            {
                "id": "O1",
                "kind": "defect",
                "category": ["modularity"],
                "file": "./src/a.cs",
                "line": None,
                "alt_paths": ["src/b"],
                "expected_detector": "MOD-*",
            },
            {"id": "O2", "kind": "positive", "category": []},
        ],
        "signals": [{"id": "S1", "category": "hot-spot", "scored": False, "file": "app.py"}],
        "true_negatives": [{"id": "N1", "category": ["xss", "sql-injection"], "file": None}],
    }
    key = parse_key(data, cmap)
    o1, o2, s1 = key.truths
    assert o1.categories == {"boundary-violation", "cyclic-dependency"}
    assert [a.path for a in o1.anchors] == ["src/a.cs", "src/b"]
    assert o1.static
    assert o1.family == "structure"
    assert not o2.scored
    assert o2.family == "other"
    assert s1.kind == "signal"
    assert s1.categories == {"hotspot"}
    assert key.true_negatives[0].anchors == (Anchor(None, None, ""),)


def test_unknown_category_in_key_names_the_item(cmap: CategoryMap) -> None:
    with pytest.raises(UnknownCategoryError, match="p/X1"):
        parse_key({"project": "p", "findings": [{"id": "X1", "category": "bogus"}]}, cmap)


def test_findings_from_report_envelope() -> None:
    doc = {
        "result": {
            "results": [
                {
                    "analyzer": "security",
                    "findings": [
                        {
                            "rule_id": "SEC-SQLI",
                            "category": "sql-injection",
                            "severity": "high",
                            "confidence": "high",
                            "location": {"path": "./app.py", "line": 9},
                            "evidence": "x",
                            "fingerprint": "f",
                        },
                        {"rule_id": "REL-NO-CI", "category": "no-ci", "severity": "medium"},
                    ],
                }
            ]
        }
    }
    a, b = findings_from_report(doc)
    assert (a.path, a.line, a.index) == ("app.py", 9, 0)
    assert (b.path, b.line, b.index) == (None, None, 1)
    with pytest.raises(HarnessError):
        findings_from_report({"result": {}})


def test_load_adjudicated(tmp_path: Path) -> None:
    assert load_adjudicated(tmp_path / "missing.yaml") == {}
    good = tmp_path / "a.yaml"
    good.write_text("entries:\n- {project: p, fingerprint: f1, verdict: tp, reviewer: r}\n")
    assert load_adjudicated(good) == {"p:f1": "tp"}
    bad = tmp_path / "b.yaml"
    bad.write_text("entries:\n- {project: p, fingerprint: f1, verdict: maybe}\n")
    with pytest.raises(HarnessError):
        load_adjudicated(bad)


def test_detector_helpers() -> None:
    assert detector_analyzer("MOD-CYCLE") == "modules"
    assert detector_analyzer("agent") is None
    assert detector_matches("SEC-*", "SEC-SQLI-PY")
    assert detector_matches("MOD-CYCLE", "MOD-CYCLE")
    assert not detector_matches("MOD-CYCLE", "MOD-CYCLES")


def test_family_dataclass_defaults() -> None:
    fam = Family("x", frozenset(), 1.0, 1.0, 1.0)
    assert fam.source == ""

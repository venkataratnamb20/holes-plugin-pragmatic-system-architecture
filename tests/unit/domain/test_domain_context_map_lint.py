"""Unit tests for the ``CTX-`` context-map rules (positive and negative cases)."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from pragmatic_arch.core.model import Severity
from pragmatic_arch.domain import context_map_lint as lint

CLEAN: dict[str, Any] = {
    "processes": [
        {"name": "Treatment", "criticality": "critical"},
        {"name": "Billing", "criticality": "normal"},
    ],
    "subdomains": [
        {
            "name": "Treatment",
            "classification": "core",
            "decision": "build",
            "chart": {
                "current": {"differentiation": 0.9, "complexity": 0.9},
                "predicted": {"differentiation": "high", "complexity": "high"},
            },
        },
        {
            "name": "Billing",
            "classification": "generic",
            "decision": "buy",
            "chart": {
                "current": {"differentiation": 0.1, "complexity": 0.2},
                "predicted": {"differentiation": "low", "complexity": "low"},
            },
        },
    ],
    "contexts": [
        {
            "name": "Treatment",
            "subdomain": "Treatment",
            "complexity": "complex",
            "canvas": {"purpose": "Run treatments"},
            "team": "clinical",
        },
        {
            "name": "Billing",
            "subdomain": "Billing",
            "complexity": "crud",
            "canvas": {"purpose": "Bill patients"},
            "team": "finance",
        },
    ],
    "external_systems": [{"name": "Payment Gateway", "kind": "third-party"}],
    "relations": [
        {
            "upstream": "Payment Gateway",
            "downstream": "Billing",
            "upstream_patterns": ["OHS"],
            "downstream_patterns": ["ACL"],
        },
        {"upstream": "Treatment", "downstream": "Billing", "pattern": "customer-supplier"},
    ],
}


def _data(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(CLEAN)
    data.update(changes)
    return data


def _ids(data: object) -> list[str]:
    return [f.rule_id for f in lint.validate_map(data).findings]


def test_clean_map_has_no_findings() -> None:
    assert _ids(CLEAN) == []


def test_rules_are_unique_and_step_2() -> None:
    assert len({r.id for r in lint.RULES}) == len(lint.RULES)
    assert all(r.id.startswith("CTX-") and r.step == 2 for r in lint.RULES)


def test_non_object_map() -> None:
    assert _ids("x") == ["CTX-SCHEMA"]


def test_schema_problems_become_findings_with_lines() -> None:
    data = _data(contexts=[*CLEAN["contexts"], {"name": "Bad", "complexity": "huge"}])
    text = json.dumps(data, indent=2)
    report = lint.validate_map(data, path="map.json", text=text)
    finding = next(f for f in report.findings if f.rule_id == "CTX-INVALID-VALUE")
    assert finding.location is not None
    assert finding.location.path == "map.json"
    assert finding.location.line == text.splitlines().index('      "complexity": "huge"') + 1
    assert finding.severity is Severity.MEDIUM


def test_locator_offsets_and_sections() -> None:
    text = '{\n  "contexts": [{"name": "A"}],\n  "relations": [{"upstream": "A"}]\n}'
    locate = lint.make_locator(text, first_line=10)
    assert locate("A") == 11
    assert locate("A", "relations") == 12
    assert locate("missing") is None
    assert locate("") is None
    assert locate("A", "nope") == 11


def test_duplicate_names() -> None:
    data = _data(
        external_systems=[{"name": "Billing"}],
        processes=[{"name": "X"}, {"name": "X"}],
        subdomains=[*CLEAN["subdomains"], {"name": "Billing", "classification": "generic"}],
    )
    findings = [f for f in lint.validate_map(data).findings if f.rule_id == "CTX-DUPLICATE-NAME"]
    assert sorted(f.key for f in findings) == ["name:Billing", "process:X", "subdomain:Billing"]


def test_unknown_references() -> None:
    data = _data(
        contexts=[
            *CLEAN["contexts"],
            {"name": "Lab", "subdomain": "Nope", "canvas": {"purpose": "x"}},
        ],
        relations=[*CLEAN["relations"], {"upstream": "Ghost", "downstream": "Lab"}],
    )
    msgs = [
        f.message for f in lint.validate_map(data).findings if f.rule_id == "CTX-UNKNOWN-REFERENCE"
    ]
    assert len(msgs) == 2
    assert any("'Nope'" in m for m in msgs)
    assert any("'Ghost'" in m for m in msgs)


def test_self_relation() -> None:
    data = _data(relations=[{"upstream": "Billing", "downstream": "Billing"}])
    assert "CTX-SELF-RELATION" in _ids(data)


@pytest.mark.parametrize(
    "relation",
    [
        {"upstream": "Treatment", "downstream": "Billing", "upstream_patterns": ["ACL"]},
        {"upstream": "Treatment", "downstream": "Billing", "downstream_patterns": ["OHS"]},
        {"upstream": "Treatment", "downstream": "Billing", "downstream_patterns": ["partnership"]},
        {
            "upstream": "Treatment",
            "downstream": "Billing",
            "upstream_patterns": ["customer-supplier"],
        },
        {"upstream": "Treatment", "downstream": "Billing", "downstream_patterns": ["bbom"]},
    ],
)
def test_pattern_on_wrong_side(relation: dict[str, Any]) -> None:
    assert "CTX-PATTERN-SIDE" in _ids(_data(relations=[relation]))


def test_pattern_on_right_side() -> None:
    relation = {
        "upstream": "Treatment",
        "downstream": "Billing",
        "upstream_patterns": ["OHS", "PL", "supplier", "bbom"],
        "downstream_patterns": ["customer", "CF"],
    }
    assert "CTX-PATTERN-SIDE" not in _ids(_data(relations=[relation]))


def test_acl_and_conformist_on_one_edge() -> None:
    relation = {"upstream": "Treatment", "downstream": "Billing", "pattern": ["ACL", "CF"]}
    assert "CTX-ACL-AND-CONFORMIST" in _ids(_data(relations=[relation]))


@pytest.mark.parametrize(
    "relation",
    [
        {"upstream": "Treatment", "downstream": "Billing", "pattern": ["partnership", "ACL"]},
        {"between": ["Treatment", "Billing"], "pattern": "OHS"},
        {
            "upstream": "Treatment",
            "downstream": "Billing",
            "pattern": ["separate-ways", "shared-kernel"],
        },
    ],
)
def test_symmetric_mixed(relation: dict[str, Any]) -> None:
    assert "CTX-SYMMETRIC-MIXED" in _ids(_data(relations=[relation]))


def test_symmetric_pure_is_fine() -> None:
    relation = {"between": ["Treatment", "Billing"], "pattern": ["partnership", "shared-kernel"]}
    assert _ids(_data(relations=[*CLEAN["relations"][:1], relation])) == []


def test_shared_kernel_without_partnership_is_info() -> None:
    relation = {"between": ["Treatment", "Billing"], "pattern": "shared-kernel"}
    report = lint.validate_map(_data(relations=[*CLEAN["relations"][:1], relation]))
    assert [(f.rule_id, f.severity) for f in report.findings] == [
        ("CTX-SHARED-KERNEL", Severity.INFO)
    ]


def test_separate_ways_with_interactions() -> None:
    relation = {
        "between": ["Treatment", "Billing"],
        "pattern": "separate-ways",
        "interactions": ["Send invoice"],
    }
    assert "CTX-SEPARATE-WAYS-INTERACTIONS" in _ids(_data(relations=[relation]))


def test_customer_supplier_cycle() -> None:
    relations = [
        {"upstream": "Treatment", "downstream": "Billing", "pattern": "customer-supplier"},
        {"upstream": "Billing", "downstream": "Treatment", "pattern": ["customer", "supplier"]},
    ]
    ids = _ids(_data(relations=relations))
    assert "CTX-CS-CYCLE" in ids
    assert "CTX-UD-CYCLE" not in ids


def test_upstream_downstream_cycle_without_customer_supplier() -> None:
    relations = [
        {"upstream": "Treatment", "downstream": "Billing", "pattern": "OHS"},
        {"upstream": "Billing", "downstream": "Treatment", "pattern": "customer-supplier"},
        {"upstream": "Billing", "downstream": "Billing"},
    ]
    ids = _ids(_data(relations=relations))
    assert "CTX-UD-CYCLE" in ids
    assert "CTX-CS-CYCLE" not in ids


def test_symmetric_edges_do_not_form_cycles() -> None:
    relations = [
        {"between": ["Treatment", "Billing"], "pattern": "partnership"},
        {"upstream": "Billing", "downstream": "Treatment", "pattern": "OHS"},
    ]
    ids = _ids(_data(relations=relations))
    assert "CTX-UD-CYCLE" not in ids


def test_duplicate_relation() -> None:
    relations = [
        {"between": ["Treatment", "Billing"], "pattern": "partnership"},
        {"between": ["Billing", "Treatment"], "pattern": "partnership"},
        {"upstream": "Payment Gateway", "downstream": "Billing", "pattern": "ACL"},
        {"upstream": "Payment Gateway", "downstream": "Billing", "pattern": "ACL"},
    ]
    assert _ids(_data(relations=relations)).count("CTX-DUPLICATE-RELATION") == 2


def test_strategic_sourcing_warnings() -> None:
    subs = copy.deepcopy(CLEAN["subdomains"])
    subs[0]["decision"] = "outsource"
    subs[1]["decision"] = "build"
    report = lint.validate_map(_data(subdomains=subs))
    found = {f.rule_id: f for f in report.findings}
    assert found["CTX-CORE-BOUGHT"].severity is Severity.LOW
    assert found["CTX-GENERIC-BUILT"].category == "over-engineering"


def test_chart_mismatch_and_predicted_move() -> None:
    subs = copy.deepcopy(CLEAN["subdomains"])
    subs[0]["chart"]["current"] = {"differentiation": 0.1, "complexity": 0.9}
    subs[0]["chart"]["predicted"] = {"differentiation": 0.5, "complexity": 0.9}
    subs[1]["chart"]["predicted"] = {"classification": "generic"}
    report = lint.validate_map(_data(subdomains=subs))
    found = {f.rule_id: f for f in report.findings}
    assert "core" in found["CTX-CHART-MISMATCH"].message
    assert found["CTX-CHART-MISMATCH"].added
    move = found["CTX-PREDICTED-MOVE"]
    assert "supporting" in move.message
    assert move.severity is Severity.INFO
    assert [f.rule_id for f in report.findings].count("CTX-PREDICTED-MOVE") == 1


def test_classification_gaps_are_aggregated() -> None:
    subs = [
        {"name": "Treatment", "classification": "core", "decision": "build"},
        {"name": "Billing"},
    ]
    report = lint.validate_map(_data(subdomains=subs))
    found = {f.rule_id: f for f in report.findings}
    assert "Treatment" in found["CTX-NO-PREDICTION"].message
    assert "Billing" in found["CTX-UNCLASSIFIED"].message


def test_context_rules() -> None:
    contexts = [
        {
            "name": "Treatment",
            "subdomains": ["Treatment", "Billing"],
            "teams": ["a", "b"],
        },
        {"name": "Billing", "subdomain": "Billing", "canvas": {"purpose": "x"}},
        {"name": "Lab", "canvas": {"purpose": "y"}},
    ]
    ids = _ids(_data(contexts=contexts))
    for rule in ("CTX-MERGE-RATIONALE", "CTX-MULTI-TEAM", "CTX-NO-PURPOSE", "CTX-ISOLATED-CONTEXT"):
        assert rule in ids
    merged = copy.deepcopy(contexts)
    merged[0]["merge_rationale"] = "same language"
    assert "CTX-MERGE-RATIONALE" not in _ids(_data(contexts=merged))


def test_unmapped_subdomain_and_empty_map() -> None:
    data = _data(contexts=[], relations=[])
    ids = _ids(data)
    assert "CTX-EMPTY" in ids
    assert ids.count("CTX-UNMAPPED-SUBDOMAIN") == 2


def test_no_critical_process() -> None:
    data = _data(processes=[{"name": "A"}])
    assert "CTX-NO-CRITICAL-PROCESS" in _ids(data)
    assert "CTX-NO-CRITICAL-PROCESS" not in _ids(_data(processes=[]))


def test_foreign_upstream_rules() -> None:
    conformist = {"upstream": "Payment Gateway", "downstream": "Billing", "pattern": "CF"}
    assert "CTX-CONFORMIST-FOREIGN" in _ids(_data(relations=[*CLEAN["relations"][1:], conformist]))
    exempt = {**conformist, "translation_exempt_reason": "regulation requires original format"}
    assert "CTX-CONFORMIST-FOREIGN" not in _ids(_data(relations=[*CLEAN["relations"][1:], exempt]))
    bare = {"upstream": "Payment Gateway", "downstream": "Billing"}
    assert "CTX-FOREIGN-NO-ACL" in _ids(_data(relations=[*CLEAN["relations"][1:], bare]))
    apart = {"between": ["Payment Gateway", "Billing"], "pattern": "separate-ways"}
    assert "CTX-FOREIGN-NO-ACL" not in _ids(_data(relations=[*CLEAN["relations"][1:], apart]))


def test_mud_marked_upstream_needs_reason_for_conformist() -> None:
    contexts = copy.deepcopy(CLEAN["contexts"])
    contexts[0]["big_ball_of_mud"] = True
    relations = [{"upstream": "Treatment", "downstream": "Billing", "pattern": "CF"}]
    assert "CTX-CONFORMIST-FOREIGN" in _ids(
        _data(contexts=contexts, relations=[*CLEAN["relations"][:1], *relations])
    )
    marked = [{"upstream": "Treatment", "downstream": "Billing", "pattern": ["CF", "BBoM"]}]
    assert "CTX-CONFORMIST-FOREIGN" in _ids(_data(relations=[*CLEAN["relations"][:1], *marked]))


def test_open_host_candidate() -> None:
    contexts = [
        {"name": n, "subdomain": "Treatment", "canvas": {"purpose": "p"}}
        for n in ("Core", "A", "B", "C")
    ]
    relations = [{"upstream": "Core", "downstream": n, "pattern": "CF"} for n in ("A", "B", "C")]
    data = _data(contexts=contexts, relations=relations, subdomains=CLEAN["subdomains"][:1])
    report = lint.validate_map(data)
    candidate = [f for f in report.findings if f.rule_id == "CTX-OHS-CANDIDATE"]
    assert len(candidate) == 1
    assert candidate[0].added
    relations[0]["upstream_patterns"] = ["OHS"]
    assert "CTX-OHS-CANDIDATE" not in _ids(_data(contexts=contexts, relations=relations))


def test_report_summary_and_ordering() -> None:
    report = lint.validate_map(_data(relations=[{"upstream": "Billing", "downstream": "Billing"}]))
    assert report.summary() == {
        "processes": 2,
        "subdomains": 2,
        "contexts": 2,
        "external_systems": 1,
        "relations": 1,
    }
    severities = [f.severity.rank for f in report.findings]
    assert severities == sorted(severities, reverse=True)

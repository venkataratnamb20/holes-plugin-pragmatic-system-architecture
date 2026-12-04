"""Unit tests for the context-map model: parsing, normalisation and serialisation."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pragmatic_arch.domain import context_map as cm

CASE: dict[str, Any] = {
    "processes": [
        {"name": "Patient treatment", "criticality": "critical"},
        {"name": "Invoicing", "criticality": "normal"},
        "Drug prescription",
    ],
    "subdomains": [
        {
            "name": "Patient Treatment",
            "classification": "core",
            "decision": "build",
            "chart": {
                "current": {"differentiation": 0.9, "complexity": "high"},
                "predicted": {
                    "differentiation": "med",
                    "complexity": "high",
                    "classification": "supporting",
                    "horizon_months": 12,
                    "rationale": "competitors catch up",
                },
            },
        },
        {"name": "Drug Prescription", "classification": "supporting", "decision": "build"},
        {"name": "Medical Records", "classification": "Generic", "decision": "buy"},
        {"name": "Lab"},
    ],
    "contexts": [
        {
            "name": "Patient Treatment",
            "subdomain": "Patient Treatment",
            "complexity": "complex",
            "canvas": {
                "purpose": "Run treatments",
                "roles": ["execution"],
                "business_model": ["revenue"],
                "evolution": "custom built",
            },
            "team": "clinical",
        },
        {
            "name": "Drug Prescription",
            "subdomains": ["Drug Prescription"],
            "complexity": "complicated",
            "purpose": "Automate prescriptions",
            "teams": ["clinical", "pharmacy"],
            "merge_rationale": "same language",
            "big_ball_of_mud": True,
        },
        {"name": "Medical Records", "subdomain": "Medical Records", "complexity": "simple"},
    ],
    "external_systems": [{"name": "National Prescription Registry", "kind": "government"}],
    "relations": [
        {
            "upstream": "National Prescription Registry",
            "downstream": "Drug Prescription",
            "upstream_patterns": ["OHS"],
            "downstream_patterns": ["acl"],
            "interactions": ["Send prescription copy", {"kind": "query", "name": "Get guidelines"}],
        },
        {
            "upstream": "Medical Records",
            "downstream": "Patient Treatment",
            "pattern": ["open host service", "Conformist"],
            "translation_exempt_reason": "regulated format",
        },
        {"between": ["Patient Treatment", "Drug Prescription"], "pattern": "partnership"},
    ],
}


def test_parse_case_map_normalises_vocabulary() -> None:
    model, problems = cm.parse_map(CASE)
    assert problems == ()
    assert [p.name for p in model.processes] == [
        "Patient treatment",
        "Invoicing",
        "Drug prescription",
    ]
    assert model.processes[0].criticality == "critical"
    assert model.processes[2].criticality == "normal"
    treatment = model.subdomains[0]
    assert treatment.current == cm.ChartPosition(0.9, "high")
    assert treatment.predicted == cm.ChartPosition(
        "medium", "high", "supporting", 12, "competitors catch up"
    )
    assert model.subdomains[2].classification == "generic"
    ctx = {c.name: c for c in model.contexts}
    assert ctx["Patient Treatment"].evolution == "custom-built"
    assert ctx["Patient Treatment"].teams == ("clinical",)
    assert ctx["Drug Prescription"].teams == ("clinical", "pharmacy")
    assert ctx["Drug Prescription"].purpose == "Automate prescriptions"
    assert ctx["Medical Records"].complexity == "crud"
    registry, records, partnership = model.relations
    assert registry.upstream_patterns == ("open-host-service",)
    assert registry.downstream_patterns == ("anticorruption-layer",)
    assert registry.interactions == ("Send prescription copy", "query: Get guidelines")
    assert records.patterns == ("open-host-service", "conformist")
    assert partnership.symmetric
    assert (partnership.upstream, partnership.downstream) == (
        "Patient Treatment",
        "Drug Prescription",
    )
    assert model.external_systems[0].kind == "government"


def test_round_trip_is_stable() -> None:
    model, _ = cm.parse_map(CASE)
    data = json.loads(json.dumps(cm.map_to_dict(model)))
    again, problems = cm.parse_map(data)
    assert problems == ()
    assert again == model
    assert cm.map_to_dict(again) == data


def test_map_to_dict_emits_compact_fields() -> None:
    model, _ = cm.parse_map(CASE)
    data = cm.map_to_dict(model)
    assert data["contexts"][0]["subdomain"] == "Patient Treatment"
    assert data["contexts"][0]["team"] == "clinical"
    assert data["contexts"][1]["subdomain"] == "Drug Prescription"
    assert data["contexts"][1]["teams"] == ["clinical", "pharmacy"]
    assert data["relations"][2] == {
        "between": ["Patient Treatment", "Drug Prescription"],
        "pattern": "partnership",
    }
    assert data["relations"][1]["pattern"] == ["open-host-service", "conformist"]


def test_parse_rejects_non_object() -> None:
    model, problems = cm.parse_map([1, 2])
    assert model == cm.EMPTY_MAP
    assert [p.rule_id for p in problems] == ["CTX-SCHEMA"]


def test_missing_required_keys_are_reported_once_each() -> None:
    _, problems = cm.parse_map({"contexts": []})
    assert sorted(p.message for p in problems if p.rule_id == "CTX-MISSING-KEY") == [
        "missing required key 'processes'",
        "missing required key 'relations'",
        "missing required key 'subdomains'",
    ]


@pytest.mark.parametrize(
    ("data", "rule", "fragment"),
    [
        ({"processes": "x"}, "CTX-SCHEMA", "'processes' must be a list"),
        ({"processes": [3]}, "CTX-SCHEMA", "processes[0] must be an object"),
        ({"processes": [{"name": ""}]}, "CTX-SCHEMA", "processes[0].name"),
        (
            {"processes": [{"name": "A", "criticality": "urgent"}]},
            "CTX-INVALID-VALUE",
            "criticality",
        ),
        (
            {"subdomains": [{"name": "A", "classification": 1}]},
            "CTX-INVALID-VALUE",
            "classification",
        ),
        ({"subdomains": [{"name": "A", "decision": "rent"}]}, "CTX-INVALID-VALUE", "decision"),
        ({"subdomains": [{"name": "A", "chart": []}]}, "CTX-SCHEMA", "chart must be an object"),
        (
            {"subdomains": [{"name": "A", "chart": {"current": 5}}]},
            "CTX-SCHEMA",
            "chart.current must be an object",
        ),
        (
            {"subdomains": [{"name": "A", "chart": {"current": {"differentiation": 1.5}}}]},
            "CTX-INVALID-VALUE",
            "differentiation",
        ),
        (
            {"subdomains": [{"name": "A", "chart": {"current": {"complexity": True}}}]},
            "CTX-INVALID-VALUE",
            "complexity",
        ),
        (
            {"subdomains": [{"name": "A", "chart": {"predicted": {"horizon_months": -1}}}]},
            "CTX-INVALID-VALUE",
            "horizon_months",
        ),
        (
            {"subdomains": [{"name": "A", "chart": {"predicted": {"classification": "x"}}}]},
            "CTX-INVALID-VALUE",
            "classification",
        ),
        ({"contexts": [{"name": "A", "complexity": "huge"}]}, "CTX-INVALID-VALUE", "complexity"),
        ({"contexts": [{"name": "A", "subdomain": 3}]}, "CTX-SCHEMA", "subdomain"),
        ({"contexts": [{"name": "A", "teams": ["x", 2]}]}, "CTX-SCHEMA", "teams"),
        ({"contexts": [{"name": "A", "purpose": 7}]}, "CTX-SCHEMA", "purpose"),
        ({"contexts": [{"name": "A", "canvas": "x"}]}, "CTX-SCHEMA", "canvas must be an object"),
        ({"contexts": [{"name": "A", "canvas": {"roles": ["boss"]}}]}, "CTX-CANVAS-VALUE", "roles"),
        (
            {"contexts": [{"name": "A", "canvas": {"evolution": "old"}}]},
            "CTX-CANVAS-VALUE",
            "evolution",
        ),
        ({"contexts": [{"name": "A", "big_ball_of_mud": "yes"}]}, "CTX-SCHEMA", "big_ball_of_mud"),
        ({"external_systems": [{"name": "X", "kind": "alien"}]}, "CTX-INVALID-VALUE", "kind"),
        ({"relations": [{"upstream": "A"}]}, "CTX-SCHEMA", "relations[0] needs"),
        ({"relations": [{"between": ["A"]}]}, "CTX-SCHEMA", "between"),
        (
            {"relations": [{"upstream": "A", "downstream": "B", "pattern": "friendship"}]},
            "CTX-INVALID-VALUE",
            "friendship",
        ),
        (
            {"relations": [{"upstream": "A", "downstream": "B", "pattern": 3}]},
            "CTX-SCHEMA",
            "pattern",
        ),
        (
            {"relations": [{"upstream": "A", "downstream": "B", "interactions": "x"}]},
            "CTX-SCHEMA",
            "interactions",
        ),
    ],
)
def test_schema_problems(data: dict[str, Any], rule: str, fragment: str) -> None:
    _, problems = cm.parse_map(data)
    matching = [p for p in problems if p.rule_id == rule and fragment in p.message]
    assert matching, problems


def test_coordinate_levels_and_regions() -> None:
    assert cm.level_of(0.1) == "low"
    assert cm.level_of(0.5) == "medium"
    assert cm.level_of(0.9) == "high"
    assert cm.level_of("high") == "high"
    assert cm.level_of(None) is None
    assert cm.region(cm.ChartPosition(0.1, 0.9)) == "generic"
    assert cm.region(cm.ChartPosition("high", "high")) == "core"
    assert cm.region(cm.ChartPosition("high", "low")) == "supporting"
    assert cm.region(cm.ChartPosition("medium", None)) == "supporting"
    assert cm.region(cm.ChartPosition("high", None)) is None
    assert cm.region(cm.ChartPosition(None, "high")) is None
    assert cm.region(None) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("OHS", "open-host-service"),
        ("Open Host Service", "open-host-service"),
        ("anti-corruption layer", "anticorruption-layer"),
        ("customer/supplier", "customer-supplier"),
        ("Shared_Kernel", "shared-kernel"),
        ("BBoM", "big-ball-of-mud"),
        ("published-language", "published-language"),
        ("nope", None),
    ],
)
def test_normalise_pattern(raw: str, expected: str | None) -> None:
    assert cm.normalise_pattern(raw) == expected


def test_relation_helpers() -> None:
    model, _ = cm.parse_map(CASE)
    registry, records, partnership = model.relations
    assert registry.all_patterns == frozenset({"open-host-service", "anticorruption-layer"})
    assert cm.side_badges(registry) == (("OHS",), ("ACL",))
    assert cm.side_badges(records) == (("OHS",), ("CF",))
    cs = cm.Relation("A", "B", patterns=("customer-supplier", "big-ball-of-mud"))
    assert cm.side_badges(cs) == (("SUP", "BBoM"), ("CUS",))
    assert partnership.is_symmetric
    assert cm.Relation("A", "B", patterns=("separate-ways",)).is_symmetric
    assert not cs.is_symmetric
    assert model.kind_of("National Prescription Registry") == "external"
    assert model.kind_of("Medical Records") == "context"
    assert model.kind_of("Nope") is None


def test_interaction_entries_of_every_shape() -> None:
    data = {
        "relations": [
            {
                "upstream": "A",
                "downstream": "B",
                "interactions": ["  ", {"kind": "x"}, {"name": "Ping"}, 3],
            }
        ]
    }
    model, problems = cm.parse_map(data)
    assert model.relations[0].interactions == ('{"kind": "x"}', "Ping")
    assert any("entries must be strings or objects" in p.message for p in problems)


def test_side_badges_ignore_symmetric_patterns() -> None:
    rel = cm.Relation("A", "B", patterns=("partnership", "open-host-service"))
    assert cm.side_badges(rel) == (("OHS",), ())

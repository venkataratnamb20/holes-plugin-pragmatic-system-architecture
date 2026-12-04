"""Unit tests for pragmatic_arch.decide.docs (``--from-docs`` inference)."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.decide import deployment_matrix as dm
from pragmatic_arch.decide import docs
from pragmatic_arch.decide import release_rules as rr

ENV = {
    "team_size": 5,
    "competency": {
        "Modular monolith": {"expert": 2, "ok": 3, "no_idea": 0},
        "Microservices": {"expert": 0, "ok": 2, "no_idea": 3},
        "Message brokers": {"expert": 1, "ok": 1, "no_idea": 3},
        "Basic": {"expert": 3, "ok": 2, "no_idea": 0},
        "Blue green": {"expert": 1, "ok": 3, "no_idea": 1},
        "Canary": {"expert": 0, "ok": 2, "no_idea": 3},
        "Continuous_deployment": {"expert": 0, "ok": 1, "no_idea": 4},
    },
    "infra_team": "none",
    "sla": 99.5,
    "rps_avg": 2.5,
    "rps_peak": 24,
    "budget_monthly": 4000,
    "deadline_weeks": 8,
    "time_zones": 1,
    "regulation": ["GDPR"],
}
DOMAIN = {
    "processes": [],
    "subdomains": [],
    "contexts": [
        {"name": "Appointments", "subdomain": "s", "complexity": "complicated"},
        {"name": "Invoicing", "subdomain": "s", "complexity": "crud"},
        {"name": "Reminders", "subdomain": "s", "complexity": "crud"},
        {"name": "Appointments"},
        {"subdomain": "nameless"},
    ],
    "relations": [
        {"upstream": "Appointments", "downstream": "Reminders", "pattern": "partnership"},
        {"upstream": "Appointments", "downstream": "Invoicing", "pattern": "customer-supplier"},
        {"upstream": "Ghost", "downstream": "Invoicing", "pattern": "shared-kernel"},
        "not a relation",
    ],
}
DRIVERS = {
    "drivers": [
        {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Availability",
         "measure": ">= 99.9% per year", "key": True},
        {"id": "BC-1", "type": "BC", "subtype": "time", "statement": "Two months"},
        {"id": "BC-2", "type": "BC", "subtype": "budget", "statement": "Capped"},
        {"id": "BC-3", "type": "BC", "subtype": "regulation", "statement": "GDPR"},
        "junk",
    ]
}  # fmt: skip


def _blocks(**kinds: object) -> Mapping[str, tuple[Block, ...]]:
    return {
        kind: (Block(kind, data, 3, f"docs/architecture/{kind}.md"),)  # type: ignore[arg-type]
        for kind, data in kinds.items()
    }


def _keys(inference: docs.Inference) -> dict[str, object]:
    return {i.key: i.value for i in inference.inferred}


def test_environment_maps_to_counter_forces_and_gates() -> None:
    inference = docs.infer_deployment(_blocks(environment=ENV))
    keys = _keys(inference)
    assert keys["counter_forces.MM3"] == 2
    assert keys["factors.MS6"] == 0
    assert keys["counter_forces.MM4"] == 2
    assert keys["readiness.RG7"] is False
    assert keys["counter_forces.MM5"] == 2
    assert keys["readiness.RG8"] is False
    assert keys["counter_forces.MM2"] == 2
    assert keys["counter_forces.MM6"] == 2
    assert keys["counter_forces.MM7"] == 1
    assert inference.blocks == {"environment": "docs/architecture/environment.md:3"}
    mm6 = inference.answers["counter_forces"]["MM6"]  # type: ignore[index]
    assert mm6 == {"score": 2, "evidence": "inferred: environment.deadline_weeks = 8"}
    assert all(i.source == "plugin-default" for i in inference.inferred)
    verdict = dm.score(inference.answers)
    assert verdict.verdict == "single-unit"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"team_size": 14}, {"factors.MS6": 1, "counter_forces.MM3": 0}),
        ({"infra_team": "deep"}, {"counter_forces.MM5": 0, "readiness.RG8": True}),
        ({"infra_team": "limited"}, {"counter_forces.MM5": 1, "readiness.RG8": False}),
        ({"infra_team": "mystery"}, {}),
        ({"rps_avg": 400}, {"counter_forces.MM2": 1}),
        ({"rps_peak": 5000}, {"counter_forces.MM2": 0, "factors.MS1": 1}),
        ({"deadline_weeks": 20}, {"counter_forces.MM6": 1}),
        ({"deadline_weeks": 52}, {"counter_forces.MM6": 0}),
        ({"budget_monthly": 0}, {}),
        ({"team_size": True, "rps_peak": "lots"}, {}),
        (
            {"competency": {"Kafka": {"expert": 3, "ok": 1}, "Microservices": {"ok": 3}}},
            {"counter_forces.MM4": 0, "readiness.RG7": True},
        ),
        (
            {"team_size": 6, "competency": {"Kafka": {"ok": 4}, "Microservices": {"ok": 1}}},
            {
                "counter_forces.MM3": 2,
                "factors.MS6": 0,
                "counter_forces.MM4": 1,
                "readiness.RG7": False,
            },
        ),
        ({"competency": {"SQL": {"ok": 5}, "Brokers": "lots"}}, {}),
        ({"competency": ["x"]}, {}),
    ],
)
def test_environment_variants(env: Mapping[str, object], expected: Mapping[str, object]) -> None:
    assert _keys(docs.infer_deployment(_blocks(environment=env))) == expected


def test_drivers_fill_deadline_and_budget_only_without_environment() -> None:
    alone = _keys(docs.infer_deployment(_blocks(drivers=DRIVERS)))
    assert alone == {"counter_forces.MM6": 1, "counter_forces.MM7": 1}
    both = _keys(docs.infer_deployment(_blocks(drivers=DRIVERS, environment=ENV)))
    assert both["counter_forces.MM6"] == 2


def test_domain_contexts_become_modules_with_chatty_partners() -> None:
    inference = docs.infer_deployment(_blocks(domain=DOMAIN))
    modules = inference.answers["modules"]
    assert modules == [
        {"name": "Appointments", "chatty_with": ["Reminders"]},
        {"name": "Invoicing"},
        {"name": "Reminders"},
    ]
    verdict = dm.score(inference.answers)
    assert {m.name: m.chatty_with for m in verdict.extraction_candidates}["Reminders"] == (
        "Appointments",
    )


def test_domain_without_contexts_infers_nothing() -> None:
    assert docs.infer_deployment(_blocks(domain={"contexts": "x"})).inferred == ()


def test_release_inference() -> None:
    inference = docs.infer_release(
        _blocks(environment=ENV, deployment={"instances": 1, "verdict": "single-unit"})
    )
    keys = _keys(inference)
    assert keys["instances"] == 1
    assert keys["sla"] == 99.5
    assert keys["time_zones"] == 1
    assert keys["team_size"] == 5
    assert keys["existing_infra"] is False
    assert keys["compliance"] is True
    assert keys["skills"] == {
        "basic": 5,
        "blue-green": 4,
        "canary": 2,
        "continuous-deployment": 1,
    }
    advice = rr.evaluate(inference.answers)
    assert advice.recommended == "basic"


def test_release_inference_from_drivers_and_odd_values() -> None:
    env = {"sla": 0.995, "infra_team": "deep", "time_zones": 0, "regulation": []}
    inference = docs.infer_release(
        _blocks(environment=env, drivers=DRIVERS, deployment={"instances": 0})
    )
    keys = _keys(inference)
    assert keys == {"existing_infra": True, "sla": 99.9, "compliance": True}
    assert any("environment.sla" in p for p in inference.problems)


def test_skills_infer_team_size_from_rows_when_missing() -> None:
    env = {"competency": {"Canary": {"expert": 1, "ok": 1, "no_idea": 2}}}
    keys = _keys(docs.infer_release(_blocks(environment=env)))
    assert keys["team_size"] == 4
    assert keys["skills"] == {"canary": 2}


def test_drivers_without_availability_percent_give_no_sla() -> None:
    drivers = {"drivers": [{"id": "QA-1", "type": "QA", "subtype": "availability",
                            "statement": "Highly available"}]}  # fmt: skip
    assert _keys(docs.infer_release(_blocks(drivers=drivers))) == {}


def test_invalid_and_duplicate_blocks() -> None:
    found = {
        "environment": (
            Block("environment", None, 4, "docs/architecture/env.md", "invalid JSON: x"),
            Block("environment", {"team_size": 3}, 9, "docs/architecture/env.md"),
            Block("environment", {"team_size": 30}, 20, "docs/architecture/other.md"),
        ),
        "release": (Block("release", None, 1, "r.md", "unterminated block"),),
    }
    inference = docs.infer_deployment(found)
    assert inference.blocks["environment"] == "docs/architecture/env.md:9"
    assert "docs/architecture/env.md:4: environment block: invalid JSON: x" in inference.problems
    assert any("other.md:20" in p and "ignored" in p for p in inference.problems)
    assert _keys(inference)["counter_forces.MM3"] == 2


def test_combine_lets_explicit_answers_win() -> None:
    inference = docs.infer_deployment(_blocks(environment=ENV, domain=DOMAIN))
    explicit = {
        "$schema": "x",
        "counter_forces": {"MM6": 0, "MM1": 2},
        "heavy_operations": False,
        "modules": [{"name": "Billing"}],
    }
    combined = docs.combine(explicit, inference)
    answers = combined.answers
    assert answers["counter_forces"]["MM6"] == 0  # type: ignore[index]
    assert answers["counter_forces"]["MM3"]["score"] == 2  # type: ignore[index]
    assert answers["modules"] == [{"name": "Billing"}]
    assert combined.given == (
        "counter_forces.MM6",
        "counter_forces.MM1",
        "heavy_operations",
        "modules",
    )
    inferred_keys = {i.key for i in combined.inferred}
    assert "counter_forces.MM6" not in inferred_keys
    assert "modules" not in inferred_keys
    assert "counter_forces.MM3" in inferred_keys


def test_combine_without_inference_or_answers() -> None:
    assert docs.combine({"sla": 99.9}, None).answers == {"sla": 99.9}
    empty = docs.combine(None, None)
    assert empty.answers == {}
    assert empty.given == ()
    assert empty.blocks == {}


def test_combine_scalar_overrides_mapping() -> None:
    inference = docs.Inference(
        {"skills": {"canary": 1}}, (docs.Inferred("skills", {"canary": 1}, "x"),), {}, ()
    )
    combined = docs.combine({"skills": 3}, inference)
    assert combined.answers == {"skills": 3}
    assert combined.inferred == ()


def test_missing_questions_cover_every_key() -> None:
    deployment = dm.score({}).unanswered
    release = rr.evaluate({}).unanswered
    for key in (*deployment, *release):
        assert docs.QUESTIONS[key].endswith("?")
    missing = docs.missing(("sla", "factors.MS3"))
    assert [m.key for m in missing] == ["sla", "factors.MS3"]
    assert "percent" in missing[0].question
    assert docs.missing(("unknown.key",))[0].question == "Provide a value for unknown.key."

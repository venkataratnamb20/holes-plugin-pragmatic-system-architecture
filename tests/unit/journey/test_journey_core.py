"""Unit tests for the pure journey core (``journey.evaluate`` and helpers)."""

from __future__ import annotations

from pragmatic_arch import journey
from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.journey import (
    MISSING,
    PARTIAL,
    DecisionLog,
    block_problems,
    evaluate,
    loops_from_record,
)

D = "docs/architecture"

DRIVERS = {"drivers": [{"id": "QA-1", "type": "QA", "statement": "x", "measure": None}]}
DOMAIN = {"processes": [], "subdomains": [], "contexts": [], "relations": []}
ENVIRONMENT = {
    "team_size": 4,
    "competency": {},
    "infra_team": "none",
    "sla": 99.5,
    "rps_avg": 2.5,
    "rps_peak": 24,
    "budget_monthly": None,
    "deadline_weeks": 12,
    "time_zones": 1,
    "regulation": [],
}
DEPLOYMENT = {"verdict": "single-unit", "instances": 1, "communication": [], "revisit_triggers": []}
RELEASE = {
    "strategy": "basic",
    "automation": "continuous-delivery",
    "cadence": "weekly",
    "db_compat_policy": "expand-contract",
}
TESTING = {
    "critical_processes": [],
    "target_shape": "diamond",
    "deferred_tests": [],
    "pentest_cadence_months": 12,
}
STAGE = {"stage": 1, "date": "2026-01-01"}

ALL_FILES = (
    f"{D}/drivers.md",
    f"{D}/domain/kickoff.board.md",
    f"{D}/domain/context-map.json",
    f"{D}/environment.md",
    f"{D}/deployment.md",
    f"{D}/release.md",
    f"{D}/testing.md",
    f"{D}/evolution.md",
    f"{D}/security.md",
)


def _blocks(**kinds: dict[str, object]) -> dict[str, tuple[Block, ...]]:
    return {k: (Block(k, v, 1, f"{D}/{k}.md"),) for k, v in kinds.items()}


def _all_blocks() -> dict[str, tuple[Block, ...]]:
    return _blocks(
        drivers=DRIVERS,
        domain=DOMAIN,
        environment=ENVIRONMENT,
        deployment=DEPLOYMENT,
        release=RELEASE,
        testing=TESTING,
        stage=STAGE,
    )


ADRS = {"architecture-decision-log/0001-record-architecture-decisions.md": "# 1. Record"}


def _step(status: journey.JourneyStatus, number: int) -> journey.StepStatus:
    return next(s for s in status.steps if s.step == number)


def test_given_nothing_when_evaluated_then_every_step_missing_and_step1_next() -> None:
    result = evaluate(D, [], {}, {})
    assert [s.status for s in result.steps if not s.optional] == [MISSING] * 8
    assert result.next_step is not None
    assert result.next_step.step == 1
    assert result.next_step.kind == "next"
    assert result.next_step.reason.startswith("missing: drivers.md")
    assert result.progress == "0/8"
    assert result.decision_log == DecisionLog("", False, 0)


def test_given_every_artifact_and_block_when_evaluated_then_all_done_and_no_next() -> None:
    result = evaluate(D, ALL_FILES, ADRS, _all_blocks())
    assert all(s.done for s in result.steps if not s.optional)
    assert result.progress == "8/8"
    assert result.next_step is None
    assert result.loops == ()
    assert _step(result, 0).status == MISSING
    assert _step(result, 1).blocks == ("drivers",)


def test_given_file_without_block_when_evaluated_then_step_partial_with_block_missing() -> None:
    result = evaluate(D, [f"{D}/drivers.md"], {}, {})
    step = _step(result, 1)
    assert step.status == PARTIAL
    assert step.missing == ("a valid `pragmatic-arch drivers` block",)
    assert "later steps read it" in step.problems[0]
    assert result.next_step is not None
    assert result.next_step.reason == "missing: a valid `pragmatic-arch drivers` block"


def test_given_invalid_block_when_evaluated_then_problems_cite_path_and_line() -> None:
    bad = {"drivers": (Block("drivers", None, 7, f"{D}/drivers.md", "invalid JSON: x"),)}
    step = _step(evaluate(D, [f"{D}/drivers.md"], {}, bad), 1)
    assert step.status == PARTIAL
    assert step.problems == (f"{D}/drivers.md:7: invalid JSON: x",)


def test_given_optional_artifact_only_when_evaluated_then_partial_not_done() -> None:
    step = _step(evaluate(D, [f"{D}/tradeoffs.md"], {}, {}), 1)
    assert step.status == PARTIAL
    assert step.artifacts_found == (f"{D}/tradeoffs.md",)
    assert step.missing == ("drivers.md",)


def test_given_domain_block_elsewhere_when_evaluated_then_context_map_requirement_met() -> None:
    files = [f"{D}/domain/a/billing.story.md", f"{D}/domain/context-map.md"]
    step = _step(evaluate(D, files, {}, _blocks(domain=DOMAIN)), 2)
    assert step.done
    assert f"{D}/domain/a/billing.story.md" in step.artifacts_found


def test_given_board_but_no_map_when_evaluated_then_map_listed_missing() -> None:
    step = _step(evaluate(D, [f"{D}/domain/kickoff.board.md"], {}, {}), 2)
    assert step.status == PARTIAL
    assert step.missing == ("context map (domain/context-map.json)",)


def test_given_deployment_adr_when_evaluated_then_step4_found_but_needs_block() -> None:
    adrs = {"adr/0002-use-modular-monolith.md": "# 2. Use a Modular Monolith\nOne deployable."}
    result = evaluate(D, [], adrs, {})
    step = _step(result, 4)
    assert step.artifacts_found == ("adr/0002-use-modular-monolith.md",)
    assert step.status == PARTIAL
    assert _step(result, 5).status == MISSING
    assert _step(result, 7).artifacts_found == ("adr/0002-use-modular-monolith.md",)


def test_given_release_adr_and_block_when_evaluated_then_step5_done() -> None:
    adrs = {"adr/0003-canary.md": "We use CANARY releases"}
    step = _step(evaluate(D, [], adrs, _blocks(release=RELEASE)), 5)
    assert step.done


def test_given_wrongly_typed_block_when_validated_then_type_problems_listed() -> None:
    assert block_problems("release", {**RELEASE, "strategy": "big-bang"}) == (
        "release: 'strategy' must be a release strategy",
    )
    assert block_problems("drivers", {"drivers": [{"id": "X", "type": "NFR"}]})
    assert block_problems("drivers", {"drivers": "nope"})
    assert block_problems("stage", {"stage": True}) == ("stage: 'stage' must be an integer 1..4",)
    assert block_problems("stage", {"stage": 4}) == ()
    assert block_problems("environment", {**ENVIRONMENT, "team_size": "four"})
    assert block_problems("environment", {**ENVIRONMENT, "sla": True})
    assert block_problems("deployment", {**DEPLOYMENT, "instances": 1.5})
    assert block_problems("domain", {**DOMAIN, "contexts": {}})
    assert block_problems("testing", TESTING) == ()
    assert block_problems("unknown-kind", {}) == ("unknown block kind 'unknown-kind'",)
    assert block_problems("release", {}) == (
        "release: missing key 'strategy'",
        "release: missing key 'automation'",
        "release: missing key 'cadence'",
        "release: missing key 'db_compat_policy'",
    )


def test_given_unknown_and_duplicate_blocks_when_evaluated_then_journey_problems() -> None:
    blocks = {
        "drivers": (
            Block("drivers", DRIVERS, 3, f"{D}/drivers.md"),
            Block("drivers", DRIVERS, 9, f"{D}/drivers.md"),
        ),
        "mystery": (Block("mystery", {}, 2, f"{D}/x.md"),),
        "stage": (Block("stage", STAGE, 1, f"{D}/a.md"), Block("stage", STAGE, 5, f"{D}/a.md")),
    }
    result = evaluate(D, [], {}, blocks)
    assert result.problems == (
        f"{D}/drivers.md:9: second `drivers` block; readers use the first ({D}/drivers.md:3)",
        f"{D}/x.md:2: unknown block kind 'mystery'",
    )
    assert [b.valid for b in result.blocks] == [True, True, False, True, True]


def test_given_record_with_problems_when_loops_derived_then_steps_2_to_4() -> None:
    record = {
        "stage": 3,
        "problems": [
            {"category": "Performance"},
            {"category": "Functional requirements"},
            {"category": "Communication"},
            "not a row",
            {"category": 7},
        ],
        "decisions": [{"area": "Deployment strategy", "decision": "Extract billing"}, {"area": 3}],
    }
    loops = loops_from_record(record)
    assert [(lp.from_step, lp.to_step) for lp in loops] == [(7, 2), (7, 3), (7, 4)]
    assert "load or cost" in loops[1].reason
    assert "deployment units" in loops[2].reason


def test_given_what_changed_only_when_loops_derived_then_step3() -> None:
    loops = loops_from_record({"stage": 2, "what_changed": ["team 4 → 14"], "problems": "x"})
    assert [lp.to_step for lp in loops] == [3]
    assert "lists changes" in loops[0].reason
    team = loops_from_record({"stage": 2, "problems": [{"category": "Team structure"}]})
    assert "team changed" in team[0].reason


def test_given_no_record_or_quiet_record_when_loops_derived_then_none() -> None:
    assert loops_from_record(None) == ()
    assert loops_from_record({"stage": 1, "what_changed": []}) == ()


def test_given_stage1_record_restating_defaults_when_loops_derived_then_none() -> None:
    # A normal first record: the Step 4 verdict and communication restated, a baseline line.
    record = {
        "stage": 1,
        "what_changed": ["baseline: team size 5, deployment units 1"],
        "problems": [],
        "decisions": [
            {"area": "Deployment strategy", "decision": "Keep a single deployment unit"},
            {"area": "Deployment strategy", "decision": "Single unit (modular monolith), ADR 2"},
            {"area": "Communication", "decision": "In-process events; outbox for provider calls"},
            {"area": "Performance", "decision": "One instance behind a load balancer"},
            {"area": "Deployment strategy"},
            {"area": "Deployment strategy", "decision": 7},
        ],
    }
    assert loops_from_record(record) == ()


def test_given_decision_changing_deployment_verdict_when_loops_derived_then_step4() -> None:
    for text in (
        "Extract billing into its own deployment unit",
        "Split payments out as a microservice",
        "Measure first, then decouple the deployed units or fold back the rest",
        "Remove or defer components without a driver",
    ):
        record = {"stage": 1, "decisions": [{"area": "Deployment strategy", "decision": text}]}
        loops = loops_from_record(record)
        assert [lp.to_step for lp in loops] == [4], text
        assert "deployment units" in loops[0].reason
    keep = {"area": "deployment-strategy", "decision": "Keep one unit; extract billing later"}
    assert loops_from_record({"stage": 3, "decisions": [keep]}) == ()


def test_given_evolution_decisions_past_stage1_when_loops_derived_then_steps() -> None:
    decisions = [
        {"area": "Communication", "decision": "Outbox + inbox for async messages"},
        {"area": "Team structure", "decision": "Teams own bounded contexts"},
    ]
    assert [lp.to_step for lp in loops_from_record({"stage": 2, "decisions": decisions})] == [3, 4]
    assert loops_from_record({"stage": 1, "decisions": decisions}) == ()
    assert loops_from_record({"stage": "x", "decisions": decisions}) == ()


def test_given_baseline_and_real_changes_when_loops_derived_then_step3() -> None:
    changed = ["baseline: team size 5", "team size: 5 → 9"]
    assert [lp.to_step for lp in loops_from_record({"stage": 1, "what_changed": changed})] == [3]
    assert loops_from_record({"stage": 1, "what_changed": ["Baseline: first record", 3]}) == ()


def test_given_all_done_and_loops_when_evaluated_then_next_is_revisit() -> None:
    blocks = _all_blocks()
    old = Block("stage", {"stage": 1, "date": "2025-01-01"}, 1, f"{D}/evolution.md")
    new = Block(
        "stage",
        {"stage": 2, "date": "2026-02-01", "problems": [{"category": "Team structure"}]},
        30,
        f"{D}/evolution.md",
    )
    invalid = Block("stage", {"stage": 9}, 60, f"{D}/evolution.md")
    blocks["stage"] = (new, old, invalid)
    result = evaluate(D, ALL_FILES, ADRS, blocks)
    assert result.next_step is not None
    assert result.next_step.kind == "revisit"
    assert result.next_step.step == 3
    assert result.next_step.command == "/pragmatic-arch:environment"


def test_given_status_when_rendered_then_text_and_markdown_name_steps() -> None:
    result = evaluate(
        D,
        [f"{D}/drivers.md"],
        {},
        {"mystery": (Block("mystery", {}, 2, f"{D}/x.md"),)},
        mode="brownfield",
        opted_in=True,
        decision_log=DecisionLog("architecture-decision-log", True, 2),
    )
    text = journey.journey_text(result)
    assert text.startswith("Architecture journey (brownfield, opted in): 0/8 steps done")
    assert "[~] Step 1" in text
    assert "Extras" in text
    assert "Decision log: architecture-decision-log — 2 record(s)" in text
    assert "Problem: " in text
    assert "Next: Step 1" in text
    md = journey.journey_markdown(result)
    assert md.startswith("# Architecture journey\n")
    assert "| Step 1 | Understand architecture | partial |" in md
    assert "Master Software Architecture" in md


def test_given_finished_journey_when_rendered_then_no_next_and_loops_shown() -> None:
    done = evaluate(D, ALL_FILES, ADRS, _all_blocks())
    assert "every step has its artifacts" in journey.journey_text(done)
    assert "not opted in" in journey.journey_text(done)
    blocks = _all_blocks()
    blocks["stage"] = (Block("stage", {"stage": 2, "what_changed": ["x"]}, 1, f"{D}/e.md"),)
    looping = evaluate(D, ALL_FILES, ADRS, blocks)
    text = journey.journey_text(looping)
    assert "Loop: Step 7 → Step 3" in text
    assert "Revisit: Step 3" in text
    nolog = journey.journey_text(evaluate(D, [], {}, {}))
    assert "Decision log: (none) — not created yet" in nolog


def test_given_both_area_spellings_when_loops_derived_then_same_steps() -> None:
    title = {
        "stage": 3,
        "problems": [
            {"category": "Functional requirements"},
            {"category": "Team structure"},
            {"category": "Communication"},
        ],
    }
    kebab = {
        "stage": 3,
        "problems": [
            {"category": "functional-requirements"},
            {"category": "team_structure"},
            {"category": "COMMUNICATION"},
        ],
        "decisions": [{"area": "deployment-strategy"}],
    }
    assert [lp.to_step for lp in loops_from_record(title)] == [2, 3, 4]
    assert [lp.to_step for lp in loops_from_record(kebab)] == [2, 3, 4]
    assert journey.area_key("  Deployment  Strategy ") == "deployment-strategy"

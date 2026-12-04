"""Unit tests for the stage signal rules, pitfall scores and per-module stages."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from pragmatic_arch import stage
from pragmatic_arch.core.artifacts import Block
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.model import Finding, Report
from pragmatic_arch.stage import Answers, Inputs, Observations, observe

Finder = Callable[..., Finding]


def _inp(
    obs: Observations | None = None,
    answers: Answers | None = None,
    env: Mapping[str, object] | None = None,
) -> Inputs:
    return Inputs(obs or Observations(), answers or Answers(), env or {})


def _signals(inp: Inputs) -> list[stage.Signal]:
    return [s for rule in stage.SIGNAL_RULES for s in rule(inp)]


def _ids(inp: Inputs) -> list[tuple[str, int, float]]:
    return [(s.signal, s.points_to_stage, s.weight) for s in _signals(inp)]


# --------------------------------------------------------------------------- team


def test_given_big_team_answer_when_signals_then_stage2_team_structure() -> None:
    signals = _signals(_inp(answers=Answers(team_size=14)))
    team = next(s for s in signals if s.signal == "team-size")
    assert (team.points_to_stage, team.weight, team.source) == (2, 2.0, "answers")
    assert "91 communication lines" in team.evidence
    assert team.category == "Team structure"
    assert team.added


def test_given_team_sizes_when_signals_then_small_medium_big() -> None:
    assert ("team-size", 1, 1.0) in _ids(_inp(answers=Answers(team_size=3)))
    assert not [i for i in _ids(_inp(answers=Answers(team_size=7))) if i[0] == "team-size"]


def test_given_team_in_environment_block_when_signals_then_docs_source() -> None:
    signals = _signals(_inp(env={"team_size": 12}))
    assert next(s for s in signals if s.signal == "team-size").source == "docs"


def test_given_authors_when_signals_then_weight_depends_on_known_team() -> None:
    many = Observations(authors=9)
    assert ("active-authors", 2, 1.0) in _ids(_inp(many))
    assert ("active-authors", 2, 0.0) in _ids(_inp(many, Answers(team_size=12)))
    assert ("active-authors", 1, 1.0) in _ids(_inp(Observations(authors=2)))
    assert not [
        i
        for i in _ids(_inp(Observations(authors=2), Answers(team_size=2)))
        if i[0] == "active-authors"
    ]
    assert not [i for i in _ids(_inp(Observations(authors=6))) if i[0] == "active-authors"]


def test_given_no_recent_authors_when_signals_then_team_unknown_not_small() -> None:
    # A dormant or legacy repository (no commits in 90 days) says nothing about team size.
    signals = [s for s in _signals(_inp(Observations(authors=0))) if s.signal == "active-authors"]
    assert [(s.points_to_stage, s.weight) for s in signals] == [(1, 0.0)]
    assert "team size unknown" in signals[0].evidence
    assert "small" not in signals[0].evidence
    assert signals[0].category is None
    # A known team size makes the note unnecessary.
    known = _ids(_inp(Observations(authors=0), Answers(team_size=4)))
    assert not [i for i in known if i[0] == "active-authors"]


def test_given_no_recent_authors_when_scored_then_people_unknown() -> None:
    dormant = Observations(authors=0, deployables=2, infra=("redis", "kafka"))
    assert stage._over_engineering(_inp(dormant)).level == "none"
    neglected = Observations(analyzers=frozenset({"modules"}), authors=0, module_names=("app",))
    under = stage._under_evolution(_inp(neglected))
    assert not any("people" in e for e in under.evidence)


def test_given_single_relational_database_when_scored_then_never_over_engineering() -> None:
    for db in ("postgres", "mysql", "sqlserver", "oracle"):
        assert stage._over_engineering(_inp(Observations(authors=3, infra=(db,)))).level == "none"
    low_load = _inp(Observations(infra=("postgres",)), Answers(rps_avg=2))
    assert stage._over_engineering(low_load).level == "none"
    with_cache = stage._over_engineering(_inp(Observations(authors=3, infra=("postgres", "redis"))))
    assert with_cache.score == 0.1
    assert with_cache.evidence == ("infrastructure (redis) at low load or with a small team",)
    # A second relational database is no longer the primary datastore.
    two = stage._over_engineering(_inp(Observations(authors=3, infra=("mysql", "postgres"))))
    assert two.score == 0.1
    assert two.evidence == ("infrastructure (postgres) at low load or with a small team",)


def test_given_team_growth_when_signals_then_growth_signal() -> None:
    assert ("team-growth", 2, 1.0) in _ids(
        _inp(answers=Answers(team_size=14, team_size_previous=4))
    )
    assert not [
        i
        for i in _ids(_inp(answers=Answers(team_size=14, team_size_previous=10)))
        if i[0] == "team-growth"
    ]
    assert not [
        i
        for i in _ids(_inp(answers=Answers(team_size=4, team_size_previous=2)))
        if i[0] == "team-growth"
    ]


# --------------------------------------------------------------------------- answers


def test_given_complaints_when_signals_then_classified_by_kind() -> None:
    ids = _ids(_inp(answers=Answers(complaints=("merge conflicts", "slow pages", "regressions"))))
    assert ("complaints", 2, 2.0) in ids
    assert ("complaints", 3, 2.0) in ids
    assert ("complaints", 4, 1.5) in ids
    assert not [i for i in _ids(_inp(answers=Answers(complaints=("meh",)))) if i[0] == "complaints"]


def test_given_business_numbers_when_signals_then_book_triggers() -> None:
    answers = Answers(
        lost_events_per_day=30,
        infra_cost_pct_revenue=16,
        rps_trend="rising",
        hottest_module="billing",
        hottest_module_traffic_share=0.4,
        redeploys_per_day=4,
        regulation_changes=("prescriptions",),
    )
    signals = _signals(_inp(answers=answers))
    by_id = {s.signal: s for s in signals}
    assert by_id["lost-events"].category == "Communication"
    assert by_id["infra-cost"].points_to_stage == 3
    assert "16% of revenue" in by_id["infra-cost"].evidence
    assert by_id["rps-trend"].weight == 0.5
    assert by_id["traffic-share"].evidence.startswith("billing carries 40% of traffic")
    assert by_id["redeploys"].points_to_stage == 3
    assert by_id["regulation"].value == ["prescriptions"]


def test_given_quiet_business_numbers_when_signals_then_no_triggers() -> None:
    answers = Answers(
        lost_events_per_day=1,
        infra_cost_pct_revenue=15,
        rps_trend="flat",
        hottest_module_traffic_share=0.2,
        redeploys_per_day=1,
    )
    ids = {i[0] for i in _ids(_inp(answers=answers))}
    assert ids.isdisjoint({"lost-events", "infra-cost", "rps-trend", "traffic-share", "redeploys"})


def test_given_unnamed_hot_module_when_signals_then_generic_name() -> None:
    signals = _signals(_inp(answers=Answers(hottest_module_traffic_share=0.5)))
    assert next(s for s in signals if s.signal == "traffic-share").evidence.startswith(
        "the hottest module carries 50%"
    )


# --------------------------------------------------------------------------- repo proxies


def test_given_low_load_and_single_unit_when_signals_then_stage1() -> None:
    ids = _ids(_inp(Observations(deployables=1), Answers(rps_avg=2.5)))
    assert ("rps", 1, 1.0) in ids
    assert ("deployables", 1, 1.0) in ids
    busy = _ids(_inp(Observations(deployables=3), Answers(rps_avg=500)))
    assert not [i for i in busy if i[0] in {"rps", "deployables"}]


def test_given_structure_findings_when_signals_then_stage2_proxies(make_finding: Finder) -> None:
    findings = (
        *(make_finding("MOD-INTERNAL-IMPORT") for _ in range(2)),
        make_finding("MOD-UNDECLARED-DEP"),
        make_finding("MOD-GOD-MODULE"),
        make_finding("HIS-COCHANGE"),
        make_finding("HIS-SILO"),
        make_finding("MSG-DUAL-WRITE"),
    )
    obs = Observations(
        cycles=(("a", "b"), ("c", "d"), ("e", "f"), ("g", "h")),
        rule_counts={
            f.rule_id: sum(1 for g in findings if g.rule_id == f.rule_id) for f in findings
        },
    )
    ids = _ids(_inp(obs))
    assert ("cycles", 2, 1.0) in ids
    assert ("boundaries", 2, 0.5) in ids
    assert ("god-module", 2, 0.5) in ids
    assert ("change-coupling", 2, 0.5) in ids
    assert ("knowledge-silo", 2, 0.25) in ids
    assert ("unreliable-messaging", 2, 0.5) in ids
    cycles = next(s for s in _signals(_inp(obs)) if s.signal == "cycles")
    assert cycles.evidence.startswith("4 module dependency cycle(s): a → b; c → d; e → f")


def test_given_in_process_bus_when_signals_then_stage1_design_not_unreliable() -> None:
    # Book Step 7 stage 1: async events on an in-memory queue; outbox/inbox wait until lost
    # events reach dozens a day, a number only the business can report.
    counts = {"MSG-DUAL-WRITE": 4, "MSG-NO-IDEMPOTENCY": 1}
    ids = _ids(_inp(Observations(transport="in-process", rule_counts=counts)))
    assert ("in-process-bus", 1, 1.0) in ids
    assert not [i for i in ids if i[0] == "unreliable-messaging"]


def test_given_outbox_and_inbox_on_in_process_bus_when_signals_then_stage2_marker() -> None:
    obs = Observations(transport="in-process", outbox=True, inbox=True)
    marker = next(s for s in _signals(_inp(obs)) if s.signal == "outbox-inbox")
    assert (marker.points_to_stage, marker.weight, marker.category) == (2, 0.5, None)
    half = Observations(transport="in-process", outbox=True)
    assert ("in-process-bus", 1, 1.0) in _ids(_inp(half))


def test_given_external_broker_when_signals_then_missing_outbox_is_unreliable() -> None:
    external = Observations(transport="external", rule_counts={"MSG-DUAL-WRITE": 2})
    assert ("unreliable-messaging", 2, 0.5) in _ids(_inp(external))
    assert _ids(_inp(Observations(transport="external"))) == []
    assert _ids(_inp(Observations(transport="none"))) == []


def test_given_coupled_deployables_when_signals_then_stage3_position() -> None:
    coupled = {"DEP-DISTRIBUTED-MONOLITH": 1, "DEP-SYNC-CHAIN": 2}
    split = next(
        s
        for s in _signals(_inp(Observations(deployables=3, rule_counts=coupled)))
        if s.signal == "distributed"
    )
    assert (split.points_to_stage, split.weight, split.category) == (3, 1.0, "Deployment strategy")
    assert split.added
    assert split.evidence.startswith("3 coupled deployment units already run apart")
    for quiet in (
        Observations(deployables=3),
        Observations(deployables=1, rule_counts={"DEP-SYNC-CHAIN": 1}),
        # Too complex from the start: five units for two people (book Step 7 pitfall).
        Observations(
            authors=2,
            deployables=5,
            rule_counts={"DEP-OVERENGINEERING": 1, "DEP-DISTRIBUTED-MONOLITH": 1},
        ),
    ):
        assert not [i for i in _ids(_inp(quiet)) if i[0] == "distributed"]


def test_given_high_under_evolution_when_signals_then_stage2_pressure() -> None:
    obs = Observations(
        cycles=(("app", "billing"),),
        shape="insufficient-data",
        rule_counts={"TST-INVERTED": 1, "HIS-CADENCE": 1, "REL-NO-CI": 1},
        category_counts={"no-adr": 1},
    )
    mud = next(s for s in _signals(_inp(obs)) if s.signal == "too-trivial-for-too-long")
    assert (mud.points_to_stage, mud.weight, mud.category) == (2, 1.0, "Code structure")
    assert mud.value == 0.7
    assert mud.evidence.startswith("too trivial for too long (book Step 7 pitfall): ")
    medium = Observations(cycles=obs.cycles, rule_counts={"REL-NO-CI": 1, "HIS-CADENCE": 1})
    assert not [i for i in _ids(_inp(medium)) if i[0] == "too-trivial-for-too-long"]


def test_given_churn_distributions_when_signals_then_only_dominant_module() -> None:
    dominant = Observations(module_churn={"a": 60, "b": 20, "c": 20})
    churn = next(s for s in _signals(_inp(dominant)) if s.signal == "churn-share")
    assert churn.value == 0.6
    assert churn.points_to_stage == 3
    for churn_map in ({"a": 9, "b": 1}, {"a": 0, "b": 0, "c": 0}, {"a": 3, "b": 3, "c": 3}):
        quiet = _ids(_inp(Observations(module_churn=churn_map)))
        assert not [i for i in quiet if i[0] == "churn-share"]


def test_given_domain_findings_when_signals_then_stage4_proxies() -> None:
    assert ("complex-methods", 4, 0.5) in _ids(_inp(Observations(complex_methods=1)))
    heavy = Observations(
        rule_counts={"DOM-COMPLEX-METHOD": 3, "DOM-ANEMIC": 1, "DOM-MULTI-AGGREGATE-TX": 2}
    )
    ids = _ids(_inp(heavy))
    assert ("complex-methods", 4, 1.0) in ids
    assert ("anemic-complex", 4, 1.0) in ids
    assert ("multi-aggregate", 4, 0.5) in ids


# --------------------------------------------------------------------------- scores


def test_given_overbuilt_repo_when_scored_then_high_over_engineering() -> None:
    obs = Observations(
        authors=2,
        deployables=6,
        infra=("kafka", "kubernetes", "redis", "elasticsearch"),
        rule_counts={"DEP-OVERENGINEERING": 1, "DEP-DISTRIBUTED-MONOLITH": 1, "DEP-SYNC-CHAIN": 1},
    )
    score = stage._over_engineering(_inp(obs))
    assert score.score == 1.0
    assert score.level == "high"
    assert "6 deployables for 2 people" in score.evidence
    assert any("kafka" in e for e in score.evidence)


def test_given_infra_and_load_when_scored_then_quiet_depends_on_rps() -> None:
    obs = Observations(infra=("redis",))
    assert stage._over_engineering(_inp(obs, Answers(rps_avg=5))).score == 0.1
    assert stage._over_engineering(_inp(obs, Answers(rps_avg=900))).level == "none"
    assert stage._over_engineering(_inp(obs)).level == "none"
    small = stage._over_engineering(_inp(Observations(authors=3, infra=("redis", "kafka"))))
    assert small.score == 0.2
    assert small.level == "low"


def test_given_neglected_repo_when_scored_then_high_under_evolution() -> None:
    obs = Observations(
        analyzers=frozenset({"modules"}),
        authors=10,
        module_names=("app",),
        cycles=(("a", "b"),),
        releases_per_month=0.2,
        shape="inverted",
        complex_methods=5,
        rule_counts={
            "MOD-INTERNAL-IMPORT": 3,
            "MOD-GOD-MODULE": 1,
            "HIS-HOTSPOT": 3,
            "REL-NO-CI": 1,
            "HIS-COCHANGE": 1,
        },
        category_counts={"no-adr": 1},
    )
    score = stage._under_evolution(_inp(obs))
    assert score.level == "high"
    assert "no module boundaries for 10 people" in score.evidence
    assert "0.2 releases a month" in score.evidence
    assert "test shape: inverted" in score.evidence
    assert stage._under_evolution(_inp(Observations(rule_counts={"TST-NONE": 1}))).evidence == (
        "test shape: none",
    )


def test_given_inverted_suite_and_rare_tags_when_scored_then_counted() -> None:
    # Small suites are labelled insufficient-data, yet the tests analyzer still reports the
    # inversion; no tags at all means rare releases (book: sparse release tags).
    counts = {"TST-INVERTED": 1, "HIS-CADENCE": 1}
    obs = Observations(shape="insufficient-data", rule_counts=counts)
    assert stage._under_evolution(_inp(obs)).evidence == (
        "rare or no release tags",
        "test shape: inverted",
    )
    unlabelled = Observations(shape="insufficient-data", rule_counts={"TST-NONE": 1})
    assert stage._under_evolution(_inp(unlabelled)).evidence == ("test shape: none",)


def test_given_scores_when_levels_computed_then_bands() -> None:
    assert stage._score([]).level == "none"
    assert stage._score([(0.0, "x")]).level == "none"
    assert stage._score([(0.3, "x")]).level == "low"
    assert stage._score([(0.5, "x")]).level == "medium"
    assert stage._score([(0.7, "x"), (0.7, "y")]) == stage.Score(1.0, "high", ("x", "y"))


# --------------------------------------------------------------------------- modules


def test_given_names_from_three_sources_when_collected_then_merged_with_complexity() -> None:
    cfg = parse_config(
        {
            "modules": [
                {"name": "billing", "paths": ["src/billing/**"], "complexity": "crud"},
                {"name": "Orders", "paths": ["src/orders/**"]},
            ]
        }
    )
    blocks = {
        "domain": (
            Block("domain", None, 1, "a.md", "invalid JSON"),
            Block("domain", {"contexts": "bad"}, 1, "b.md"),
            Block(
                "domain",
                {
                    "contexts": [
                        {"name": "Billing", "complexity": "complex"},
                        {"name": "orders", "complexity": "complex"},
                        {"name": "Patient Treatment", "complexity": "complicated"},
                        {"name": "x"},
                        "junk",
                    ]
                },
                1,
                "c.md",
            ),
        )
    }
    modules = stage._modules(Observations(module_names=("billing", "catalog", "!!")), cfg, blocks)
    found = {m.name: (m.complexity, m.spec is not None) for m in modules}
    assert found == {
        "billing": ("crud", True),
        "catalog": (None, False),
        "Orders": ("complex", True),
        "Patient Treatment": ("complicated", False),
    }


def test_given_findings_when_mapped_then_by_key_glob_or_segment(make_finding: Finder) -> None:
    cfg = parse_config({"modules": [{"name": "billing", "paths": ["lib/pay/**"]}]})
    billing = stage._modules(Observations(), cfg, {})[0]
    catalog = stage._Module("catalog", None, None)
    assert stage._in_module(make_finding("MOD-GOD-MODULE", key="Billing"), billing)
    assert not stage._in_module(make_finding("MOD-GOD-MODULE"), billing)
    assert stage._in_module(make_finding("MOD-CYCLE", "lib/pay/x.py"), billing)
    assert stage._in_module(make_finding("MOD-CYCLE", "src/catalog/x.py"), catalog)
    assert not stage._in_module(make_finding("MOD-CYCLE", "src/catalog.py"), catalog)


def test_given_module_evidence_when_staged_then_highest_stage_wins(make_finding: Finder) -> None:
    findings = (
        *(make_finding("DOM-COMPLEX-METHOD", "src/rx/a.py") for _ in range(3)),
        make_finding("DOM-ANEMIC", "src/inv/a.py"),
        make_finding("MOD-INTERNAL-IMPORT", "src/cat/a.py"),
    )
    obs = Observations(
        cycles=(("inv", "cat"),),
        module_churn={"pay": 50, "cat": 10, "inv": 10},
        findings=findings,
    )
    answers = Answers(
        regulation_changes=("Law",), hottest_module="pay", hottest_module_traffic_share=0.45
    )
    inp = _inp(obs, answers)

    def grade(name: str, complexity: str | None = None) -> tuple[int, tuple[str, ...]]:
        return stage._module_stage(stage._Module(name, None, complexity), inp)

    assert grade("law") == (4, ("new external rules land here (answers)",))
    assert grade("rx")[0] == 4
    assert grade("inv", "complex")[0] == 4
    assert grade("inv")[0] == 2
    pay = grade("pay")
    assert pay[0] == 3
    assert pay[1] == (
        "hottest module: 45% of traffic (answers)",
        "71% of module changes (repo proxy)",
    )
    assert grade("cat") == (2, ("part of a dependency cycle", "1 boundary violation(s)"))
    assert grade("crud", "crud") == (1, ("CRUD: Transaction Script is fine",))
    assert grade("quiet") == (1, ("no signal",))


def test_given_hot_module_redeploys_or_idle_when_staged_then_by_activity() -> None:
    busy = _inp(answers=Answers(hottest_module="pay", redeploys_per_day=5))
    idle = _inp(answers=Answers(hottest_module="pay"))
    assert stage._module_stage(stage._Module("pay", None, None), busy)[0] == 3
    assert stage._module_stage(stage._Module("pay", None, None), idle)[0] == 1


def test_given_report_when_observed_then_signals_from_findings(
    make_report: Callable[..., Report], make_finding: Finder
) -> None:
    obs = observe(make_report({}, (make_finding("HIS-SILO"),)))
    assert ("knowledge-silo", 2, 0.25) in _ids(_inp(obs))


def test_given_messaging_metrics_when_observed_then_transport_and_tables(
    make_report: Callable[..., Report],
) -> None:
    metrics = {"transport": "in-process", "outbox_present": True, "inbox_present": False}
    obs = observe(make_report({"messaging": metrics}))
    assert (obs.transport, obs.outbox, obs.inbox) == ("in-process", True, False)
    odd = observe(make_report({"messaging": {"transport": 3, "outbox_present": "yes"}}))
    assert (odd.transport, odd.outbox, odd.inbox) == (None, False, False)

"""Domain-discovery rules report under the ``domain-discovery`` category, not ``config``.

Workshop lint (Event Storming boards, domain stories) and the content-judging context-map
rules describe what the team discovered about the domain; ``config`` stays for malformed
or inconsistent files, and the two aggregate rules keep ``anemic-domain-model``.
"""

from __future__ import annotations

from pragmatic_arch.domain import board_lint, context_map_lint, story_lint

DISCOVERY = "domain-discovery"

CONTENT_CTX = frozenset(
    f"CTX-{name}"
    for name in (
        "CORE-BOUGHT",
        "CHART-MISMATCH",
        "PREDICTED-MOVE",
        "NO-PREDICTION",
        "UNCLASSIFIED",
        "MERGE-RATIONALE",
        "MULTI-TEAM",
        "NO-PURPOSE",
        "ISOLATED-CONTEXT",
        "UNMAPPED-SUBDOMAIN",
        "EMPTY",
        "NO-CRITICAL-PROCESS",
        "OHS-CANDIDATE",
    )
)
AGGREGATE_RULES = frozenset({"ES-NO-AGGREGATE", "ES-MULTI-AGGREGATE"})


def test_every_story_rule_is_domain_discovery() -> None:
    assert {r.id: r.category for r in story_lint.RULES} == {
        r.id: DISCOVERY for r in story_lint.RULES
    }


def test_board_rules_are_domain_discovery_except_the_aggregate_rules() -> None:
    categories = {r.id: r.category for r in board_lint.RULES}
    assert {i for i, c in categories.items() if c != DISCOVERY} == AGGREGATE_RULES
    assert {categories[i] for i in AGGREGATE_RULES} == {"anemic-domain-model"}


def test_content_judging_context_map_rules_are_domain_discovery() -> None:
    categories = {r.id: r.category for r in context_map_lint.RULES}
    assert set(categories) >= CONTENT_CTX
    assert {i for i, c in categories.items() if c == DISCOVERY} == CONTENT_CTX
    assert categories["CTX-SCHEMA"] == "config"  # structural problems stay config
    assert categories["CTX-GENERIC-BUILT"] == "over-engineering"

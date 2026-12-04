"""Unit tests for pragmatic_arch.decide.drivers_lint (Step 1 drivers register lint)."""

from __future__ import annotations

import json

import pytest

from pragmatic_arch.core.model import Finding, Severity
from pragmatic_arch.decide.drivers_lint import RULES, lint, parse_drivers

PATH = "docs/architecture/drivers.md"


def _block(entries: object) -> str:
    body = json.dumps({"drivers": entries}, indent=1)
    return f"# Drivers\n\nIntro.\n\n```pragmatic-arch drivers\n{body}\n```\n"


def _by_rule(findings: tuple[Finding, ...]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for f in findings:
        found.setdefault(f.rule_id, []).append(f.key)
    return found


BLOCK_DRIVERS = [
    {"id": "FR-1", "type": "FR", "subtype": None, "statement": "Patients book visits online",
     "measure": None, "key": False},
    {"id": "QA-1", "type": "QA", "subtype": "availability", "statement": "Availability",
     "measure": ">= 99.5% per year", "key": True},
    {"id": "QA-2", "type": "QA", "subtype": "performance", "statement": "Fast responses",
     "measure": None, "key": True},
    {"id": "QA-3", "type": "QA", "subtype": "performance", "statement": "Search latency",
     "measure": "under 1 s", "key": False},
    {"id": "QA-4", "type": "QA", "subtype": "simplicity",
     "statement": "Few areas, an inexperienced team", "measure": None, "key": True},
    {"id": "QA-5", "type": "QA", "subtype": None,
     "statement": "Cost-efficiency: delegate infrastructure to the cloud", "key": True},
    {"id": "BC-1", "type": "BC", "subtype": "budget", "statement": "Budget up to $500k",
     "measure": None, "key": False},
    {"id": "BC-2", "type": "BC", "subtype": None, "statement": "Deliver ASAP", "key": False},
    {"id": "TC-1", "type": "TC", "subtype": "galaxy", "statement": "Team new to distribution"},
    {"id": "FR-2", "type": "Functional requirement", "statement": "Store invoices in PostgreSQL"},
]  # fmt: skip


def test_block_register_is_linted_with_entry_lines() -> None:
    text = _block(BLOCK_DRIVERS)
    findings = lint(text, path=PATH)
    rules = _by_rule(findings)
    assert rules["DRV-QA-UNMEASURABLE"] == ["QA-2"]
    assert rules["DRV-QA-NO-CONDITION"] == ["QA-3"]
    assert rules["DRV-SUBTYPE-MISSING"] == ["BC-2"]
    assert rules["DRV-VAGUE"] == ["BC-2"]
    assert rules["DRV-SUBTYPE-UNKNOWN"] == ["TC-1"]
    assert rules["DRV-FR-IMPLEMENTATION"] == ["FR-2"]
    assert "DRV-NO-KEY" not in rules
    assert "DRV-MISSING-GROUP" not in rules
    unmeasurable = next(f for f in findings if f.rule_id == "DRV-QA-UNMEASURABLE")
    assert "'fast'" in unmeasurable.message
    assert unmeasurable.severity is Severity.MEDIUM
    assert unmeasurable.location is not None
    assert text.splitlines()[unmeasurable.location.line - 1].strip() == '"id": "QA-2",'
    implementation = next(f for f in findings if f.rule_id == "DRV-FR-IMPLEMENTATION")
    assert "PostgreSQL" in implementation.message
    assert all(f.step == 1 and f.location and f.location.path == PATH for f in findings)
    assert parse_drivers(text).source == "block"


TABLE = """# Drivers register

| ID | Type | Sub-type | Statement | Measure | Key |
|----|------|----------|-----------|---------|:---:|
| FR-01 | Functional requirement | | Clinic staff schedule visits \\| reschedule | | |
| QA-01 | Quality attribute (performance) | | Report generation | <= 7 s at peak | yes |
| QA-02 | Quality attribute | availability | Highly available | | yes |
| BC-01 | Business constraint | time | Launch before the fair in 2 months | | |
| TC-01 | Technical constraint | | Must use C# like the other systems | | |
| n/a | note | | not a driver row | | |

Text after the table.
"""


def test_table_register() -> None:
    parsed = parse_drivers(TABLE)
    assert parsed.source == "markdown"
    by_id = {d.id: d for d in parsed.drivers}
    assert by_id["QA-01"].subtype == "performance"
    assert by_id["QA-01"].type == "QA"
    assert by_id["QA-01"].key is True
    assert by_id["FR-01"].key is False
    assert by_id["FR-01"].statement == "Clinic staff schedule visits | reschedule"
    assert by_id["QA-02"].line == 7
    rules = _by_rule(lint(TABLE, path=PATH))
    assert rules == {"DRV-QA-UNMEASURABLE": ["QA-02"], "DRV-SUBTYPE-MISSING": ["TC-01"]}


def test_table_without_id_header_uses_first_cell_ids() -> None:
    text = (
        "| | Statement | Target |\n|---|---|---|\n"
        "| QA-7 | Checkout latency | p95 300 ms at peak |\n"
        "| FR-7 | Pay by card | |\n"
        "| BC-7 | Budget | |\n"
        "| TC-7 | Runs on AWS | |\n"
    )
    parsed = parse_drivers(text)
    assert [d.id for d in parsed.drivers] == ["QA-7", "FR-7", "BC-7", "TC-7"]
    assert parsed.drivers[0].measure == "p95 300 ms at peak"
    assert parsed.drivers[0].statement == "Checkout latency"
    assert _by_rule(lint(text, path=PATH)) == {"DRV-SUBTYPE-MISSING": ["BC-7", "TC-7"]}


LIST = """# Drivers

## Functional requirements
- **FR-1**: Customers search for machines by type and date.
- FR-2 — Bookings are sent via Kafka to suppliers.
- see FR-1 for details

## Quality attributes
1. QA-1 (performance): p95 search latency 300 ms at peak
- `QA-2` (availability) — 99.9% (key)
### QA-3 Scalability: must be scalable
- QA-4: Throughput — target: 500 requests per second

## Constraints
- BC-1 (regulation): GDPR consent before processing personal data
- [ ] TC-1 [platform]: AWS Frankfurt only
"""


def test_list_register() -> None:
    parsed = parse_drivers(LIST)
    by_id = {d.id: d for d in parsed.drivers}
    assert list(by_id) == ["FR-1", "FR-2", "QA-1", "QA-2", "QA-3", "QA-4", "BC-1", "TC-1"]
    assert by_id["QA-1"].subtype == "performance"
    assert by_id["QA-2"].key is True
    assert by_id["TC-1"].subtype == "platform"
    assert by_id["QA-4"].measure == "500 requests per second"
    assert by_id["QA-4"].statement == "Throughput"
    assert by_id["FR-1"].key is None
    rules = _by_rule(lint(LIST, path=PATH))
    assert rules == {
        "DRV-FR-IMPLEMENTATION": ["FR-2"],
        "DRV-QA-NO-CONDITION": ["QA-2", "QA-4"],
        "DRV-QA-UNMEASURABLE": ["QA-3"],
    }


def test_deprioritised_qa_without_measure_is_info_only() -> None:
    entries = [
        {"id": "QA-1", "type": "QA", "statement": "Portability", "measure": None, "key": False},
        {"id": "QA-2", "type": "QA", "statement": "Search latency", "measure": "under 1 s",
         "key": False},
        {"id": "QA-3", "type": "QA", "statement": "Auditability", "status": "deprioritised"},
        {"id": "QA-4", "type": "QA", "statement": "Elastic scaling", "priority": "low"},
        {"id": "QA-5", "type": "QA", "statement": "Single cloud (deliberately low priority)"},
        {"id": "QA-6", "type": "QA", "statement": "Usability", "notes": "De-prioritized for MVP"},
        {"id": "QA-7", "type": "QA", "statement": "Fast pages", "key": True},
        {"id": "QA-8", "type": "QA", "statement": "Resilience", "priority": 2, "status": None},
    ]  # fmt: skip
    findings = {f.key: f for f in lint(_block(entries), path=PATH) if f.key.startswith("QA-")}
    for ident in ("QA-1", "QA-2", "QA-3", "QA-4", "QA-5", "QA-6"):
        assert findings[ident].severity is Severity.INFO, ident
        assert "deprioritised" in findings[ident].message
    assert findings["QA-1"].rule_id == "DRV-QA-UNMEASURABLE"
    assert findings["QA-2"].rule_id == "DRV-QA-NO-CONDITION"
    assert findings["QA-7"].severity is Severity.MEDIUM
    assert "deprioritised" not in findings["QA-7"].message
    assert findings["QA-8"].severity is Severity.MEDIUM
    parsed = {d.id: d for d in parse_drivers(_block(entries)).drivers}
    assert parsed["QA-3"].deprioritised
    assert not parsed["QA-7"].deprioritised


def test_deprioritised_qa_in_table_and_list_is_info_only() -> None:
    table = (
        "| Id | Statement | Measure | Key |\n|---|---|---|---|\n"
        "| QA-1 | Portability | n/a | no |\n"
        "| QA-2 | Fast search | | yes |\n"
    )
    severities = {f.key: f.severity for f in lint(table, path=PATH) if f.key.startswith("QA-")}
    assert severities == {"QA-1": Severity.INFO, "QA-2": Severity.MEDIUM}
    listed = "- QA-1 (portability): one cloud, deprioritised\n- QA-2: fast pages\n"
    severities = {f.key: f.severity for f in lint(listed, path=PATH) if f.key.startswith("QA-")}
    assert severities == {"QA-1": Severity.INFO, "QA-2": Severity.MEDIUM}


def test_empty_register_reports_none() -> None:
    findings = lint("# Drivers\n\nTBD\n", path=PATH)
    assert [f.rule_id for f in findings] == ["DRV-NONE"]
    assert parse_drivers("").source == "none"


def test_missing_groups_and_key_drivers() -> None:
    findings = lint(_block([{"id": "FR-1", "type": "FR", "statement": "Book", "key": False}]))
    rules = _by_rule(findings)
    assert rules["DRV-MISSING-GROUP"] == ["BC", "QA", "TC"]
    assert rules["DRV-NO-KEY"] == [""]
    no_key = next(f for f in findings if f.rule_id == "DRV-NO-KEY")
    assert no_key.added is True
    assert no_key.severity is Severity.INFO


def test_duplicate_ids_in_markdown() -> None:
    text = "- FR-1: Book a visit\n- FR-1: Cancel a visit\n"
    findings = lint(text, path=PATH)
    duplicate = next(f for f in findings if f.rule_id == "DRV-DUPLICATE-ID")
    assert duplicate.key == "FR-1"
    assert duplicate.location is not None
    assert duplicate.location.line == 2


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("```pragmatic-arch drivers\n{oops\n```\n", "invalid JSON"),
        ('```pragmatic-arch drivers\n{"drivers": 3}\n```\n', "drivers list"),
        ('```pragmatic-arch drivers\n{"drivers": [3]}\n```\n', "entry 1 is not an object"),
        (
            '```pragmatic-arch drivers\n{"drivers": [{"type": "FR"}]}\n```\n',
            "entry 1 has no id",
        ),
        ('```pragmatic-arch drivers\n{"drivers": []\n', "unterminated block"),
    ],
)
def test_invalid_blocks_are_config_findings(text: str, fragment: str) -> None:
    findings = lint(text, path=PATH)
    invalid = [f for f in findings if f.rule_id == "DRV-BLOCK-INVALID"]
    assert invalid
    assert fragment in invalid[0].message
    assert invalid[0].category == "config"


def test_invalid_block_falls_back_to_markdown_drivers() -> None:
    text = "```pragmatic-arch drivers\n[1]\n```\n- QA-1 (availability): 99.9% per month\n"
    parsed = parse_drivers(text)
    assert parsed.source == "markdown"
    assert [d.id for d in parsed.drivers] == ["QA-1"]
    rules = _by_rule(lint(text, path=PATH))
    assert "DRV-BLOCK-INVALID" in rules
    assert "DRV-NONE" not in rules


def test_unknown_types() -> None:
    text = _block(
        [
            {"id": "FR-9", "type": "XX", "statement": "Export reports"},
            {"id": "D-1", "type": "Wish", "statement": "Be fast"},
            {"id": "QA-9", "statement": "Latency 200 ms at peak", "subtype": 3},
        ]
    )
    parsed = parse_drivers(text)
    types = {d.id: d.type for d in parsed.drivers}
    assert types == {"FR-9": "FR", "D-1": None, "QA-9": "QA"}
    rules = _by_rule(lint(text, path=PATH))
    assert rules["DRV-UNKNOWN-TYPE"] == ["FR-9", "D-1"]
    assert "DRV-VAGUE" not in rules  # untyped drivers get no type-specific checks


def test_second_valid_block_is_used_when_first_is_broken() -> None:
    text = "```pragmatic-arch drivers\nnope\n```\n```pragmatic-arch release\n{}\n```\n" + _block(
        [{"id": "QA-1", "type": "QA", "statement": "99.9% per month", "key": True}]
    )
    parsed = parse_drivers(text)
    assert parsed.source == "block"
    assert [d.id for d in parsed.drivers] == ["QA-1"]


@pytest.mark.parametrize(
    ("statement", "measure", "rule"),
    [
        ("Availability", "99.95% of the time", None),
        ("Peak users", "10k concurrent users", None),
        ("Report", "<= 7 s at peak", None),
        ("Recovery", "RTO 1 h during business hours", None),
        ("Storage", "500 GB", "DRV-QA-NO-CONDITION"),
        ("Cost", "$6,000 per month", None),
        ("Durability", "never lose a booking", "DRV-QA-UNMEASURABLE"),
        ("Latency", "fast enough", "DRV-QA-UNMEASURABLE"),
    ],
)
def test_measurability_heuristics(statement: str, measure: str, rule: str | None) -> None:
    text = _block([{"id": "QA-1", "type": "QA", "subtype": "performance",
                    "statement": statement, "measure": measure, "key": True}])  # fmt: skip
    rules = {f.rule_id for f in lint(text, path=PATH)} - {"DRV-MISSING-GROUP"}
    assert rules == ({rule} if rule else set())


@pytest.mark.parametrize(
    "statement",
    [
        "Customers react to price changes within the app",
        "Users pay using a card",
        "Express delivery is offered for spare parts",
    ],
)
def test_plain_english_is_not_an_implementation_term(statement: str) -> None:
    text = _block([{"id": "FR-1", "type": "FR", "statement": statement, "key": True}])
    assert "DRV-FR-IMPLEMENTATION" not in {f.rule_id for f in lint(text, path=PATH)}


@pytest.mark.parametrize(
    "statement",
    ["Built with Django", "Deploy on Kubernetes", "Expose a REST API", "Runs on .NET 8"],
)
def test_implementation_terms_are_flagged(statement: str) -> None:
    text = _block([{"id": "FR-1", "type": "FR", "statement": statement, "key": True}])
    assert "DRV-FR-IMPLEMENTATION" in {f.rule_id for f in lint(text, path=PATH)}


def test_rules_use_only_known_categories_and_step_one() -> None:
    assert {r.category for r in RULES.values()} <= {"holism-gap", "config"}
    assert all(r.id.startswith("DRV-") and r.step == 1 for r in RULES.values())


def test_default_path_and_deterministic_order() -> None:
    text = LIST + "\n" + TABLE
    first = lint(text)
    assert first == lint(text)
    assert all(f.location and f.location.path == "docs/architecture/drivers.md" for f in first)
    lines = [(f.location.line or 0) for f in first if f.location]
    assert lines == sorted(lines)


def test_table_without_statement_column_uses_the_longest_free_cell() -> None:
    text = (
        "| ID | Type | Notes | Owner |\n|---|---|---|---|\n"
        "| FR-3 | FR | Export invoices monthly | Ana |\n"
    )
    driver = parse_drivers(text).drivers[0]
    assert driver.statement == "Export invoices monthly"
    assert driver.key is None


def test_key_marker_right_after_the_id() -> None:
    driver = parse_drivers("- QA-5 (key): 99.9% per month\n").drivers[0]
    assert driver.key is True
    assert driver.subtype is None
    assert driver.statement == "99.9% per month"

"""Unit tests for the context-map Mermaid flowchart and Markdown tables."""

from __future__ import annotations

from pragmatic_arch.domain import context_map as cm
from pragmatic_arch.domain import context_map_render as render
from pragmatic_arch.domain.mermaid import lint_flowchart

BOOK_CASE = {
    "processes": [{"name": "Patient treatment", "criticality": "critical"}],
    "subdomains": [
        {
            "name": "Patient Treatment",
            "classification": "core",
            "decision": "build",
            "chart": {
                "current": {"differentiation": 0.9, "complexity": "high"},
                "predicted": {"classification": "supporting", "horizon_months": 12},
            },
        },
        {"name": "Drug Prescription", "classification": "supporting", "decision": "build"},
        {"name": "Medical Records Management", "classification": "generic", "decision": "buy"},
    ],
    "contexts": [
        {
            "name": "Patient Treatment",
            "subdomain": "Patient Treatment",
            "complexity": "complex",
            "canvas": {"purpose": "Treat | cure"},
            "team": "clinical",
        },
        {
            "name": "Drug Prescription",
            "subdomain": "Drug Prescription",
            "complexity": "complicated",
        },
        {
            "name": "Medical Records Management",
            "subdomain": "Medical Records Management",
            "complexity": "crud",
            "big_ball_of_mud": True,
        },
    ],
    "external_systems": [{"name": "National Prescription Registry", "kind": "government"}],
    "relations": [
        {
            "upstream": "National Prescription Registry",
            "downstream": "Drug Prescription",
            "upstream_patterns": ["OHS"],
            "downstream_patterns": ["ACL"],
        },
        {
            "upstream": "Medical Records Management",
            "downstream": "Patient Treatment",
            "pattern": ["OHS", "CF"],
        },
        {"between": ["Patient Treatment", "Drug Prescription"], "pattern": "partnership"},
        {
            "between": ["Drug Prescription", "Medical Records Management"],
            "pattern": "separate-ways",
        },
        {"upstream": "Ghost", "downstream": "Patient Treatment"},
    ],
}


def _model() -> cm.ContextMap:
    return cm.parse_map(BOOK_CASE)[0]


def test_mermaid_declares_every_node_and_labels_edges() -> None:
    source = render.render_mermaid(_model())
    assert source.startswith("flowchart LR\n")
    assert lint_flowchart(source) == ()
    assert 'ext_national_prescription_registry -->|"U OHS → D ACL"| ctx_drug_prescription' in source
    assert 'ctx_medical_records_management -->|"U OHS → D CF"| ctx_patient_treatment' in source
    assert 'ctx_patient_treatment <-->|"Partnership"| ctx_drug_prescription' in source
    assert 'ctx_drug_prescription -.-|"Separate Ways"| ctx_medical_records_management' in source
    assert 'unk_ghost["Ghost<br/>(unknown)"]' in source
    assert "class ctx_patient_treatment core" in source
    assert "class ext_national_prescription_registry external" in source
    assert "class ctx_medical_records_management generic" in source
    assert "class unk_ghost unknown" in source
    assert "core · complex · clinical" in source


def test_mermaid_of_empty_map_is_valid() -> None:
    source = render.render_mermaid(cm.EMPTY_MAP)
    assert lint_flowchart(source) == ()
    assert "no bounded contexts" in source


def test_edge_without_patterns_shows_direction_only() -> None:
    model = cm.ContextMap(
        contexts=(cm.BoundedContext("A"), cm.BoundedContext("B")),
        relations=(cm.Relation("A", "B"),),
    )
    source = render.render_mermaid(model)
    assert 'ctx_a -->|"U → D"| ctx_b' in source
    assert "class ctx_a unclassified" in source


def test_tables_escape_pipes_and_list_sections() -> None:
    md = render.render_tables(_model())
    assert "### Bounded contexts" in md
    assert "Treat \\| cure" in md
    assert "### Relations" in md
    assert "| National Prescription Registry | Drug Prescription | OHS → ACL |" in md
    assert "| Patient Treatment | Drug Prescription | Partnership (symmetric) |" in md
    assert "### Subdomains (Core Domain Chart)" in md
    assert "| Patient Treatment | core | build | 0.9 / high | supporting (12 months) |" in md
    assert "### External systems" in md
    assert "### Processes" in md
    assert "| Patient treatment | critical |" in md


def test_tables_of_empty_map_say_so() -> None:
    md = render.render_tables(cm.EMPTY_MAP)
    assert "_No bounded contexts._" in md
    assert "### Relations" not in md


def test_render_markdown_wraps_mermaid_and_tables() -> None:
    md = render.render_markdown(_model(), title="Clinic map")
    assert md.startswith("## Clinic map\n")
    assert "```mermaid\nflowchart LR\n" in md
    assert "### Bounded contexts" in md
    assert md.endswith("\n")


def test_chart_cell_formats() -> None:
    assert render.chart_cell(None) == ""
    assert render.chart_cell(cm.ChartPosition(0.25, None)) == "0.25 / ?"
    assert render.chart_cell(cm.ChartPosition(None, None, "core")) == "core"
    assert render.chart_cell(cm.ChartPosition("low", "high", None, None)) == "low / high"

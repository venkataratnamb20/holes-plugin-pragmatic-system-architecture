"""Unit tests for Mermaid identifiers, labels, statements and the flowchart checker."""

from __future__ import annotations

import pytest

from pragmatic_arch.domain import mermaid as mm


def test_label_escapes_mermaid_specials_and_flattens_whitespace() -> None:
    assert (
        mm.label('A "quoted"\n<b>#1 `x` | y')
        == "A #quot;quoted#quot; #lt;b#gt;#35;1 #96;x#96; #124; y"
    )


def test_label_truncates_and_redacts() -> None:
    assert mm.label("x" * 200, max_len=10) == "xxxxxxxxx…"
    assert "sk-live" not in mm.label("token sk-live-abcdefghijklmnopqrstuvwx")


def test_make_ids_are_unique_slugs_with_prefix() -> None:
    ids = mm.make_ids(
        ["Drug Prescription", "drug prescription!", "", "Ärzte", "Drug Prescription"], "ctx_"
    )
    assert ids == {
        "Drug Prescription": "ctx_drug_prescription",
        "drug prescription!": "ctx_drug_prescription_2",
        "": "ctx_n",
        "Ärzte": "ctx_rzte",
    }


def test_node_shapes() -> None:
    assert mm.node("a", "A") == 'a["A"]'
    assert mm.node("a", "A", "stadium") == 'a(["A"])'
    assert mm.node("a", "A", "subroutine") == 'a[["A"]]'
    assert mm.node("a", "A", "hexagon") == 'a{{"A"}}'
    assert mm.node("a", "A", "round") == 'a("A")'
    assert mm.node("a", "A", "flag") == 'a>"A"]'
    assert mm.node("a", "A", "parallelogram") == 'a[/"A"/]'


def test_edges() -> None:
    assert mm.edge("a", "b") == "a --> b"
    assert mm.edge("a", "b", "U | D") == 'a -->|"U #124; D"| b'
    assert mm.edge("a", "b", style="dotted") == "a -.-> b"
    assert mm.edge("a", "b", "x", style="both") == 'a <-->|"x"| b'
    assert mm.edge("a", "b", style="dotted-line") == "a -.- b"


def test_lint_flowchart_accepts_generated_statements() -> None:
    text = "\n".join(
        [
            "flowchart LR",
            "  %% comment",
            '  subgraph lane_1["Lane"]',
            "    direction LR",
            '    a["A"]',
            "  end",
            '  b(["B"])',
            '  a -->|"x"| b',
            "  a -.- b",
            "  classDef core fill:#fff",
            "  class a core",
            "  style b fill:#eee",
            "",
        ]
    )
    assert mm.lint_flowchart(text) == ()


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("graph TD\n", None),
        ("", "line 1: expected 'flowchart' header"),
        ("pie\n", "line 1: expected 'flowchart' header"),
        ('flowchart LR\n  a["A]\n', "line 2: unbalanced quotes"),
        ('flowchart LR\n  a["A"\n', "line 2: unbalanced brackets"),
        ('flowchart LR\n  a["A"]]\n', "line 2: unbalanced brackets"),
        ('flowchart LR\n  a["A"]\n  a --> b\n', "line 3: undeclared node 'b'"),
        ("flowchart LR\n  ???\n", "line 2: unrecognised statement"),
        ("flowchart LR\n  end\n", "line 2: 'end' without subgraph"),
        ('flowchart LR\n  subgraph s["S"]\n', "unclosed subgraph"),
    ],
)
def test_lint_flowchart_reports_problems(text: str, problem: str | None) -> None:
    problems = mm.lint_flowchart(text)
    if problem is None:
        assert problems == ()
    else:
        assert problem in problems


def test_fence_wraps_source() -> None:
    assert mm.fence("flowchart LR\n") == "```mermaid\nflowchart LR\n```\n"

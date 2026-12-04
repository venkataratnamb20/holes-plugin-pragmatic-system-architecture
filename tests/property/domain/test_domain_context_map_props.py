"""Property tests: context-map parsing, validation and rendering never break."""

from __future__ import annotations

import json
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch.core.model import Severity, at_least
from pragmatic_arch.domain import context_map as cm
from pragmatic_arch.domain import context_map_lint as lint
from pragmatic_arch.domain import context_map_render as render
from pragmatic_arch.domain.mermaid import lint_flowchart

JSON = st.recursive(
    st.none() | st.booleans() | st.floats(allow_nan=False) | st.integers() | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=20,
)

NAMES = st.text(
    alphabet=st.sampled_from(list('abcAB "<>|#`[](){}éß-_ ')), min_size=1, max_size=12
).filter(lambda s: s.strip())
PATTERN_NAMES = st.sampled_from([*cm.PATTERNS, *cm.PATTERN_ALIASES, "OHS", "Anti corruption layer"])
COORD = st.one_of(st.floats(min_value=0, max_value=1), st.sampled_from(["low", "med", "high"]))


@st.composite
def maps(draw: st.DrawFn) -> dict[str, Any]:
    names = draw(st.lists(NAMES, min_size=1, max_size=5, unique=True))
    subdomains = [
        {
            "name": n,
            "classification": draw(st.sampled_from(cm.CLASSIFICATIONS)),
            "decision": draw(st.sampled_from(cm.DECISIONS)),
            "chart": {
                "current": {"differentiation": draw(COORD), "complexity": draw(COORD)},
                "predicted": {"differentiation": draw(COORD), "complexity": draw(COORD)},
            },
        }
        for n in names
    ]
    contexts = [
        {
            "name": n,
            "subdomain": n,
            "complexity": draw(st.sampled_from(cm.COMPLEXITIES)),
            "canvas": {"purpose": draw(NAMES)},
            "team": draw(NAMES),
        }
        for n in names
    ]
    relations = [
        {
            "upstream": draw(st.sampled_from(names)),
            "downstream": draw(st.sampled_from(names)),
            "pattern": draw(st.lists(PATTERN_NAMES, max_size=3)),
        }
        for _ in range(draw(st.integers(0, 6)))
    ]
    processes = [{"name": n, "criticality": draw(st.sampled_from(cm.CRITICALITIES))} for n in names]
    return {
        "processes": processes,
        "subdomains": subdomains,
        "contexts": contexts,
        "external_systems": [
            {"name": "ext " + n} for n in draw(st.lists(NAMES, max_size=2, unique=True))
        ],
        "relations": relations,
    }


@given(JSON)
def test_validate_never_crashes_on_arbitrary_json(data: object) -> None:
    report = lint.validate_map(data, path="m.json", text=json.dumps(data))
    assert all(f.rule_id.startswith("CTX-") for f in report.findings)
    assert lint_flowchart(render.render_mermaid(report.map)) == ()
    render.render_tables(report.map)


@given(st.dictionaries(st.sampled_from((*cm.REQUIRED_KEYS, "external_systems")), JSON))
def test_validate_never_crashes_on_section_shaped_json(data: dict[str, object]) -> None:
    report = lint.validate_map(data)
    assert lint_flowchart(render.render_mermaid(report.map)) == ()


@given(maps())
def test_json_round_trip(data: dict[str, Any]) -> None:
    model, _ = cm.parse_map(data)
    encoded = json.loads(json.dumps(cm.map_to_dict(model)))
    again, problems = cm.parse_map(encoded)
    assert problems == ()
    assert again == model
    assert cm.map_to_dict(again) == encoded


@settings(max_examples=200)
@given(maps())
def test_render_of_validated_map_is_wellformed_mermaid(data: dict[str, Any]) -> None:
    report = lint.validate_map(data)
    ok = not any(at_least(f.severity, Severity.MEDIUM) for f in report.findings)
    source = render.render_mermaid(report.map)
    assert lint_flowchart(source) == ()
    if ok:
        declared = source.count('"]') + source.count('"]]')
        assert declared >= len(report.map.contexts)
        assert source.count("-->") + source.count("<-->") + source.count("-.-") >= len(
            report.map.relations
        )

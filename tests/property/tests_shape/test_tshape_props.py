"""Property tests for the test-shape analyzer: totality, ordering consistency, robustness."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.tests_shape import classify_test_file, pitfalls
from pragmatic_arch.analyzers.tests_shape.classify import classify, count_cases, header
from pragmatic_arch.analyzers.tests_shape.shape import (
    SHAPES,
    composition,
    process_coverage,
    shape_of,
)
from pragmatic_arch.analyzers.tests_shape.signals import EXTENSION_FAMILY, LABELS

_SEGMENTS = st.sampled_from(
    ["tests", "test", "e2e", "unit", "integration", "src", "Ordering.UnitTests", "__tests__",
     "src/test/java", "cypress", "perf", "ArchTests", "smoke", "app", "spec", "k6", "it"]
)  # fmt: skip
_NAMES = st.sampled_from(
    ["test_a", "a_test", "a.test", "a.spec", "app.e2e-spec", "OrderTests", "OrderIT", "conftest",
     "locustfile", "LoadSimulation", "main", "a.cy", "types.d"]
)  # fmt: skip
_EXTENSIONS = st.sampled_from([*EXTENSION_FAMILY, ".md", ".txt", ""])
_SNIPPETS = st.sampled_from(
    ["def test_a(): pass\n", "it('x', f)\n", "@Test void a(){}\n", "[Fact] void A(){}\n",
     "@pytest.mark.integration\n", "from playwright.sync_api import Page\n", "import fakeredis\n",
     "@pytest.mark.flaky\n", "retries: 2\n", '"""Smoke tests."""\n', "Scenario: x\n",
     "from locust import HttpUser\n", "import com.tngtech.archunit.core;\n", ":memory:\n",
     "@pytest.mark.parametrize('x', [1, 2])\n", "test.describe.serial(\n", "xit('a', f)\n"]
)  # fmt: skip
_paths = st.builds(
    lambda dirs, name, ext: "/".join([*dirs, name + ext]),
    st.lists(_SEGMENTS, max_size=4),
    _NAMES,
    _EXTENSIONS,
)
_texts = st.one_of(
    st.text(max_size=400),
    st.lists(st.one_of(_SNIPPETS, st.text(max_size=40)), max_size=12).map("".join),
)
_counts = st.integers(min_value=0, max_value=10_000)


@given(path=_paths, text=_texts)
def test_classification_is_total(path: str, text: str) -> None:
    verdict = classify(path, text)
    assert verdict.label in LABELS
    assert classify_test_file(path, text) == verdict.label
    if verdict.label == "not-a-test":
        assert verdict.cases == 0
    else:
        assert verdict.cases >= 1
        assert verdict.tier in {0, 1, 2, 3, 4}


@given(path=st.text(max_size=80), text=st.text(max_size=300))
def test_classification_never_crashes_on_arbitrary_input(path: str, text: str) -> None:
    assert classify_test_file(path, text) in LABELS


@given(path=_paths, text=_texts, prod=st.sets(st.sampled_from(["postgres", "sqlite", "redis"])))
def test_pitfalls_never_crash_and_are_sorted(path: str, text: str, prod: set[str]) -> None:
    found = pitfalls(path, text, prod_dbs=frozenset(prod))
    assert all(f.rule_id in {"TST-FLAKY-MARKER", "TST-FAKE-INFRA"} for f in found)
    lines = [f.location.line or 0 for f in found if f.location]
    assert lines == sorted(lines)


@given(family=st.sampled_from(sorted(set(EXTENSION_FAMILY.values()))), text=_texts)
def test_case_counts_are_non_negative(family: str, text: str) -> None:
    assert count_cases(family, text) >= 0


@given(text=st.text(max_size=3000))
def test_header_is_bounded_lowercase(text: str) -> None:
    head = header(text)
    assert head == head.lower()
    assert len(head) <= 1500


@given(unit=_counts, integration=_counts, e2e=_counts)
def test_shape_label_is_consistent_with_count_ordering(
    unit: int, integration: int, e2e: int
) -> None:
    label = composition(unit, integration, e2e)
    assert label in SHAPES
    expected_order = {
        "none": unit == integration == e2e == 0,
        "unit-only": unit > 0 and integration == e2e == 0,
        "integration-only": integration > 0 and unit == e2e == 0,
        "inverted": e2e > unit and e2e > integration,
        "diamond": integration >= max(unit, e2e) and integration > 0,
        "pyramid": unit > integration and unit >= e2e,
        "hourglass": unit > integration and unit >= e2e > 1.5 * integration,
    }
    assert expected_order[label]


@given(unit=_counts, integration=_counts, e2e=_counts, minimum=st.integers(1, 50))
def test_shape_of_only_adds_the_sample_check(
    unit: int, integration: int, e2e: int, minimum: int
) -> None:
    total = unit + integration + e2e
    label = shape_of(unit, integration, e2e, min_cases=minimum)
    if total == 0:
        assert label == "none"
    elif total < minimum:
        assert label == "insufficient-data"
    else:
        assert label == composition(unit, integration, e2e)


@given(
    processes=st.lists(st.text(max_size=30), max_size=8),
    titles=st.dictionaries(st.text(max_size=20), st.text(max_size=60), max_size=4),
)
def test_process_coverage_partitions_the_input(
    processes: list[str], titles: dict[str, str]
) -> None:
    result = process_coverage(processes, titles)
    assert sorted(result["covered"] + result["missing"]) == sorted(processes)

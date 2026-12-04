"""Deterministic eval gates (R4 §1): families, true negatives, runtime, stage, ratchet.

One session-scoped run reviews every example (``evals.run.run_all``) and writes
``evals/results/latest.{json,md}``; each test checks one gate. A family gate is marked
``xfail`` only when an analyzer its static truths need does not exist yet; thresholds come
from ``evals/category_map.yaml`` and are never lowered here.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from evals.match import load_category_map
from evals.run import (
    Gate,
    evaluate_gates,
    load_baseline,
    run_all,
    sample_keys,
    write_results,
)

CMAP = load_category_map()
PROJECTS = sorted(sample_keys(CMAP))
FAMILIES = sorted(CMAP.families)


@pytest.fixture(scope="session")
def summary(tmp_path_factory: pytest.TempPathFactory) -> Mapping[str, object]:
    data = run_all(tmp_path_factory.mktemp("evals"))
    write_results(data)
    return data


@pytest.fixture(scope="session")
def gates(summary: Mapping[str, object]) -> dict[str, Gate]:
    return {g.name: g for g in evaluate_gates(summary, load_baseline())}


def _check(gate: Gate | None) -> None:
    if gate is None:
        pytest.skip("gate not applicable")
    if not gate.passed and gate.xfail:
        pytest.xfail(gate.xfail)
    assert gate.passed, f"{gate.name}: {gate.detail}"


@pytest.mark.parametrize("family", FAMILIES)
def test_family_gate(family: str, summary: Mapping[str, object], gates: dict[str, Gate]) -> None:
    fam = summary["families"].get(family, {})  # type: ignore[attr-defined]
    if not fam.get("gated"):
        pytest.skip(f"{family}: fewer than {CMAP.min_items} static truths (report only)")
    _check(gates.get(f"family:{family}"))


@pytest.mark.parametrize("project", PROJECTS)
def test_no_crash(project: str, gates: dict[str, Gate]) -> None:
    _check(gates.get(f"no-crash:{project}"))


@pytest.mark.parametrize("project", PROJECTS)
def test_zero_true_negative_violations(project: str, gates: dict[str, Gate]) -> None:
    _check(gates.get(f"true-negatives:{project}"))


@pytest.mark.parametrize("project", PROJECTS)
def test_runtime_within_budget(project: str, gates: dict[str, Gate]) -> None:
    _check(gates.get(f"runtime:{project}"))


@pytest.mark.parametrize("project", PROJECTS)
def test_stage_matches_exactly(project: str, gates: dict[str, Gate]) -> None:
    _check(gates.get(f"stage:{project}"))


@pytest.mark.parametrize("project", PROJECTS)
def test_test_shape_label(project: str, gates: dict[str, Gate]) -> None:
    _check(gates.get(f"test-shape:{project}"))


def test_ratchet_no_regressions(gates: dict[str, Gate]) -> None:
    _check(gates.get("ratchet"))


def test_every_family_threshold_is_the_r4_number() -> None:
    # Guards against silent weakening: the R4 §1 table, verbatim.
    r4 = {
        "exposed-secret": (1.00, 0.95, 0.95),
        "injection": (0.90, 0.85, 0.85),
        "security-static": (0.60, 0.50, 0.70),
        "security-config": (0.60, 0.50, 0.70),
        "structure": (0.90, 0.90, 0.90),
        "distribution": (0.85, 0.75, 0.80),
        "release-process": (1.00, 0.90, 0.90),
        "testing": (0.80, 0.80, 0.80),
    }
    got = {
        name: (fam.recall_high, fam.recall_all, fam.precision)
        for name, fam in CMAP.families.items()
    }
    assert got == r4
    assert CMAP.min_items == 5

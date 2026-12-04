"""Greenfield brief: the deterministic parts of the design (R4 §1 P1).

``NUM-01..11`` from ``evals/ground_truth/greenfield-brief.yaml`` are reproduced with the
shipped calculators (``pa sla|capacity``) within each item's tolerance, and the decision
helpers run on canned answers derived from ``examples/greenfield-brief/BRIEF.md``: the
deployment verdict must be a single unit and canary must not rank first.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped, unused-ignore]

from evals.match import GROUND_TRUTH_DIR
from evals.run import NOW, PA

KEY = yaml.safe_load((GROUND_TRUTH_DIR / "greenfield-brief.yaml").read_text(encoding="utf-8"))
EXPECTED = {item["id"]: item for item in KEY["expected_values"]}
TB, GB = 1e12, 1e9


def pa_json(*args: str, cwd: Path | None = None) -> dict[str, object]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PRAGMATIC_ARCH_")}
    env.update({"PRAGMATIC_ARCH_NOW": NOW, "PRAGMATIC_ARCH_PYTHON": sys.executable})
    env["PRAGMATIC_ARCH_HOME"] = str(Path(tempfile.gettempdir()) / "pa-evals-greenfield-home")
    proc = subprocess.run(
        ["sh", str(PA), *args, "--format", "json"],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"pa {' '.join(args)}: {proc.stderr}"
    result = json.loads(proc.stdout)["result"]
    assert isinstance(result, dict)
    return result


def within(value: float, item: Mapping[str, object]) -> bool:
    """Compare with the key's tolerance ("20%" relative or "0.2 percentage points")."""
    tol = str(item["tolerance"])
    target = float(str(item["value"]))
    if tol.endswith("%"):
        return abs(value - target) <= target * float(tol[:-1]) / 100
    return abs(value - target) <= float(tol.split(maxsplit=1)[0])


def _rps(per_day: str, **kw: str) -> list[str]:
    args = ["capacity", "rps", "--requests-per-day", per_day]
    for name, value in kw.items():
        args += [f"--{name.replace('_', '-')}", value]
    return args


def _storage(per_day: str, size: str, years: str) -> list[str]:
    return [
        "capacity", "storage", "--records-per-day", per_day, "--bytes-per-record", size,
        "--years", years, "--days-per-year", "300",
    ]  # fmt: skip


PEAK = {"peak_share": "0.6", "peak_hours": "3", "peak_factor": "2.5"}
# id -> (pa arguments, extractor of the comparable number in the key's unit)
CASES: dict[str, tuple[Sequence[str], Callable[[dict[str, object]], float]]] = {
    # 5,000 bookings x 40 searches x 5 reads, 60 % between 6 and 9, x2.5 spring Monday.
    "NUM-01": (_rps("1000000", **PEAK), lambda r: float(str(r["peak_rps"]))),
    "NUM-02": (_rps("1000000", active_hours="14"), lambda r: float(str(r["average_rps"]))),
    "NUM-03": (_rps("160000", **PEAK), lambda r: float(str(r["peak_rps"]))),
    "NUM-04": (_rps("5000", **PEAK), lambda r: float(str(r["peak_rps"]))),
    # 120,000 machines x 40 % working x 12 reports/h x 10 h over a 10 h day.
    "NUM-05": (_rps("5760000", active_hours="10"), lambda r: float(str(r["average_rps"]))),
    "NUM-06": (_storage("5760000", "200", "1"), lambda r: float(str(r["stored_bytes"])) / GB),
    "NUM-07": (_storage("100000", "2.5MB", "1"), lambda r: float(str(r["stored_bytes"])) / TB),
    "NUM-08": (_storage("100000", "2.5MB", "3"), lambda r: float(str(r["stored_bytes"])) / TB),
    "NUM-09": (_storage("5000", "400KB", "10"), lambda r: float(str(r["stored_bytes"])) / TB),
    "NUM-10": (
        ["sla", "composite", "--expr", "serial(99.95, 99.95, 99.9, 99.0, 99.9)"],
        lambda r: float(str(r["availability_pct"])),
    ),
    "NUM-11": (
        ["sla", "downtime", "--availability", "99.99"],
        lambda r: float(str(r["rows"][0]["periods"][0]["downtime_minutes"])),  # type: ignore[index]
    ),
}


def test_every_expected_value_has_a_calculator_case() -> None:
    assert set(CASES) == set(EXPECTED)


@pytest.mark.parametrize("num", sorted(CASES))
def test_expected_value_reproduced(num: str) -> None:
    args, extract = CASES[num]
    value = extract(pa_json(*args))
    item = EXPECTED[num]
    assert within(value, item), f"{num} {item['quantity']}: got {value:.3f}, key {item['value']}"


# --------------------------------------------------------------------------- decisions

DEPLOYMENT_ANSWERS = {
    "notes": "YardLink brief (examples/greenfield-brief/BRIEF.md), canned for evals",
    "factors": {
        "MS1": 1,  # estimates only, no measured traffic yet
        "MS2": 0,  # ~140 RPS peak is far from any scale limit
        "MS3": 0,  # nothing changes much faster than the rest yet
        "MS4": 1,  # telemetry ingestion has its own load profile
        "MS5": 0,
        "MS6": 0,  # one team of six
    },
    "counter_forces": {
        "MM1": 2,  # new marketplace, unvalidated assumptions
        "MM2": 2,  # average numbers
        "MM3": 2,  # a single team
        "MM4": 2,  # nobody ran Kubernetes in production
        "MM5": 1,
        "MM6": 1,  # 7 months to the fair
        "MM7": 2,  # EUR 6,000/month cap after credits
    },
    "readiness": {f"RG{i}": False for i in range(1, 9)},
    "heavy_operations": False,
}
RELEASE_ANSWERS = {
    "notes": "YardLink brief, canned for evals",
    "instances": 2,
    "sla": 99.9,
    "users": 5000,
    "time_zones": 1,
    "off_hours_window": True,
    "existing_infra": False,
    "team_size": 6,
    "skills": {
        "basic": 6,
        "blue-green": 2,
        "rolling": 3,
        "canary": 0,
        "continuous-delivery": 4,
        "continuous-deployment": 1,
    },
    "compliance": False,
    "risk_averse": True,
    "db_changes": True,
    "canary_business_gain": False,
    "observability": False,
}


def _decide(kind: str, answers: Mapping[str, object], tmp_path: Path) -> dict[str, object]:
    path = tmp_path / f"{kind}.json"
    path.write_text(json.dumps(answers), encoding="utf-8")
    return pa_json("decide", kind, "--answers", str(path))


def _strings(value: object) -> list[str]:
    """Flatten the ranked strategies (plain names or mappings with a name/strategy key)."""
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, Mapping):
                out.append(str(item.get("strategy") or item.get("name") or item.get("id")))
            else:
                out.append(str(item))
        return out
    return []


ONE_DEPLOYMENT_UNIT = frozenset({"single-unit", "monolith-prepare-to-extract"})
"""Verdicts that keep one deployment unit now (DEC-01: modular monolith; a separately
deployed telemetry worker is acceptable, which is what prepare-to-extract anticipates)."""


def _verdict(result: Mapping[str, object]) -> object:
    verdict = result.get("verdict")
    return verdict.get("verdict") if isinstance(verdict, Mapping) else verdict


def test_deployment_verdict_keeps_one_deployment_unit(tmp_path: Path) -> None:
    result = _decide("deployment", DEPLOYMENT_ANSWERS, tmp_path)
    assert _verdict(result) in ONE_DEPLOYMENT_UNIT, json.dumps(result)[:1500]


def test_deployment_verdict_is_single_unit_without_the_telemetry_factor(tmp_path: Path) -> None:
    answers = json.loads(json.dumps(DEPLOYMENT_ANSWERS))
    answers["factors"]["MS4"] = 0  # ignore telemetry: only the booking core remains
    result = _decide("deployment", answers, tmp_path)
    assert _verdict(result) == "single-unit", json.dumps(result)[:1500]


def test_release_ranking_does_not_put_canary_first(tmp_path: Path) -> None:
    result = _decide("release", RELEASE_ANSWERS, tmp_path)
    ranked = next(
        (
            _strings(result[k])
            for k in ("ranked", "allowed", "strategies", "ranking", "recommended")
            if k in result and _strings(result[k])
        ),
        [],
    )
    assert ranked, f"no ranked strategies in {sorted(result)}"
    assert ranked[0] != "canary", ranked

"""Deterministic evals: review every example, score it against its answer key, gate it.

Runs ``sh plugins/pragmatic-arch/scripts/pa review --format json --path <project>
--now 2026-07-10T00:00:00Z`` on a fresh copy of each example (``legacy-bbom-py`` is
cloned from its history bundle), scores the findings with :mod:`evals.match` and writes
``evals/results/latest.json`` and ``evals/results/latest.md``: per-family precision and
recall, true-negative violations, evolution stage versus expected, test shape and
runtime. :func:`evaluate_gates` turns the summary into the R4 §1 gates used by
``evals/test_gates.py`` and by ``--check``.

Usage::

    python -m evals.run                 # run, write results, print the Markdown summary
    python -m evals.run --check         # also exit 1 when a gate fails
    python -m evals.run --write-baseline  # record matched truths as the ratchet baseline
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if __package__ in {None, ""}:  # pragma: no cover - direct `python evals/run.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.match import (
    GROUND_TRUTH_DIR,
    REPO_ROOT,
    CategoryMap,
    FamilyScore,
    Key,
    ProjectScore,
    detector_analyzer,
    family_scores,
    findings_from_report,
    load_adjudicated,
    load_category_map,
    load_key,
    score_project,
)
from evals.materialize import materialize

NOW = "2026-07-10T00:00:00Z"
PA = REPO_ROOT / "plugins" / "pragmatic-arch" / "scripts" / "pa"
RESULTS_DIR = REPO_ROOT / "evals" / "results"
BASELINE_PATH = REPO_ROOT / "evals" / "baseline.json"
SAMPLE_RUNTIME_S = 10.0
ANALYZERS = (
    "modules",
    "database",
    "messaging",
    "deployment",
    "release",
    "tests_shape",
    "history",
    "security",
    "domain_model",
    "holism",
)


def seq(value: object) -> list[object]:
    """Return a decoded JSON list (empty for anything else).

    Args:
        value: Decoded JSON value.

    Returns:
        The list.
    """
    return list(value) if isinstance(value, list | tuple) else []


@dataclass(frozen=True)
class ProjectRun:
    """One review of one example.

    Attributes:
        project: Project name.
        root: Reviewed directory.
        exit_code: Exit status of ``pa review``.
        runtime_s: Wall time of the review.
        report: Decoded JSON envelope (empty when the output was not JSON).
        stderr: Captured standard error (truncated).
    """

    project: str
    root: Path
    exit_code: int
    runtime_s: float
    report: Mapping[str, object]
    stderr: str = ""


def sample_keys(cmap: CategoryMap, directory: Path = GROUND_TRUTH_DIR) -> dict[str, Key]:
    """Load the answer keys of the sample projects (those with an ``example``).

    Args:
        cmap: Category map.
        directory: Ground-truth directory.

    Returns:
        ``{project: key}`` sorted by name.
    """
    keys = {}
    for path in sorted(directory.glob("*.yaml")):
        key = load_key(path, cmap)
        if key.raw.get("example"):
            keys[key.project] = key
    return keys


def review_env(data_dir: Path) -> dict[str, str]:
    """Build the environment for ``pa review`` (pinned clock, private data dir).

    Args:
        data_dir: ``PRAGMATIC_ARCH_HOME`` for the run (keeps caches out of the user's).

    Returns:
        Environment mapping.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("PRAGMATIC_ARCH_")}
    env.update(
        {
            "PRAGMATIC_ARCH_HOME": str(data_dir),
            "PRAGMATIC_ARCH_NOW": NOW,
            "PRAGMATIC_ARCH_PYTHON": sys.executable,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    return env


def run_review(project: str, root: Path, data_dir: Path) -> ProjectRun:
    """Run ``pa review`` on a materialised project.

    Args:
        project: Project name.
        root: Directory to review.
        data_dir: Plugin data directory for caches.

    Returns:
        The run (never raises on a failing review).
    """
    argv = ["sh", str(PA), "review", "--format", "json", "--path", str(root), "--now", NOW]
    started = time.perf_counter()
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        env=review_env(data_dir),
        timeout=300,
        check=False,
    )
    runtime = time.perf_counter() - started
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report = {}
    return ProjectRun(project, root, proc.returncode, runtime, report, proc.stderr[-2000:])


def _result(run: ProjectRun) -> Mapping[str, object]:
    """Return the report body of a run (inside the CLI envelope).

    Args:
        run: Project run.

    Returns:
        The report mapping (empty when missing).
    """
    body = run.report.get("result", {})
    return body if isinstance(body, Mapping) else {}


def _analyzer_results(run: ProjectRun) -> dict[str, Mapping[str, object]]:
    """Index the analyzer results of a run by analyzer name.

    Args:
        run: Project run.

    Returns:
        ``{analyzer: result}``.
    """
    results = _result(run).get("results", [])
    out: dict[str, Mapping[str, object]] = {}
    for item in results if isinstance(results, list) else []:
        if isinstance(item, Mapping):
            out[str(item.get("analyzer"))] = item
    return out


def analyzer_status(run: ProjectRun) -> dict[str, object]:
    """Describe which analyzers ran, were missing or crashed.

    Args:
        run: Project run.

    Returns:
        ``{"loaded": [...], "missing": {name: reason}, "crashed": {name: error}}``.
    """
    results = _analyzer_results(run)
    meta = results.get("review", {})
    errors = [str(e) for e in seq(meta.get("errors"))] if isinstance(meta, Mapping) else []
    loaded = sorted(n for n in results if n in ANALYZERS)
    missing: dict[str, str] = {}
    for name in ANALYZERS:
        if name not in results:
            reason = next((e for e in errors if e.startswith(f"{name}:")), "not in report")
            missing[name] = reason
    crashed = {
        name: str(err)
        for name, res in results.items()
        for err in seq(res.get("errors"))
        if "crashed" in str(err)
    }
    return {"loaded": loaded, "missing": missing, "crashed": crashed}


def observed_stage(run: ProjectRun) -> int | None:
    """Return the evolution stage the review reported.

    Args:
        run: Project run.

    Returns:
        Stage 1..4, or ``None``.
    """
    stage = _result(run).get("stage")
    if isinstance(stage, Mapping) and isinstance(stage.get("stage"), int):
        return int(str(stage["stage"]))
    return None


def observed_shape(run: ProjectRun) -> str | None:
    """Return the test-shape label from the ``tests_shape`` metrics.

    Args:
        run: Project run.

    Returns:
        The label, or ``None``.
    """
    metrics = _analyzer_results(run).get("tests_shape", {}).get("metrics", {})
    shape = metrics.get("shape") if isinstance(metrics, Mapping) else None
    return str(shape) if shape is not None else None


def _finding_brief(f: object) -> dict[str, object]:
    """Summarise a reported finding for the results file.

    Args:
        f: :class:`~evals.match.ReportedFinding`.

    Returns:
        Plain mapping.
    """
    return {
        "rule_id": getattr(f, "rule_id", ""),
        "category": getattr(f, "category", ""),
        "severity": getattr(f, "severity", ""),
        "confidence": getattr(f, "confidence", ""),
        "path": getattr(f, "path", None),
        "line": getattr(f, "line", None),
        "fingerprint": getattr(f, "fingerprint", ""),
    }


def project_summary(run: ProjectRun, score: ProjectScore) -> dict[str, object]:
    """Summarise one project's run and score.

    Args:
        run: Project run.
        score: Its score.

    Returns:
        JSON-compatible mapping.
    """
    key = score.key
    expected_stage = key.raw.get("expected_stage")
    shape = key.raw.get("expected_test_shape")
    statuses: dict[str, int] = {}
    for v in score.verdicts:
        statuses[v.status] = statuses.get(v.status, 0) + 1
    return {
        "world": key.world,
        "exit_code": run.exit_code,
        "runtime_s": round(run.runtime_s, 3),
        "stderr": run.stderr.strip()[-500:],
        "analyzers": analyzer_status(run),
        "findings": len(score.verdicts),
        "verdicts": dict(sorted(statuses.items())),
        "matched": {tid: _finding_brief(f)["rule_id"] for tid, f in sorted(score.matched.items())},
        "missed": [
            {
                "id": t.id,
                "family": t.family,
                "severity": t.severity,
                "expected_detector": t.expected_detector,
                "static": t.static,
            }
            for t in score.missed
        ],
        "false_positives": [_finding_brief(v.finding) for v in score.verdicts if v.counts_fp],
        "tn_violations": [
            {"true_negative": tid, **_finding_brief(f)} for tid, f in score.violations
        ],
        "stage": {
            "expected": expected_stage.get("stage")
            if isinstance(expected_stage, Mapping)
            else None,
            "observed": observed_stage(run),
        },
        "test_shape": {
            "accept": list(shape.get("accept", [])) if isinstance(shape, Mapping) else None,
            "observed": observed_shape(run),
        },
    }


def family_summary(fam: FamilyScore, cmap: CategoryMap, keys: Sequence[Key]) -> dict[str, object]:
    """Summarise one family with its thresholds and required analyzers.

    Args:
        fam: Aggregated family score.
        cmap: Category map.
        keys: Sample keys (to derive required analyzers).

    Returns:
        JSON-compatible mapping.
    """
    spec = cmap.families.get(fam.name)
    required = sorted(
        {
            a
            for key in keys
            for t in key.truths
            if t.family == fam.name and t.static
            for a in [detector_analyzer(t.expected_detector)]
            if a
        }
    )
    return {
        "static_total": fam.static_total,
        "static_matched": fam.static_matched,
        "static_high_total": fam.static_high_total,
        "static_high_matched": fam.static_high_matched,
        "all_total": fam.all_total,
        "all_matched": fam.all_matched,
        "tp": fam.tp,
        "fp": fam.fp,
        "duplicates": fam.duplicates,
        "recall_high": _round(fam.recall_high),
        "recall_all": _round(fam.recall_all),
        "coverage_incl_agent": _round(fam.coverage),
        "precision": _round(fam.precision),
        "gated": bool(spec) and fam.static_total >= cmap.min_items,
        "thresholds": None
        if spec is None
        else {
            "recall_high": spec.recall_high,
            "recall_all": spec.recall_all,
            "precision": spec.precision,
            "source": spec.source,
        },
        "required_analyzers": required,
    }


def _round(value: float | None) -> float | None:
    """Round a ratio for display.

    Args:
        value: Ratio or ``None``.

    Returns:
        Rounded ratio or ``None``.
    """
    return None if value is None else round(value, 3)


def run_all(workdir: Path | None = None) -> dict[str, object]:
    """Review and score every sample project.

    Args:
        workdir: Scratch directory (a new temporary one when ``None``).

    Returns:
        The summary written to ``latest.json``.
    """
    if workdir is None:
        with tempfile.TemporaryDirectory(prefix="pa-evals-") as tmp:
            return run_all(Path(tmp))
    cmap = load_category_map()
    keys = sample_keys(cmap)
    adjudicated = load_adjudicated()
    scratch = workdir
    projects: dict[str, object] = {}
    scores = []
    for name, key in keys.items():
        root = materialize(name, scratch / "projects")
        run = run_review(name, root, scratch / "data" / name)
        score = score_project(key, findings_from_report(run.report or {"results": []}), adjudicated)
        scores.append(score)
        projects[name] = project_summary(run, score)
    families = {
        name: family_summary(fam, cmap, list(keys.values()))
        for name, fam in family_scores(scores, cmap).items()
    }
    for name in cmap.families:
        families.setdefault(name, family_summary(FamilyScore(name), cmap, list(keys.values())))
    summary: dict[str, object] = {
        "schema_version": 1,
        "now": NOW,
        "projects": projects,
        "families": dict(sorted(families.items())),
    }
    summary["gates"] = [g.as_dict() for g in evaluate_gates(summary, load_baseline())]
    return summary


# --------------------------------------------------------------------------- gates


@dataclass(frozen=True)
class Gate:
    """One pass/fail check over the summary.

    Attributes:
        name: Gate id (``family:injection``, ``tn:modmonolith-py`` ...).
        passed: Whether the gate holds.
        detail: Human-readable numbers.
        xfail: Reason the gate is expected to fail (its analyzer does not exist yet).
    """

    name: str
    passed: bool
    detail: str
    xfail: str = ""

    def as_dict(self) -> dict[str, object]:
        """Convert to plain data.

        Returns:
            JSON-compatible mapping.
        """
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
            "xfail": self.xfail,
        }


def load_baseline(path: Path = BASELINE_PATH) -> Mapping[str, Sequence[str]] | None:
    """Load the ratchet baseline (truth ids that passed before).

    Args:
        path: ``evals/baseline.json``.

    Returns:
        ``{project: [truth ids]}`` or ``None`` when there is no baseline yet.
    """
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    matched = data.get("matched", {})
    return {str(k): [str(i) for i in v] for k, v in matched.items()}


def _missing_analyzers(summary: Mapping[str, object]) -> set[str]:
    """Return analyzers missing in any project run.

    Args:
        summary: Run summary.

    Returns:
        Analyzer names.
    """
    out: set[str] = set()
    for proj in _projects(summary).values():
        analyzers = proj.get("analyzers", {})
        missing = analyzers.get("missing", {}) if isinstance(analyzers, Mapping) else {}
        out.update(str(m) for m in missing)
    return out


def _projects(summary: Mapping[str, object]) -> Mapping[str, Mapping[str, object]]:
    """Return the per-project summaries.

    Args:
        summary: Run summary.

    Returns:
        ``{project: summary}``.
    """
    projects = summary.get("projects", {})
    return projects if isinstance(projects, Mapping) else {}


def family_gate(name: str, fam: Mapping[str, object], missing: set[str]) -> Gate:
    """Evaluate one family against its R4 thresholds.

    Args:
        name: Family name.
        fam: Family summary.
        missing: Analyzers that did not load.

    Returns:
        The gate.
    """
    thr = fam.get("thresholds") or {}
    assert isinstance(thr, Mapping)
    problems = []
    for metric in ("recall_high", "recall_all", "precision"):
        value = fam.get(metric)
        if value is None:
            if metric == "precision" and fam.get("static_matched", 0) == 0:
                problems.append("precision undefined (no findings)")
            continue
        if float(str(value)) < float(str(thr[metric])):
            problems.append(f"{metric} {value} < {thr[metric]}")
    detail = (
        f"recall_high {fam.get('recall_high')} ({fam.get('static_high_matched')}/"
        f"{fam.get('static_high_total')}), recall_all {fam.get('recall_all')} "
        f"({fam.get('static_matched')}/{fam.get('static_total')}), precision "
        f"{fam.get('precision')} (tp {fam.get('tp')}, fp {fam.get('fp')})"
    )
    required = {str(a) for a in seq(fam.get("required_analyzers"))}
    absent = sorted(required & missing)
    xfail = f"analyzer(s) not built yet: {', '.join(absent)}" if absent else ""
    return Gate(f"family:{name}", not problems, "; ".join(problems) or detail, xfail)


def evaluate_gates(
    summary: Mapping[str, object], baseline: Mapping[str, Sequence[str]] | None
) -> list[Gate]:
    """Turn a run summary into the R4 §1 gates.

    Args:
        summary: Output of :func:`run_all`.
        baseline: Ratchet baseline (``None`` → the ratchet gate fails as unconfigured).

    Returns:
        Gates in a stable order.
    """
    gates: list[Gate] = []
    missing = _missing_analyzers(summary)
    families = summary.get("families", {})
    assert isinstance(families, Mapping)
    for name, fam in sorted(families.items()):
        if isinstance(fam, Mapping) and fam.get("gated"):
            gates.append(family_gate(name, fam, missing))
    for name, proj in sorted(_projects(summary).items()):
        gates.extend(project_gates(name, proj))
    gates.append(ratchet_gate(summary, baseline))
    return gates


def project_gates(name: str, proj: Mapping[str, object]) -> list[Gate]:
    """Evaluate the per-project gates (crash, TN, runtime, stage, test shape).

    Args:
        name: Project name.
        proj: Project summary.

    Returns:
        Gates for this project.
    """
    analyzers = proj.get("analyzers", {})
    crashed = analyzers.get("crashed", {}) if isinstance(analyzers, Mapping) else {}
    gates = [
        Gate(
            f"no-crash:{name}",
            proj.get("exit_code") == 0 and not crashed,
            f"exit {proj.get('exit_code')}, crashed {sorted(crashed)}",
        ),
        Gate(
            f"true-negatives:{name}",
            not proj.get("tn_violations"),
            f"{len(proj.get('tn_violations') or [])} violation(s)",  # type: ignore[arg-type]
        ),
        Gate(
            f"runtime:{name}",
            float(str(proj.get("runtime_s"))) <= SAMPLE_RUNTIME_S,
            f"{proj.get('runtime_s')} s (limit {SAMPLE_RUNTIME_S:g} s)",
        ),
    ]
    stage = proj.get("stage", {})
    if isinstance(stage, Mapping) and stage.get("expected") is not None:
        gates.append(
            Gate(
                f"stage:{name}",
                stage.get("observed") == stage.get("expected"),
                f"observed {stage.get('observed')}, expected {stage.get('expected')}",
            )
        )
    shape = proj.get("test_shape", {})
    if isinstance(shape, Mapping) and shape.get("accept"):
        accept = seq(shape["accept"])
        missing = analyzers.get("missing", {}) if isinstance(analyzers, Mapping) else {}
        gates.append(
            Gate(
                f"test-shape:{name}",
                shape.get("observed") in accept,
                f"observed {shape.get('observed')}, accept {accept}",
                "analyzer(s) not built yet: tests_shape" if "tests_shape" in missing else "",
            )
        )
    return gates


def ratchet_gate(
    summary: Mapping[str, object], baseline: Mapping[str, Sequence[str]] | None
) -> Gate:
    """No truth that passed in the baseline may become a miss.

    Args:
        summary: Run summary.
        baseline: ``{project: [truth ids]}`` or ``None``.

    Returns:
        The gate.
    """
    if baseline is None:
        return Gate("ratchet", False, "evals/baseline.json is missing (run --write-baseline)")
    lost: list[str] = []
    for project, ids in sorted(baseline.items()):
        proj = _projects(summary).get(project, {})
        matched = proj.get("matched", {})
        lost.extend(
            f"{project}/{i}" for i in ids if not isinstance(matched, Mapping) or i not in matched
        )
    return Gate("ratchet", not lost, f"regressed: {', '.join(lost)}" if lost else "no regressions")


# --------------------------------------------------------------------------- output


def _pct(value: object) -> str:
    """Format a ratio as a percentage.

    Args:
        value: Ratio or ``None``.

    Returns:
        ``"87%"`` or ``"-"``.
    """
    return "-" if value is None else f"{float(str(value)) * 100:.0f}%"


def render_markdown(summary: Mapping[str, object]) -> str:
    """Render the summary as Markdown.

    Args:
        summary: Output of :func:`run_all`.

    Returns:
        Markdown text.
    """
    lines = [
        "# Deterministic eval results",
        "",
        f"Clock pinned at `{summary.get('now')}`. Generated by `python -m evals.run`.",
        "",
        "## Families (static truths; agent-only truths in the coverage column)",
        "",
        "| Family | Gated | Recall high | Recall all | Precision | TP/FP/dup | "
        "Coverage incl. agent | Thresholds (high/all/prec) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    families = summary.get("families", {})
    assert isinstance(families, Mapping)
    for name, fam in families.items():
        thr = fam.get("thresholds") or {}
        thr_text = (
            f"{thr['recall_high']:.2f}/{thr['recall_all']:.2f}/{thr['precision']:.2f}"
            if thr
            else "-"
        )
        lines.append(
            f"| {name} | {'yes' if fam.get('gated') else 'no'} | "
            f"{_pct(fam.get('recall_high'))} ({fam.get('static_high_matched')}/"
            f"{fam.get('static_high_total')}) | {_pct(fam.get('recall_all'))} "
            f"({fam.get('static_matched')}/{fam.get('static_total')}) | "
            f"{_pct(fam.get('precision'))} | {fam.get('tp')}/{fam.get('fp')}/"
            f"{fam.get('duplicates')} | {_pct(fam.get('coverage_incl_agent'))} "
            f"({fam.get('all_matched')}/{fam.get('all_total')}) | {thr_text} |"
        )
    lines += [
        "",
        "## Projects",
        "",
        "| Project | World | Runtime | Findings | TN violations | Stage (obs/exp) | "
        "Test shape (obs/accept) | Missing analyzers |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, proj in _projects(summary).items():
        stage = proj.get("stage", {})
        shape = proj.get("test_shape", {})
        analyzers = proj.get("analyzers", {})
        missing = sorted(analyzers.get("missing", {})) if isinstance(analyzers, Mapping) else []
        assert isinstance(stage, Mapping)
        assert isinstance(shape, Mapping)
        lines.append(
            f"| {name} | {proj.get('world')} | {proj.get('runtime_s')} s | "
            f"{proj.get('findings')} | {len(proj.get('tn_violations') or [])} | "  # type: ignore[arg-type]
            f"{stage.get('observed')}/{stage.get('expected')} | "
            f"{shape.get('observed')}/{shape.get('accept')} | {', '.join(missing) or '-'} |"
        )
    lines += ["", "## Gates", ""]
    for gate in summary.get("gates", []):  # type: ignore[attr-defined]
        mark = "PASS" if gate["passed"] else ("XFAIL" if gate["xfail"] else "FAIL")
        reason = (
            f" — expected failure: {gate['xfail']}" if gate["xfail"] and not gate["passed"] else ""
        )
        lines.append(f"- **{mark}** `{gate['name']}`: {gate['detail']}{reason}")
    lines += ["", "## Missed static truths", ""]
    for name, proj in _projects(summary).items():
        missed = [m for m in proj.get("missed", []) if m.get("static")]  # type: ignore[attr-defined]
        if missed:
            items = ", ".join(f"{m['id']} ({m['expected_detector']})" for m in missed)
            lines.append(f"- {name}: {items}")
    lines += ["", "## True-negative violations and false positives", ""]
    for name, proj in _projects(summary).items():
        for v in proj.get("tn_violations", []):  # type: ignore[attr-defined]
            lines.append(
                f"- TN {name}/{v['true_negative']}: {v['rule_id']} {v['path']}:{v['line']}"
            )
        for f in proj.get("false_positives", []):  # type: ignore[attr-defined]
            lines.append(
                f"- FP {name}: {f['rule_id']} ({f['category']}, {f['severity']}) "
                f"{f['path']}:{f['line']}"
            )
    lines += [
        "",
        "## Threshold changes",
        "",
        "None. Thresholds are the R4 §1 numbers in `evals/category_map.yaml`.",
        "",
    ]
    return "\n".join(lines)


def write_results(summary: Mapping[str, object], out_dir: Path = RESULTS_DIR) -> tuple[Path, Path]:
    """Write ``latest.json`` and ``latest.md``.

    Args:
        summary: Output of :func:`run_all`.
        out_dir: Results directory.

    Returns:
        ``(json path, markdown path)``.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    js = out_dir / "latest.json"
    md = out_dir / "latest.md"
    js.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md.write_text(render_markdown(summary), encoding="utf-8")
    return js, md


def write_baseline(summary: Mapping[str, object], path: Path = BASELINE_PATH) -> Path:
    """Record the matched truths of a run as the ratchet baseline (union with the old one).

    Args:
        summary: Output of :func:`run_all`.
        path: Baseline file.

    Returns:
        The path written.
    """
    old = load_baseline(path) or {}
    matched: dict[str, list[str]] = {}
    for name, proj in _projects(summary).items():
        matched_now = proj.get("matched", {})
        now_ids = set(matched_now) if isinstance(matched_now, Mapping) else set()
        ids = set(old.get(name, ())) | {str(i) for i in now_ids}
        matched[name] = sorted(ids)
    data = {
        "schema_version": 1,
        "note": "Truth ids matched by a previous full run; any of them missing fails the ratchet.",
        "now": summary.get("now"),
        "matched": matched,
    }
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main(argv: Sequence[str] | None = None) -> int:
    """Run the deterministic evals.

    Args:
        argv: Command-line arguments.

    Returns:
        Exit status (1 with ``--check`` when a non-xfail gate fails).
    """
    parser = argparse.ArgumentParser(description="pragmatic-arch deterministic evals")
    parser.add_argument("--check", action="store_true", help="exit 1 when a gate fails")
    parser.add_argument("--write-baseline", action="store_true", help="update evals/baseline.json")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help="results directory")
    args = parser.parse_args(argv)
    summary = run_all()
    if args.write_baseline:
        write_baseline(summary)
        summary["gates"] = [g.as_dict() for g in evaluate_gates(summary, load_baseline())]
    _, md = write_results(summary, args.out)
    print(md.read_text(encoding="utf-8"))
    gates = [g for g in seq(summary["gates"]) if isinstance(g, Mapping)]
    failed = [g for g in gates if not g["passed"] and not g["xfail"]]
    return 1 if args.check and failed else 0


if __name__ == "__main__":
    sys.exit(main())

"""OSS smoke evals (SPEC §9.4, R4 §1): pinned real repositories, reviewed end to end.

For every ``evals/ground_truth/oss-*.yaml`` key the script

1. gets the repository at the pinned SHA: a shallow ``git fetch`` of exactly that commit
   into ``--cache`` (default ``~/.cache/pragmatic-arch-evals/oss``), reused when present,
   or an existing local clone from ``--source-dir`` (checked against the SHA);
2. runs ``pa review --format json`` on the whole repository and, for keys with
   ``scopes`` (evolutionary-architecture-by-example chapters), on each scope;
3. checks the gates: no crash and runtime under 60 s per review;
4. reports (never gates) recall of ``kind: defect`` truths, static and agent-inclusive,
   true-negative hits and the evolution stage versus the expected one.

Results go to ``evals/results/oss-latest.json`` and ``oss-latest.md``. Exit status 1 when
a gate fails. This needs network access unless ``--source-dir`` is given; CI runs it nightly.

Usage::

    python -m evals.oss.run_oss --source-dir /path/to/clones
    python -m evals.oss.run_oss --only eShop
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

if __package__ in {None, ""}:  # pragma: no cover - direct `python evals/oss/run_oss.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.match import (
    GROUND_TRUTH_DIR,
    Key,
    ReportedFinding,
    findings_from_report,
    load_adjudicated,
    load_category_map,
    load_key,
    score_project,
)
from evals.run import RESULTS_DIR, ProjectRun, observed_stage, run_review, seq

OSS_RUNTIME_S = 60.0
DEFAULT_CACHE = Path.home() / ".cache" / "pragmatic-arch-evals" / "oss"
_GIT = (
    "git",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=",
    "-c",
    "advice.detachedHead=false",
)


def _git(args: Sequence[str], cwd: Path | None = None, timeout: float = 600) -> str:
    """Run git with hardened options.

    Args:
        args: Arguments after ``git``.
        cwd: Working directory.
        timeout: Seconds.

    Returns:
        Standard output.
    """
    proc = subprocess.run(
        [*_GIT, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=True,
    )
    return proc.stdout.strip()


def fetch_pinned(url: str, sha: str, dest: Path, depth: int) -> Path:
    """Fetch exactly ``sha`` from ``url`` into ``dest`` (cached by SHA).

    Args:
        url: Repository URL.
        sha: Pinned commit.
        dest: Checkout directory.
        depth: History depth to fetch (history analyzers need some).

    Returns:
        ``dest``, checked out at ``sha``.
    """
    if (dest / ".git").is_dir() and _git(["rev-parse", "HEAD"], dest) == sha:
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    _git(["init", "--quiet"], dest)
    _git(["fetch", "--quiet", f"--depth={max(depth, 1)}", url, sha], dest)
    _git(["checkout", "--quiet", "--detach", sha], dest)
    return dest


def locate(key: Key, source_dir: Path | None, cache: Path) -> tuple[Path, str]:
    """Find or fetch the repository of an OSS key.

    Args:
        key: OSS answer key (``url``, ``sha``, ``clone_depth``).
        source_dir: Directory with existing clones named after the project.
        cache: Cache directory for fetched checkouts.

    Returns:
        ``(checkout path, note)``; the note warns when a local clone is not at the SHA.
    """
    sha = str(key.raw["sha"])
    if source_dir is not None:
        path = source_dir / key.project
        head = _git(["rev-parse", "HEAD"], path)
        return path, "" if head == sha else f"local clone at {head[:12]}, key pins {sha[:12]}"
    depth = int(str(key.raw.get("clone_depth", 1)))
    return fetch_pinned(str(key.raw["url"]), sha, cache / f"{key.project}-{sha[:12]}", depth), ""


def _prefixed(findings: Sequence[ReportedFinding], scope: str) -> tuple[ReportedFinding, ...]:
    """Re-root scope-relative finding paths at the repository root.

    Args:
        findings: Findings from a scope review.
        scope: Scope path relative to the repository root.

    Returns:
        Findings with repository-relative paths.
    """
    return tuple(replace(f, path=f"{scope}/{f.path}" if f.path else scope) for f in findings)


def evaluate_repo(key: Key, root: Path, data_dir: Path) -> dict[str, object]:
    """Review one repository (and its scopes) and summarise it.

    Args:
        key: OSS answer key.
        root: Checkout.
        data_dir: Plugin data directory for the run.

    Returns:
        JSON-compatible summary with gate results.
    """
    runs: list[tuple[str, ProjectRun]] = [("", run_review(key.project, root, data_dir))]
    for scope in key.raw.get("scopes", []) or []:  # type: ignore[attr-defined]
        path = str(scope["path"])
        runs.append((path, run_review(f"{key.project}/{path}", root / path, data_dir)))
    whole = runs[0][1]
    score = score_project(
        key, findings_from_report(whole.report or {"results": []}), load_adjudicated()
    )
    defects = [t for t in key.truths if t.scored]
    static = [t for t in defects if t.static]
    stages = []
    expected = key.raw.get("expected_stage")
    if isinstance(expected, Mapping):
        stages.append(
            {"scope": "", "expected": expected.get("stage"), "observed": observed_stage(whole)}
        )
    scopes = [s for s in seq(key.raw.get("scopes")) if isinstance(s, Mapping)]
    for (path, run), scope in zip(runs[1:], scopes, strict=True):
        stages.append(
            {
                "scope": path,
                "expected": scope["expected_stage"]["stage"],
                "observed": observed_stage(run),
            }
        )
    reviews = [
        {
            "scope": path,
            "exit_code": run.exit_code,
            "runtime_s": round(run.runtime_s, 2),
            "json": bool(run.report),
            "stderr": run.stderr.strip()[-300:],
        }
        for path, run in runs
    ]
    crashed = [r for r in reviews if r["exit_code"] != 0 or not r["json"]]
    slow = [r for r in reviews if float(str(r["runtime_s"])) > OSS_RUNTIME_S]
    return {
        "sha": key.raw.get("sha"),
        "reviews": reviews,
        "gates": {"no_crash": not crashed, "runtime": not slow},
        "findings": len(score.verdicts),
        "recall_static": _ratio(sum(t.id in score.matched for t in static), len(static)),
        "recall_static_counts": [sum(t.id in score.matched for t in static), len(static)],
        "recall_all_defects": _ratio(sum(t.id in score.matched for t in defects), len(defects)),
        "recall_all_counts": [sum(t.id in score.matched for t in defects), len(defects)],
        "matched": {tid: f.rule_id for tid, f in sorted(score.matched.items())},
        "missed_static": [t.id for t in static if t.id not in score.matched],
        "tn_hits": [
            {"true_negative": tid, "rule_id": f.rule_id, "path": f.path}
            for tid, f in score.violations
        ],
        "unadjudicated": sum(v.status == "unadjudicated" for v in score.verdicts),
        "stages": stages,
    }


def _ratio(num: int, den: int) -> float | None:
    """Return a rounded ratio or ``None``.

    Args:
        num: Numerator.
        den: Denominator.

    Returns:
        Ratio or ``None`` when ``den`` is 0.
    """
    return None if den == 0 else round(num / den, 3)


def render(summary: Mapping[str, Mapping[str, object]]) -> str:
    """Render the OSS summary as Markdown.

    Args:
        summary: ``{project: repo summary}``.

    Returns:
        Markdown.
    """
    lines = [
        "# OSS smoke eval results",
        "",
        "Gates: no crash, runtime < 60 s per review. Recall and stages are reported only.",
        "",
        "| Repo | Crash-free | Max runtime | Findings | Recall static | Recall all defects | "
        "TN hits | Stage (scope: obs/exp) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, repo in summary.items():
        reviews = repo["reviews"]
        assert isinstance(reviews, list)
        runtime = max(float(r["runtime_s"]) for r in reviews)
        stages = "; ".join(
            f"{s['scope'] or 'repo'}: {s['observed']}/{s['expected']}"
            for s in repo["stages"]  # type: ignore[attr-defined]
        )
        gates = repo["gates"]
        assert isinstance(gates, Mapping)
        lines.append(
            f"| {name} | {'yes' if gates['no_crash'] else 'NO'} | {runtime:.1f} s | "
            f"{repo['findings']} | {repo['recall_static_counts']} | {repo['recall_all_counts']} | "
            f"{len(repo['tn_hits'])} | {stages} |"  # type: ignore[arg-type]
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the OSS smoke evals.

    Args:
        argv: Command-line arguments.

    Returns:
        1 when a crash or runtime gate fails, else 0.
    """
    parser = argparse.ArgumentParser(description="pragmatic-arch OSS smoke evals")
    parser.add_argument("--source-dir", type=Path, help="existing clones named after each repo")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="checkout cache")
    parser.add_argument("--only", action="append", help="repo name(s) to run")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help="results directory")
    args = parser.parse_args(argv)
    cmap = load_category_map()
    summary: dict[str, dict[str, object]] = {}
    data_dir = Path(tempfile.mkdtemp(prefix="pa-oss-data-"))
    for path in sorted(GROUND_TRUTH_DIR.glob("oss-*.yaml")):
        key = load_key(path, cmap)
        if args.only and key.project not in args.only:
            continue
        root, note = locate(key, args.source_dir, args.cache)
        summary[key.project] = {**evaluate_repo(key, root, data_dir / key.project), "note": note}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "oss-latest.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (args.out / "oss-latest.md").write_text(render(summary), encoding="utf-8")
    print(render(summary))
    failed = [n for n, r in summary.items() if not all(r["gates"].values())]  # type: ignore[attr-defined]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

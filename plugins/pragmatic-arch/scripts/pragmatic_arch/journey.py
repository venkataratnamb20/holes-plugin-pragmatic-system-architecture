"""Eight-step journey status: which artifacts of the book's method exist, and what comes next.

The book's method (Preface; Step 1 §1) walks eight steps, each leaving an artifact in the
repository (SPEC §1). :func:`status` looks for those artifacts under ``Config.docs_dir``
and in the decision log, parses and validates the machine-readable blocks they carry
(SPEC v1.1 §D) and reports, per step, what was found, what is missing and whether the
step is done. A step is *done* when its required artifacts exist and its block (when the
step has one) is present and valid, because later steps read those blocks.

The journey is not a straight line: Step 7 (Evolve) regularly sends a team back to
earlier steps (re-assess the environment, split contexts, revisit the deployment
strategy). Those loops are read from the latest stage record (the ``stage`` block of
``evolution.md``) and reported in :attr:`JourneyStatus.loops`; once every step is done,
the first loop becomes the next step to revisit.

The step catalogue is data (:func:`step_specs`, a Registry of :class:`StepSpec`), and the
evaluation is a pure function (:func:`evaluate`) over a listing of files, so the I/O edge
(:func:`status`) stays thin.

Examples:
    >>> [s.step for s in step_specs("docs/architecture")][:3]
    [1, 2, 3]
"""

from __future__ import annotations

import argparse
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from pragmatic_arch.core.artifacts import Block, find_blocks, validate_block
from pragmatic_arch.core.clikit import EXIT_OK, common_parent, emit, output_format
from pragmatic_arch.core.config import CONFIG_FILENAME, Config, load_config, resolve_adr_dir
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import DiskSource, snapshot
from pragmatic_arch.core.globs import match_any
from pragmatic_arch.core.model import STEP_TITLES
from pragmatic_arch.core.render import METHOD_CREDIT, to_plain
from pragmatic_arch.core.textutil import sanitize_line

__all__ = [
    "ADR_FILE",
    "DONE",
    "MISSING",
    "PARTIAL",
    "BlockInfo",
    "DecisionLog",
    "JourneyStatus",
    "Loop",
    "NextStep",
    "Requirement",
    "StepSpec",
    "StepStatus",
    "area_key",
    "block_problems",
    "evaluate",
    "is_opted_in",
    "journey_markdown",
    "journey_text",
    "latest_stage_record",
    "loops_from_record",
    "register_cli",
    "status",
    "step_specs",
]

DONE, PARTIAL, MISSING = "done", "partial", "missing"
"""Step states: everything present / something present / nothing present."""

ADR_FILE = re.compile(r"^\d{4}-[^/]+\.(?:md|adoc|txt)$")
"""Decision-record file names (book: four digits, kebab title, any text extension)."""

CODE_SCAN_LIMIT = 2_000
"""Files listed when deciding greenfield vs brownfield (bounded so the check stays fast)."""

_NON_CODE = frozenset({"markdown", "other", "json", "yaml", "toml", "xml"})
_DEPLOYMENT_WORDS = (
    "deployment unit",
    "deployable",
    "deployment strategy",
    "modular monolith",
    "microservice",
    "monolith",
)
_RELEASE_WORDS = (
    "release strategy",
    "blue-green",
    "blue/green",
    "canary",
    "rolling",
    "continuous delivery",
    "continuous deployment",
    "feature flag",
)
_ADR_TEXT_LIMIT = 65_536


@dataclass(frozen=True)
class Requirement:
    """One artifact a step expects (Registry entry).

    A requirement is met by any file matching one of ``patterns`` (globs relative to the
    repository root), by a decision record mentioning one of ``adr_keywords``, by any
    decision record at all when ``any_adr`` is set, or by a valid block of
    ``block_kind`` anywhere under the docs directory.

    Attributes:
        label: Human-readable name shown in ``missing`` lists.
        patterns: Root-relative globs.
        adr_keywords: Lower-case phrases searched in decision records.
        any_adr: Met by the existence of one decision record.
        block_kind: Met by a valid block of this kind.
        optional: Never reported as missing.
    """

    label: str
    patterns: tuple[str, ...] = ()
    adr_keywords: tuple[str, ...] = ()
    any_adr: bool = False
    block_kind: str | None = None
    optional: bool = False


@dataclass(frozen=True)
class StepSpec:
    """What one step of the method leaves in the repository.

    Attributes:
        step: Book step (1..8; 0 for the extra chapters).
        title: Step theme.
        requirements: Artifacts the step expects.
        block_kind: Machine-readable block later steps read (``None`` when none).
        command: Slash command that works on the step.
        optional: The step never becomes the "next step" (extras).
    """

    step: int
    title: str
    requirements: tuple[Requirement, ...]
    block_kind: str | None
    command: str
    optional: bool = False


def step_specs(docs_dir: str) -> tuple[StepSpec, ...]:
    """Return the step catalogue for a docs directory (SPEC §1 artifact map).

    Args:
        docs_dir: Artifacts directory relative to the repository root.

    Returns:
        Steps 1..8 in order, then the optional extras (step 0).
    """
    d = docs_dir.rstrip("/")
    return (
        StepSpec(
            1,
            STEP_TITLES[1],
            (
                Requirement("drivers.md", (f"{d}/drivers.md",)),
                Requirement("tradeoffs.md", (f"{d}/tradeoffs.md",), optional=True),
            ),
            "drivers",
            "/pragmatic-arch:drivers",
        ),
        StepSpec(
            2,
            STEP_TITLES[2],
            (
                Requirement(
                    "workshop board or story (domain/*.board.md, domain/*.story.md)",
                    (f"{d}/domain/**/*.board.md", f"{d}/domain/**/*.story.md"),
                ),
                Requirement(
                    "context map (domain/context-map.json)",
                    (f"{d}/domain/context-map.json",),
                    block_kind="domain",
                ),
                Requirement("case-profile.md", (f"{d}/domain/case-profile.md",), optional=True),
                Requirement("context-map.md", (f"{d}/domain/context-map.md",), optional=True),
            ),
            "domain",
            "/pragmatic-arch:domain",
        ),
        StepSpec(
            3,
            STEP_TITLES[3],
            (Requirement("environment.md", (f"{d}/environment.md",)),),
            "environment",
            "/pragmatic-arch:environment",
        ),
        StepSpec(
            4,
            STEP_TITLES[4],
            (
                Requirement(
                    "deployment decision (deployment.md or a deployment ADR)",
                    (f"{d}/deployment.md",),
                    adr_keywords=_DEPLOYMENT_WORDS,
                ),
            ),
            "deployment",
            "/pragmatic-arch:deployment",
        ),
        StepSpec(
            5,
            STEP_TITLES[5],
            (
                Requirement(
                    "release decision (release.md or a release ADR)",
                    (f"{d}/release.md",),
                    adr_keywords=_RELEASE_WORDS,
                ),
            ),
            "release",
            "/pragmatic-arch:release",
        ),
        StepSpec(
            6,
            STEP_TITLES[6],
            (Requirement("testing.md", (f"{d}/testing.md",)),),
            "testing",
            "/pragmatic-arch:testing",
        ),
        StepSpec(
            7,
            STEP_TITLES[7],
            (
                Requirement("evolution.md (stage record)", (f"{d}/evolution.md",)),
                Requirement("decision log with at least one ADR", any_adr=True),
            ),
            "stage",
            "/pragmatic-arch:evolve",
        ),
        StepSpec(
            8,
            STEP_TITLES[8],
            (Requirement("security.md", (f"{d}/security.md",)),),
            None,
            "/pragmatic-arch:security",
        ),
        StepSpec(
            0,
            STEP_TITLES[0],
            (Requirement("tech-debt.md", (f"{d}/tech-debt.md",)),),
            None,
            "/pragmatic-arch:debt",
            optional=True,
        ),
    )


@dataclass(frozen=True)
class BlockInfo:
    """A machine-readable block found in the docs and its validation result.

    Attributes:
        kind: Block kind.
        path: Root-relative file path.
        line: Line of the opening fence.
        valid: ``True`` when it decodes and satisfies the contract.
        problems: Contract problems (empty when valid).
    """

    kind: str
    path: str
    line: int
    valid: bool
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class StepStatus:
    """Status of one step.

    Attributes:
        step: Book step (0 = extras).
        title: Step theme.
        status: ``done``, ``partial`` or ``missing``.
        done: ``status == "done"``.
        artifacts_found: Root-relative paths that satisfy a requirement.
        missing: Labels of unmet required artifacts (and a missing block).
        blocks: Kinds of valid blocks the step provides.
        problems: Why a found artifact is not good enough yet.
        command: Slash command that works on the step.
        optional: Extras never become the next step.
    """

    step: int
    title: str
    status: str
    done: bool
    artifacts_found: tuple[str, ...]
    missing: tuple[str, ...]
    blocks: tuple[str, ...]
    problems: tuple[str, ...]
    command: str
    optional: bool = False


@dataclass(frozen=True)
class Loop:
    """A jump back from Step 7 to an earlier step suggested by the stage record.

    Attributes:
        from_step: Step that triggers the loop (7).
        to_step: Step to revisit.
        reason: Why (from the stage record).
    """

    from_step: int
    to_step: int
    reason: str


@dataclass(frozen=True)
class NextStep:
    """The step to work on next.

    Attributes:
        step: Book step.
        title: Step theme.
        command: Slash command for it.
        reason: What is missing, or why to revisit.
        kind: ``next`` (not done yet) or ``revisit`` (a Step-7 loop).
    """

    step: int
    title: str
    command: str
    reason: str
    kind: str = "next"


@dataclass(frozen=True)
class DecisionLog:
    """Where the decision log lives and how many records it holds.

    Attributes:
        path: Root-relative directory.
        exists: Whether the directory exists.
        adr_count: Number of record files.
    """

    path: str
    exists: bool
    adr_count: int


@dataclass(frozen=True)
class JourneyStatus:
    """Journey status of one repository.

    Attributes:
        root: Absolute POSIX path of the repository.
        docs_dir: Artifacts directory.
        mode: ``greenfield`` (no code yet) or ``brownfield``.
        opted_in: Config file, decision log or docs directory present.
        steps: Steps 1..8 then the extras.
        next_step: The step to work on next, ``None`` when nothing is left.
        loops: Step-7 loops back to earlier steps.
        decision_log: Decision-log location and size.
        blocks: Every block found with its validation result.
        problems: Journey-level problems (unknown block kinds, duplicates...).
        progress: ``"done/8"`` for steps 1..8.
    """

    root: str
    docs_dir: str
    mode: str
    opted_in: bool
    steps: tuple[StepStatus, ...]
    next_step: NextStep | None
    loops: tuple[Loop, ...] = ()
    decision_log: DecisionLog = field(default_factory=lambda: DecisionLog("", False, 0))
    blocks: tuple[BlockInfo, ...] = ()
    problems: tuple[str, ...] = ()
    progress: str = ""


# --------------------------------------------------------------------------- block contract

Check = Callable[[object], bool]


def _is_list(value: object) -> bool:
    """Tell whether a value is a JSON array.

    Args:
        value: Decoded JSON value.

    Returns:
        ``True`` for lists.
    """
    return isinstance(value, list)


def _is_number_or_null(value: object) -> bool:
    """Tell whether a value is a JSON number (not a boolean) or ``null``.

    Args:
        value: Decoded JSON value.

    Returns:
        ``True`` for ints, floats and ``None``.
    """
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool))


def _is_int(value: object) -> bool:
    """Tell whether a value is a JSON integer (not a boolean).

    Args:
        value: Decoded JSON value.

    Returns:
        ``True`` for ints.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def _one_of(*choices: str) -> Check:
    """Build a check accepting one of a few strings.

    Args:
        *choices: Allowed values.

    Returns:
        The check.
    """
    allowed = frozenset(choices)
    return lambda value: isinstance(value, str) and value in allowed


def _stage_number(value: object) -> bool:
    """Tell whether a value is an evolution stage 1..4.

    Args:
        value: Decoded JSON value.

    Returns:
        ``True`` for 1, 2, 3 or 4.
    """
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 4


def _driver_items(value: object) -> bool:
    """Check the ``drivers`` list: objects with an ``id`` and a known ``type``.

    Args:
        value: Decoded JSON value.

    Returns:
        ``True`` when every item is a driver object.
    """
    types_ = frozenset({"FR", "QA", "TC", "BC"})
    return isinstance(value, list) and all(
        isinstance(item, dict) and isinstance(item.get("id"), str) and item.get("type") in types_
        for item in value
    )


_TYPE_CHECKS: Mapping[str, Mapping[str, tuple[Check, str]]] = {
    "drivers": {"drivers": (_driver_items, "a list of {id, type: FR|QA|TC|BC, ...}")},
    "domain": {
        "processes": (_is_list, "a list"),
        "subdomains": (_is_list, "a list"),
        "contexts": (_is_list, "a list"),
        "relations": (_is_list, "a list"),
    },
    "environment": {
        "team_size": (_is_number_or_null, "a number or null"),
        "sla": (_is_number_or_null, "a number or null"),
        "rps_avg": (_is_number_or_null, "a number or null"),
        "rps_peak": (_is_number_or_null, "a number or null"),
        "infra_team": (_one_of("deep", "limited", "none"), "deep, limited or none"),
    },
    "deployment": {
        "instances": (_is_int, "an integer"),
        "communication": (_is_list, "a list"),
        "revisit_triggers": (_is_list, "a list"),
    },
    "release": {
        "strategy": (_one_of("basic", "blue-green", "canary", "rolling"), "a release strategy"),
        "automation": (
            _one_of("continuous-deployment", "continuous-delivery", "manual"),
            "continuous-deployment, continuous-delivery or manual",
        ),
    },
    "testing": {
        "critical_processes": (_is_list, "a list"),
        "deferred_tests": (_is_list, "a list"),
        "pentest_cadence_months": (_is_number_or_null, "a number or null"),
    },
    "stage": {"stage": (_stage_number, "an integer 1..4")},
}
"""Type checks per block kind on top of the required keys (Registry)."""


def block_problems(kind: str, data: Mapping[str, object]) -> tuple[str, ...]:
    """Validate one decoded block against the SPEC v1.1 §D contract.

    Args:
        kind: Block kind.
        data: Decoded JSON object.

    Returns:
        Problems (missing keys first, then wrongly typed values); empty when valid.

    Examples:
        >>> block_problems("stage", {"stage": 5})
        ("stage: 'stage' must be an integer 1..4",)
    """
    missing = validate_block(kind, data)
    checks = _TYPE_CHECKS.get(kind, {})
    wrong = tuple(
        f"{kind}: {key!r} must be {expected}"
        for key, (check, expected) in checks.items()
        if key in data and not check(data[key])
    )
    return (*missing, *wrong)


def _block_info(block: Block) -> BlockInfo:
    """Validate one parsed block.

    Args:
        block: Block from :func:`pragmatic_arch.core.artifacts.find_blocks`.

    Returns:
        The validation result.
    """
    if block.data is None:
        return BlockInfo(block.kind, block.path, block.line, False, (str(block.error),))
    problems = block_problems(block.kind, block.data)
    return BlockInfo(block.kind, block.path, block.line, not problems, problems)


# --------------------------------------------------------------------------- loops


def latest_stage_record(
    blocks: Mapping[str, Sequence[Block]],
) -> Mapping[str, object] | None:
    """Pick the most recent valid stage record (by ``date``, then document order).

    Args:
        blocks: Blocks by kind.

    Returns:
        The record, or ``None`` when there is no valid ``stage`` block.
    """
    records = [
        b.data
        for b in blocks.get("stage", ())
        if b.data is not None and not block_problems("stage", b.data)
    ]
    if not records:
        return None
    return max(enumerate(records), key=lambda pair: (str(pair[1].get("date", "")), pair[0]))[1]


def area_key(name: str) -> str:
    """Normalise a problem category or decision area for comparison.

    Records written by the plugin, by skills or by hand spell areas differently
    (``Team structure``, ``team-structure``, ``team_structure``); all compare equal.

    Args:
        name: Category or area name.

    Returns:
        Lower-case kebab form.

    Examples:
        >>> area_key("Team structure"), area_key("team_structure"), area_key(" Team-Structure ")
        ('team-structure', 'team-structure', 'team-structure')
    """
    return "-".join(re.split(r"[\s_-]+", name.strip().lower())).strip("-")


_LOOP_TARGETS: tuple[tuple[str, int, str], ...] = (
    ("Functional requirements", 2, "business rules changed; revisit subdomains and contexts"),
    ("Performance", 3, "load or cost changed; recompute RPS and re-assess the environment"),
    ("Team structure", 3, "the team changed; update the competency matrix and team split"),
    ("Deployment strategy", 4, "the record questions the deployment units"),
    ("Communication", 4, "communication between modules or units needs a new decision"),
)
"""Problem category → step to revisit (book: Step 7 re-runs Steps 2-4)."""


_UNIT_CHANGE = re.compile(
    r"\b(extract|split|separat|decoupl|fold|merg|consolidat|remov|microservice|own (deployment )?"
    r"(unit|service))",
    re.IGNORECASE,
)
"""Decision words that change the Step 4 deployment verdict (plugin heuristic)."""
_UNIT_KEEP = re.compile(r"\b(keep|stay|remain)", re.IGNORECASE)
"""Decision words that restate the current deployment verdict."""
_DEPLOYMENT = area_key("Deployment strategy")


def _rows(record: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    """Return the object rows of a record list (``problems`` or ``decisions``).

    Args:
        record: Stage record.
        key: List key.

    Returns:
        Rows that are JSON objects.
    """
    rows = record.get(key)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _changes_units(decision: object) -> bool:
    """Tell whether a deployment-strategy decision changes the deployment verdict.

    Restating the verdict (one unit, keep the modular monolith) changes nothing; an
    extraction, split, de-coupling or fold-back does.

    Args:
        decision: The decision text.

    Returns:
        ``True`` for a change of deployment units.
    """
    if not isinstance(decision, str):
        return False
    return bool(_UNIT_CHANGE.search(decision)) and not _UNIT_KEEP.search(decision)


def _categories(record: Mapping[str, object]) -> set[str]:
    """Collect the categories of a stage record that call for a loop.

    Every problem row counts. A decision counts only when it changes an earlier step's
    outcome: a deployment-strategy decision that changes the deployment verdict, or any
    decision of a record past stage 1. A stage-1 record's other decisions restate the
    initial design of Steps 2-4, so they loop nowhere.

    Args:
        record: Stage record.

    Returns:
        Normalised category / area names (see :func:`area_key`).
    """
    categories = (row.get("category") for row in _rows(record, "problems"))
    found = {area_key(c) for c in categories if isinstance(c, str)}
    stage = record.get("stage")
    evolved = isinstance(stage, int) and not isinstance(stage, bool) and stage >= 2
    for row in _rows(record, "decisions"):
        area = row.get("area")
        if not isinstance(area, str):
            continue
        key = area_key(area)
        if key == _DEPLOYMENT:
            if _changes_units(row.get("decision")):
                found.add(key)
        elif evolved:
            found.add(key)
    return found


def _real_changes(record: Mapping[str, object]) -> bool:
    """Tell whether ``what_changed`` lists a change (a ``baseline:`` line is not one).

    Args:
        record: Stage record.

    Returns:
        ``True`` when at least one text line describes a change.
    """
    changed = record.get("what_changed")
    lines = changed if isinstance(changed, list) else []
    return any(
        isinstance(line, str) and not line.strip().lower().startswith("baseline") for line in lines
    )


def loops_from_record(record: Mapping[str, object] | None) -> tuple[Loop, ...]:
    """Derive Step-7 loops back to Steps 2-4 from a stage record.

    Problem rows, real changes and decisions that change an earlier step's outcome loop
    back (see :func:`_categories`); a first stage-1 record that restates the design and
    lists only a ``baseline:`` line loops nowhere.

    Args:
        record: Latest stage record, or ``None``.

    Returns:
        One loop per target step, in step order.

    Examples:
        >>> loops_from_record({"stage": 3, "problems": [{"category": "Performance"}]})[0].to_step
        3
    """
    if record is None:
        return ()
    named = _categories(record)
    by_step: dict[int, str] = {}
    for category, step, reason in _LOOP_TARGETS:
        if area_key(category) in named:
            by_step.setdefault(step, reason)
    if _real_changes(record):
        by_step.setdefault(3, "the stage record lists changes; recompute RPS and the environment")
    return tuple(Loop(7, step, by_step[step]) for step in sorted(by_step))


# --------------------------------------------------------------------------- evaluation


def _matches(requirement: Requirement, files: Sequence[str]) -> tuple[str, ...]:
    """List files satisfying a requirement's patterns.

    Args:
        requirement: Requirement.
        files: Root-relative paths.

    Returns:
        Matching paths in order.
    """
    if not requirement.patterns:
        return ()
    return tuple(f for f in files if match_any(f, requirement.patterns, anchored=True))


def _adr_matches(requirement: Requirement, adrs: Mapping[str, str]) -> tuple[str, ...]:
    """List decision records satisfying a requirement.

    Args:
        requirement: Requirement.
        adrs: Root-relative ADR path → lower-cased text.

    Returns:
        Matching record paths.
    """
    if requirement.any_adr:
        return tuple(adrs)[:1]
    if not requirement.adr_keywords:
        return ()
    return tuple(
        path for path, text in adrs.items() if any(w in text for w in requirement.adr_keywords)
    )


def _step_status(
    spec: StepSpec,
    files: Sequence[str],
    adrs: Mapping[str, str],
    valid_kinds: frozenset[str],
    infos: Sequence[BlockInfo],
) -> StepStatus:
    """Evaluate one step.

    Args:
        spec: Step specification.
        files: Root-relative paths under the docs directory.
        adrs: Decision records (path → lower-cased text).
        valid_kinds: Kinds with at least one valid block.
        infos: Every block's validation result.

    Returns:
        The step status.
    """
    found: list[str] = []
    missing: list[str] = []
    met_required = 0
    required = [r for r in spec.requirements if not r.optional]
    for requirement in spec.requirements:
        hits = _matches(requirement, files) + _adr_matches(requirement, adrs)
        met = bool(hits) or (requirement.block_kind in valid_kinds)
        found.extend(h for h in hits if h not in found)
        if met and not requirement.optional:
            met_required += 1
        elif not met and not requirement.optional:
            missing.append(requirement.label)
    problems = [
        f"{i.path}:{i.line}: {p}" for i in infos if i.kind == spec.block_kind for p in i.problems
    ]
    has_block = spec.block_kind is None or spec.block_kind in valid_kinds
    reported = any(r.block_kind == spec.block_kind and r.label in missing for r in required)
    if met_required and not has_block and not reported:
        missing.append(f"a valid `pragmatic-arch {spec.block_kind}` block")
        if not problems:
            problems.append(f"no `pragmatic-arch {spec.block_kind}` block yet; later steps read it")
    complete = met_required == len(required) and has_block
    state = DONE if complete else (PARTIAL if found else MISSING)
    return StepStatus(
        step=spec.step,
        title=spec.title,
        status=state,
        done=state == DONE,
        artifacts_found=tuple(found),
        missing=tuple(missing),
        blocks=(spec.block_kind,) if spec.block_kind in valid_kinds else (),
        problems=tuple(problems),
        command=spec.command,
        optional=spec.optional,
    )


def _journey_problems(infos: Sequence[BlockInfo]) -> tuple[str, ...]:
    """Report blocks no step reads and duplicate blocks of single-record kinds.

    Args:
        infos: Every block's validation result.

    Returns:
        Problems in block order.
    """
    problems: list[str] = []
    seen: dict[str, str] = {}
    for info in infos:
        where = f"{info.path}:{info.line}"
        if info.problems and info.problems[0].startswith("unknown block kind"):
            problems.append(f"{where}: {info.problems[0]}")
        elif info.kind != "stage" and info.kind in seen:
            problems.append(
                f"{where}: second `{info.kind}` block; readers use the first ({seen[info.kind]})"
            )
        seen.setdefault(info.kind, where)
    return tuple(problems)


def _next_step(steps: Sequence[StepStatus], loops: Sequence[Loop]) -> NextStep | None:
    """Pick the first unfinished step, else the first Step-7 loop.

    Args:
        steps: Step statuses.
        loops: Step-7 loops.

    Returns:
        The next step, or ``None``.
    """
    for item in steps:
        if not item.done and not item.optional:
            reason = "missing: " + ", ".join(item.missing) if item.missing else item.status
            return NextStep(item.step, item.title, item.command, reason)
    if loops:
        loop = loops[0]
        target = next(s for s in steps if s.step == loop.to_step)
        return NextStep(target.step, target.title, target.command, loop.reason, "revisit")
    return None


def evaluate(  # noqa: PLR0913 - pure core takes every input explicitly
    docs_dir: str,
    files: Iterable[str],
    adrs: Mapping[str, str],
    blocks: Mapping[str, Sequence[Block]],
    *,
    root: str = "",
    mode: str = "greenfield",
    opted_in: bool = False,
    decision_log: DecisionLog | None = None,
) -> JourneyStatus:
    """Compute the journey status from already-collected inputs (pure).

    Args:
        docs_dir: Artifacts directory (root-relative).
        files: Root-relative paths of files under the docs directory.
        adrs: Decision records (root-relative path → text; case is ignored).
        blocks: Blocks by kind (as returned by ``find_blocks``).
        root: Repository root for the report.
        mode: ``greenfield`` or ``brownfield``.
        opted_in: Whether the project opted in.
        decision_log: Decision-log information.

    Returns:
        The journey status.
    """
    paths = sorted(set(files))
    records = {p: t.lower() for p, t in sorted(adrs.items())}
    ordered = [b for kind in sorted(blocks) for b in blocks[kind]]
    infos = tuple(_block_info(b) for b in ordered)
    valid = frozenset(i.kind for i in infos if i.valid)
    specs = step_specs(docs_dir)
    steps = tuple(_step_status(s, paths, records, valid, infos) for s in specs)
    loops = loops_from_record(latest_stage_record(blocks))
    done = sum(1 for s in steps if s.done and not s.optional)
    log = decision_log or DecisionLog("", bool(records), len(records))
    return JourneyStatus(
        root=root,
        docs_dir=docs_dir,
        mode=mode,
        opted_in=opted_in,
        steps=steps,
        next_step=_next_step(steps, loops),
        loops=loops,
        decision_log=log,
        blocks=infos,
        problems=_journey_problems(infos),
        progress=f"{done}/8",
    )


# --------------------------------------------------------------------------- I/O edge


def is_opted_in(root: Path, cfg: Config) -> bool:
    """Tell whether a project opted in to the plugin's architecture hooks (SPEC v1.1 C.3).

    Args:
        root: Repository root.
        cfg: Configuration.

    Returns:
        ``True`` when the config file, the decision log or the docs directory exists.
    """
    base = Path(root)
    return (
        (base / CONFIG_FILENAME).is_file()
        or resolve_adr_dir(base, cfg).is_dir()
        or (base / cfg.docs_dir).is_dir()
    )


def _docs_files(root: Path, docs_dir: str) -> tuple[str, ...]:
    """List files under the docs directory (root-relative POSIX paths).

    Args:
        root: Repository root.
        docs_dir: Artifacts directory.

    Returns:
        Paths, empty when the directory does not exist.
    """
    docs = root / docs_dir
    if not docs.is_dir():
        return ()
    prefix = docs_dir.rstrip("/")
    return tuple(f"{prefix}/{f.path}" for f in snapshot(docs, git=None).files)


def _decision_records(root: Path, cfg: Config) -> tuple[DecisionLog, dict[str, str]]:
    """Read the decision log (record names and capped texts).

    Args:
        root: Repository root.
        cfg: Configuration.

    Returns:
        ``(log information, {root-relative path: text})``.
    """
    directory = resolve_adr_dir(root, cfg)
    try:
        rel = directory.relative_to(root).as_posix()
    except ValueError:  # adr_dir configured outside the repository
        rel = directory.as_posix()
    if not directory.is_dir():
        return DecisionLog(rel, False, 0), {}
    try:
        names = sorted(e.name for e in os.scandir(directory) if ADR_FILE.match(e.name))
    except OSError:
        return DecisionLog(rel, True, 0), {}
    source = DiskSource(directory)
    texts = {f"{rel}/{n}": source.read(n)[:_ADR_TEXT_LIMIT] for n in names}
    return DecisionLog(rel, True, len(names)), texts


def _mode(root: Path) -> str:
    """Decide greenfield (no code yet) vs brownfield from a bounded listing.

    Args:
        root: Repository root.

    Returns:
        ``greenfield`` or ``brownfield``.
    """
    snap = snapshot(root, git=None, max_files=CODE_SCAN_LIMIT)
    has_code = any(f.language not in _NON_CODE for f in snap.files)
    return "brownfield" if has_code else "greenfield"


def status(root: Path, cfg: Config) -> JourneyStatus:
    """Report the journey status of a repository (the I/O edge around :func:`evaluate`).

    Args:
        root: Repository root.
        cfg: Configuration (``docs_dir`` and ``adr_dir`` are used).

    Returns:
        The journey status; unreadable files count as absent, never raise.
    """
    base = Path(root)
    log, adrs = _decision_records(base, cfg)
    return evaluate(
        cfg.docs_dir,
        _docs_files(base, cfg.docs_dir),
        adrs,
        find_blocks(base, cfg.docs_dir),
        root=base.resolve().as_posix(),
        mode=_mode(base),
        opted_in=is_opted_in(base, cfg),
        decision_log=log,
    )


# --------------------------------------------------------------------------- rendering

_MARKS: Mapping[str, str] = {DONE: "[x]", PARTIAL: "[~]", MISSING: "[ ]"}


def _step_label(item: StepStatus) -> str:
    """Name a step for display (``Extras`` for step 0).

    Args:
        item: Step status.

    Returns:
        ``Step N`` or ``Extras``.
    """
    return "Extras" if item.step == 0 else f"Step {item.step}"


def _detail(item: StepStatus) -> str:
    """Summarise what a step has or lacks.

    Args:
        item: Step status.

    Returns:
        One short line.
    """
    if item.missing:
        return "missing: " + "; ".join(item.missing)
    return ", ".join(item.artifacts_found)


def _summary_lines(journey: JourneyStatus) -> list[str]:
    """Render the lines shared by the text and Markdown views (loops, log, next step).

    Args:
        journey: Journey status.

    Returns:
        Lines without trailing newlines.
    """
    log = journey.decision_log
    lines = [
        f"Decision log: {log.path or '(none)'} — "
        + (f"{log.adr_count} record(s)" if log.exists else "not created yet (`pa adr init`)")
    ]
    lines += [f"Loop: Step {lp.from_step} → Step {lp.to_step}: {lp.reason}" for lp in journey.loops]
    lines += [f"Problem: {sanitize_line(p)}" for p in journey.problems]
    nxt = journey.next_step
    if nxt is None:
        lines.append("Next: every step has its artifacts; revisit when the business changes.")
    else:
        verb = "Revisit" if nxt.kind == "revisit" else "Next"
        lines.append(f"{verb}: Step {nxt.step} — {nxt.title} → {nxt.command} ({nxt.reason})")
    return lines


def journey_text(journey: JourneyStatus) -> str:
    """Render the journey as plain text.

    Args:
        journey: Journey status.

    Returns:
        Text ending in a newline.
    """
    head = (
        f"Architecture journey ({journey.mode}, "
        f"{'opted in' if journey.opted_in else 'not opted in'}): {journey.progress} steps done"
    )
    rows = [
        f"  {_MARKS[s.status]} {_step_label(s):<7} {s.title:<38} {sanitize_line(_detail(s))}"
        for s in journey.steps
    ]
    return "\n".join([head, *rows, *_summary_lines(journey)]) + "\n"


def journey_markdown(journey: JourneyStatus) -> str:
    """Render the journey as Markdown.

    Args:
        journey: Journey status.

    Returns:
        Markdown ending in a newline.
    """
    lines = [
        "# Architecture journey",
        "",
        f"{journey.mode.capitalize()} project, "
        f"{'opted in' if journey.opted_in else 'not opted in'}; {journey.progress} steps done.",
        "",
        "| Step | Theme | Status | Found / missing | Command |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {_step_label(s)} | {s.title} | {s.status} | "
        f"{sanitize_line(_detail(s)).replace('|', '/')} | `{s.command}` |"
        for s in journey.steps
    ]
    lines += ["", *(f"- {line}" for line in _summary_lines(journey)), "", METHOD_CREDIT]
    return "\n".join(lines) + "\n"


def _run(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa journey``.

    Args:
        args: Parsed arguments (``path``).
        out: Output stream.

    Returns:
        Exit status 0.

    Raises:
        ConfigError: When the path is not a directory or the config is invalid (exit 2).
    """
    root = Path(args.path)
    if not root.is_dir():
        raise ConfigError(f"--path {args.path!r} is not a directory")
    journey = status(root, load_config(root, os.environ))
    fmt = output_format(args, "text")
    text = journey_markdown(journey) if fmt == "md" else journey_text(journey)
    emit(out, command="journey", fmt=fmt, result=to_plain(journey), text=text)
    return EXIT_OK


def register_cli(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``pa journey``.

    Args:
        sub: Root sub-parser action.
    """
    parser = sub.add_parser(
        "journey",
        parents=[common_parent()],
        help="eight-step method status: artifacts found/missing and the next step",
        description="Check which artifacts of the 8-step method exist (docs/architecture/**, "
        "the decision log), validate their machine-readable blocks, show Step-7 loops "
        "and the next step. Read-only.",
    )
    parser.add_argument("--path", default=".", help="repository root (default: .)")
    parser.set_defaults(func=_run)

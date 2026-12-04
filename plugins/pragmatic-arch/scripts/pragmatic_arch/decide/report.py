"""Markdown rendering of deployment verdicts and release advice (pure functions).

The output is meant to be pasted into an ADR: it always states the book's rule, lists
every counter-force and the heavy-operation exception, and tags each reason and
threshold that the plugin added with "(plugin default)".

Examples:
    >>> from pragmatic_arch.decide.deployment_matrix import score
    >>> deployment_markdown(score({})).splitlines()[0]
    '# Deployment strategy: Single deployment unit (modular monolith)'
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from pragmatic_arch.core.render import METHOD_CREDIT
from pragmatic_arch.decide.common import Reason, Threshold, format_duration
from pragmatic_arch.decide.deployment_matrix import ScoredItem, Verdict
from pragmatic_arch.decide.docs import Combined, Missing
from pragmatic_arch.decide.release_rules import DowntimeBudget, Option, ReleaseAdvice

__all__ = ["deployment_markdown", "release_markdown"]

_PLUGIN = "_(plugin default)_"


def _cell(text: object) -> str:
    """Make text safe inside a Markdown table cell.

    Args:
        text: Any value.

    Returns:
        Single-line text with pipes escaped.
    """
    return " ".join(str(text).split()).replace("|", "\\|")


def _table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    """Render a Markdown table.

    Args:
        headers: Column titles.
        rows: Row values.

    Returns:
        Lines of the table.
    """
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return lines


def _reason(reason: Reason) -> str:
    """Render one reason as a list item tagged by provenance.

    Args:
        reason: Reason.

    Returns:
        A Markdown list item.
    """
    tag = _PLUGIN if reason.source == "plugin-default" else "_(book)_"
    return f"- {reason.text} {tag}"


def _source(source: str) -> str:
    """Render a provenance label for tables.

    Args:
        source: ``book`` or ``plugin-default``.

    Returns:
        ``book`` or ``plugin default``.
    """
    return "plugin default" if source == "plugin-default" else source


def _provenance(source: str, threshold_source: str | None) -> str:
    """Render an item's provenance, naming an item-specific cut-off that differs.

    Args:
        source: Provenance of the item itself.
        threshold_source: Provenance of its own cut-off, if different.

    Returns:
        E.g. ``book`` or ``book; threshold plugin default``.
    """
    if threshold_source is None or threshold_source == source:
        return _source(source)
    return f"{_source(source)}; threshold {_source(threshold_source)}"


def _bullets(title: str, items: Sequence[str]) -> list[str]:
    """Render a titled bullet list (nothing when empty).

    Args:
        title: Section title.
        items: Bullet texts.

    Returns:
        Lines.
    """
    return ["", f"## {title}", "", *(f"- {i}" for i in items)] if items else []


def _thresholds(thresholds: Sequence[Threshold]) -> list[str]:
    """Render the thresholds table.

    Args:
        thresholds: Thresholds applied.

    Returns:
        Lines.
    """
    rows = [(t.description, t.value, _source(t.source)) for t in thresholds]
    return ["", "## Thresholds", "", *_table(("Threshold", "Value", "Source"), rows)]


def _inputs(combined: Combined | None, missing: Sequence[Missing]) -> list[str]:
    """Render where the answers came from and what is still missing.

    Args:
        combined: Provenance of the answers, if known.
        missing: Unanswered keys with questions.

    Returns:
        Lines.
    """
    lines: list[str] = []
    if missing:
        lines += ["", "## Missing answers", "", "Ask the user (unanswered keys score 0 or fail):"]
        lines += [f"- `{m.key}`: {m.question}" for m in missing]
    if combined is None:
        return lines
    lines += ["", "## Inputs", ""]
    lines.append(f"- From the answers file: {', '.join(combined.given) or 'none'}")
    lines += [
        f"- Inferred `{i.key}` = {i.value!r} from {i.origin} {_PLUGIN}" for i in combined.inferred
    ]
    lines += [f"- Blocks used: {kind} at {where}" for kind, where in combined.blocks.items()]
    lines += [f"- Docs problem: {p}" for p in combined.problems]
    return lines


def _scored_rows(items: Sequence[ScoredItem]) -> list[tuple[object, ...]]:
    """Build matrix A/B table rows.

    Args:
        items: Scored rows.

    Returns:
        Table rows.
    """
    return [
        (
            i.id,
            i.title,
            i.scope,
            i.score if i.answered else f"{i.score} (unanswered)",
            i.evidence + (f" (modules: {', '.join(i.modules)})" if i.modules else ""),
            _provenance(i.source, i.threshold_source),
        )
        for i in items
    ]


def _gate_rows(verdict: Verdict) -> list[tuple[object, ...]]:
    """Build matrix C table rows.

    Args:
        verdict: The verdict.

    Returns:
        Table rows.
    """
    return [
        (
            g.id,
            g.title,
            ("yes" if g.passed else "no") + ("" if g.answered else " (unanswered)"),
            g.evidence,
            _provenance(g.source, g.threshold_source),
        )
        for g in verdict.readiness
    ]


def _module_rows(verdict: Verdict) -> list[tuple[object, ...]]:
    """Build extraction-ranking table rows.

    Args:
        verdict: The verdict.

    Returns:
        Table rows.
    """
    return [
        (
            m.rank,
            m.name,
            m.factor_sum,
            ", ".join(m.chatty_with) or "-",
            m.score,
            "yes" if m.candidate else "no",
            m.note,
        )
        for m in verdict.extraction_candidates
    ]


def deployment_markdown(
    verdict: Verdict, combined: Combined | None = None, missing: Sequence[Missing] = ()
) -> str:
    """Render a deployment verdict as Markdown.

    Args:
        verdict: The verdict.
        combined: Where the answers came from, if known.
        missing: Unanswered keys with questions.

    Returns:
        Markdown ending in a newline.
    """
    heavy = verdict.heavy_operation
    applies = {True: "applies", False: "does not apply", None: "not answered"}[heavy.applies]
    lines = [
        f"# Deployment strategy: {verdict.label}",
        "",
        f"**Verdict:** `{verdict.verdict}`",
        "",
        f"> {verdict.book_rule}",
        "",
        "## Why",
        "",
        *(_reason(r) for r in verdict.reasons),
        "",
        "## Matrix A: microservice factors",
        "",
        "Scores: 0 absent, 1 indirect evidence, 2 measured evidence " + _PLUGIN,
        "",
        *_table(
            ("ID", "Factor", "Scope", "Score", "Evidence", "Source"),
            _scored_rows(verdict.factors),
        ),
        "",
        f"Factors present: {verdict.factors_present} of 6 (book rule: at least 2).",
        "",
        "## Matrix B: counter-forces",
        "",
        *_table(
            ("ID", "Counter-force", "Scope", "Score", "Evidence", "Source"),
            _scored_rows(verdict.counter_forces),
        ),
        "",
        f"Counter-forces scored 2: {verdict.strong_counter_forces} (3 or more keeps the "
        f"monolith for now {_PLUGIN}).",
        "",
        f"> Heavy-operation exception ({applies}): {heavy.note}",
        "",
        "## Matrix C: readiness gates",
        "",
        *_table(("ID", "Gate", "Passes", "Evidence", "Source"), _gate_rows(verdict)),
        "",
        f"Readiness: {verdict.readiness_pct:g}% (below 50% prepare first, 75% or more "
        f"extract {_PLUGIN}).",
        "",
        "## Extraction candidates",
        "",
    ]
    if verdict.extraction_candidates:
        lines += _table(
            ("Rank", "Module", "Factor sum", "Chatty with", "Score", "Candidate", "Note"),
            _module_rows(verdict),
        )
        lines.append("")
        lines.append(f"Rank = module factor sum minus chatty partners {_PLUGIN}.")
    else:
        lines.append("_No modules given: list modules to rank extraction candidates._")
    lines += _bullets("Revisit triggers", verdict.revisit_triggers)
    lines += _bullets("Warnings", verdict.warnings)
    lines += _thresholds(verdict.thresholds)
    lines += _inputs(combined, missing)
    lines += ["", "---", "", METHOD_CREDIT]
    return "\n".join(lines) + "\n"


def _status(option: Option) -> str:
    """Render an option's status.

    Args:
        option: Option.

    Returns:
        ``rank N`` or ``eliminated``.
    """
    return f"rank {option.rank}" if option.allowed else "eliminated"


def _why(option: Option) -> str:
    """Summarise why an option is allowed or eliminated.

    Args:
        option: Option.

    Returns:
        One cell of text.
    """
    if option.eliminated_by:
        return "; ".join(
            f"{e.rule} ({_source(e.source)}): {e.reason}" for e in option.eliminated_by
        )
    parts = [r.text for r in option.fits] + [f"Caution: {c.text}" for c in option.cautions]
    return " ".join(parts)


def _budget_lines(budget: DowntimeBudget | None) -> list[str]:
    """Render the downtime budget check.

    Args:
        budget: Budget, if any.

    Returns:
        Lines.
    """
    if budget is None:
        return ["", "## Downtime budget", "", "_No SLA given: budget not checked._"]
    scope = "" if budget.window is None else f" inside its operating window of {budget.window}"
    lines = [
        "",
        "## Downtime budget",
        "",
        f"- SLA {budget.sla:g}% allows {budget.year_text} of downtime per year{scope} "
        f"({format_duration(budget.month_seconds)} per average month; {budget.convention}-day "
        f"year, source: {budget.source}).",
    ]
    if budget.window is not None:
        lines.append(f"- Downtime outside the window does not count {_PLUGIN}.")
    if budget.deploys_outside_window:
        lines.append(
            "- Basic deploys run outside the operating window: only an overrun past the "
            f"nightly gap counts (book Step 5: off-hours windows make basic acceptable) {_PLUGIN}."
        )
    if budget.deploy_seconds is not None:
        verdict = "fits" if budget.fits else "does NOT fit"
        lines.append(
            f"- Planned basic-deploy downtime: {format_duration(budget.deploy_seconds)} per "
            f"year = {budget.used_pct:g}% of the budget ({verdict}) {_PLUGIN}."
        )
    lines.append("- Never promise an SLA that the release strategy cannot meet (book).")
    return lines


def release_markdown(
    advice: ReleaseAdvice, combined: Combined | None = None, missing: Sequence[Missing] = ()
) -> str:
    """Render release advice as Markdown.

    Args:
        advice: The advice.
        combined: Where the answers came from, if known.
        missing: Unanswered keys with questions.

    Returns:
        Markdown ending in a newline.
    """
    lines = [
        f"# Release strategy: {advice.recommended} with {advice.recommended_automation}",
        "",
        "Ranked simplest-sufficient first: an option is listed only if no rule eliminates it.",
        "",
        "## Deployment strategies",
        "",
        *_table(
            ("Strategy", "Status", "Why"),
            [(o.name, _status(o), _why(o)) for o in advice.strategies],
        ),
        "",
        "## Automation level",
        "",
        *_table(
            ("Level", "Status", "Why"),
            [(o.name, _status(o), _why(o)) for o in advice.automation],
        ),
        *_budget_lines(advice.downtime_budget),
        *_bullets("Evolution path", advice.evolution_path),
        "",
        "## Practices (book)",
        "",
        *(f"- {p.text}" for p in advice.practices),
        "",
        "## Elimination rules",
        "",
        *_table(
            ("Rule", "Eliminates", "Source", "Basis"),
            [(r.id, ", ".join(r.eliminates), _source(r.source), r.basis) for r in advice.rules],
        ),
    ]
    lines += _bullets("Warnings", advice.warnings)
    lines += _inputs(combined, missing)
    lines += ["", "---", "", METHOD_CREDIT]
    return "\n".join(lines) + "\n"

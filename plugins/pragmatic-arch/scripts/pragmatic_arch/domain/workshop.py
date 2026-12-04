r"""Facade over the workshop linters: pick the linter, resolve process lists, render.

``pa board lint FILE`` accepts both Event Storming boards and domain stories; this
module decides which one a file is (``*.board.md`` / ``*.story.md``, else by content),
reads kickoff process lists from companion artifacts, and exposes one entry point for
the CLI and for hooks (pure: callers pass text, never paths to open).

Examples:
    >>> detect_kind("x.md", "1. Patient makes a call to the Front desk\n")
    'story'
    >>> lint_document("b.board.md", "## Lane: A\nE: Invoice sent\n").kind
    'board'
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from pragmatic_arch.core.artifacts import parse_blocks
from pragmatic_arch.domain.board_lint import board_mermaid, lint_board, parse_board
from pragmatic_arch.domain.coverage import (
    ProcessRef,
    parse_processes_section,
    processes_from_domain,
)
from pragmatic_arch.domain.report import LintReport
from pragmatic_arch.domain.story_lint import lint_story, parse_story, story_mermaid

KINDS: tuple[str, ...] = ("auto", "board", "story")
COMPANIONS: tuple[str, ...] = ("case-profile.md", "context-map.json", "context-map.md")
"""Files beside a board or story (or one directory up) searched for a process list."""

FORMAT_HELP = """\
Event Storming board (*.board.md), one note per line:
  Level: big-picture|process|design     State: as-is|to-be
  ## Processes          - kickoff process (critical)
  ## Lane: <name>       (### subprocess headings allowed inside a lane)
  E: event (past tense)  C: command   A: actor     P: policy     RM: read model
  X: external system     HS: hot spot ('HS: [x] ...' resolved)   N:/CM: comment
  AG: aggregate          R: rule (design level)
  [p] marks a pivotal event; ~~...~~ marks a removed note.

Domain story (*.story.md), one numbered sentence per line:
  Granularity: coarse|between|fine     State: as-is|to-be
  ## Actors             - Front desk (group)
  ## Processes          - kickoff process
  ## Group: <name>
  1. Actor verb work-object [to Receiving actor]
     (or '1. Actor | verb | object | to | Actor', or '1. [Actor] verb object to [Actor]')
  Annotation 1: side path      > blockquote = annotation on the previous sentence
"""
"""Board and story text formats, shown by ``pa board lint --help``."""


def detect_kind(path: str, text: str) -> str:
    """Decide whether a file is an Event Storming board or a domain story.

    Args:
        path: File name or path (``*.board.md`` / ``*.story.md`` decide directly).
        text: File content (used otherwise: whichever parser finds more items wins).

    Returns:
        ``board`` or ``story``.
    """
    name = path.lower()
    if name.endswith(".story.md"):
        return "story"
    if name.endswith(".board.md"):
        return "board"
    story, board = parse_story(text), parse_board(text)
    return "story" if len(story.sentences) > len(board.notes) else "board"


def processes_from_source(name: str, text: str) -> tuple[ProcessRef, ...]:
    """Read a kickoff process list from a companion artifact.

    Args:
        name: File name (``.json`` files are read as context maps).
        text: File content.

    Returns:
        Processes (without line numbers) or an empty tuple.
    """
    if name.lower().endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            return ()
        return processes_from_domain(data) if isinstance(data, Mapping) else ()
    found = parse_processes_section(text)
    if not found:
        blocks = (b.data for b in parse_blocks(text) if b.kind == "domain" and b.data)
        found = next((refs for refs in map(processes_from_domain, blocks) if refs), ())
    return tuple(ProcessRef(p.name, p.critical) for p in found)


def lint_document(
    path: str,
    text: str,
    *,
    kind: str = "auto",
    processes: Sequence[ProcessRef] = (),
    source: str = "",
) -> LintReport:
    """Lint a board or a story.

    Args:
        path: Path used in findings.
        text: File content.
        kind: ``auto``, ``board`` or ``story``.
        processes: Kickoff processes used when the file has no ``## Processes`` section.
        source: Where ``processes`` came from.

    Returns:
        The lint report.
    """
    chosen = detect_kind(path, text) if kind == "auto" else kind
    if chosen == "story":
        return lint_story(parse_story(text, path=path), processes, source=source)
    return lint_board(parse_board(text, path=path), processes, source=source)


def render_document(path: str, text: str, *, kind: str = "auto") -> tuple[str, str]:
    """Render a board or a story as Mermaid.

    Args:
        path: File path (for kind detection).
        text: File content.
        kind: ``auto``, ``board`` or ``story``.

    Returns:
        ``(kind, Mermaid source)``.
    """
    chosen = detect_kind(path, text) if kind == "auto" else kind
    if chosen == "story":
        return chosen, story_mermaid(parse_story(text, path=path))
    return chosen, board_mermaid(parse_board(text, path=path))

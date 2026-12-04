r"""Event Storming board linter (``*.board.md``; ``ES-`` rules) and Mermaid export.

Board text format (one sticky note per line; anything else is free text)::

    # Board: Patient treatment          <- free title
    Level: big-picture | process | design   (optional; inferred from the notes)
    State: as-is | to-be                     (optional)

    ## Processes                         <- kickoff process list (discovery coverage)
    - Appointment scheduling (critical)
    - Drug prescription

    ## Lane: Appointment Scheduling      <- swim lane ('## Swim lane: ...' also works)
    ### 1 Request appointment            <- optional subprocess inside the lane
    RM: Doctor availability              <- read model (green)
    A:  Front desk                       <- actor (small yellow), placed before its command
    C:  Book examination room            <- command (blue)
    E:  Appointment scheduled [p]        <- event (orange); [p] / (p) / [pivotal] = pivotal
    P:  No insurance, no appointment     <- policy (purple), placed after its event
    HS: Who confirms the slot?           <- hot spot (red); 'HS: [x] ...' = resolved
    X:  National Healthcare System       <- external system (pink), after the note it serves
    N:  The doctor always reviews        <- comment (yellow; 'CM:' also works)
    AG: Prescription                     <- aggregate (design level, large yellow)
    R:  Only the issuing doctor cancels  <- business rule (design level, lilac)
    ~~E: Review button clicked~~         <- struck through = removed (ignored)

Prefixes are case-insensitive and may follow a list bullet. Notes are read in order:
left-to-right time within a lane, top-to-bottom within a column. Each heading starts a
new segment; the command/event/policy grammar is checked inside a segment.

Checks (Book Step 2 and the Step 7 design level, paraphrased):

* every level: events are past-tense business facts, never UI or integration details;
  near-duplicates (difflib >= 0.85) are reported for the authors to decide, never
  removed; events belong to named swim lanes once lanes exist ("stopping at the
  snake" otherwise); hot spots, comments and external systems sit next to a note;
  open hot spots are counted; hard-to-reverse events are suggested as pivotal;
  kickoff processes without a matching lane are listed with probing questions;
* process and design levels: a command has an actor (or is triggered by a policy) and
  is followed by an event; policies follow events; on process-level boards a command
  must not merely echo its event's words (design-level boards are exempt: there a
  command named after its event is the usual aggregate-method shape);
* design level: an aggregate guards each command's state change, and one command
  touches one aggregate.

Examples:
    >>> board = parse_board("## Lane: Billing\nE: Invoice sent\n")
    >>> [n.kind for n in board.notes], board.level
    (['event'], 'big-picture')
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from types import MappingProxyType

from pragmatic_arch.core.model import Finding, Severity, priority_key
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.domain.coverage import (
    HEADING,
    Coverage,
    ProcessRef,
    check_coverage,
    parse_processes_section,
)
from pragmatic_arch.domain.lexicon import (
    clean,
    has_past_tense,
    irreversible_verb,
    similarity,
    stems,
    strip_markup,
    technical_terms,
    words,
)
from pragmatic_arch.domain.mermaid import edge, label, node
from pragmatic_arch.domain.report import LintReport

NOTE_PREFIXES: Mapping[str, str] = MappingProxyType(
    {
        "E": "event",
        "C": "command",
        "A": "actor",
        "P": "policy",
        "RM": "read_model",
        "X": "external_system",
        "HS": "hot_spot",
        "N": "comment",
        "CM": "comment",
        "AG": "aggregate",
        "R": "rule",
    }
)
"""Line prefix to note kind."""

NOTE_KINDS: tuple[str, ...] = (
    "event",
    "command",
    "actor",
    "policy",
    "read_model",
    "external_system",
    "hot_spot",
    "comment",
    "aggregate",
    "rule",
)
LEVELS: tuple[str, ...] = ("big-picture", "process", "design")
PROCESS_KINDS = frozenset({"actor", "command", "policy", "read_model"})
DESIGN_KINDS = frozenset({"aggregate", "rule"})
ATTACHMENTS = frozenset({"hot_spot", "comment", "external_system"})
DUPLICATE_RATIO = 0.85
"""difflib ratio from which two events are near-duplicates (02a automation item 3)."""
MAX_DUPLICATE_EVENTS = 300
"""Events compared pairwise for near-duplicates (bounds the quadratic check)."""

_NOTE = re.compile(r"^(RM|HS|CM|AG|E|C|A|P|X|N|R)\s*:\s*(.*)$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*+]\s+)?")
_LANE = re.compile(r"^(?:swim\s*)?lane\b\s*:?\s*(.*)$", re.IGNORECASE)
_META = re.compile(r"^(level|state)\s*:\s*(.+)$", re.IGNORECASE)
# ``(?<!\s)`` starts the leading space at the run's first character (the leftmost match
# anyway); without it every suffix of a long whitespace run is re-scanned (quadratic).
_PIVOTAL = re.compile(
    r"(?<!\s)\s*[\[(]\s*(?:p|pivotal)\s*[\])]\s*$|^\s*[\[(]\s*(?:p|pivotal)\s*[\])]\s*",
    re.IGNORECASE,
)
_RESOLVED = re.compile(
    r"^(?:\[\s*x\s*\]|\[\s*(?:resolved|done)\s*\]|\(\s*(?:resolved|done)\s*\)|[✓✔])\s*",
    re.IGNORECASE,
)
_OPEN_BOX = re.compile(r"^\[\s\]\s*")
_STEP = 2
_DESIGN_STEP = 7

RULES: tuple[Rule, ...] = (
    Rule(
        "ES-EMPTY",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "No sticky notes were found on the board.",
        "Write one note per line with a type prefix (E:, C:, A:, P:, RM:, X:, HS:, N:, "
        "AG:, R:) under '## Lane: <name>' headings.",
    ),
    Rule(
        "ES-NOT-PAST-TENSE",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "An event is not phrased as a past-tense business fact.",
        "Rename it to something that already happened (e.g. 'Appointment scheduled'); a "
        "present-tense or imperative name is usually a command.",
    ),
    Rule(
        "ES-TECHNICAL-EVENT",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "An event describes a UI or integration detail, not a business fact.",
        "Remove technical events (clicks, API requests, exports, rows) from the board; "
        "keep only facts a domain expert would recognise.",
    ),
    Rule(
        "ES-NEAR-DUPLICATE",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "Two events look like duplicates.",
        "Ask their authors: remove one if they are the same fact, keep both if they "
        "belong to different business operations.",
    ),
    Rule(
        "ES-NO-LANES",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "Events are ordered but not grouped into swim lanes.",
        "Mark pivotal events and group the timeline into named, cohesive swim lanes; an "
        "ungrouped snake only shows sequence.",
    ),
    Rule(
        "ES-EVENT-OUTSIDE-LANE",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "An event is not in any swim lane.",
        "Place every event in the lane of the subprocess it belongs to, keeping its "
        "position in time.",
    ),
    Rule(
        "ES-UNNAMED-LANE",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A swim lane has no name.",
        "Let the participants name each lane after the cohesive subprocess it holds.",
    ),
    Rule(
        "ES-UNATTACHED-NOTE",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "A hot spot, comment or external system is not attached to a note.",
        "Place it right after the event or command it clarifies or interacts with.",
    ),
    Rule(
        "ES-OPEN-HOT-SPOTS",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "The board has open hot spots.",
        "Carry open questions into the hot-spot backlog and resolve them in the next "
        "(in-depth) workshop.",
    ),
    Rule(
        "ES-PIVOTAL-CANDIDATE",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "An event looks hard to reverse but is not marked pivotal.",
        "Ask how hard it is to undo and who must be contacted; if reversal is costly, "
        "mark it [p] and consider a subprocess boundary there.",
    ),
    Rule(
        "ES-COMMAND-NO-ACTOR",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A command has no actor and is not triggered by a policy.",
        "Put the actor who issues it (A:) right before the command, or the policy that "
        "triggers it.",
    ),
    Rule(
        "ES-COMMAND-NO-EVENT",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "A command is not followed by the event it causes.",
        "Add the resulting business event after the command (or merge the command into "
        "the one that does produce it).",
    ),
    Rule(
        "ES-POLICY-NOT-AFTER-EVENT",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A policy does not follow an event.",
        "Policies react to events: place the policy after the event that triggers it.",
    ),
    Rule(
        "ES-COMMAND-ECHO",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A command only repeats the words of its event.",
        "Name the real activity behind the command (e.g. 'Analyse exam results' instead "
        "of 'Prepare treatment plan'), or drop a redundant event.",
    ),
    Rule(
        "ES-LEVEL-MISMATCH",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "The board mixes notes from a deeper Event Storming level.",
        "Keep levels apart: start a new Process or Design Level board instead of "
        "overwriting the higher-level one.",
    ),
    Rule(
        "ES-NO-AGGREGATE",
        "anemic-domain-model",
        Severity.LOW,
        _DESIGN_STEP,
        "A design-level command reaches its event without an aggregate.",
        "Group the commands, rules and events that guard the same state and place the "
        "aggregate between the rules and the event.",
    ),
    Rule(
        "ES-MULTI-AGGREGATE",
        "anemic-domain-model",
        Severity.INFO,
        _DESIGN_STEP,
        "One command touches several aggregates.",
        "A use case changing more than one aggregate signals wrong boundaries; revisit "
        "them so each command touches one aggregate.",
    ),
    Rule(
        "ES-COVERAGE-GAP",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "A kickoff process has no matching swim lane.",
        "Probe the missing area (who, first step, end event, documents, systems) or plan "
        "an in-depth workshop; coarse sessions often miss whole areas.",
    ),
    Rule(
        "ES-COVERAGE-UNKNOWN",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "Discovery coverage could not be checked: no kickoff process list.",
        "Add a '## Processes' section (or a domain block / context-map.json beside the "
        "board) listing the kickoff process areas.",
    ),
)
"""Every ``ES-`` rule (ids are a stable surface)."""

_RULE = MappingProxyType({rule.id: rule for rule in RULES})


@dataclass(frozen=True)
class Note:
    """One sticky note.

    Attributes:
        kind: One of :data:`NOTE_KINDS`.
        text: Note text without prefix and markers.
        line: 1-based line.
        lane: Lane name (``""`` for an unnamed lane, ``None`` outside lanes).
        lane_index: Index of the lane in :attr:`Board.lanes`, or ``None``.
        segment: Heading-delimited segment number.
        pivotal: Event marked pivotal.
        resolved: Hot spot marked resolved.
    """

    kind: str
    text: str
    line: int
    lane: str | None = None
    lane_index: int | None = None
    segment: int = 0
    pivotal: bool = False
    resolved: bool = False


@dataclass(frozen=True)
class Lane:
    """A swim lane heading.

    Attributes:
        name: Lane name (may be empty).
        line: Line of the heading.
    """

    name: str
    line: int


@dataclass(frozen=True)
class Board:
    """A parsed Event Storming board.

    Attributes:
        path: Path as given.
        declared_level: ``Level:`` value when valid.
        level: Declared level, else inferred from note kinds.
        state: ``State:`` value (``as-is``/``to-be``), if any.
        notes: Notes in document order.
        lanes: Lanes in document order.
        processes: Kickoff processes from the board's own ``## Processes`` section.
        removed: Struck-through notes.
    """

    path: str
    declared_level: str | None
    level: str
    state: str | None
    notes: tuple[Note, ...]
    lanes: tuple[Lane, ...]
    processes: tuple[ProcessRef, ...]
    removed: int = 0


@dataclass(frozen=True)
class Hit:
    """A rule match before it becomes a finding.

    Attributes:
        rule_id: Rule id.
        message: Specific message.
        line: Line, if any.
        key: Fingerprint key.
        evidence: Evidence text.
        severity: Severity override.
    """

    rule_id: str
    message: str
    line: int | None
    key: str
    evidence: str = ""
    severity: Severity | None = None


# --------------------------------------------------------------------------- parsing


def normalise_level(raw: str) -> str | None:
    """Map a ``Level:`` value to ``big-picture``, ``process`` or ``design``.

    Args:
        raw: Value as written (``Big Picture``, ``process level`` ...).

    Returns:
        Canonical level or ``None``.
    """
    key = re.sub(r"[\s_]+", "-", raw.strip().lower()).removesuffix("-level")
    return key if key in LEVELS else None


def _note_text(kind: str, body: str) -> tuple[str, bool, bool]:
    """Strip markers from a note body.

    Args:
        kind: Note kind.
        body: Text after the prefix.

    Returns:
        ``(text, pivotal, resolved)``.
    """
    pivotal = bool(_PIVOTAL.search(body)) and kind == "event"
    body = _PIVOTAL.sub("", body)
    resolved = False
    if kind == "hot_spot":
        resolved = bool(_RESOLVED.match(body))
        body = _OPEN_BOX.sub("", _RESOLVED.sub("", body))
    return clean(body).rstrip(" .;,"), pivotal, resolved


def _struck(text: str) -> tuple[str, bool]:
    """Remove a ``~~...~~`` strike-through wrapper.

    Args:
        text: Line or note body.

    Returns:
        ``(inner text, struck?)``.
    """
    if len(text) >= 4 and text.startswith("~~") and text.endswith("~~"):
        return text[2:-2].strip(), True
    return text, False


def _parse_note(line: str) -> tuple[str, str, bool, bool] | bool | None:
    """Parse one line as a note.

    Args:
        line: Line without its bullet.

    Returns:
        ``(kind, text, pivotal, resolved)``, ``True`` for a removed note, or ``None``.
    """
    inner, struck = _struck(line)
    match = _NOTE.match(inner)
    if not match:
        return None
    kind = NOTE_PREFIXES[match.group(1).upper()]
    body, struck_body = _struck(match.group(2).strip())
    if struck or struck_body:
        return True
    text, pivotal, resolved = _note_text(kind, body)
    return (kind, text, pivotal, resolved) if text else None


def parse_board(text: str, *, path: str = "") -> Board:
    """Parse board text (see the module docstring for the format).

    Args:
        text: Board Markdown.
        path: Path recorded on the board.

    Returns:
        The board; never raises.
    """
    notes: list[Note] = []
    lanes: list[Lane] = []
    meta: dict[str, str] = {}
    lane: int | None = None
    lane_depth = segment = removed = 0
    for number, raw in enumerate(text.splitlines(), 1):
        heading = HEADING.match(raw)
        if heading:
            segment += 1
            depth, title = len(heading.group(1)), strip_markup(heading.group(2))
            named = _LANE.match(title)
            if named:
                lanes.append(Lane(named.group(1).strip(), number))
                lane, lane_depth = len(lanes) - 1, depth
            elif lane is not None and depth <= lane_depth:
                lane = None
            continue
        line = _BULLET.sub("", raw, count=1).strip()
        field = _META.match(line)
        if field:
            meta.setdefault(field.group(1).lower(), field.group(2).strip())
            continue
        parsed = _parse_note(line)
        if parsed is True:
            removed += 1
        elif isinstance(parsed, tuple):
            kind, note_text, pivotal, resolved = parsed
            name = None if lane is None else lanes[lane].name
            notes.append(Note(kind, note_text, number, name, lane, segment, pivotal, resolved))
    declared = normalise_level(meta.get("level", ""))
    state = meta.get("state")
    return Board(
        path=path,
        declared_level=declared,
        level=declared or _infer_level(notes),
        state=re.sub(r"\s+", "-", state.lower()) if state else None,
        notes=tuple(notes),
        lanes=tuple(lanes),
        processes=parse_processes_section(text),
        removed=removed,
    )


def _infer_level(notes: Iterable[Note]) -> str:
    """Infer the Event Storming level from the note kinds present.

    Args:
        notes: Notes.

    Returns:
        ``design`` with aggregates/rules, ``process`` with actors/commands/policies/read
        models, else ``big-picture``.
    """
    kinds = {n.kind for n in notes}
    if kinds & DESIGN_KINDS:
        return "design"
    return "process" if kinds & PROCESS_KINDS else "big-picture"


# --------------------------------------------------------------------------- checks


def _events(board: Board) -> list[Note]:
    """Return the board's events.

    Args:
        board: Board.

    Returns:
        Events in order.
    """
    return [n for n in board.notes if n.kind == "event"]


def _naming(board: Board) -> Iterator[Hit]:
    """Check that events are past-tense business facts.

    Args:
        board: Board.

    Yields:
        ``ES-NOT-PAST-TENSE`` and ``ES-TECHNICAL-EVENT`` hits.
    """
    for ev in _events(board):
        if not has_past_tense(ev.text):
            yield Hit(
                "ES-NOT-PAST-TENSE",
                f"Event '{ev.text}' is not in the past tense.",
                ev.line,
                ev.text,
                ev.text,
            )
        terms = technical_terms(ev.text)
        if terms:
            yield Hit(
                "ES-TECHNICAL-EVENT",
                f"Event '{ev.text}' looks technical ({', '.join(terms)}).",
                ev.line,
                ev.text,
                ev.text,
            )


def near_duplicate(a: str, b: str) -> bool:
    """Tell whether two event texts are probably the same fact.

    Texts must be at least :data:`DUPLICATE_RATIO` similar, and the words that differ
    must pair up as near-identical spellings (so "plan prepared" and "plan agreed" are
    different facts, while a typo is a duplicate).

    Args:
        a: First text.
        b: Second text.

    Returns:
        ``True`` for duplicates.
    """
    left, right = " ".join(words(a)), " ".join(words(b))
    if left == right:
        return True
    matcher = SequenceMatcher(None, left, right)
    for ratio in (matcher.real_quick_ratio, matcher.quick_ratio, matcher.ratio):
        if ratio() < DUPLICATE_RATIO:
            return False
    only_a, only_b = stems(a) - stems(b), stems(b) - stems(a)
    return len(only_a) == len(only_b) and all(
        any(similarity(x, y) >= 0.8 for y in only_b) for x in only_a
    )


def _duplicates(board: Board) -> Iterator[Hit]:
    """Report near-duplicate events (report only; never removed).

    Args:
        board: Board.

    Yields:
        ``ES-NEAR-DUPLICATE`` hits: LOW in one lane, INFO across lanes.
    """
    events = _events(board)[:MAX_DUPLICATE_EVENTS]
    for i, first in enumerate(events):
        for second in events[i + 1 :]:
            if near_duplicate(first.text, second.text):
                same = first.lane_index == second.lane_index
                yield Hit(
                    "ES-NEAR-DUPLICATE",
                    f"Events '{first.text}' (line {first.line}) and "
                    f"'{second.text}' look like duplicates; ask their authors.",
                    second.line,
                    f"{first.text}|{second.text}",
                    second.text,
                    None if same else Severity.INFO,
                )


def _lanes(board: Board) -> Iterator[Hit]:
    """Check swim lanes: grouping exists, events sit in lanes, lanes are named.

    Args:
        board: Board.

    Yields:
        Lane hits.
    """
    events = _events(board)
    if not board.lanes:
        if len(events) >= 3:
            yield Hit(
                "ES-NO-LANES",
                f"{len(events)} events are not grouped into swim lanes.",
                None,
                "no-lanes",
            )
        return
    for ev in events:
        if ev.lane_index is None:
            yield Hit(
                "ES-EVENT-OUTSIDE-LANE",
                f"Event '{ev.text}' is outside every swim lane.",
                ev.line,
                ev.text,
                ev.text,
            )
    for lane in board.lanes:
        if not lane.name:
            yield Hit(
                "ES-UNNAMED-LANE",
                f"The swim lane at line {lane.line} has no name.",
                lane.line,
                f"lane@{lane.line}",
            )


def _segments(board: Board) -> list[list[Note]]:
    """Split the notes into heading-delimited segments.

    Args:
        board: Board.

    Returns:
        Segments in order, each a list of notes.
    """
    groups: dict[int, list[Note]] = {}
    for note in board.notes:
        groups.setdefault(note.segment, []).append(note)
    return list(groups.values())


def _attachments(board: Board) -> Iterator[Hit]:
    """Report hot spots, comments and external systems with nothing to attach to.

    Args:
        board: Board.

    Yields:
        ``ES-UNATTACHED-NOTE`` hits.
    """
    for segment in _segments(board):
        for note in segment:
            if note.kind not in ATTACHMENTS:
                break
            yield Hit(
                "ES-UNATTACHED-NOTE",
                f"{note.kind.replace('_', ' ').capitalize()} "
                f"'{note.text}' precedes every note of its section.",
                note.line,
                note.text,
                note.text,
            )


def _hot_spots(board: Board) -> Iterator[Hit]:
    """Count open hot spots.

    Args:
        board: Board.

    Yields:
        At most one ``ES-OPEN-HOT-SPOTS`` hit.
    """
    open_spots = [n for n in board.notes if n.kind == "hot_spot" and not n.resolved]
    if open_spots:
        yield Hit(
            "ES-OPEN-HOT-SPOTS",
            f"{len(open_spots)} open hot spot(s), first: '{open_spots[0].text}'.",
            open_spots[0].line,
            "open-hot-spots",
        )


def _pivotal(board: Board) -> Iterator[Hit]:
    """Suggest pivotal events from irreversibility verbs.

    Args:
        board: Board.

    Yields:
        ``ES-PIVOTAL-CANDIDATE`` hits.
    """
    for ev in _events(board):
        verb = irreversible_verb(ev.text)
        if verb and not ev.pivotal:
            yield Hit(
                "ES-PIVOTAL-CANDIDATE",
                f"Event '{ev.text}' ({verb}) may be pivotal.",
                ev.line,
                ev.text,
                ev.text,
            )


def _neighbour(
    seq: Sequence[Note], start: int, step: int, skip: frozenset[str]
) -> tuple[int, Note] | None:
    """Find the nearest note before or after ``start`` whose kind is not skipped.

    Args:
        seq: Segment notes.
        start: Index of the reference note.
        step: ``-1`` (previous) or ``1`` (next).
        skip: Kinds to step over.

    Returns:
        ``(index, note)`` or ``None``.
    """
    index = start + step
    while 0 <= index < len(seq):
        if seq[index].kind not in skip:
            return index, seq[index]
        index += step
    return None


_BEFORE_COMMAND = ATTACHMENTS | {"read_model"}
_AFTER_COMMAND = ATTACHMENTS | {"read_model", "rule", "aggregate"}


def _command_hits(board: Board, seq: Sequence[Note], index: int) -> Iterator[Hit]:
    """Check one command: actor or policy before it, event after it, no echo, aggregate.

    Args:
        board: Board.
        seq: Segment notes.
        index: Index of the command.

    Yields:
        Command hits.
    """
    cmd = seq[index]
    before = _neighbour(seq, index, -1, _BEFORE_COMMAND)
    if before is None or before[1].kind not in ("actor", "policy"):
        yield Hit(
            "ES-COMMAND-NO-ACTOR",
            f"Command '{cmd.text}' has no actor or triggering policy.",
            cmd.line,
            cmd.text,
            cmd.text,
        )
    after = _neighbour(seq, index, 1, _AFTER_COMMAND)
    if after is None or after[1].kind != "event":
        yield Hit(
            "ES-COMMAND-NO-EVENT",
            f"Command '{cmd.text}' is not followed by an event.",
            cmd.line,
            cmd.text,
            cmd.text,
        )
        return
    event = after[1]
    # The echo smell is a Process Level naming rule (02b D2); on Design Level boards a
    # command named after its event is the normal aggregate-method shape (07c P5).
    if board.level != "design" and stems(cmd.text) and stems(cmd.text) == stems(event.text):
        yield Hit(
            "ES-COMMAND-ECHO",
            f"Command '{cmd.text}' only echoes event '{event.text}'.",
            cmd.line,
            f"{cmd.text}|{event.text}",
            cmd.text,
        )
    if board.level == "design":
        aggregates = {n.text for n in seq[index + 1 : after[0]] if n.kind == "aggregate"}
        if not aggregates:
            yield Hit(
                "ES-NO-AGGREGATE",
                f"Command '{cmd.text}' reaches '{event.text}' without an aggregate.",
                cmd.line,
                cmd.text,
                cmd.text,
            )
        elif len(aggregates) > 1:
            yield Hit(
                "ES-MULTI-AGGREGATE",
                f"Command '{cmd.text}' touches "
                f"{len(aggregates)} aggregates ({', '.join(sorted(aggregates))}).",
                cmd.line,
                cmd.text,
                cmd.text,
            )


def _sequence(board: Board) -> Iterator[Hit]:
    """Check the process/design grammar inside each segment.

    Args:
        board: Board.

    Yields:
        Command and policy hits (none on big-picture boards).
    """
    if board.level == "big-picture":
        return
    for seq in _segments(board):
        for index, note in enumerate(seq):
            if note.kind == "command":
                yield from _command_hits(board, seq, index)
            elif note.kind == "policy":
                before = _neighbour(seq, index, -1, ATTACHMENTS)
                if before is None or before[1].kind != "event":
                    yield Hit(
                        "ES-POLICY-NOT-AFTER-EVENT",
                        f"Policy '{note.text}' does not follow an event.",
                        note.line,
                        note.text,
                        note.text,
                    )


def _level_mismatch(board: Board) -> Iterator[Hit]:
    """Report notes from a deeper level than the declared one.

    Args:
        board: Board.

    Yields:
        ``ES-LEVEL-MISMATCH`` hits (at most one per deeper level).
    """
    declared = board.declared_level
    deeper: list[tuple[frozenset[str], str]] = []
    if declared in ("big-picture", "process"):
        deeper.append((DESIGN_KINDS, "design-level notes (aggregates, rules)"))
    if declared == "big-picture":
        deeper.append((PROCESS_KINDS, "process-level notes (actors, commands, policies)"))
    for kinds, what in deeper:
        first = next((n for n in board.notes if n.kind in kinds), None)
        if first is not None:
            yield Hit(
                "ES-LEVEL-MISMATCH",
                f"A {declared} board contains {what}.",
                first.line,
                what,
                first.text,
            )


CHECKS: tuple[Callable[[Board], Iterable[Hit]], ...] = (
    _naming,
    _duplicates,
    _lanes,
    _attachments,
    _hot_spots,
    _pivotal,
    _sequence,
    _level_mismatch,
)
"""Registry of board checks (open for extension)."""


def _coverage(
    board: Board, processes: Sequence[ProcessRef], source: str
) -> tuple[Coverage | None, list[Hit]]:
    """Run the discovery-coverage check.

    Args:
        board: Board.
        processes: Fallback process list (used when the board has none of its own).
        source: Where the fallback list came from.

    Returns:
        ``(coverage or None, hits)``.
    """
    own = bool(board.processes)
    refs = board.processes if own else tuple(processes)
    if not refs:
        return None, [
            Hit(
                "ES-COVERAGE-UNKNOWN",
                "No kickoff process list was found.",
                None,
                "coverage-unknown",
            )
        ]
    names = list(dict.fromkeys(lane.name for lane in board.lanes if lane.name))
    result = check_coverage(
        refs,
        names,
        source=(board.path or "board") if own else (source or "processes"),
        basis="lanes" if names else "text",
        text=" ".join(n.text for n in board.notes),
    )
    where = "swim lane" if names else "note"
    hits = [
        Hit(
            "ES-COVERAGE-GAP",
            f"Kickoff process '{item.process}' has no matching {where} on the board.",
            item.line if own else None,
            item.process,
            item.process,
        )
        for item in result.uncovered
    ]
    return result, hits


def _summary(board: Board) -> dict[str, object]:
    """Summarise a board.

    Args:
        board: Board.

    Returns:
        JSON-compatible facts.
    """
    counts = Counter(n.kind for n in board.notes)
    return {
        "level": board.level,
        "declared_level": board.declared_level,
        "state": board.state,
        "notes": {kind: counts[kind] for kind in NOTE_KINDS if counts[kind]},
        "lanes": [lane.name or "(unnamed)" for lane in board.lanes],
        "open_hot_spots": sum(1 for n in board.notes if n.kind == "hot_spot" and not n.resolved),
        "pivotal_events": [n.text for n in board.notes if n.pivotal],
        "removed_notes": board.removed,
    }


def _finding(hit: Hit, path: str) -> Finding:
    """Turn a hit into a finding.

    Args:
        hit: Hit.
        path: File path ("" = no location).

    Returns:
        The finding.
    """
    return _RULE[hit.rule_id].at(
        path or None,
        hit.line,
        evidence=hit.evidence,
        key=hit.key,
        message=hit.message,
        severity=hit.severity,
    )


def lint_board(
    board: Board, processes: Sequence[ProcessRef] = (), *, source: str = ""
) -> LintReport:
    """Lint a parsed board.

    Args:
        board: Board.
        processes: Kickoff processes used when the board has no ``## Processes`` section.
        source: Where ``processes`` came from (reported).

    Returns:
        The report with findings, most severe first.
    """
    coverage: Coverage | None = None
    if not board.notes:
        hits = [Hit("ES-EMPTY", "No sticky notes were found on the board.", None, "empty")]
    else:
        hits = [hit for check in CHECKS for hit in check(board)]
        coverage, gaps = _coverage(board, processes, source)
        hits += gaps
    findings = sorted((_finding(h, board.path) for h in hits), key=priority_key)
    return LintReport("board", board.path, _summary(board), tuple(findings), coverage)


# --------------------------------------------------------------------------- Mermaid

_SHAPES: Mapping[str, str] = MappingProxyType(
    {
        "event": "box",
        "command": "box",
        "actor": "stadium",
        "policy": "hexagon",
        "read_model": "parallelogram",
        "external_system": "subroutine",
        "hot_spot": "flag",
        "comment": "round",
        "aggregate": "box",
        "rule": "hexagon",
    }
)
_COLOURS: Mapping[str, str] = MappingProxyType(
    {
        "event": "#fdba74",
        "command": "#93c5fd",
        "actor": "#fef08a",
        "policy": "#c4b5fd",
        "read_model": "#86efac",
        "external_system": "#f9a8d4",
        "hot_spot": "#fca5a5",
        "comment": "#fef9c3",
        "aggregate": "#fde047",
        "rule": "#ddd6fe",
    }
)
"""Legend colours (orange events, blue commands, purple policies, ...)."""


def _node_line(note: Note, indent: str) -> str:
    """Declare one note as a node.

    Args:
        note: Note.
        indent: Indentation.

    Returns:
        Statement.
    """
    text = label(note.text) + (" (p)" if note.pivotal else "")
    return indent + node(f"n{note.line}", text, _SHAPES[note.kind])


def _edges(board: Board) -> list[str]:
    """Chain flow notes per segment; attach supporting notes with dotted lines.

    Args:
        board: Board.

    Returns:
        Edge statements.
    """
    lines: list[str] = []
    for seq in _segments(board):
        previous: Note | None = None
        for note in seq:
            if previous is not None:
                style = "dotted-line" if note.kind in ATTACHMENTS else "solid"
                lines.append("  " + edge(f"n{previous.line}", f"n{note.line}", style=style))
            if note.kind not in ATTACHMENTS:
                previous = note
    return lines


def board_mermaid(board: Board) -> str:
    """Render a board as a Mermaid flowchart with one subgraph per swim lane.

    Args:
        board: Board.

    Returns:
        Diagram source ending with a newline.
    """
    lines = ["flowchart LR", f"  %% Event Storming board ({board.level} level)"]
    for index, lane in enumerate(board.lanes):
        title = label(lane.name) or "(unnamed lane)"
        lines += [f'  subgraph lane_{index + 1}["{title}"]', "    direction LR"]
        lines += [_node_line(n, "    ") for n in board.notes if n.lane_index == index]
        lines.append("  end")
    lines += [_node_line(n, "  ") for n in board.notes if n.lane_index is None]
    lines += _edges(board)
    lines += [
        f"  classDef {kind} fill:{colour},stroke:#374151,color:#111"
        for kind, colour in _COLOURS.items()
    ]
    lines += [f"  class n{n.line} {n.kind}" for n in board.notes]
    return "\n".join(lines) + "\n"

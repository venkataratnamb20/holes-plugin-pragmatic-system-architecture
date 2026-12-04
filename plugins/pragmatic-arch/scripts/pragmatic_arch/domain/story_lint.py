r"""Domain Storytelling linter (``*.story.md``; ``DS-`` rules) and Mermaid export.

Story text format::

    # Story: Patient treatment
    Granularity: coarse | between | fine     (optional; coarse is the high-level default)
    State: as-is | to-be                     (optional)

    ## Actors                                <- roles, never personal names
    - Patient
    - Front desk (group)

    ## Processes                             <- kickoff process list (discovery coverage)
    - Drug prescription

    ## Group: Appointment Scheduling         <- a cohesive group of sentences
    1. Patient makes a call to the Front desk
    2. Front desk schedules an appointment
    Annotation 2: if no slot is free, the patient is put on a waiting list
    > a blockquote is an annotation on the previous sentence

Each sentence is ``n. Actor verb WorkObject [preposition ReceivingActor]``. Declared
actors are matched first (longest name wins); otherwise the verb is found from a verb
list or its ``-s``/``-ed`` form. Explicit forms are accepted too:
``n. Actor | verb | work object | to | Actor`` and ``n. [Actor] verb object to [Actor]``.

Checks (Book Step 2, paraphrased): numbering is contiguous; each sentence names an
actor, a verb and a work object; actors are roles (not first names) and, when an
``## Actors`` list exists, declared; overview stories keep negative or conditional paths
in annotations, not sentences; sentences are outlined in groups (hints point at
actor-and-object changes); annotations point at existing sentences; kickoff processes
without a matching group are listed with probing questions.

Examples:
    >>> story = parse_story("1. Front desk sends the invoice to the patient\n")
    >>> s = story.sentences[0]
    >>> s.actor, s.verb, s.work_object, s.preposition, s.target
    ('Front desk', 'sends', 'invoice', 'to', 'patient')
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.model import Finding, Severity, priority_key
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.domain.coverage import (
    HEADING,
    LIST_ITEM,
    Coverage,
    ProcessRef,
    check_coverage,
    parse_processes_section,
)
from pragmatic_arch.domain.lexicon import (
    ARTICLES,
    PARTICLES,
    PREPOSITIONS,
    clean,
    conditional_words,
    is_known_verb,
    is_verb_like,
    looks_like_personal_name,
    stems,
    strip_markup,
)
from pragmatic_arch.domain.mermaid import edge, label, make_ids, node
from pragmatic_arch.domain.report import LintReport

__all__ = ["RULES", "LintReport", "lint_story", "parse_story", "split_sentence", "story_mermaid"]

_SENTENCE = re.compile(r"^\s*(\d{1,6})[.)]\s+(\S.*)$")
_GROUP = re.compile(r"^(?:group|area)\b\s*:?\s*(.*)$", re.IGNORECASE)
_ACTORS = re.compile(r"^(?:actors?|roles?)\b", re.IGNORECASE)
_PROCESSES = re.compile(r"^(?:kickoff\s+)?process(?:es|\s+list)\b", re.IGNORECASE)
_ANNOTATION = re.compile(r"^(?:annotation|note)\s*(\d{1,6})?\s*:\s*(.+)$", re.IGNORECASE)
_QUOTE = re.compile(r"^>\s*(.+)$")
_META = re.compile(r"^(granularity|state)\s*:\s*(.+)$", re.IGNORECASE)
# ``(?<!\s)``: start at a whitespace run's first character (quadratic on long runs otherwise).
_KIND_SUFFIX = re.compile(r"(?<!\s)\s*\((?:person|group|system|role)\)\s*$", re.IGNORECASE)
_STEP = 2
MAX_HINTS = 5
"""Boundary hints quoted in the ``DS-NO-GROUPS`` message."""

RULES: tuple[Rule, ...] = (
    Rule(
        "DS-EMPTY",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "No numbered sentences were found in the story.",
        "Write one sentence per line: 'n. Actor verb WorkObject [to Actor]', numbered in "
        "the order the storyteller tells them.",
    ),
    Rule(
        "DS-NUMBERING",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "Sentence numbering is not contiguous.",
        "Number activities 1, 2, 3 ... in telling order so the story reads without a narrator.",
    ),
    Rule(
        "DS-INCOMPLETE",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "A sentence lacks an actor, a verb or a work object.",
        "Every activity links an actor, through a verb, to a work object (and optionally "
        "on to a receiving actor).",
    ),
    Rule(
        "DS-PERSONAL-NAME",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "An actor is named after a person instead of a role.",
        "Name actors by their role (Doctor, Front desk), never by personal names.",
    ),
    Rule(
        "DS-UNDECLARED-ACTOR",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "An actor is not in the story's declared actors.",
        "Add the role to '## Actors' or reuse the declared name, so one role is not "
        "split across spellings.",
    ),
    Rule(
        "DS-CONDITIONAL",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "An overview sentence describes a conditional or negative path.",
        "Keep overview stories on the main path: attach an annotation and model the "
        "alternative path in a separate story.",
    ),
    Rule(
        "DS-NO-GROUPS",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "The story has no groups.",
        "Outline cohesive groups where the activity, the actor or the meaning of a work "
        "object changes; groups become candidate subdomains.",
    ),
    Rule(
        "DS-UNGROUPED",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "A sentence lies outside every group.",
        "Place every sentence in the cohesive group it belongs to.",
    ),
    Rule(
        "DS-DANGLING-ANNOTATION",
        "domain-discovery",
        Severity.LOW,
        _STEP,
        "An annotation refers to a sentence that does not exist.",
        "Attach the annotation to an existing sentence number.",
    ),
    Rule(
        "DS-COVERAGE-GAP",
        "domain-discovery",
        Severity.MEDIUM,
        _STEP,
        "A kickoff process has no matching group in the story.",
        "Ask targeted questions about the missing area, or tell a finer-grained story; "
        "storytellers skip what seems obvious to them.",
    ),
    Rule(
        "DS-COVERAGE-UNKNOWN",
        "domain-discovery",
        Severity.INFO,
        _STEP,
        "Discovery coverage could not be checked: no kickoff process list.",
        "Add a '## Processes' section (or a domain block / context-map.json beside the "
        "story) listing the kickoff process areas.",
    ),
)
"""Every ``DS-`` rule (ids are a stable surface)."""

_RULE = MappingProxyType({rule.id: rule for rule in RULES})


@dataclass(frozen=True)
class Sentence:
    """One numbered activity.

    Attributes:
        n: Number as written.
        text: Sentence text.
        line: 1-based line.
        actor: Acting role.
        verb: Activity verb (with particle or leading preposition).
        work_object: Work object.
        preposition: Preposition before the receiving actor.
        target: Receiving actor.
        group: Group name, or ``None``.
    """

    n: int
    text: str
    line: int
    actor: str
    verb: str
    work_object: str
    preposition: str = ""
    target: str = ""
    group: str | None = None


@dataclass(frozen=True)
class Group:
    """A named group of sentences.

    Attributes:
        name: Group name.
        line: Heading line.
    """

    name: str
    line: int


@dataclass(frozen=True)
class Annotation:
    """A free-text note attached to a sentence.

    Attributes:
        attached_to: Sentence number, or ``None``.
        text: Note text.
        line: 1-based line.
    """

    attached_to: int | None
    text: str
    line: int


@dataclass(frozen=True)
class Story:
    """A parsed domain story.

    Attributes:
        path: Path as given.
        granularity: ``coarse``, ``between``, ``fine`` or ``None``.
        state: ``as-is``/``to-be`` or ``None``.
        actors: Declared actors (roles).
        sentences: Sentences in document order.
        groups: Groups in document order.
        annotations: Annotations in document order.
        processes: Kickoff processes from the story's own section.
    """

    path: str
    granularity: str | None
    state: str | None
    actors: tuple[str, ...]
    sentences: tuple[Sentence, ...]
    groups: tuple[Group, ...]
    annotations: tuple[Annotation, ...]
    processes: tuple[ProcessRef, ...]


@dataclass(frozen=True)
class Hit:
    """A rule match before it becomes a finding.

    Attributes:
        rule_id: Rule id.
        message: Specific message.
        line: Line, if any.
        key: Fingerprint key.
        evidence: Evidence text.
    """

    rule_id: str
    message: str
    line: int | None
    key: str
    evidence: str = ""


# --------------------------------------------------------------------------- sentences


def _drop_articles(tokens: Sequence[str]) -> list[str]:
    """Drop leading determiners.

    Args:
        tokens: Words.

    Returns:
        Words without leading articles.
    """
    rest = list(tokens)
    while rest and rest[0].lower() in ARTICLES:
        rest.pop(0)
    return rest


def _bracketed(tokens: Sequence[str]) -> tuple[list[str], list[str]] | None:
    """Split off a ``[Actor name]`` prefix.

    Args:
        tokens: Words.

    Returns:
        ``(actor words, rest)`` or ``None`` when there is no bracketed actor.
    """
    if not tokens or not tokens[0].startswith("["):
        return None
    close = next((i for i, t in enumerate(tokens) if t.endswith("]")), None)
    if close is None:
        return None
    return " ".join(tokens[: close + 1])[1:-1].split(), list(tokens[close + 1 :])


def _split_actor(tokens: Sequence[str], declared: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split a sentence into actor words and the rest.

    Args:
        tokens: Words of the sentence.
        declared: Declared actor names.

    Returns:
        ``(actor words, remaining words starting with the verb)``.
    """
    words = list(tokens[1:] if len(tokens) > 1 and tokens[0].lower() in ARTICLES else tokens)
    bracketed = _bracketed(words)
    if bracketed is not None:
        return bracketed
    lowered = [w.lower() for w in words]
    for name in sorted(declared, key=lambda a: -len(a.split())):
        parts = name.lower().split()
        if parts and lowered[: len(parts)] == parts:
            return words[: len(parts)], words[len(parts) :]
    if words and is_verb_like(words[0]):
        return [], words
    candidates = range(1, len(words))
    index = next(
        (i for i in candidates if words[i][:1].islower() and is_known_verb(words[i])), None
    )
    if index is None:
        index = next((i for i in candidates if is_verb_like(words[i])), len(words))
    return words[:index], words[index:]


def _split_object(tokens: Sequence[str]) -> tuple[str, str, str]:
    """Split the words after the verb into work object, preposition and receiver.

    Args:
        tokens: Words after the verb.

    Returns:
        ``(work object, preposition, receiving actor)``.
    """
    words = _drop_articles(tokens)
    for k in range(1, len(words)):
        target = _drop_articles(words[k + 1 :])
        if words[k].lower() in PREPOSITIONS and target:
            return " ".join(words[:k]), words[k], " ".join(target).strip("[]").strip()
    return " ".join(words), "", ""


def split_sentence(text: str, declared: Sequence[str]) -> tuple[str, str, str, str, str]:
    """Split a story sentence into its parts.

    Args:
        text: Sentence without its number.
        declared: Declared actor names (matched first).

    Returns:
        ``(actor, verb, work object, preposition, receiving actor)``; missing parts are
        empty strings.
    """
    plain = strip_markup(text)
    if "|" in plain:
        parts = [p.strip() for p in plain.split("|")] + [""] * 5
        return parts[0], parts[1], parts[2], parts[3], parts[4]
    actor, rest = _split_actor(plain.split(), declared)
    if not rest:
        return " ".join(actor), "", "", "", ""
    verb, j = [rest[0]], 1
    while j < len(rest) and (
        rest[j].lower() in PARTICLES or (j == 1 and rest[j].lower() in PREPOSITIONS)
    ):
        verb.append(rest[j])
        j += 1
    work_object, preposition, target = _split_object(rest[j:])
    return " ".join(actor), " ".join(verb), work_object, preposition, target


# --------------------------------------------------------------------------- parsing


@dataclass
class _Cursor:
    """Mutable parsing position (local to one :func:`parse_story` call)."""

    section: str = "story"
    group: str | None = None
    group_depth: int = 0
    last_sentence: int | None = None


def _enter_heading(cursor: _Cursor, depth: int, title: str, groups: list[Group], line: int) -> None:
    """Update the cursor for a heading.

    Args:
        cursor: Parsing position (mutated).
        depth: Heading level.
        title: Heading title.
        groups: Groups found so far (appended to).
        line: Heading line.
    """
    named = _GROUP.match(title)
    if named:
        groups.append(Group(named.group(1).strip(), line))
        cursor.section, cursor.group, cursor.group_depth = "story", groups[-1].name, depth
        return
    if _ACTORS.match(title):
        cursor.section = "actors"
    elif _PROCESSES.match(title):
        cursor.section = "processes"
    else:
        cursor.section = "story"
    if cursor.group is not None and depth <= cursor.group_depth:
        cursor.group = None


def _annotation(line: str, cursor: _Cursor, number: int) -> Annotation | None:
    """Parse an annotation line.

    Args:
        line: Stripped line.
        cursor: Parsing position.
        number: Line number.

    Returns:
        The annotation, or ``None``.
    """
    explicit = _ANNOTATION.match(line)
    if explicit:
        target = int(explicit.group(1)) if explicit.group(1) else cursor.last_sentence
        return Annotation(target, clean(explicit.group(2)), number)
    quoted = _QUOTE.match(line)
    return Annotation(cursor.last_sentence, clean(quoted.group(1)), number) if quoted else None


def parse_story(text: str, *, path: str = "") -> Story:
    """Parse story text (see the module docstring for the format).

    Args:
        text: Story Markdown.
        path: Path recorded on the story.

    Returns:
        The story; never raises.
    """
    cursor = _Cursor()
    actors: list[str] = []
    raw_sentences: list[tuple[int, str, int, str | None]] = []
    groups: list[Group] = []
    annotations: list[Annotation] = []
    meta: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        heading = HEADING.match(raw)
        if heading:
            title = strip_markup(heading.group(2))
            _enter_heading(cursor, len(heading.group(1)), title, groups, number)
            continue
        line = raw.strip()
        item = LIST_ITEM.match(raw)
        if cursor.section != "story":
            if cursor.section == "actors" and item:
                name = _KIND_SUFFIX.sub("", strip_markup(item.group(1)))
                actors += [name] if name else []
            continue
        field, sentence = _META.match(line), _SENTENCE.match(raw)
        note = _annotation(line, cursor, number)
        if field:
            meta.setdefault(field.group(1).lower(), field.group(2).strip().lower())
        elif sentence:
            n = int(sentence.group(1))
            raw_sentences.append((n, sentence.group(2).strip(), number, cursor.group))
            cursor.last_sentence = n
        elif note is not None:
            annotations.append(note)
    declared = tuple(dict.fromkeys(actors))
    sentences = tuple(
        Sentence(n, body, line, *split_sentence(body, declared), group)
        for n, body, line, group in raw_sentences
    )
    return Story(
        path=path,
        granularity=meta.get("granularity"),
        state=re.sub(r"\s+", "-", meta["state"]) if "state" in meta else None,
        actors=declared,
        sentences=sentences,
        groups=tuple(groups),
        annotations=tuple(annotations),
        processes=parse_processes_section(text),
    )


# --------------------------------------------------------------------------- checks


def _numbering(story: Story) -> Iterator[Hit]:
    """Check that sentences are numbered 1, 2, 3 ... without gaps or repeats.

    Args:
        story: Story.

    Yields:
        ``DS-NUMBERING`` hits.
    """
    expected = 1
    for s in story.sentences:
        if s.n != expected:
            kind = "skips ahead" if s.n > expected else "repeats or goes back"
            yield Hit(
                "DS-NUMBERING",
                f"Sentence {s.n} {kind}: expected {expected}.",
                s.line,
                f"{s.n}@{expected}",
                s.text,
            )
        expected = s.n + 1


def _completeness(story: Story) -> Iterator[Hit]:
    """Check that each sentence has an actor, a verb and a work object.

    Args:
        story: Story.

    Yields:
        ``DS-INCOMPLETE`` hits.
    """
    for s in story.sentences:
        missing = [
            name
            for name, value in (
                ("actor", s.actor),
                ("verb", s.verb),
                ("work object", s.work_object),
            )
            if not value
        ]
        if missing:
            yield Hit(
                "DS-INCOMPLETE",
                f"Sentence {s.n} has no {' or '.join(missing)}.",
                s.line,
                str(s.n),
                s.text,
            )


def _actors(story: Story) -> Iterator[Hit]:
    """Check that actors are roles and, when declared, known.

    Args:
        story: Story.

    Yields:
        ``DS-PERSONAL-NAME`` and ``DS-UNDECLARED-ACTOR`` hits.
    """
    declared = {a.lower() for a in story.actors}
    for s in story.sentences:
        for who in dict.fromkeys(filter(None, (s.actor, s.target))):
            if looks_like_personal_name(who):
                yield Hit(
                    "DS-PERSONAL-NAME",
                    f"Sentence {s.n} names a person ('{who}'), not a role.",
                    s.line,
                    f"{s.n}:{who}",
                    who,
                )
        if declared and s.actor and s.actor.lower() not in declared:
            yield Hit(
                "DS-UNDECLARED-ACTOR",
                f"Actor '{s.actor}' in sentence {s.n} is not declared.",
                s.line,
                f"{s.n}:{s.actor}",
                s.actor,
            )


def _conditionals(story: Story) -> Iterator[Hit]:
    """Flag conditional or negative wording outside fine-grained stories.

    Args:
        story: Story.

    Yields:
        ``DS-CONDITIONAL`` hits.
    """
    if story.granularity == "fine":
        return
    for s in story.sentences:
        found = conditional_words(s.text)
        if found:
            yield Hit(
                "DS-CONDITIONAL",
                f"Sentence {s.n} describes a side path ({', '.join(found)}); use an annotation.",
                s.line,
                str(s.n),
                s.text,
            )


def group_hints(story: Story) -> tuple[str, ...]:
    """Suggest group boundaries where both the actor and the work object change.

    Args:
        story: Story.

    Returns:
        Boundaries such as ``"3-4"`` (sentence numbers either side).
    """
    pairs = zip(story.sentences, story.sentences[1:], strict=False)
    return tuple(
        f"{a.n}-{b.n}"
        for a, b in pairs
        if a.actor.lower() != b.actor.lower() and stems(a.work_object) != stems(b.work_object)
    )


def _groups(story: Story) -> Iterator[Hit]:
    """Check that sentences are outlined in groups.

    Args:
        story: Story.

    Yields:
        ``DS-NO-GROUPS`` (with boundary hints) or ``DS-UNGROUPED`` hits.
    """
    if not story.groups:
        if len(story.sentences) >= 4:
            hints = group_hints(story)
            shown = ", ".join(hints[:MAX_HINTS]) or "none found"
            yield Hit(
                "DS-NO-GROUPS",
                f"{len(story.sentences)} sentences have no groups; "
                f"candidate boundaries (actor and object change): {shown}.",
                None,
                "no-groups",
            )
        return
    for s in story.sentences:
        if s.group is None:
            yield Hit(
                "DS-UNGROUPED", f"Sentence {s.n} is outside every group.", s.line, str(s.n), s.text
            )


def _annotations(story: Story) -> Iterator[Hit]:
    """Check that annotations point at existing sentences.

    Args:
        story: Story.

    Yields:
        ``DS-DANGLING-ANNOTATION`` hits.
    """
    numbers = {s.n for s in story.sentences}
    for note in story.annotations:
        if note.attached_to is not None and note.attached_to not in numbers:
            yield Hit(
                "DS-DANGLING-ANNOTATION",
                f"Annotation refers to sentence {note.attached_to}, which does not exist.",
                note.line,
                f"{note.attached_to}:{note.text}",
                note.text,
            )


CHECKS: tuple[Callable[[Story], Iterable[Hit]], ...] = (
    _numbering,
    _completeness,
    _actors,
    _conditionals,
    _groups,
    _annotations,
)
"""Registry of story checks (open for extension)."""


def _coverage(
    story: Story, processes: Sequence[ProcessRef], source: str
) -> tuple[Coverage | None, list[Hit]]:
    """Run the discovery-coverage check against the story's groups.

    Args:
        story: Story.
        processes: Fallback process list (used when the story has none).
        source: Where the fallback list came from.

    Returns:
        ``(coverage or None, hits)``.
    """
    own = bool(story.processes)
    refs = story.processes if own else tuple(processes)
    if not refs:
        return None, [
            Hit(
                "DS-COVERAGE-UNKNOWN",
                "No kickoff process list was found.",
                None,
                "coverage-unknown",
            )
        ]
    names = list(dict.fromkeys(g.name for g in story.groups if g.name))
    result = check_coverage(
        refs,
        names,
        source=(story.path or "story") if own else (source or "processes"),
        basis="groups" if names else "text",
        text=" ".join(s.text for s in story.sentences),
    )
    where = "group" if names else "sentence"
    hits = [
        Hit(
            "DS-COVERAGE-GAP",
            f"Kickoff process '{item.process}' has no matching {where} in the story.",
            item.line if own else None,
            item.process,
            item.process,
        )
        for item in result.uncovered
    ]
    return result, hits


def _summary(story: Story) -> dict[str, object]:
    """Summarise a story.

    Args:
        story: Story.

    Returns:
        JSON-compatible facts.
    """
    used = dict.fromkeys(s.actor for s in story.sentences if s.actor)
    return {
        "granularity": story.granularity,
        "state": story.state,
        "sentences": len(story.sentences),
        "actors": list(used),
        "declared_actors": list(story.actors),
        "groups": [g.name or "(unnamed)" for g in story.groups],
        "annotations": len(story.annotations),
        "group_hints": list(group_hints(story)),
    }


def lint_story(
    story: Story, processes: Sequence[ProcessRef] = (), *, source: str = ""
) -> LintReport:
    """Lint a parsed story.

    Args:
        story: Story.
        processes: Kickoff processes used when the story has no ``## Processes`` section.
        source: Where ``processes`` came from (reported).

    Returns:
        The report with findings, most severe first.
    """
    coverage: Coverage | None = None
    if not story.sentences:
        hits = [Hit("DS-EMPTY", "No numbered sentences were found in the story.", None, "empty")]
    else:
        hits = [hit for check in CHECKS for hit in check(story)]
        coverage, gaps = _coverage(story, processes, source)
        hits += gaps
    findings: list[Finding] = sorted(
        (
            _RULE[h.rule_id].at(
                story.path or None, h.line, evidence=h.evidence, key=h.key, message=h.message
            )
            for h in hits
        ),
        key=priority_key,
    )
    return LintReport("story", story.path, _summary(story), tuple(findings), coverage)


# --------------------------------------------------------------------------- Mermaid


def story_mermaid(story: Story) -> str:
    """Render a story as a Mermaid flowchart (actors, numbered activities, groups).

    Work objects are drawn once per sentence, as in the book's diagrams; groups become
    subgraphs around their sentences' work objects; annotations hang off the sentence
    they describe.

    Args:
        story: Story.

    Returns:
        Diagram source ending with a newline.
    """
    names: dict[str, str] = {}
    for s in story.sentences:
        for who in (s.actor, s.target):
            if who:
                names.setdefault(who.lower(), who)
    ids = make_ids(names, "act_")
    lines = ["flowchart LR", "  %% Domain story: actor -(n. verb)-> work object -(prep)-> actor"]
    lines += ["  " + node(ids[key], label(name), "stadium") for key, name in names.items()]

    def work_node(s: Sentence, indent: str) -> str:
        return indent + node(f"w{s.line}", label(s.work_object or "(missing work object)"))

    for index, group in enumerate(story.groups, 1):
        lines += [f'  subgraph grp_{index}["{label(group.name) or "(unnamed group)"}"]']
        lines += [work_node(s, "    ") for s in story.sentences if s.group == group.name]
        lines.append("  end")
    known = {g.name for g in story.groups}
    lines += [work_node(s, "  ") for s in story.sentences if s.group not in known]
    for s in story.sentences:
        if s.actor:
            lines.append(
                "  " + edge(ids[s.actor.lower()], f"w{s.line}", f"{s.n}. {s.verb}".strip())
            )
        if s.target:
            lines.append("  " + edge(f"w{s.line}", ids[s.target.lower()], s.preposition))
    by_number = {s.n: s for s in story.sentences}
    for note in story.annotations:
        lines.append("  " + node(f"note{note.line}", label(note.text), "flag"))
        owner = by_number.get(note.attached_to) if note.attached_to is not None else None
        if owner is not None:
            lines.append("  " + edge(f"w{owner.line}", f"note{note.line}", style="dotted-line"))
    return "\n".join(lines) + "\n"

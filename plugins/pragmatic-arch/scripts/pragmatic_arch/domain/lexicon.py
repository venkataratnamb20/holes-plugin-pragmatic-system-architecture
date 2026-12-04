"""Shared Step-2 vocabulary: past tense, technical words, stems, fuzzy names, role names.

Pure, table-driven helpers used by the Event Storming board linter, the Domain
Storytelling linter and the discovery-coverage check. Word lists are data (open for
extension without touching the algorithms).

Book Step 2 conventions encoded here (paraphrased):

* business events are past-tense domain facts; UI and integration details ("button
  clicked", "request sent to the API", "exported to PDF") are technical and discarded;
* pivotal events are hard to reverse (sent, paid, agreed, completed, ...);
* Domain Storytelling actors are roles, never personal first names;
* negative or conditional paths in an overview story belong in annotations.

Examples:
    >>> has_past_tense("Invoice sent to patient")
    True
    >>> technical_terms("Review button clicked")
    ('button', 'clicked')
    >>> names_match("Medical records management", "Medical Records")
    True
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from difflib import SequenceMatcher
from types import MappingProxyType

_WORD = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")
_MARKUP = re.compile(r"(?<!\w)[*_`]+|[*_`]+(?!\w)")
_TRAILING = ".;:!?, \t"


def _pairs(spec: str) -> Mapping[str, str]:
    """Parse ``"past:base past:base"`` (or a bare word meaning past == base) into a map.

    Args:
        spec: Whitespace-separated entries.

    Returns:
        Read-only mapping from past form to base form.
    """
    table: dict[str, str] = {}
    for entry in spec.split():
        past, _, base = entry.partition(":")
        table[past] = base or past
    return MappingProxyType(table)


IRREGULAR_PAST: Mapping[str, str] = _pairs(
    """
    arisen:arise arose:arise awoke:awake awoken:awake been:be was:be were:be bore:bear
    borne:bear became:become begun:begin began:begin bent:bend bound:bind bitten:bite
    bled:bleed blew:blow blown:blow broke:break broken:break bred:breed brought:bring
    built:build burnt:burn bought:buy caught:catch chose:choose chosen:choose came:come
    crept:creep dealt:deal dug:dig did:do done:do drew:draw drawn:draw dreamt:dream
    drank:drink drunk:drink drove:drive driven:drive ate:eat eaten:eat fell:fall
    fallen:fall fed:feed felt:feel fought:fight found:find fled:flee flew:fly flown:fly
    forbade:forbid forbidden:forbid forgot:forget forgotten:forget forgave:forgive
    forgiven:forgive froze:freeze frozen:freeze got:get gotten:get gave:give given:give
    went:go gone:go ground:grind grew:grow grown:grow hung:hang had:have heard:hear
    hid:hide hidden:hide held:hold kept:keep knelt:kneel knew:know known:know laid:lay
    led:lead leant:lean learnt:learn left:leave lent:lend lain:lie lit:light lost:lose
    made:make meant:mean met:meet paid:pay proven:prove ran:run rang:ring rung:ring
    rose:rise risen:rise rode:ride ridden:ride said:say saw:see seen:see sought:seek
    sold:sell sent:send shook:shake shaken:shake shone:shine shot:shoot shown:show
    shrank:shrink shrunk:shrink sang:sing sung:sing sank:sink sunk:sink sat:sit
    slept:sleep slid:slide spoke:speak spoken:speak spent:spend spun:spin sprang:spring
    sprung:spring stood:stand stole:steal stolen:steal stuck:stick stung:sting
    struck:strike strove:strive swore:swear sworn:swear swept:sweep swam:swim swum:swim
    swung:swing took:take taken:take taught:teach tore:tear torn:tear told:tell
    thought:think threw:throw thrown:throw understood:understand woke:wake woken:wake
    wore:wear worn:wear won:win wound:wind wrote:write written:write
    put set cut split spread cast shut let read quit
    """
)
"""Irregular past forms (and same-form verbs common in business events) to base form."""

_IRREGULAR_PREFIXES: tuple[str, ...] = (
    "re",
    "un",
    "pre",
    "over",
    "under",
    "mis",
    "out",
    "up",
    "with",
    "fore",
)

NON_VERB_ED: frozenset[str] = frozenset(
    [
        "need",
        "speed",
        "seed",
        "feed",
        "breed",
        "bleed",
        "creed",
        "greed",
        "weed",
        "steed",
        "deed",
        "heed",
        "embed",
        "shed",
        "shred",
        "sled",
        "proceed",
        "exceed",
        "succeed",
        "hundred",
        "kindred",
        "sacred",
        "naked",
        "wicked",
        "rugged",
        "ragged",
        "wretched",
        "bed",
        "red",
    ]
)
"""Words ending in ``-ed`` that are not past-tense verbs."""

TECHNICAL_TERMS: frozenset[str] = frozenset(
    [
        "click",
        "clicked",
        "clicks",
        "button",
        "buttons",
        "api",
        "apis",
        "endpoint",
        "endpoints",
        "pdf",
        "export",
        "exported",
        "exporting",
        "db",
        "database",
        "row",
        "rows",
        "http",
        "https",
        "queue",
        "queued",
        "json",
        "xml",
        "csv",
        "sql",
        "webhook",
        "ui",
        "screen",
        "popup",
        "modal",
        "dropdown",
        "checkbox",
        "cache",
        "cached",
        "server",
    ]
)
"""Words marking a UI or integration detail rather than a business fact (02a §7.5)."""

TECHNICAL_PHRASES: tuple[str, ...] = (
    "request sent",
    "row inserted",
    "record inserted",
    "message published",
    "form submitted",
    "page loaded",
)
"""Multi-word technical events (``request`` alone is often a business noun)."""

IRREVERSIBLE_VERBS: frozenset[str] = frozenset(
    [
        "sent",
        "paid",
        "booked",
        "scheduled",
        "agreed",
        "completed",
        "signed",
        "approved",
        "issued",
        "provided",
        "delivered",
        "shipped",
        "published",
        "closed",
        "cancelled",
        "canceled",
    ]
)
"""Past forms hinting at a hard-to-reverse (pivotal) event (02a D10)."""

STOPWORDS: frozenset[str] = frozenset(
    [
        "a",
        "an",
        "the",
        "to",
        "of",
        "for",
        "and",
        "or",
        "in",
        "on",
        "at",
        "by",
        "with",
        "from",
        "into",
        "via",
        "is",
        "are",
        "be",
    ]
)
"""Words ignored when comparing names and stems."""

ARTICLES: frozenset[str] = frozenset(
    [
        "a",
        "an",
        "the",
        "its",
        "their",
        "his",
        "her",
        "our",
        "your",
        "this",
        "that",
        "these",
        "those",
        "some",
    ]
)
"""Determiners dropped in front of Domain Storytelling work objects and actors."""

PREPOSITIONS: frozenset[str] = frozenset(
    ["to", "for", "with", "from", "by", "via", "at", "on", "into", "onto", "toward", "towards"]
)
"""Prepositions linking a work object to a receiving actor (``... to Patient``)."""

PARTICLES: frozenset[str] = frozenset(["up", "out", "off", "back", "down", "over"])
"""Phrasal-verb particles kept with the verb (``sets up``)."""

_HONORIFICS: frozenset[str] = frozenset(["dr", "mr", "mrs", "ms", "miss", "prof", "sir"])

FIRST_NAMES: frozenset[str] = frozenset(
    [
        "james",
        "john",
        "robert",
        "michael",
        "william",
        "david",
        "richard",
        "joseph",
        "thomas",
        "charles",
        "daniel",
        "matthew",
        "anthony",
        "donald",
        "steven",
        "paul",
        "andrew",
        "joshua",
        "kevin",
        "brian",
        "george",
        "edward",
        "ronald",
        "timothy",
        "jason",
        "jeffrey",
        "ryan",
        "jacob",
        "gary",
        "nicholas",
        "eric",
        "jonathan",
        "stephen",
        "larry",
        "justin",
        "scott",
        "brandon",
        "benjamin",
        "samuel",
        "gregory",
        "alexander",
        "patrick",
        "jack",
        "dennis",
        "jerry",
        "tyler",
        "aaron",
        "henry",
        "peter",
        "adam",
        "nathan",
        "oliver",
        "harry",
        "noah",
        "liam",
        "lucas",
        "leo",
        "tom",
        "tim",
        "bob",
        "alice",
        "mary",
        "patricia",
        "jennifer",
        "linda",
        "elizabeth",
        "barbara",
        "susan",
        "jessica",
        "sarah",
        "karen",
        "lisa",
        "nancy",
        "betty",
        "sandra",
        "margaret",
        "ashley",
        "kimberly",
        "emily",
        "donna",
        "michelle",
        "carol",
        "amanda",
        "melissa",
        "deborah",
        "stephanie",
        "rebecca",
        "sharon",
        "laura",
        "cynthia",
        "amy",
        "angela",
        "anna",
        "emma",
        "olivia",
        "sophia",
        "sophie",
        "isabella",
        "mia",
        "charlotte",
        "amelia",
        "julia",
        "chloe",
        "lucy",
        "hannah",
        "eva",
        "marie",
        "anne",
        "claire",
        "ada",
        "eve",
        "maria",
        "jose",
        "juan",
        "carlos",
        "luis",
        "miguel",
        "pedro",
        "ana",
        "sofia",
        "lucia",
        "pablo",
        "javier",
        "hans",
        "klaus",
        "ivan",
        "olga",
        "dmitri",
        "piotr",
        "maciej",
        "jan",
        "tomasz",
        "katarzyna",
        "agnieszka",
        "marek",
        "ming",
        "yuki",
        "hiroshi",
        "kenji",
        "raj",
        "priya",
        "amit",
        "ravi",
        "arjun",
        "ananya",
        "mohammed",
        "ahmed",
        "fatima",
        "ali",
        "omar",
        "aisha",
    ]
)
"""Common first names (ambiguous ones such as Bill, Mark or Grace are left out)."""

VERB_BASES: frozenset[str] = frozenset(
    [
        "accept",
        "add",
        "adjust",
        "agree",
        "allocate",
        "analyse",
        "analyze",
        "answer",
        "apply",
        "approve",
        "archive",
        "arrange",
        "ask",
        "assess",
        "assign",
        "attach",
        "attend",
        "authorise",
        "authorize",
        "bill",
        "book",
        "bring",
        "buy",
        "calculate",
        "call",
        "cancel",
        "capture",
        "carry",
        "change",
        "charge",
        "check",
        "choose",
        "claim",
        "close",
        "collect",
        "come",
        "compile",
        "complete",
        "compute",
        "confirm",
        "contact",
        "create",
        "decide",
        "decline",
        "define",
        "deliver",
        "deny",
        "describe",
        "design",
        "determine",
        "discuss",
        "dispatch",
        "document",
        "draft",
        "enter",
        "escalate",
        "estimate",
        "evaluate",
        "examine",
        "explain",
        "fetch",
        "file",
        "fill",
        "find",
        "finish",
        "fix",
        "follow",
        "forward",
        "fulfil",
        "fulfill",
        "gather",
        "generate",
        "get",
        "give",
        "go",
        "grant",
        "greet",
        "handle",
        "hand",
        "have",
        "hire",
        "identify",
        "inform",
        "inspect",
        "install",
        "interview",
        "invoice",
        "issue",
        "keep",
        "label",
        "list",
        "load",
        "log",
        "look",
        "make",
        "manage",
        "mark",
        "measure",
        "meet",
        "message",
        "monitor",
        "move",
        "negotiate",
        "note",
        "notify",
        "offer",
        "open",
        "order",
        "organise",
        "organize",
        "pack",
        "pass",
        "pay",
        "perform",
        "pick",
        "place",
        "plan",
        "post",
        "prepare",
        "prescribe",
        "present",
        "prioritise",
        "prioritize",
        "print",
        "process",
        "produce",
        "propose",
        "provide",
        "publish",
        "purchase",
        "put",
        "quote",
        "rate",
        "read",
        "receive",
        "recommend",
        "record",
        "refer",
        "refund",
        "register",
        "reject",
        "release",
        "remind",
        "remove",
        "renew",
        "repair",
        "replace",
        "reply",
        "report",
        "request",
        "reserve",
        "resolve",
        "respond",
        "return",
        "review",
        "revise",
        "run",
        "schedule",
        "search",
        "select",
        "sell",
        "send",
        "set",
        "ship",
        "show",
        "sign",
        "sort",
        "start",
        "stock",
        "store",
        "submit",
        "suggest",
        "supply",
        "take",
        "talk",
        "tell",
        "test",
        "track",
        "transfer",
        "treat",
        "triage",
        "update",
        "upload",
        "use",
        "validate",
        "verify",
        "visit",
        "write",
    ]
)
"""Base forms of verbs common in Domain Storytelling sentences."""


def _third_person(base: str) -> str:
    """Return the third-person singular present of a regular verb.

    Args:
        base: Base form.

    Returns:
        ``schedules``, ``carries``, ``fixes`` ...
    """
    if base.endswith("y") and base[-2:-1] not in "aeiou":
        return base[:-1] + "ies"
    if base.endswith(("s", "sh", "ch", "x", "z", "o")):
        return base + "es"
    return base + "s"


VERB_FORMS: frozenset[str] = VERB_BASES | frozenset(_third_person(v) for v in VERB_BASES)
"""Base and third-person forms of :data:`VERB_BASES`."""

CONDITIONAL = re.compile(
    r"\b(if|unless|otherwise|in case|no longer|cannot|can't|does not|doesn't|did not|"
    r"didn't|fails|fail|failed|failure|not|rejected|rejects|reject|errors|error)\b"
)
"""Wording that signals a negative or alternative path (02a D12)."""


def words(text: str) -> tuple[str, ...]:
    """Split text into lowercase words (hyphenated and apostrophe words stay whole).

    Args:
        text: Any text.

    Returns:
        Lowercase words in order.
    """
    return tuple(w.lower() for w in _WORD.findall(text))


def clean(text: str) -> str:
    """Remove Markdown emphasis/code markers and collapse whitespace.

    Args:
        text: A line of Markdown.

    Returns:
        Plain, single-spaced text (punctuation kept).
    """
    return " ".join(_MARKUP.sub("", text).split())


def strip_markup(text: str) -> str:
    """Remove Markdown emphasis/code markers and trailing punctuation.

    Args:
        text: A line of Markdown.

    Returns:
        Plain, single-spaced text.
    """
    return clean(text).rstrip(_TRAILING)


def _irregular(word: str) -> bool:
    """Tell whether a word is an irregular past form, possibly with a prefix.

    Args:
        word: Lowercase word.

    Returns:
        ``True`` for ``sent``, ``resent``, ``withdrawn`` ...
    """
    if word in IRREGULAR_PAST:
        return True
    return any(
        word.startswith(prefix) and word[len(prefix) :] in IRREGULAR_PAST
        for prefix in _IRREGULAR_PREFIXES
    )


def is_past_word(word: str) -> bool:
    """Tell whether one word is a past-tense or past-participle verb form.

    Args:
        word: A word (any case).

    Returns:
        ``True`` for regular ``-ed`` forms and known irregular forms.
    """
    w = word.lower()
    if _irregular(w):
        return True
    return len(w) >= 4 and w.endswith("ed") and w not in NON_VERB_ED


def has_past_tense(text: str) -> bool:
    """Tell whether a note reads as a past-tense fact (Book Step 2: events).

    Args:
        text: Event text such as ``Appointment scheduled``.

    Returns:
        ``True`` when any word (or hyphen part) is a past form.
    """
    return any(is_past_word(part) for w in words(text) for part in w.split("-"))


def technical_terms(text: str) -> tuple[str, ...]:
    """List the technical words and phrases found in a note (02a §7.5).

    Args:
        text: Event text.

    Returns:
        Matched single words in order of appearance, then matched phrases.
    """
    found = tuple(dict.fromkeys(w for w in words(text) if w in TECHNICAL_TERMS))
    joined = f" {' '.join(words(text))} "
    return found + tuple(p for p in TECHNICAL_PHRASES if f" {p} " in joined)


def irreversible_verb(text: str) -> str | None:
    """Return the first word hinting that an event is hard to reverse.

    Args:
        text: Event text.

    Returns:
        The word, or ``None``.
    """
    return next((w for w in words(text) if w in IRREVERSIBLE_VERBS), None)


def _undouble(word: str) -> str:
    """Drop a doubled final consonant left by suffix stripping (``stopp`` -> ``stop``).

    Args:
        word: Stem candidate.

    Returns:
        The stem.
    """
    if len(word) >= 3 and word[-1] == word[-2] and word[-1] not in "aeiouslzf":
        return word[:-1]
    return word


def stem(word: str) -> str:
    """Reduce a word to a crude stem so command/event and name variants compare equal.

    Args:
        word: Any word.

    Returns:
        Lowercase stem (``prepared`` and ``prepare`` both give ``prepar``).
    """
    w = word.lower()
    w = IRREGULAR_PAST.get(w, w)
    if len(w) > 4 and w.endswith(("ies", "ied")):
        return w[:-3] + "y"
    for suffix in ("ing", "ed"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            return _undouble(w[: -len(suffix)])
    if w.endswith("es") and len(w) >= 5:
        w = w[:-2]
    elif w.endswith("s") and len(w) >= 4 and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if w.endswith("e") and len(w) >= 4:
        w = w[:-1]
    return w


def stems(text: str) -> frozenset[str]:
    """Return the stems of the meaningful words of a text.

    Args:
        text: Any text.

    Returns:
        Stems without stopwords.
    """
    return frozenset(stem(w) for w in words(text) if w not in STOPWORDS)


def similarity(a: str, b: str) -> float:
    """Return the case-insensitive ``difflib`` ratio of two short texts.

    Args:
        a: First text.
        b: Second text.

    Returns:
        Ratio in ``[0, 1]``.
    """
    return SequenceMatcher(None, " ".join(words(a)), " ".join(words(b))).ratio()


def names_match(a: str, b: str) -> bool:
    """Fuzzy-match a process name with a lane or group name (discovery coverage).

    Matches when one name's stems are a subset of the other's, when the stems overlap
    by at least half (Jaccard), or when the texts are 80% similar. Names made only of
    stopwords match only when their words are identical.

    Args:
        a: First name.
        b: Second name.

    Returns:
        ``True`` when the names plausibly denote the same area.
    """
    ta, tb = stems(a), stems(b)
    if not ta or not tb:
        return bool(words(a)) and words(a) == words(b)
    if ta <= tb or tb <= ta or len(ta & tb) / len(ta | tb) >= 0.5:
        return True
    return similarity(a, b) >= 0.8


def looks_like_personal_name(actor: str) -> bool:
    """Tell whether an actor label is a personal first name rather than a role.

    Args:
        actor: Actor label such as ``Front desk`` or ``Sophie``.

    Returns:
        ``True`` when a capitalised token is a known first name.
    """
    for token in actor.split():
        bare = token.strip(".,;:")
        if bare.lower() in _HONORIFICS:
            continue
        if bare[:1].isupper() and bare.lower() in FIRST_NAMES:
            return True
    return False


def conditional_words(text: str) -> tuple[str, ...]:
    """List conditional or negative wording in a sentence (02a D12).

    Args:
        text: Story sentence.

    Returns:
        Distinct matches in order of appearance.
    """
    return tuple(dict.fromkeys(m.group(1) for m in CONDITIONAL.finditer(text.lower())))


def is_known_verb(word: str) -> bool:
    """Tell whether a word is a listed verb form (case-insensitive).

    Args:
        word: A word.

    Returns:
        ``True`` for forms in :data:`VERB_FORMS`.
    """
    return word.lower() in VERB_FORMS


def is_verb_like(word: str) -> bool:
    """Guess whether a lowercase word is the verb of a story sentence.

    Capitalised words are treated as part of a name (``Front Desk``).

    Args:
        word: Token from a sentence.

    Returns:
        ``True`` for listed verbs, past forms and ``-s`` third-person forms.
    """
    w = word.strip(_TRAILING)
    if not w or not w[0].islower():
        return False
    if is_known_verb(w) or is_past_word(w):
        return True
    return len(w) >= 4 and w.endswith("s") and not w.endswith(("ss", "us", "is"))

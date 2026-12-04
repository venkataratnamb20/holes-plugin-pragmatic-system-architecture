"""UserPromptSubmit: a short pragmatism nudge when a prompt weighs an architecture decision.

Book Steps 1 and 7: new infrastructure or a new architectural style is justified by a
driver, not by fashion -- start with the simplest option the drivers allow and record
the decision. When a prompt combines a decision verb ("should we", "add", "adopt",
"introduce", "move to", "split" ...) with a topic term (microservices, a broker, a cache,
Kubernetes, a rewrite, event sourcing/CQRS, scaling) within :data:`NEAR_CHARS`, the hook
adds a ≤ 400-character note pointing to the matching skill and command.

Quiet by design (SPEC v1.1 C.4): opted-in projects only, prompts starting with ``/`` are
skipped, and each topic is mentioned once per session (append-only session state). The
prompt itself is never echoed back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pragmatic_arch.hooks import state
from pragmatic_arch.hooks.io import AdditionalContext, HookEnv, HookInput, HookOutput, clip
from pragmatic_arch.hooks.profiles import advisory_project, session_dir

EVENT = "UserPromptSubmit"
MAX_CHARS = 400
NEAR_CHARS = 80
"""Maximum distance between a decision verb and a topic term."""
PROMPT_SCAN_CHARS = 20_000
"""Only the beginning of very long prompts is inspected."""


@dataclass(frozen=True)
class Topic:
    """An architecture-decision topic and where the plugin covers it.

    Attributes:
        key: Stable id (session state).
        label: Display name.
        terms: Pattern of the topic's terms.
        pointers: Skill and command names to mention.
    """

    key: str
    label: str
    terms: re.Pattern[str]
    pointers: tuple[str, ...]


def _topic(key: str, label: str, terms: str, *pointers: str) -> Topic:
    """Build a topic with a case-insensitive term pattern.

    Args:
        key: Stable id.
        label: Display name.
        terms: Regular expression of the topic's terms.
        *pointers: Skill and command names.

    Returns:
        The topic.
    """
    return Topic(key, label, re.compile(terms, re.IGNORECASE), pointers)


TOPICS: tuple[Topic, ...] = (
    _topic(
        "microservices",
        "microservices",
        r"\bmicro-?services?\b|\b(?:separate|independent|own) (?:deployable |micro)?services?\b"
        r"|\bservice (?:split|extraction)\b|\bdistributed monolith\b",
        "skill deployment-strategy",
        "/pragmatic-arch:deployment",
    ),
    _topic(
        "broker",
        "message broker",
        r"\bkafka\b|\brabbit-?mq\b|\b(?:message|event) (?:broker|bus|queue)s?\b|\bsqs\b"
        r"|\bservice ?bus\b|\bnats\b|\bpub/?sub\b",
        "skill messaging-reliability",
        "/pragmatic-arch:deployment",
    ),
    _topic(
        "cache",
        "cache",
        r"\bredis\b|\bmemcached?\b|\bcach(?:e|es|ing)\b",
        "skill scaling-ladder",
        "/pragmatic-arch:evolve",
    ),
    _topic(
        "kubernetes",
        "Kubernetes",
        r"\bkubernetes\b|\bk8s\b|\bhelm\b|\bservice mesh\b|\bistio\b",
        "skill evolutionary-architecture",
        "/pragmatic-arch:evolve",
    ),
    _topic(
        "rewrite",
        "rewrite",
        r"\brewrite\b|\bre-?architect\w*|\bfrom scratch\b",
        "skill evolutionary-architecture",
        "/pragmatic-arch:evolve",
    ),
    _topic(
        "event-sourcing",
        "event sourcing / CQRS",
        r"\bevent[- ]sourc(?:e|ed|ing)\b|\bcqrs\b",
        "skill evolutionary-architecture",
        "/pragmatic-arch:evolve",
    ),
    _topic(
        "scale",
        "scaling",
        r"\bscal(?:e|es|ing|ability)\b|\bshard(?:s|ed|ing)?\b|\bread replicas?\b"
        r"|\bload balanc\w*",
        "skill scaling-ladder",
        "/pragmatic-arch:capacity",
    ),
)
"""Topics in display order (Registry of term patterns)."""

DECISION_VERBS = re.compile(
    r"\b(?:should (?:we|i)|shall we|do we need|add(?:ing)?|adopt(?:ing)?|introduc(?:e|ing)"
    r"|(?:move|moving|migrate|migrating|switch|switching) to|split(?:ting)?|go with"
    r"|let'?s use)\b",
    re.IGNORECASE,
)
"""Phrases that turn a mention into a decision."""


def _near(topic: Topic, verbs: tuple[re.Match[str], ...], text: str) -> bool:
    """Tell whether a topic term occurs near a decision verb (spans must not overlap).

    Args:
        topic: Topic.
        verbs: Decision-verb matches in ``text``.
        text: Prompt text.

    Returns:
        ``True`` when some term and some verb are within :data:`NEAR_CHARS`.
    """
    for term in topic.terms.finditer(text):
        for verb in verbs:
            apart = verb.end() <= term.start() or term.end() <= verb.start()
            if apart and abs(verb.start() - term.start()) <= NEAR_CHARS:
                return True
    return False


def topics_in(prompt: str) -> tuple[Topic, ...]:
    """Find the decision topics of a prompt.

    Args:
        prompt: Prompt text.

    Returns:
        Topics whose terms appear near a decision verb, in :data:`TOPICS` order.
    """
    text = prompt[:PROMPT_SCAN_CHARS]
    verbs = tuple(DECISION_VERBS.finditer(text))
    if not verbs:
        return ()
    return tuple(t for t in TOPICS if _near(t, verbs, text))


def nudge_text(topics: tuple[Topic, ...]) -> str:
    """Write the nudge (facts about the method, not instructions).

    Args:
        topics: Topics to mention (at least one).

    Returns:
        At most :data:`MAX_CHARS` characters.
    """
    labels = ", ".join(t.label for t in topics)
    pointers = ", ".join(
        dict.fromkeys([*(p for t in topics for p in t.pointers), "/pragmatic-arch:adr"])
    )
    return clip(
        f"pragmatic-arch note ({labels}): the pragmatic method adopts such a change only when "
        "a named driver with a measurable target needs it, simpler options fall short and the "
        f"team can run it; the decision goes in an ADR. Related: {pointers}.",
        MAX_CHARS,
    )


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Nudge once per topic when a prompt weighs an architecture decision.

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        Additional context, or ``None``.
    """
    if inp.event != EVENT or not inp.prompt or inp.prompt.lstrip().startswith("/"):
        return None
    found = topics_in(inp.prompt)
    if not found:
        return None
    project = advisory_project(session_dir(inp.cwd, env.environ), env.environ)
    if project is None or not project.policy.prompt_nudges:
        return None
    seen = state.load(env.environ, inp.session_id).topics
    fresh = tuple(t for t in found if t.key not in seen)
    if not fresh:
        return None
    state.record(env.environ, inp.session_id, [(state.NUDGE, t.key) for t in fresh], env.now)
    return AdditionalContext(EVENT, nudge_text(fresh))

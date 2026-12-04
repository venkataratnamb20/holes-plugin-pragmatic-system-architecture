"""Messaging reliability analyzer (Book Steps 4 and 7): outbox, inbox, DLQ, transport.

The book separates *what* a flow needs (at-most-once, at-least-once through an outbox,
exactly-once processing through an inbox plus idempotent handlers, a retry cap and a
dead-letter queue) from *when* the machinery pays off. Its Stage-1 design deliberately
uses an in-memory queue without outbox or inbox and fixes the rare lost event by hand;
the outbox and inbox become worth their cost once failures happen dozens of times a day,
and they are mandatory once messages cross process boundaries through a broker.

So every rule here is **transport and stage aware** (:func:`scaled_severity`):

* in-process / in-memory transports (MediatR, Spring events, ``EventEmitter``,
  ``asyncio.Queue``, a home-grown event bus, MassTransit in-memory) → INFO;
* an external broker inside one deployment unit → one level below the rule's top;
* an external broker with at least two deployment units → the rule's top severity.

Rules:

* ``MSG-DUAL-WRITE`` (missing-outbox): one function both writes the database (commit,
  save, insert/update SQL ...) and publishes (``publish``, ``producer.send``,
  ``kafkaTemplate.send``, Celery ``.delay`` ...) with no outbox in sight.
* ``MSG-NO-DLQ`` (missing-dlq): RabbitMQ queues without a dead-letter exchange, SQS queues
  without a redrive policy, Kafka consumers without a dead-letter topic.
* ``MSG-NO-IDEMPOTENCY`` (missing-idempotency, medium confidence): consumers with no
  processed-message / inbox / dedupe check.
* ``MSG-OUTBOX-NO-CLEANUP`` (tech-debt, low): outbox or inbox tables nobody archives.
  Cleanup is a delete or truncate of the table, an archive copy (``INSERT ... SELECT ...
  FROM``), a TTL index, a partitioned table, or a purge/retention job naming it. The
  gap is medium confidence only when the repository defines scheduled jobs (cron
  entries, Kubernetes CronJobs, Celery beat, ``@Scheduled`` ...); otherwise the cleanup
  may run elsewhere (database scheduler, platform job) and the finding is low confidence.

Detection is lexical (comments and strings masked, functions found by indentation or
braces) and data-driven: :data:`TRANSPORTS` is a Registry of transport signatures.

Examples:
    >>> sorted(detect_transports('import amqp from "amqplib";'))
    ['rabbitmq']
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import Literal

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import RepoSnapshot, SourceFile
from pragmatic_arch.core.metrics import MessagingMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import line_index, line_text

__all__ = [
    "ANALYZER",
    "RULES",
    "TRANSPORTS",
    "Block",
    "CallSite",
    "DualWrite",
    "Transport",
    "call_sites",
    "consumer_sites",
    "detect_transports",
    "dual_writes",
    "function_blocks",
    "mask_code",
    "mask_comments",
    "queue_declarations",
    "scaled_severity",
    "store_declarations",
]

TransportKind = Literal["external", "in-process", "none"]
"""How messages travel: through a broker process, inside one process, or not at all."""

# --- rules (data) --------------------------------------------------------------------------

DUAL_WRITE = Rule(
    "MSG-DUAL-WRITE",
    "missing-outbox",
    Severity.HIGH,
    4,
    "A function commits to the database and publishes a message without an outbox.",
    "Write the message to an outbox table in the same transaction as the business change "
    "and let a background processor publish it (at-least-once). With an in-memory queue "
    "this can wait until lost events stop being rare (Book Steps 4 and 7).",
    confidence="medium",
)
NO_DLQ = Rule(
    "MSG-NO-DLQ",
    "missing-dlq",
    Severity.HIGH,
    4,
    "A queue or consumer has no dead-letter queue or retry cap.",
    "Cap retries (the book suggests 5 or 10) and route failing messages to a dead-letter "
    "queue that someone inspects, fixes and reprocesses (Book Step 4: DLQ).",
)
NO_IDEMPOTENCY = Rule(
    "MSG-NO-IDEMPOTENCY",
    "missing-idempotency",
    Severity.MEDIUM,
    4,
    "A message consumer does not check whether the message was already processed.",
    "Record processed message ids (an inbox keyed by the sender's message id) and make the "
    "handler idempotent, so redelivery causes no extra side effects (Book Step 4: inbox).",
    confidence="medium",
)
OUTBOX_NO_CLEANUP = Rule(
    "MSG-OUTBOX-NO-CLEANUP",
    "tech-debt",
    Severity.LOW,
    7,
    "An outbox or inbox table is never archived or cleaned up.",
    "Add a recurring job (daily is enough) that archives or deletes processed outbox and "
    "inbox rows so the tables do not degrade performance (Book Step 4: housekeeping).",
    confidence="medium",
)
RULES: tuple[Rule, ...] = (DUAL_WRITE, NO_DLQ, NO_IDEMPOTENCY, OUTBOX_NO_CLEANUP)
"""Every rule this analyzer can report."""

# --- transports (registry) -----------------------------------------------------------------


@dataclass(frozen=True)
class Transport:
    """A messaging technology and how to recognise it.

    Attributes:
        name: Stable name reported in metrics.
        external: ``True`` for brokers running in their own process.
        pattern: Signature in code or configuration.
    """

    name: str
    external: bool
    pattern: re.Pattern[str]


TRANSPORTS: tuple[Transport, ...] = (
    Transport("rabbitmq", True, re.compile(r"(?i)rabbit|amqplib|\bpika\b|aio_pika|\bamqps?://")),
    Transport(
        "kafka",
        True,
        re.compile(
            r"(?i)kafkajs|confluent[_-]kafka|\bfrom kafka\b|aiokafka|KafkaTemplate"
            r"|KafkaListener|Confluent\.Kafka|org\.apache\.kafka|\bsarama\b|kafka-go"
            r"|bootstrap[._]servers|image:\s*\S*kafka"
        ),
    ),
    Transport(
        "sqs",
        True,
        re.compile(
            r"""(?i)(?:client|resource)\(\s*["']sqs["']|client-sqs|AmazonSQS|\bSqsClient"""
            r"|aws_sqs_queue|AWS::SQS::Queue|UsingAmazonSqs|@SqsListener"
        ),
    ),
    Transport(
        "sns",
        True,
        re.compile(
            r"""(?i)client\(\s*["']sns["']|client-sns|AmazonSimpleNotificationService"""
            r"|\bSnsClient|aws_sns_topic|AWS::SNS::Topic"
        ),
    ),
    Transport(
        "azure-service-bus",
        True,
        re.compile(
            r"(?i)azure[.-]servicebus|@azure/service-bus|Azure\.Messaging\.ServiceBus"
            r"|ServiceBusClient|UsingAzureServiceBus|azurerm_servicebus"
        ),
    ),
    Transport(
        "nats",
        True,
        re.compile(
            r"""(?i)\bnats\.connect|nats-io|\bnats://|\bfrom nats\b|\bimport nats\b"""
            r"""|require\(\s*["']nats["']\)|from\s+["']nats["']|NATS\.Client"""
        ),
    ),
    Transport("redis-streams", True, re.compile(r"(?i)\bxadd\b|\bxreadgroup\b|\bStreamAdd")),
    Transport(
        "celery",
        True,
        re.compile(r"\bfrom celery\b|\bimport celery\b|\bCelery\(|@shared_task\b|\bcelery\["),
    ),
    Transport(
        "bullmq",
        True,
        re.compile(r"""(?i)\bbullmq\b|require\(\s*["']bull["']\)|from\s+["']bull["']"""),
    ),
    Transport(
        "masstransit",
        True,
        re.compile(r"\bUsing(?:RabbitMq|AmazonSqs|AzureServiceBus|ActiveMq|Kafka)\b|\bAddRider\b"),
    ),
    Transport(
        "nservicebus",
        True,
        re.compile(r"\b(?:RabbitMQ|SqlServer|AzureServiceBus|Sqs|AzureStorageQueue)Transport\b"),
    ),
    Transport("masstransit-in-memory", False, re.compile(r"\bUsingInMemory\b")),
    Transport(
        "mediatr",
        False,
        re.compile(r"MediatR\b|\bINotificationHandler<|\bIMediator\b"),
    ),
    Transport(
        "spring-events",
        False,
        re.compile(r"\bApplicationEventPublisher\b|@(?:Transactional)?EventListener\b"),
    ),
    Transport(
        "event-emitter",
        False,
        re.compile(r"\bEventEmitter\b|\beventemitter[23]\b|@nestjs/event-emitter|@OnEvent\("),
    ),
    Transport("asyncio-queue", False, re.compile(r"\basyncio\.Queue\b|\bqueue\.Queue\(")),
    Transport(
        "in-process-bus",
        False,
        re.compile(
            r"\bclass\s+\w*(?:Event|Message|Domain)(?:Bus|Dispatcher)\b|\bInMemory\w*Bus\b"
            r"|\bblinker\b|\bdjango\.dispatch\b"
        ),
    ),
)
"""Transport signatures (Registry): add one entry to support another technology."""

_EXTERNAL = frozenset(t.name for t in TRANSPORTS if t.external)


def detect_transports(text: str) -> frozenset[str]:
    """Name the messaging transports a text uses.

    A home-grown bus class next to an external client (``class RabbitMQEventBus``) is the
    broker's adapter, not an in-process bus, so it is not reported separately.

    Args:
        text: File content.

    Returns:
        Transport names.
    """
    found = {t.name for t in TRANSPORTS if t.pattern.search(text)}
    if found & _EXTERNAL:
        found.discard("in-process-bus")
    return frozenset(found)


def scaled_severity(top: Severity, transport: str, *, crosses: bool) -> Severity:
    """Scale a rule's severity by transport and deployment topology (Book Step 7).

    Args:
        top: Severity when an external broker crosses deployment units.
        transport: ``external``, ``in-process`` or ``none``.
        crosses: Whether the system has at least two deployment units.

    Returns:
        ``top`` across units, one level lower inside one unit, INFO for in-process
        transports (the book's Stage-1 in-memory queue). Never HIGH in-process.
    """
    if transport != "external":
        return Severity.INFO
    if crosses:
        return top
    return _LOWER[top]


_LOWER: Mapping[Severity, Severity] = {
    Severity.HIGH: Severity.MEDIUM,
    Severity.MEDIUM: Severity.LOW,
    Severity.LOW: Severity.INFO,
    Severity.INFO: Severity.INFO,
}

# --- masking --------------------------------------------------------------------------------

_PY_TOKENS = re.compile(
    r"""(?P<c>\#[^\n]*)
      | [rRbBuUfF]{0,2}(?P<s>\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''
                           |"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')""",
    re.VERBOSE | re.DOTALL,
)
_C_TOKENS = re.compile(
    r"""(?P<c>//[^\n]*|/\*.*?\*/)
      | [@$]?(?P<s>\"\"\"(?:\\.|[^\\])*?\"\"\"|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'
               |`(?:\\.|[^`\\])*`)""",
    re.VERBOSE | re.DOTALL,
)
_INDENT_LANGUAGES = frozenset({"python", "ruby"})
_CODE_LANGUAGES = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "php", "ruby"}
)
_BLANK = re.compile(r"[^\n]")


def _blank(match: re.Match[str]) -> str:
    """Blank a comment, or a string's interior, keeping newlines and quotes.

    Args:
        match: Token match.

    Returns:
        Replacement of the same length.
    """
    text = match.group(0)
    if match.group("c") is not None:
        return _BLANK.sub(" ", text)
    raw = match.group("s")
    prefix = text[: len(text) - len(raw)]
    width = 3 if raw[:3] in ('"""', "'''") and len(raw) >= 6 else 1
    inner = _BLANK.sub(" ", raw[width:-width])
    return prefix + raw[:width] + inner + raw[-width:]


def mask_code(text: str, language: str) -> str:
    """Blank comments and string contents so code patterns never match inside them.

    Offsets, line numbers and quote characters are preserved.

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        The masked text (unchanged for non-code languages).
    """
    if language not in _CODE_LANGUAGES:
        return text
    tokens = _PY_TOKENS if language in _INDENT_LANGUAGES else _C_TOKENS
    return tokens.sub(_blank, text)


def _blank_comment(match: re.Match[str]) -> str:
    """Blank a comment; keep strings as written.

    Args:
        match: Token match.

    Returns:
        Replacement of the same length.
    """
    text = match.group(0)
    return _BLANK.sub(" ", text) if match.group("c") is not None else text


def mask_comments(text: str, language: str) -> str:
    """Blank comments only (string literals stay, e.g. ``"x-dead-letter-exchange"``).

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        The text without comments (unchanged for non-code languages).
    """
    if language not in _CODE_LANGUAGES:
        return text
    tokens = _PY_TOKENS if language in _INDENT_LANGUAGES else _C_TOKENS
    return tokens.sub(_blank_comment, text)


def _string_continuations(text: str, language: str) -> frozenset[int]:
    """List 1-based lines that start inside a multi-line string or comment.

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        Line numbers whose indentation says nothing about code structure.
    """
    tokens = _PY_TOKENS if language in _INDENT_LANGUAGES else _C_TOKENS
    line_of = line_index(text)
    lines: set[int] = set()
    for match in tokens.finditer(text):
        first, last = line_of(match.start()), line_of(match.end())
        lines.update(range(first + 1, last + 1))
    return frozenset(lines)


# --- function blocks --------------------------------------------------------------------------


@dataclass(frozen=True)
class Block:
    """A function, method or lambda body.

    Attributes:
        start: Offset of the header.
        end: Offset just after the body.
        line: 1-based line of the header.
        name: Function name (``<lambda>`` for anonymous functions).
    """

    start: int
    end: int
    line: int
    name: str


_PY_DEF = re.compile(r"^(?P<i>[ \t]*)(?:async[ \t]+)?def[ \t]+(?P<n>\w+)", re.MULTILINE)
_CONTROL = re.compile(
    r"^(?:if|for|foreach|while|switch|catch|using|lock|synchronized|else|try|do|finally"
    r"|with|return|new|when|unsafe|fixed|checked|unchecked|select|defer)\b"
)
_TYPE_DECL = re.compile(r"\b(?:class|interface|struct|record|enum|namespace|object|trait)\b")
_ARROW = re.compile(r"(?:=>|->)\s*$")
_SIGNATURE_END = re.compile(r"\)\s*(?::[^(){};=]*|throws\s+[\w.,\s]+|[\w.*\[\]<>,?\s]*)$")
_NAME_BEFORE = re.compile(r"(\w+)\s*(?:<[^<>()]*>)?\s*$")


def _python_blocks(text: str, masked: str) -> tuple[Block, ...]:
    """Find ``def`` blocks by indentation.

    Args:
        text: Original text (for string-continuation lines).
        masked: Masked text.

    Returns:
        Blocks in header order.
    """
    continuation = _string_continuations(text, "python")
    starts = [0]
    for line in masked.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    lines = masked.splitlines()
    line_of = line_index(masked)
    blocks = []
    for match in _PY_DEF.finditer(masked):
        first = line_of(match.start())
        indent = len(match.group("i").expandtabs())
        last = first
        for number in range(first + 1, len(lines) + 1):
            content = lines[number - 1]
            if number in continuation or not content.strip():
                continue
            if len(content) - len(content.lstrip()) <= indent:
                break
            last = number
        blocks.append(Block(starts[first - 1], starts[last], first, match.group("n")))
    return tuple(blocks)


def _header_name(header: str) -> str:
    """Name the function a brace header declares.

    Args:
        header: Collapsed header text.

    Returns:
        The identifier before the parameter list, or ``<lambda>``.
    """
    if _ARROW.search(header):
        return "<lambda>"
    depth = 0
    for index in range(len(header) - 1, -1, -1):
        char = header[index]
        depth += (char == ")") - (char == "(")
        if depth == 0 and char == "(":
            found = _NAME_BEFORE.search(header[:index])
            return found.group(1) if found else "<lambda>"
    return "<lambda>"


def _is_function_header(header: str) -> bool:
    """Tell whether the text before ``{`` opens a function body.

    Args:
        header: Collapsed text since the previous ``;``, ``{`` or ``}``.

    Returns:
        ``True`` for methods, functions and lambdas; ``False`` for control flow, types,
        object literals and initialisers.
    """
    if not header or _CONTROL.match(header) or _TYPE_DECL.search(header):
        return False
    return bool(_ARROW.search(header) or _SIGNATURE_END.search(header))


def _brace_blocks(masked: str) -> tuple[Block, ...]:
    """Find function bodies by brace matching (masked text, so strings cannot confuse it).

    Args:
        masked: Masked source text.

    Returns:
        Blocks sorted by header offset; unbalanced input yields what could be matched.
    """
    line_of = line_index(masked)
    stack: list[tuple[int, str] | None] = []
    blocks = []
    boundary = 0
    for match in re.finditer(r"[{};]", masked):
        char, pos = match.group(0), match.start()
        if char == "{":
            raw = masked[boundary:pos]
            header = " ".join(raw.split())
            start = boundary + len(raw) - len(raw.lstrip())
            stack.append((start, header) if _is_function_header(header) else None)
        elif char == "}" and stack:
            frame = stack.pop()
            if frame is not None:
                start, header = frame
                blocks.append(Block(start, pos + 1, line_of(start), _header_name(header)))
        boundary = pos + 1
    return tuple(sorted(blocks, key=lambda b: b.start))


def function_blocks(text: str, language: str) -> tuple[Block, ...]:
    """Find function, method and lambda bodies.

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        Blocks in header order (nested blocks included).
    """
    masked = mask_code(text, language)
    if language in _INDENT_LANGUAGES:
        return _python_blocks(text, masked)
    return _brace_blocks(masked)


# --- call sites -------------------------------------------------------------------------------


@dataclass(frozen=True)
class CallSite:
    """A call of a named function or method.

    Attributes:
        offset: Offset of the callee name.
        line: 1-based line.
        callee: Called name.
        receiver: Identifier before the dot (``""`` for plain calls).
    """

    offset: int
    line: int
    callee: str
    receiver: str


_CALL_WORDS = frozenset(
    {
        "await",
        "return",
        "yield",
        "if",
        "elif",
        "while",
        "not",
        "and",
        "or",
        "else",
        "in",
        "is",
        "assert",
        "throw",
        "go",
        "defer",
        "then",
        "do",
        "case",
        "lambda",
    }
)
_PREVIOUS = re.compile(r"(?P<w>[\w$]+)?(?P<p>[^\w\s]?)\s*$")
# The lookbehind starts the receiver at an identifier boundary (linear on long identifiers).
_RECEIVER = re.compile(r"(?<![\w$])(?P<r>[\w$]+)\s*(?:\?|!)?\.\s*$")


def _closing_paren(masked: str, opening: int) -> int:
    """Find the parenthesis that closes the one at ``opening``.

    Args:
        masked: Masked text.
        opening: Offset of ``(``.

    Returns:
        Offset of the matching ``)``, or ``-1`` when it is not within 2,000 characters.
    """
    depth = 0
    for index in range(opening, min(len(masked), opening + 2000)):
        depth += (masked[index] == "(") - (masked[index] == ")")
        if depth == 0:
            return index
    return -1


def _is_declaration(masked: str, name_start: int, opening: int) -> bool:
    """Tell whether ``name(`` declares a function instead of calling it.

    Args:
        masked: Masked text.
        name_start: Offset of the name.
        opening: Offset of the ``(`` after it.

    Returns:
        ``True`` when the name follows a type or keyword (``def``, ``void``, ``Task<X>``)
        or, at the start of a line, the parameter list is followed by a body.
    """
    line_start = masked.rfind("\n", 0, name_start) + 1
    before = masked[line_start:name_start]
    previous = _PREVIOUS.search(before)
    word = previous.group("w") if previous else None
    punct = previous.group("p") if previous else ""
    if punct == ">" or (word and not punct and word not in _CALL_WORDS):
        return True
    if before.strip():
        return False
    closing = _closing_paren(masked, opening)
    tail = masked[closing + 1 : closing + 200] if closing >= 0 else ""
    return bool(re.match(r"\s*(?::[^;=\n]*)?\{", tail))


def call_sites(text: str, language: str, names: str) -> tuple[CallSite, ...]:
    """Find calls of the given names in masked source text.

    Args:
        text: Masked source text (see :func:`mask_code`).
        language: Language of the file.
        names: Regex alternation of callee names (``publish|Publish``).

    Returns:
        Call sites in text order (declarations excluded).
    """
    del language  # call syntax is shared by every supported language
    line_of = line_index(text)
    found = []
    for match in re.finditer(rf"\b(?P<n>{names})\s*\(", text):
        start = match.start("n")
        if _is_declaration(text, start, match.end() - 1):
            continue
        receiver = _RECEIVER.search(text, max(0, start - 120), start)
        found.append(
            CallSite(
                start, line_of(start), match.group("n"), receiver.group("r") if receiver else ""
            )
        )
    return tuple(found)


# --- dual writes ------------------------------------------------------------------------------

_PUBLISH_ANY = (
    r"publish\w*|Publish\w*|basic_publish|convertAndSend|send_task|apply_async|sendToQueue"
    r"|xadd|XAdd|StreamAdd\w*"
)
_PUBLISH_QUALIFIED = (
    r"send|Send|SendAsync|send_message|send_messages|sendMessage|SendMessage\w*|sendBatch"
    r"|produce|Produce\w*|add|enqueue|put|put_nowait|emit|dispatch|Dispatch\w*"
)
_BROKER_RECEIVER = re.compile(
    r"(?i)producer|kafka|template|sqs|sns|queue|sender|bus|publisher|topic|broker|channel"
    r"|emitter|mediator|dispatcher|celery|nats|stream|redis"
)
_WRITE_ANY = (
    r"commit|Commit|CommitAsync|commitTransaction|CommitTransaction\w*|SaveChanges\w*"
    r"|saveAndFlush|save|Save|SaveAsync|save_all|saveAll|persist|bulk_create|bulk_update"
    r"|update_or_create|executeUpdate|ExecuteNonQuery\w*|ExecuteSqlRaw\w*|ExecuteUpdate\w*"
    r"|insert\w+|Insert\w+|upsert\w*|Upsert\w*|update[A-Z_]\w*|Update[A-Z]\w*"
)
_WRITE_QUALIFIED = (
    r"add|Add|AddAsync|update|Update|delete|Delete|remove|Remove|create|Create|execute"
    r"|Execute\w*|query|exec|Exec|put|insert|Insert"
)
_DATA_RECEIVER = re.compile(
    r"(?i)repo|dao|\bdb|session|conn|cursor|^tx$|transaction|uow|unitofwork|context|ctx"
    r"|store|table|collection|objects|prisma|knex|^em$|entitymanager|persistence|jdbc|pool"
    r"|client$"
)
_SQL_CALLEES = frozenset({"execute", "query", "exec", "Exec", "put"})
_SQL_WRITE = re.compile(r"(?i)\binsert\s+into\b|\bupdate\s+\S+\s+set\b|\bdelete\s+from\b")
_OUTBOX_HINT = re.compile(r"(?i)outbox|inbox|integration_?event_?log")
_IN_PROCESS_RECEIVER = re.compile(r"(?i)mediator|emitter|signal")


@dataclass(frozen=True)
class DualWrite:
    """A database write and a publish in one function.

    Attributes:
        line: Line of the publish call (where the finding points).
        function: Enclosing function name.
        callee: Publishing method.
        receiver: Object the publish is called on (``""`` for a plain call).
        write_line: Line of the first database write.
        evidence: The publish line.
    """

    line: int
    function: str
    callee: str
    receiver: str
    write_line: int
    evidence: str


def _publishes(masked: str, language: str) -> list[CallSite]:
    """Find publish calls.

    Args:
        masked: Masked text.
        language: Language.

    Returns:
        Publish call sites.
    """
    found = list(call_sites(masked, language, _PUBLISH_ANY))
    found += [
        s
        for s in call_sites(masked, language, _PUBLISH_QUALIFIED)
        if s.receiver and _BROKER_RECEIVER.search(s.receiver)
    ]
    if language == "python":
        found += [s for s in call_sites(masked, language, "delay") if s.receiver]
    return sorted(found, key=lambda s: s.offset)


def _writes(text: str, masked: str, language: str) -> list[int]:
    """Find database writes (calls or write SQL).

    Args:
        text: Original text.
        masked: Masked text.
        language: Language.

    Returns:
        Offsets of writes, sorted.
    """
    offsets = [s.offset for s in call_sites(masked, language, _WRITE_ANY)]
    for site in call_sites(masked, language, _WRITE_QUALIFIED):
        if not site.receiver or not _DATA_RECEIVER.search(site.receiver):
            continue
        if site.callee in _SQL_CALLEES and not _SQL_WRITE.search(
            text, site.offset, site.offset + 400
        ):
            continue
        offsets.append(site.offset)
    offsets += [m.start() for m in _SQL_WRITE.finditer(text)]
    return sorted(offsets)


def dual_writes(text: str, language: str) -> tuple[DualWrite, ...]:
    """Find functions that both write the database and publish a message.

    Each publish is attributed to the innermost function that also contains a write
    (callbacks such as ``withTransaction(async () => ...)`` count for their parent).
    Functions mentioning an outbox or inbox are the remedy (or its processor), not the
    problem, and are skipped.

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        One entry per affected function, at its first publish.
    """
    if language not in _CODE_LANGUAGES:
        return ()
    masked = mask_code(text, language)
    publishes = _publishes(masked, language)
    if not publishes:
        return ()
    writes = _writes(text, masked, language)
    line_of = line_index(text)
    claimed: set[int] = set()
    found = []
    for block in sorted(function_blocks(text, language), key=lambda b: b.end - b.start):
        inside = [p for p in publishes if block.start <= p.offset < block.end]
        fresh = [p for p in inside if p.offset not in claimed]
        written = [w for w in writes if block.start <= w < block.end]
        if not fresh or not written:
            continue
        claimed.update(p.offset for p in inside)
        if _OUTBOX_HINT.search(text, block.start, block.end):
            continue
        first = fresh[0]
        found.append(
            DualWrite(
                first.line,
                block.name,
                first.callee,
                first.receiver,
                line_of(written[0]),
                line_text(text, first.line).strip(),
            )
        )
    return tuple(sorted(found, key=lambda d: d.line))


# --- queues, consumers and stores -----------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """A location of interest inside one file.

    Attributes:
        line: 1-based line.
        kind: What was found (``rabbitmq-queue``, ``kafka-consumer``, ``outbox`` ...).
        name: Name involved (queue, table), if any.
    """

    line: int
    kind: str
    name: str = ""


_DLQ_HINT = re.compile(
    r"(?i)dead[-_ ]?letter|\bdlq\b|[._-]dlq\b|\bdlx\b|\.DLT\b|[-_]dlt\b"
    r"|DeadLetterPublishingRecoverer|redrive|maxReceiveCount|max_receive_count"
)
_RABBIT_QUEUE = re.compile(
    r"\b(?:assertQueue|queue_declare|QueueDeclare(?:Async)?)\s*\(|\bQueueBuilder\.\w+\("
    r"|\bnew\s+Queue\s*\("
)
_TF_SQS = re.compile(r"resource\s+\"aws_sqs_queue\"\s+\"(?P<n>[\w-]+)\"\s*\{")
# ReDoS: ``[ \t]`` keeps each piece on its line; blank lines are consumed one ``\n`` at a time.
_CFN_SQS = re.compile(
    r"^(?P<i>[ \t]*)(?P<n>[\w-]+):[ \t]*\r?\n(?:[ \t]*\r?\n)*"
    r"[ \t]*Type:[ \t]*[\"']?AWS::SQS::Queue",
    re.M,
)
_SDK_SQS = re.compile(r"\b(?:create_queue|CreateQueueCommand|createQueue|CreateQueueAsync)\b")
_KAFKA_CONSUMER = re.compile(
    r"@KafkaListener\b|\bconsumer\.run\s*\(|\bKafkaConsumer\s*\(|\bConsumerBuilder<"
    r"|\bConsumer\(\s*\{\s*['\"]bootstrap"
)
_DROPPED = re.compile(r"\bnack\s*\(\s*\w+\s*,\s*false\s*,\s*false\s*\)|requeue\s*=\s*False")


def _hcl_block(text: str, start: int) -> str:
    """Return a brace-delimited HCL block starting at ``start``.

    Args:
        text: HCL text.
        start: Offset of the block header.

    Returns:
        The block text (to the end of the text when unbalanced).
    """
    depth = 0
    for index in range(text.find("{", start), len(text)):
        depth += (text[index] == "{") - (text[index] == "}")
        if depth == 0:
            return text[start : index + 1]
    return text[start:]


def _is_dead_letter_queue(name: str, text: str) -> bool:
    """Tell whether an SQS queue is itself a dead-letter queue.

    Args:
        name: Queue resource name.
        text: File text.

    Returns:
        ``True`` when named like a DLQ or used as another queue's redrive target.
    """
    target = re.search(rf"aws_sqs_queue\.{re.escape(name)}\.arn|GetAtt\W+{re.escape(name)}\b", text)
    return bool(_DLQ_HINT.search(name) or target)


def queue_declarations(path: str, text: str, language: str = "other") -> tuple[Site, ...]:
    """Find queue declarations and consumers that lack a dead-letter route.

    Dead-letter evidence counts in code and string arguments but not in comments (a
    comment admitting there is no dead-letter exchange is not one).

    Args:
        path: File path.
        text: File content.
        language: File language (selects the comment syntax).

    Returns:
        Sites of RabbitMQ queues, SQS queues and Kafka consumers without DLQ evidence.
    """
    line_of = line_index(text)
    found: list[Site] = []
    if path.endswith(".tf"):
        for match in _TF_SQS.finditer(text):
            block = _hcl_block(text, match.start())
            if "redrive_policy" not in block and not _is_dead_letter_queue(match.group("n"), text):
                found.append(Site(line_of(match.start()), "sqs-queue", match.group("n")))
        return tuple(found)
    for match in _CFN_SQS.finditer(text):
        end = re.search(rf"^{match.group('i')}\S", text[match.end() :], re.M)
        block = text[match.start() : match.end() + (end.start() if end else len(text))]
        if "RedrivePolicy" not in block and not _is_dead_letter_queue(match.group("n"), text):
            found.append(Site(line_of(match.start("n")), "sqs-queue", match.group("n")))
    if _DLQ_HINT.search(mask_comments(text, language)):
        return tuple(found)
    kinds = detect_transports(text)
    patterns = (
        ("rabbitmq-queue", _RABBIT_QUEUE, "rabbitmq" in kinds),
        ("sqs-queue", _SDK_SQS, "sqs" in kinds),
        ("kafka-consumer", _KAFKA_CONSUMER, "kafka" in kinds),
    )
    for kind, pattern, active in patterns:
        if active:
            found += [Site(line_of(m.start()), kind) for m in pattern.finditer(text)]
    return tuple(found)


def _handler_class(names: str) -> str:
    """Build a pattern for a class implementing one of the given handler interfaces.

    Args:
        names: Regex alternation of generic interface names.

    Returns:
        Pattern text (interface declarations and generic constraints do not match).
    """
    return rf"\bclass\s+\w+[^{{;]*?\b(?:{names})<"


_BROKER_CONSUMER = re.compile(
    r"@(?:Rabbit|Kafka|Sqs|Jms)Listener\b|\beachMessage\b|@shared_task\b|@\w+\.task\b"
    r"|\bnew\s+Worker\s*\(|\bServiceBusProcessor\b|\bProcessMessageAsync\b"
    r"|\breceive_message\s*\(|\bReceiveMessage(?:Command|Async)\b"
    + "|"
    + _handler_class("IConsumer|IHandleMessages|IIntegrationEventHandler")
)
_CONSUME_LOOP = re.compile(
    r"\bchannel\.consume\s*\(|\bbasic_consume\s*\(|\bBasicConsume(?:Async)?\s*\("
    r"|\bConsumerBuilder<|\bxreadgroup\b"
)
_IN_PROCESS_HANDLER = re.compile(
    _handler_class("INotificationHandler")
    + r"|@(?:Transactional)?EventListener\b|@OnEvent\(|\b\w*[bB]us\w*\.(?:subscribe|Subscribe)\s*\("
)
_BUS_CLASS = re.compile(r"\bclass\s+\w*(?:Event|Message)Bus\b")


_IDEMPOTENCY_HINT = re.compile(
    r"(?i)inbox|processed_?messages?|already_?processed|is_?processed|idempoten|dedup"
    r"|message_?id|request_?id|IdentifiedCommand|on\s+conflict|insert\s+or\s+ignore"
    r"|insert\s+ignore|upsert"
)


def consumer_sites(text: str, language: str) -> tuple[Site, ...]:
    """Find message consumers that show no idempotency or inbox check.

    Handler classes, listener annotations, task decorators and raw consume loops count;
    a consume loop inside an event-bus adapter class is transport plumbing that dispatches
    to handlers, so it is not a consumer of its own.

    Args:
        text: Source text.
        language: Language of the file.

    Returns:
        The first consumer site of the file (``broker-consumer`` or
        ``in-process-handler``), or nothing when the file checks for duplicates.
    """
    if language not in _CODE_LANGUAGES:
        return ()
    masked = mask_code(text, language)
    hits = []
    loop = None if _BUS_CLASS.search(masked) else _CONSUME_LOOP.search(masked)
    for kind, match in (
        ("broker-consumer", _BROKER_CONSUMER.search(masked)),
        ("broker-consumer", loop),
        ("in-process-handler", _IN_PROCESS_HANDLER.search(masked)),
    ):
        if match:
            hits.append((match.start(), kind))
    if not hits or _IDEMPOTENCY_HINT.search(text):
        return ()
    offset, kind = min(hits)
    return (Site(line_index(text)(offset), kind),)


_STORE = re.compile(
    r"""(?ix)
    (?:create\s+table\s+(?:if\s+not\s+exists\s+)?[\w."`\[\]]*?
      |__tablename__\s*=\s*["']|ToTable\(\s*"|DbSet<\s*|@Table\(\s*name\s*=\s*"
      |@Entity\(\s*["']|^model\s+)
    (?P<n>\w*(?:outbox|inbox)\w*|processed_?messages?|integration_?event_?log\w*)\b""",
    re.MULTILINE,
)
_FRAMEWORK_STORE = re.compile(
    r"\bAdd(?:EntityFramework|MongoDb)Outbox\b|\bUseBusOutbox\b|\bEnableOutbox\b"
    r"|\bUseInbox\b|\bAddInboxState\b|EventPublicationRegistry|spring-modulith-events"
)


def store_declarations(text: str) -> tuple[Site, ...]:
    """Find outbox and inbox tables (and framework-managed stores).

    Args:
        text: File content.

    Returns:
        ``outbox``/``inbox`` sites with table names; ``framework`` sites for libraries
        that manage (and clean) their own stores.
    """
    line_of = line_index(text)
    found = []
    for match in _STORE.finditer(text):
        name = match.group("n")
        kind = "outbox" if re.search(r"(?i)outbox|event_?log", name) else "inbox"
        found.append(Site(line_of(match.start("n")), kind, name.lower()))
    found += [
        Site(line_of(m.start()), "framework", m.group(0)) for m in _FRAMEWORK_STORE.finditer(text)
    ]
    return tuple(found)


# Book Step 4 (P6 housekeeping): the forms a cleanup of table {q} (schema-qualified,
# quoted) or of a name {m} spelled loosely (``OutboxMessages`` for ``outbox_messages``) takes.
_CLEANUP = (
    r"(?i)\b(?:delete\s+from|truncate(?:\s+table)?)\s+{q}"
    r"|\binsert\s+into\s+[\w.\"`\[\]]+\s+select\b[^;]{{0,300}}?\bfrom\s+{q}"
    r"|\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?{q}[^;]{{0,4000}}?\bpartition\s+by\b"
    r"|{m}\w*[^\n;]{{0,120}}?(?:\b(?:cleanup|clean_up|purge|prune|archiv|retention|housekeep"
    r"|expire|ttl|ExecuteDelete|RemoveRange|delete_)|\.delete\w*\s*\()"
    r"|\b(?:cleanup|clean_up|purge|prune|archiv|retention|housekeep)[\w-]*[^\n;]{{0,60}}?{m}"
)
# Places where recurring jobs are defined; without one, cleanup may run outside the repo.
_SCHEDULER = re.compile(
    r"(?im)^[ \t]*kind:[ \t]*CronJob\b|^[ \t]*-[ \t]*cron:[ \t]*[\"']|\bbeat_schedule\b"
    r"|\bCELERYBEAT_SCHEDULE\b|@Scheduled\b|\bAddQuartz\b|\bRecurringJob\.|\bTimerTrigger\b"
    r"|\bcron\.schedule\s*\(|\bnew\s+CronJob\s*\(|\b(?:Background|AsyncIO)Scheduler\b"
    r"|\.add_job\s*\(|\bschedule\.every\b|\bScheduleExpression\b|\bschedule_expression\b"
    r"|^[ \t]*OnCalendar[ \t]*=|\bSidekiq::Cron\b|\$schedule->|\bpg_cron\b"
    r"|\brepeat[ \t]*:[ \t]*\{[ \t]*(?:every|pattern|cron)\b"
)
_CRON_FILE = re.compile(r"(?:^|/)(?:crontab|[\w.-]+\.cron)$|(?:^|/)cron\.d/[^/]+$")


def _table_patterns(table: str) -> tuple[str, str]:
    """Build the qualified-table and loose-name regex pieces for :data:`_CLEANUP`.

    Args:
        table: Table name (lowercase).

    Returns:
        ``(qualified, loose)``: ``schema."table"`` forms, and the name with optional
        underscores and plural ``s`` (so ``OutboxMessage(s)`` matches ``outbox_messages``).
    """
    qualified = rf"(?:[\w\"`\[\]]+\.)*[\"`\[]?{re.escape(table)}[\"`\]]?(?!\w)"
    stem = table.removesuffix("s") or table
    loose = "_?".join(re.escape(part) for part in stem.split("_") if part)
    return qualified, rf"(?<![A-Za-z0-9]){loose}s?"


def _cleaned(texts: Iterable[str], table: str) -> bool:
    """Tell whether any text archives or deletes rows of a table.

    Args:
        texts: File contents to search.
        table: Table name (lowercase).

    Returns:
        ``True`` when a cleanup statement, TTL, partitioning or job covers the table.
    """
    qualified, loose = _table_patterns(table)
    pattern = re.compile(_CLEANUP.format(q=qualified, m=loose))
    return any(pattern.search(text) for text in texts)


def _schedules_jobs(cron_files: bool, files: Iterable[tuple[SourceFile, str]]) -> bool:
    """Tell whether the repository defines recurring jobs anywhere.

    Args:
        cron_files: Whether the snapshot holds crontab files (:data:`_CRON_FILE`).
        files: Scanned files with their content.

    Returns:
        ``True`` for crontab files or any scheduler declaration (:data:`_SCHEDULER`).
    """
    return cron_files or any(_SCHEDULER.search(text) for _, text in files)


# --- units ------------------------------------------------------------------------------------

_DOCKERFILE = re.compile(r"^(?:docker|container)file(?:[._-].*)?$|\.dockerfile$", re.IGNORECASE)
_INFRA_IMAGE = re.compile(
    r"^[ \t]*FROM[ \t]+(?:--\S+[ \t]+)*\S*?(?:postgres|mysql|mariadb|mssql|sqlserver|mongo|redis"
    r"|rabbitmq|kafka|elasticsearch|nats|localstack|azure-sql-edge)",
    re.IGNORECASE | re.MULTILINE,
)
_HELPER = re.compile(r"(?i)migrat|seed|flyway|liquibase|dbup|db-?init")
_K8S_WORKLOAD = re.compile(
    r"^kind:[ \t]*(?:Deployment|StatefulSet|DaemonSet|Rollout|DeploymentConfig)[ \t\r]*$", re.M
)
_COMPOSE_BUILD = re.compile(r"^[ \t]+build:", re.MULTILINE)
_FROM_LINE = re.compile(r"(?im)^[ \t]*FROM[ \t]")
_RUNNABLE_PROJECT = re.compile(r"Sdk=\"Microsoft\.NET\.Sdk\.(?:Web|Worker)\"")
_TEST_DIRS = frozenset(
    {"test", "tests", "__tests__", "spec", "specs", "testing", "e2e", "fixtures"}
)
_LOCKFILES = re.compile(r"(?:^|/)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|[\w.-]+\.lock)$")


def _is_test(path: str) -> bool:
    """Tell whether a path belongs to tests (ignored for transports and findings).

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` for test folders, test projects and test files.
    """
    *dirs, name = path.split("/")
    if re.search(r"^test_|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Tests?\.(java|kt|cs)$", name):
        return True
    return any(d.lower() in _TEST_DIRS or d.lower().endswith("tests") for d in dirs)


def _parent(path: str) -> str:
    """Return the parent directory (``""`` at the root).

    Args:
        path: File path.

    Returns:
        Parent directory.
    """
    parent = str(PurePosixPath(path).parent)
    return "" if parent == "." else parent


def _units(snap: RepoSnapshot, ctx: Context) -> tuple[tuple[str, ...], int]:
    """Count deployment units and list the directories that hold their code.

    Prefers the ``deployment`` analyzer's inventory when it already ran; otherwise a light
    inference: application Dockerfiles, compose services with a ``build``, Kubernetes
    workloads and runnable .NET projects (database/broker images and migration jobs are
    infrastructure, not units).

    Args:
        snap: Repository snapshot.
        ctx: Context (``results["deployment"]``).

    Returns:
        ``(unit roots, unit count)``.
    """
    result = ctx.results.get("deployment")
    count = result.metrics.get("deployable_count") if result else None
    if isinstance(count, int) and not isinstance(count, bool):
        listed = result.metrics.get("deployables") if result else None
        paths = (
            [d.get("path") for d in listed if isinstance(d, Mapping)]
            if isinstance(listed, list)
            else []
        )
        return tuple(sorted({_parent(p) for p in paths if isinstance(p, str)})), count
    roots: set[str] = set()
    for file in snap.files:
        if _DOCKERFILE.search(PurePosixPath(file.path).name) and not _is_test(file.path):
            text = snap.read(file.path)
            stages = [m.start() for m in _FROM_LINE.finditer(text)]
            infra = bool(stages) and bool(_INFRA_IMAGE.match(text, stages[-1]))
            if not infra and not _HELPER.search(file.path):
                roots.add(_parent(file.path))
    compose = workloads = 0
    for file in snap.files:
        if file.language == "yaml":
            text = snap.read(file.path)
            if PurePosixPath(file.path).name.startswith(("docker-compose", "compose")):
                compose = max(compose, len(_COMPOSE_BUILD.findall(text)))
            else:
                workloads += len(_K8S_WORKLOAD.findall(text))
        elif file.path.endswith(".csproj") and not _is_test(file.path):
            nested = any(_within(file.path, r) for r in roots)
            if not nested and _RUNNABLE_PROJECT.search(snap.read(file.path)):
                roots.add(_parent(file.path))
    return tuple(sorted(roots)), max(len(roots), compose, workloads)


def _common(path: str, root: str) -> int:
    """Count the leading directories a path and a unit root share.

    Args:
        path: File path.
        root: Unit root.

    Returns:
        Number of shared leading segments.
    """
    count = 0
    for left, right in zip(path.split("/")[:-1], root.split("/") if root else [], strict=False):
        if left != right:
            break
        count += 1
    return count


def _within(path: str, root: str) -> bool:
    """Tell whether a path lies in a directory (``""`` holds everything).

    Args:
        path: Path.
        root: Directory.

    Returns:
        ``True`` when inside.
    """
    return root in ("", path) or path.startswith(root + "/")


# --- analysis -------------------------------------------------------------------------------


@dataclass
class _Repo:
    """What one pass over the repository learned (mutable accumulator)."""

    transports: dict[str, set[str]]
    files: list[tuple[SourceFile, str]]
    partial: bool = False
    cron_files: bool = False


_CHECK_EVERY = 64
_SCANNED = frozenset(
    {*_CODE_LANGUAGES, "sql", "yaml", "json", "toml", "xml", "hcl", "dockerfile", "other"}
)


_CONFIG_SUFFIXES = (".env", ".properties", ".ini", ".conf", ".cfg", ".config")


def _scanned(file: SourceFile) -> bool:
    """Tell whether a file can carry messaging code or configuration.

    Documentation (``.md``, ``.adoc``, ``.txt`` ...), tests and lockfiles are skipped: they
    mention brokers without using them.

    Args:
        file: Snapshot entry.

    Returns:
        ``True`` for code and configuration files.
    """
    if file.language not in _SCANNED or _is_test(file.path) or _LOCKFILES.search(file.path):
        return False
    name = PurePosixPath(file.path).name
    return file.language != "other" or name.startswith(".env") or name.endswith(_CONFIG_SUFFIXES)


def _read(snap: RepoSnapshot, ctx: Context) -> _Repo:
    """Read every relevant non-test file once and record its transports.

    Args:
        snap: Repository snapshot.
        ctx: Context (deadline).

    Returns:
        The accumulator.
    """
    cron_files = any(_CRON_FILE.search(file.path) for file in snap.files)
    repo = _Repo(defaultdict(set), [], cron_files=cron_files)
    candidates = [f for f in snap.files if _scanned(f)]
    for index, file in enumerate(candidates):
        if index % _CHECK_EVERY == 0 and ctx.expired():
            repo.partial = True
            break
        text = snap.read(file.path)
        repo.files.append((file, text))
        for name in detect_transports(text):
            repo.transports[name].add(file.path)
    return repo


@dataclass(frozen=True)
class _Topology:
    """Where external brokers are used, per deployment unit."""

    roots: tuple[str, ...]
    crosses: bool
    external_units: frozenset[str]
    framework_units: frozenset[str]
    repo_external: bool

    def unit_of(self, path: str) -> str:
        """Return the root of the unit holding a path (``""`` = outside every unit).

        Args:
            path: Repository-relative path.

        Returns:
            The deepest unit root containing the path, else the unit sharing the most
            leading directories, else ``""``.
        """
        inside = [r for r in self.roots if _within(path, r)]
        if inside:
            return max(inside, key=len)
        # Library code outside every unit belongs to the unit it sits next to, when one
        # unit shares strictly more leading directories with it than any other.
        shared = sorted(((_common(path, r), r) for r in self.roots), reverse=True)
        if shared and shared[0][0] >= 1 and (len(shared) == 1 or shared[1][0] < shared[0][0]):
            return shared[0][1]
        return ""

    def transport(
        self, path: str, file_kinds: frozenset[str], receiver: str = "", *, consumer: bool = False
    ) -> TransportKind:
        """Classify how a message sent from (or received by) a file travels.

        Args:
            path: File path.
            file_kinds: Transports detected in the file itself.
            receiver: Receiver of the publish call, when known.
            consumer: The file consumes broker messages (in-process helpers it also uses,
                such as a mediator, do not make its input in-process).

        Returns:
            ``external`` or ``in-process``.
        """
        if _IN_PROCESS_RECEIVER.search(receiver):
            return "in-process"
        if file_kinds & _EXTERNAL:
            return "external"
        if file_kinds and not consumer:
            return "in-process"
        unit = self.unit_of(path)
        external = unit in self.external_units if self.roots else self.repo_external
        return "external" if external else "in-process"


def _topology(repo: _Repo, roots: tuple[str, ...], count: int) -> _Topology:
    """Work out which units use an external broker or a managed outbox.

    Args:
        repo: Accumulated files and transports.
        roots: Unit roots.
        count: Number of deployment units.

    Returns:
        The topology.
    """
    external_paths = {p for name in _EXTERNAL for p in repo.transports.get(name, ())}
    temp = _Topology(roots, False, frozenset(), frozenset(), False)
    external_units = frozenset(temp.unit_of(p) for p in external_paths)
    framework_units = frozenset(
        temp.unit_of(f.path) for f, text in repo.files if _FRAMEWORK_STORE.search(text)
    )
    return _Topology(roots, count >= 2, external_units, framework_units, bool(external_paths))


def _kind(transports: Mapping[str, set[str]]) -> TransportKind:
    """Summarise the repository's transport.

    Args:
        transports: Transport name to files using it.

    Returns:
        ``external`` when any broker is used, ``in-process`` for in-memory buses only.
    """
    if set(transports) & _EXTERNAL:
        return "external"
    return "in-process" if transports else "none"


_WHERE: Mapping[tuple[str, bool], str] = {
    ("external", True): "over an external broker shared by several deployment units",
    ("external", False): "over an external broker",
    ("in-process", False): "on an in-process bus (fine at Stage 1 while lost events are rare)",
}


def _dual_write_findings(repo: _Repo, topo: _Topology) -> list[Finding]:
    """Build ``MSG-DUAL-WRITE`` findings.

    Args:
        repo: Accumulated files.
        topo: Topology.

    Returns:
        Findings (units with a framework-managed outbox are skipped).
    """
    findings = []
    for file, text in repo.files:
        if file.language not in _CODE_LANGUAGES or topo.unit_of(file.path) in topo.framework_units:
            continue
        kinds = detect_transports(text)
        for dual in dual_writes(text, file.language):
            transport = topo.transport(file.path, kinds, dual.receiver)
            target = f"{dual.receiver}.{dual.callee}" if dual.receiver else dual.callee
            where = _WHERE[(transport, topo.crosses and transport == "external")]
            findings.append(
                DUAL_WRITE.at(
                    file.path,
                    dual.line,
                    evidence=dual.evidence,
                    key=f"{dual.function}:{target}",
                    message=(
                        f"{dual.function} writes the database (line {dual.write_line}) and "
                        f"publishes via {target} without an outbox {where}."
                    ),
                    severity=scaled_severity(DUAL_WRITE.severity, transport, crosses=topo.crosses),
                )
            )
    return findings


def _dlq_findings(repo: _Repo, topo: _Topology, policies: bool) -> list[Finding]:
    """Build ``MSG-NO-DLQ`` findings (external brokers only).

    Args:
        repo: Accumulated files.
        topo: Topology.
        policies: Whether a broker-level dead-letter policy exists somewhere.

    Returns:
        Findings.
    """
    findings = []
    for file, text in repo.files:
        for site in queue_declarations(file.path, text, file.language):
            if policies and site.kind == "rabbitmq-queue":
                continue
            dropped = " and rejected messages are dropped" if _DROPPED.search(text) else ""
            label = site.kind.replace("-", " ")
            findings.append(
                NO_DLQ.at(
                    file.path,
                    site.line,
                    evidence=line_text(text, site.line),
                    key=f"{site.kind}:{site.name or site.line}",
                    message=f"The {label} has no dead-letter queue or retry cap{dropped}.",
                    severity=scaled_severity(NO_DLQ.severity, "external", crosses=topo.crosses),
                )
            )
    return findings


def _idempotency_findings(
    repo: _Repo, topo: _Topology, inbox_units: frozenset[str]
) -> list[Finding]:
    """Build ``MSG-NO-IDEMPOTENCY`` findings.

    Broker consumers get one finding per file. In-process handlers (INFO, the book's
    Stage-1 design) are summarised in one finding per deployment unit. Units with a
    framework inbox or an inbox table are skipped.

    Args:
        repo: Accumulated files.
        topo: Topology.
        inbox_units: Unit roots that have an inbox.

    Returns:
        Findings.
    """
    findings = []
    in_process: dict[str, list[tuple[str, Site, str]]] = defaultdict(list)
    for file, text in repo.files:
        unit = topo.unit_of(file.path)
        if unit in topo.framework_units or unit in inbox_units:
            continue
        for site in consumer_sites(text, file.language):
            kinds = detect_transports(text)
            transport: TransportKind = (
                "in-process"
                if site.kind == "in-process-handler"
                else topo.transport(file.path, kinds, consumer=True)
            )
            if transport == "in-process":
                in_process[unit].append((file.path, site, text))
                continue
            findings.append(
                NO_IDEMPOTENCY.at(
                    file.path,
                    site.line,
                    evidence=line_text(text, site.line),
                    key=site.kind,
                    message=(
                        "This broker consumer has no processed-message or inbox check "
                        "(messages can be redelivered by the broker)."
                    ),
                    severity=scaled_severity(
                        NO_IDEMPOTENCY.severity, transport, crosses=topo.crosses
                    ),
                )
            )
    for unit, sites in sorted(in_process.items()):
        path, site, text = sites[0]
        findings.append(
            NO_IDEMPOTENCY.at(
                path,
                site.line,
                evidence=line_text(text, site.line),
                key=f"in-process:{unit}",
                message=(
                    f"{len(sites)} in-process event handler file(s) have no processed-message "
                    "check; acceptable while the bus is in-memory (Stage 1)."
                ),
                severity=Severity.INFO,
            )
        )
    return findings


def _no_cleanup(path: str, site: Site, text: str, *, scheduled: bool) -> Finding:
    """Build a missing-housekeeping finding, sure of it only where jobs are scheduled.

    Args:
        path: File declaring the table.
        site: The outbox or inbox table.
        text: Content of that file.
        scheduled: Whether the repository defines recurring jobs anywhere.

    Returns:
        The finding (low confidence when cleanup may run outside the repository).
    """
    message = f"The {site.kind} table {site.name} has no archive or cleanup job"
    if not scheduled:
        message += (
            " in this repository, which defines no scheduled jobs; confirm that retention "
            "runs elsewhere (database scheduler, platform job) or add a daily cleanup"
        )
    finding = OUTBOX_NO_CLEANUP.at(
        path, site.line, evidence=line_text(text, site.line), key=site.name, message=message + "."
    )
    return finding if scheduled else replace(finding, confidence="low")


def _store_findings(repo: _Repo) -> tuple[list[Finding], bool, bool, list[str]]:
    """Find outbox/inbox stores and flag those nobody cleans up.

    Args:
        repo: Accumulated files.

    Returns:
        ``(findings, outbox_present, inbox_present, paths declaring an inbox)``.
    """
    stores: list[tuple[str, Site]] = []
    for file, text in repo.files:
        stores += [(file.path, site) for site in store_declarations(text)]
    kinds = {site.kind for _, site in stores}
    framework = "framework" in kinds
    by_path = {file.path: text for file, text in repo.files}
    texts = list(by_path.values())
    findings = []
    seen: set[str] = set()
    scheduled: bool | None = None
    for path, site in sorted(stores, key=lambda item: (item[0], item[1].line)):
        if site.kind == "framework" or framework or site.name in seen:
            continue
        seen.add(site.name)
        if _cleaned(texts, site.name):
            continue
        if scheduled is None:
            scheduled = _schedules_jobs(repo.cron_files, repo.files)
        findings.append(_no_cleanup(path, site, by_path[path], scheduled=scheduled))
    outbox = framework or "outbox" in kinds
    inbox = framework or "inbox" in kinds
    inbox_paths = [path for path, site in stores if site.kind == "inbox"]
    return findings, outbox, inbox, inbox_paths


def _dead_letter_policies(repo: _Repo) -> bool:
    """Tell whether a broker-level dead-letter policy exists (RabbitMQ definitions).

    Args:
        repo: Accumulated files.

    Returns:
        ``True`` when a configuration file sets a dead-letter exchange policy.
    """
    return any(
        f.language in ("json", "yaml", "other") and "dead-letter-exchange" in text
        for f, text in repo.files
    )


def run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:  # noqa: ARG001
    """Analyze messaging reliability (the ``messaging`` analyzer entry point).

    Args:
        snap: Repository snapshot.
        cfg: Configuration (no thresholds are used).
        ctx: Context (deadline, deployment results).

    Returns:
        Findings and metrics ``brokers``, ``in_process_buses``, ``outbox_present``,
        ``inbox_present`` and ``transport``.
    """
    repo = _read(snap, ctx)
    roots, count = _units(snap, ctx)
    topo = _topology(repo, roots, count)
    store_findings, outbox, inbox, inbox_paths = _store_findings(repo)
    inbox_units = frozenset(topo.unit_of(path) for path in inbox_paths)
    findings = [
        *_dual_write_findings(repo, topo),
        *_dlq_findings(repo, topo, _dead_letter_policies(repo)),
        *_idempotency_findings(repo, topo, inbox_units),
        *store_findings,
    ]
    metrics: MessagingMetrics = {
        "brokers": sorted(n for n in repo.transports if n in _EXTERNAL),
        "outbox_present": outbox,
        "inbox_present": inbox,
    }
    extra: dict[str, object] = {
        "in_process_buses": sorted(n for n in repo.transports if n not in _EXTERNAL),
        "transport": _kind(repo.transports),
    }
    errors: tuple[str, ...] = ()
    if repo.partial:
        metrics["partial"] = True
        errors = ("stopped at the deadline; results are partial",)
    return AnalyzerResult("messaging", sort_findings(findings), {**metrics, **extra}, errors)


ANALYZER = AnalyzerSpec(
    name="messaging",
    steps=(4, 7),
    rules=RULES,
    run=run,
    budget_s=15.0,
)
"""The ``messaging`` analyzer (Book Steps 4 and 7)."""

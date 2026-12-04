r"""Security scanning engine (Pipeline: plan → gate → detect → mask → findings).

For each text the engine:

1. classifies the file (:func:`~.source.file_kinds`) and fetches the cached *plan* for
   that set of kinds and precision floor: the eligible pattern rules with their regexes
   compiled once, and the eligible rules of every multi-line or AST check;
2. applies the cheap gates of each rule (path globs, path context, ``file_any``/
   ``file_none`` substrings, ``downgrade_any``);
3. runs pattern rules only on the lines that contain one of their needles, one bounded
   window (4,000 characters) at a time, and runs each check at most once per text;
4. masks secrets on the whole line before cutting the evidence snippet, then builds every
   finding through ``Rule.at`` (which redacts again), keeping per-hit precision.

Checks (Registry :data:`CHECKS`) cover what one line cannot: the Python AST detectors,
secret detection, SQL in multi-line JS template literals, logger calls whose arguments
span lines, Express IDOR heuristics, Dockerfile stages, firewall rule blocks in HCL and
CloudFormation, and non-blocking scanners in CI.

Examples:
    >>> [f.rule_id for f in scan("k8s/pod.yaml", "    privileged: true\n")]
    ['SEC-INFRA-005']
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import pairwise
from types import MappingProxyType

from pragmatic_arch.analyzers.security.python_ast import ast_hits
from pragmatic_arch.analyzers.security.rules import (
    CONFIDENCE_OF,
    POSTURE,
    RULES,
    RULES_BY_ID,
    SecurityRule,
    is_sensitive_identifier,
)
from pragmatic_arch.analyzers.security.secrets import mask_secrets, secret_hits
from pragmatic_arch.analyzers.security.source import (
    MAX_LINE_CHARS,
    PRECISION_RANK,
    SNIPPET_CHARS,
    Hit,
    Precision,
    Source,
    evidence_window,
    make_source,
    snippet,
    windows,
)
from pragmatic_arch.core.globs import match_any
from pragmatic_arch.core.model import Finding, sort_findings

Check = Callable[[Source, frozenset[str]], Iterator[Hit]]


@dataclass(frozen=True)
class CompiledRule:
    """A pattern rule with its regular expressions compiled.

    Attributes:
        spec: The rule.
        regex: Compiled ``pattern``.
        requires: Compiled ``line_requires`` (or ``None``).
        excludes: Compiled ``line_excludes`` (or ``None``).
    """

    spec: SecurityRule
    regex: re.Pattern[str]
    requires: re.Pattern[str] | None
    excludes: re.Pattern[str] | None


@dataclass(frozen=True)
class Plan:
    """What to run for one set of file kinds and one precision floor.

    Attributes:
        patterns: Eligible pattern rules.
        checks: ``(check id, eligible rules)`` pairs.
    """

    patterns: tuple[CompiledRule, ...]
    checks: tuple[tuple[str, tuple[SecurityRule, ...]], ...]


def _compile(pattern: str) -> re.Pattern[str] | None:
    """Compile an optional line gate pattern.

    Args:
        pattern: Regex text, possibly empty.

    Returns:
        The compiled pattern, or ``None`` for an empty one.
    """
    return re.compile(pattern, re.MULTILINE) if pattern else None


def precision_rank(precision: str) -> int:
    """Validate a precision floor and return its rank.

    Args:
        precision: ``H``, ``M`` or ``L``.

    Returns:
        Rank (3, 2 or 1).

    Raises:
        ValueError: For any other value.
    """
    if precision not in PRECISION_RANK:
        raise ValueError(f"min_precision must be H, M or L (got {precision!r})")
    return PRECISION_RANK[precision]


@lru_cache(maxsize=256)
def plan_for(kinds: frozenset[str], min_precision: str) -> Plan:
    """Select and compile the rules relevant to a kind of file (cached).

    Args:
        kinds: File kinds.
        min_precision: Lowest precision tier to run.

    Returns:
        The plan.
    """
    floor = precision_rank(min_precision)
    eligible = [
        rule
        for rule in RULES
        if rule.check != POSTURE
        and PRECISION_RANK[rule.precision] >= floor
        and ("*" in rule.kinds or rule.kinds & kinds)
    ]
    patterns = tuple(
        CompiledRule(
            rule,
            re.compile(rule.pattern, rule.flags | re.MULTILINE),
            _compile(rule.line_requires),
            _compile(rule.line_excludes),
        )
        for rule in eligible
        if rule.pattern
    )
    grouped: dict[str, list[SecurityRule]] = {}
    for rule in eligible:
        if rule.check:
            grouped.setdefault(rule.check, []).append(rule)
    return Plan(patterns, tuple((check, tuple(rules)) for check, rules in grouped.items()))


def _lower(precision: Precision) -> Precision:
    """Lower a precision tier by one step (L stays L).

    Args:
        precision: Tier.

    Returns:
        The next lower tier.
    """
    return "M" if precision == "H" else "L"


def gate(rule: SecurityRule, src: Source) -> Precision | None:
    """Apply a rule's cheap file-level gates.

    Args:
        rule: Rule.
        src: Source.

    Returns:
        The rule's precision for this file (possibly downgraded), or ``None`` when the
        rule does not apply.
    """
    if rule.path_any and not match_any(src.path, rule.path_any):
        return None
    if rule.context_none & src.context:
        return None
    if rule.file_any and not any(s in src.lower for s in rule.file_any):
        return None
    if any(s in src.lower for s in rule.file_none):
        return None
    downgraded = any(s in src.lower for s in rule.downgrade_any)
    return _lower(rule.precision) if downgraded else rule.precision


def pattern_hits(compiled: CompiledRule, src: Source, precision: Precision) -> Iterator[Hit]:
    """Run one pattern rule over the lines that contain its needles.

    Args:
        compiled: Compiled rule.
        src: Source.
        precision: Precision for hits (after gates).

    Yields:
        At most one hit per line (only the first one with ``once_per_file``).
    """
    spec = compiled.spec
    for number in src.lines_with(spec.needles):
        if spec.skip_comments and src.is_comment(number):
            continue
        for offset, window in windows(src.line(number)):
            match = compiled.regex.search(window)
            if match is None:
                continue
            if compiled.requires and not compiled.requires.search(window):
                continue
            if compiled.excludes and compiled.excludes.search(window):
                continue
            span = (offset + match.start(), offset + match.end())
            yield Hit(spec.id, number, span=span, precision=precision)
            if spec.once_per_file:
                return
            break


# ----------------------------------------------------------------------- text checks

_JS_SQL_CALL = re.compile(
    r"\.(?:query|execute|raw|whereRaw|orderByRaw|havingRaw|joinRaw|\$queryRawUnsafe"
    r"|\$executeRawUnsafe|unsafe)\("
)
_SQL_WORD = re.compile(r"\b(?:select|insert|update|delete|where|from)\b", re.IGNORECASE)
_TEMPLATE_LIMIT = 4000


def js_sql_template(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """SQL in a template literal with ``${...}`` passed to a query call (``SEC-SQLI-002``).

    The literal may start on the next line and span many lines; it is read up to its
    closing backtick (at most 4,000 characters).

    Args:
        src: Source.
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        Hits anchored at the first interpolation.
    """
    del wanted
    for number in src.lines_with(RULES_BY_ID["SEC-SQLI-002"].needles):
        if src.is_comment(number):
            continue
        for match in _JS_SQL_CALL.finditer(src.line(number)[:MAX_LINE_CHARS]):
            start = src.starts[number - 1] + match.end()
            gap = src.text[start : start + 200]
            stripped = gap.lstrip()
            if not stripped.startswith("`"):
                continue
            body_start = start + (len(gap) - len(stripped)) + 1
            end = src.text.find("`", body_start, body_start + _TEMPLATE_LIMIT)
            body = src.text[body_start : end if end != -1 else body_start + _TEMPLATE_LIMIT]
            hole = body.find("${")
            if hole == -1 or not _SQL_WORD.search(body):
                continue
            line = src.line_at(body_start + hole)
            column = body_start + hole - src.starts[line - 1]
            yield Hit("SEC-SQLI-002", line, span=(column, column + 2), key="template")


_LOGGERS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "js": re.compile(
            r"\b(?:console|logger|log|winston|pino|bunyan|this\.logger|this\.log)\."
            r"(?:log|info|warn|error|debug|trace|fatal)\("
        ),
        "java": re.compile(
            r"\b(?:log|logger|LOG|LOGGER|Log)\.(?:trace|debug|info|warn|error|fatal)\("
            r"|\bSystem\.(?:out|err)\.print(?:ln|f)?\("
        ),
        "csharp": re.compile(
            r"\b_?[lL]ogger\.Log(?:Trace|Debug|Information|Warning|Error|Critical)\("
            r"|\bLog\.(?:Verbose|Debug|Information|Warning|Error|Fatal)\("
            r"|\bConsole\.Write(?:Line)?\("
        ),
        "go": re.compile(
            r"\b(?:log|logger|logrus|slog)\.(?:Print|Debug|Info|Warn|Error|Fatal)\w{0,10}\("
            r"|\bfmt\.Print(?:f|ln)?\("
        ),
    }
)
_CALL_LIMIT = 600
_STRING = re.compile(r"\"(?:[^\"\\\n]|\\.){0,400}\"|'(?:[^'\\\n]|\\.){0,400}'")
_TEMPLATE = re.compile(r"`[^`]{0,600}`")
_HOLE = re.compile(r"\$\{([^}]{0,200})\}|\{@?([A-Za-z_]\w{0,40})\}")
_MEMBER = re.compile(r"[A-Za-z_$][\w$]{0,60}(?:\??\.[A-Za-z_$][\w$]{0,60}){0,6}")
_MEMBER_SPLIT = re.compile(r"\??\.")


def call_arguments(text: str, start: int) -> str:
    """Return the argument text of a call whose ``(`` ends just before ``start``.

    Args:
        text: Full text.
        start: Offset right after the opening parenthesis.

    Returns:
        At most 600 characters up to the matching ``)`` (quotes are not tracked; the
        bound keeps unbalanced input cheap).
    """
    depth = 1
    end = min(len(text), start + _CALL_LIMIT)
    for index in range(start, end):
        depth += (text[index] == "(") - (text[index] == ")")
        if depth == 0:
            return text[start:index]
    return text[start:end]


def logged_identifiers(arguments: str) -> Iterator[str]:
    """Yield identifiers (and joined member pairs) read by logger arguments.

    String literals are labels and are skipped, except their ``${expr}`` and
    ``{Placeholder}`` holes, which name logged values.

    Args:
        arguments: Argument text.

    Yields:
        Identifier candidates.

    Examples:
        >>> sorted(set(logged_identifiers('"card {x}", card.number')))
        ['card', 'card_number', 'number', 'x']
    """
    holes = [a or b for a, b in _HOLE.findall(arguments)]
    code = _TEMPLATE.sub(" ", _STRING.sub(" ", arguments))
    for chunk in (code, *holes):
        for member in _MEMBER.findall(chunk):
            parts = _MEMBER_SPLIT.split(member)
            yield from parts
            yield from (f"{a}_{b}" for a, b in pairwise(parts))


def log_tier_a(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Logger calls whose arguments read Tier-A identifiers (``SEC-LOG-004``).

    Args:
        src: Source (JS/TS, Java, C#, Go).
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        One hit per offending logger call.
    """
    del wanted
    loggers = [regex for kind, regex in _LOGGERS.items() if kind in src.kinds]
    for number in src.lines_with(RULES_BY_ID["SEC-LOG-004"].needles):
        if src.is_comment(number):
            continue
        line = src.line(number)[:MAX_LINE_CHARS]
        for regex in loggers:
            match = regex.search(line)
            if match is None:
                continue
            arguments = call_arguments(src.text, src.starts[number - 1] + match.end())
            found = next(
                (i for i in logged_identifiers(arguments) if is_sensitive_identifier(i)), None
            )
            if found is not None:
                yield Hit("SEC-LOG-004", number, span=match.span(), key=found)
                break


_EXPRESS_ROUTE = re.compile(
    r"\b(?:app|router|server|\w{1,40}Router)\.(?:get|put|patch|delete|post|all)\(\s{0,10}"
    r"([\"'`])([^\"'`\n]{0,200})\1"
)
_ID_PARAM = re.compile(r":\w{0,40}[iI]d\b")
_JS_PRINCIPAL = re.compile(
    r"\breq\.(?:user|auth|session|customerId|userId|ownerId|tenant\w{0,20}|account\w{0,20}"
    r"|principal|claims)\b|\b(?:currentUser|customerId|userId|ownerId|tenantId|accountId)\b"
)
_JS_AUTH = re.compile(r"(?i)auth|guard|require[A-Z_]\w{0,30}|ensure\w{0,30}|passport|jwt|protect")
_ROUTE_BODY_LINES = 80


def js_idor(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Express routes with id params whose handlers never reference the caller.

    Args:
        src: Source (JS/TS).
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        ``SEC-IDOR-002`` hits (low precision) at the route registration.
    """
    del wanted
    routes = [
        (number, match)
        for number, line in enumerate(src.lines, start=1)
        for match in [_EXPRESS_ROUTE.search(line[:MAX_LINE_CHARS])]
        if match is not None
    ]
    for index, (number, match) in enumerate(routes):
        if not _ID_PARAM.search(match[2]) or _JS_AUTH.search(src.line(number)[match.end() :]):
            continue
        stop = routes[index + 1][0] if index + 1 < len(routes) else len(src.lines) + 1
        body = "\n".join(src.lines[number - 1 : min(stop - 1, number - 1 + _ROUTE_BODY_LINES)])
        if "req.params" in body and not _JS_PRINCIPAL.search(body):
            yield Hit("SEC-IDOR-002", number, span=match.span(), key=match[2], precision="L")


_FROM = re.compile(
    r"^\s*FROM\s+(?:--platform=\S{1,60}\s+)?(?P<image>\S{1,300})"
    r"(?:\s+AS\s+(?P<alias>\S{1,100}))?",
    re.IGNORECASE,
)


def docker_from(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Base images without a tag or on ``:latest`` (``SEC-SUPPLY-007``).

    Stage aliases (``FROM build``), ``scratch``, build arguments and digests are fine.

    Args:
        src: Source (Dockerfile).
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        Hits.
    """
    del wanted
    aliases: set[str] = set()
    for number, line in enumerate(src.lines, start=1):
        match = _FROM.match(line[:MAX_LINE_CHARS])
        if match is None:
            continue
        image = match["image"]
        earlier = image.lower() in aliases or image.lower() == "scratch"
        if match["alias"]:
            aliases.add(match["alias"].lower())
        if earlier or "$" in image or "@" in image:
            continue
        name = image.rsplit("/", 1)[-1]
        if ":" not in name or name.endswith(":latest"):
            yield Hit("SEC-SUPPLY-007", number, span=match.span("image"), key=image)


_SENSITIVE_PORTS = (
    22,
    23,
    1433,
    1521,
    2375,
    3306,
    3389,
    5432,
    5900,
    5984,
    6379,
    9200,
    11211,
    27017,
)
_BLOCK_START = re.compile(
    r"resource\s+\"(?:aws_security_group_rule|aws_vpc_security_group_ingress_rule"
    r"|azurerm_network_security_rule|google_compute_firewall)\"\s+\"[^\"\n]{1,200}\"\s*\{"
    r"|\b(?:ingress|security_rule)\s*\{"
)
_WORLD = re.compile(
    r"\b(?:cidr_blocks|ipv6_cidr_blocks|cidr_ipv4|cidr_ipv6|source_ranges"
    r"|source_address_prefix(?:es)?)\s*=\s*\[?[^\]\n]{0,200}\"(?:0\.0\.0\.0/0|::/0|\*|Internet"
    r"|Any)\""
)
_OUTBOUND = re.compile(
    r"\btype\s*=\s*\"egress\"|\bdirection\s*=\s*\"Outbound\"|\baccess\s*=\s*\"Deny\"",
    re.IGNORECASE,
)
_FROM_PORT = re.compile(r"\bfrom_port\s*=\s*(\d{1,5})")
_TO_PORT = re.compile(r"\bto_port\s*=\s*(\d{1,5})")
_ALL_PROTOCOLS = re.compile(r"\b(?:ip_)?protocol\s*=\s*\"(?:-1|all)\"")
_PORT_LISTS = re.compile(r"\b(?:destination_port_ranges?|ports)\s*=\s*\[?([^\]\n]{0,300})")
_PORT_ITEM = re.compile(r"\"(\*|\d{1,5}(?:-\d{1,5})?)\"")
_CFN_WORLD = re.compile(r"\bCidrIp(?:v6)?\"?\s*:\s*\"?(?:0\.0\.0\.0/0|::/0)")
_CFN_FROM = re.compile(r"\bFromPort\"?\s*:\s*\"?(\d{1,5})")
_CFN_TO = re.compile(r"\bToPort\"?\s*:\s*\"?(\d{1,5})")
_BLOCK_LIMIT = 8000
_CFN_WINDOW = 8
_ALL_PORTS = (0, 65535)


def block_text(text: str, open_brace: int) -> str:
    """Return a brace-balanced block (bounded).

    Args:
        text: Full text.
        open_brace: Offset of the opening ``{``.

    Returns:
        The block up to its closing brace (or the bound).
    """
    depth = 0
    end = min(len(text), open_brace + _BLOCK_LIMIT)
    for index in range(open_brace, end):
        depth += (text[index] == "{") - (text[index] == "}")
        if depth == 0:
            return text[open_brace : index + 1]
    return text[open_brace:end]


def port_ranges(block: str) -> list[tuple[int, int]]:
    r"""Extract the port ranges a firewall block allows.

    Args:
        block: Block text.

    Returns:
        ``(low, high)`` ranges (all ports for ``-1``/``all``/``*``).

    Examples:
        >>> port_ranges('from_port = 20\n to_port = 23')
        [(20, 23)]
    """
    if _ALL_PROTOCOLS.search(block):
        return [_ALL_PORTS]
    ranges = []
    low, high = _FROM_PORT.search(block), _TO_PORT.search(block)
    if low and high:
        ranges.append((int(low[1]), int(high[1])))
    for listing in _PORT_LISTS.findall(block):
        for item in _PORT_ITEM.findall(listing):
            bounds = [int(p) for p in item.split("-")] if item != "*" else list(_ALL_PORTS)
            ranges.append((bounds[0], bounds[-1]))
    return ranges


def exposed_port(ranges: Iterable[tuple[int, int]]) -> int | None:
    """Return the first sensitive port covered by any range.

    Args:
        ranges: Port ranges.

    Returns:
        A port, or ``None``.
    """
    spans = list(ranges)
    return next((p for p in _SENSITIVE_PORTS for lo, hi in spans if lo <= p <= hi), None)


def iac_open_ports(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Firewall rules opening management/database ports to the internet (``SEC-INFRA-002``).

    HCL ``ingress``/``security_rule`` blocks and rule resources are read brace-balanced;
    CloudFormation ``CidrIp: 0.0.0.0/0`` is paired with ``FromPort``/``ToPort`` nearby.

    Args:
        src: Source (HCL, YAML or JSON).
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        Hits keyed by the exposed port.
    """
    del wanted
    for match in _BLOCK_START.finditer(src.text):
        block = block_text(src.text, match.end() - 1)
        port = exposed_port(port_ranges(block))
        if port is None or not _WORLD.search(block) or _OUTBOUND.search(block):
            continue
        number = src.line_at(match.start())
        column = match.start() - src.starts[number - 1]
        yield Hit("SEC-INFRA-002", number, span=(column, column + 1), key=str(port))
    for number, line in enumerate(src.lines, start=1):
        if not _CFN_WORLD.search(line[:MAX_LINE_CHARS]):
            continue
        window = "\n".join(src.lines[max(0, number - 1 - _CFN_WINDOW) : number + _CFN_WINDOW])
        low, high = _CFN_FROM.search(window), _CFN_TO.search(window)
        port = exposed_port([(int(low[1]), int(high[1]))]) if low and high else None
        if port is not None:
            yield Hit("SEC-INFRA-002", number, key=str(port))


_SCANNERS = re.compile(
    r"\b(?:checkov|tfsec|trivy|terrascan|kics|kube-linter|kubesec|hadolint|conftest|tflint"
    r"|snyk|semgrep|gitleaks|trufflehog|npm audit|yarn audit|pip-audit|safety|bandit|codeql"
    r"|sonar\w{0,20}|grype|osv-scanner|dependency-check|zap)\b",
    re.IGNORECASE,
)
_NON_BLOCKING = re.compile(
    r"continue-on-error:\s*true|soft_fail:\s*true|\|\|\s*true\b|--exit-code[ =]0\b"
    r"|allow_failure:\s*true|--soft-fail\b",
    re.IGNORECASE,
)
_STEP_LINES = 8


def ci_nonblocking(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Security scanners configured not to fail the build (``SEC-INFRA-014``).

    Args:
        src: Source (CI file).
        wanted: Requested rule ids (unused; the engine filters).

    Yields:
        Hits at the non-blocking setting.
    """
    del wanted
    for number in src.lines_with(RULES_BY_ID["SEC-INFRA-014"].needles):
        match = _NON_BLOCKING.search(src.line(number)[:MAX_LINE_CHARS])
        step = "\n".join(src.lines[max(0, number - 1 - _STEP_LINES) : number])
        if match is not None and _SCANNERS.search(step):
            yield Hit("SEC-INFRA-014", number, span=match.span(), key="non-blocking")


def _secrets(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Adapter running :func:`~.secrets.secret_hits` with the wanted rules' needles.

    Args:
        src: Source.
        wanted: Requested secret rule ids.

    Returns:
        The hits.
    """
    needles = tuple(dict.fromkeys(n for r in sorted(wanted) for n in RULES_BY_ID[r].needles))
    return secret_hits(src, needles)


CHECKS: Mapping[str, Check] = MappingProxyType(
    {
        "py_ast": ast_hits,
        "secrets": _secrets,
        "js_sql_template": js_sql_template,
        "log_tier_a": log_tier_a,
        "js_idor": js_idor,
        "docker_from": docker_from,
        "iac_open_ports": iac_open_ports,
        "ci_nonblocking": ci_nonblocking,
    }
)
"""Detector per check id (Registry)."""


# ----------------------------------------------------------------------- findings


def evidence(src: Source, hit: Hit) -> str:
    """Build the evidence snippet of a hit with every secret on its line masked.

    Args:
        src: Source.
        hit: Hit.

    Returns:
        Masked, readable snippet (``Rule.at`` truncates and redacts it again).
    """
    region, span = evidence_window(src.line(hit.line), hit.span)
    masked = mask_secrets(region)
    if len(masked) <= SNIPPET_CHARS:
        return masked.strip()
    shift = len(mask_secrets(region[: span[0]]))
    return snippet(masked, (shift, shift + span[1] - span[0]))


def to_findings(src: Source, hits: Iterable[Hit], floor: int) -> tuple[Finding, ...]:
    """Turn hits into findings: filter by precision, de-duplicate, mask and sort.

    Args:
        src: Source.
        hits: Raw hits.
        floor: Minimum precision rank.

    Returns:
        Findings in deterministic order.
    """
    seen: set[tuple[str, int, str]] = set()
    findings: list[Finding] = []
    for hit in hits:
        spec = RULES_BY_ID[hit.rule_id]
        precision = hit.precision or spec.precision
        identity = (hit.rule_id, hit.line, hit.key)
        if PRECISION_RANK[precision] < floor or identity in seen:
            continue
        seen.add(identity)
        finding = spec.rule.at(
            src.path,
            hit.line,
            evidence=evidence(src, hit),
            key=hit.key,
            message=hit.message,
            severity=hit.severity,
        )
        if precision != spec.precision:
            finding = replace(finding, confidence=CONFIDENCE_OF[precision])
        findings.append(finding)
    return sort_findings(findings)


def _hits(src: Source, plan: Plan, floor: int) -> Iterator[Hit]:
    """Run a plan's pattern rules and checks over one source.

    Args:
        src: Source.
        plan: Plan for the source's kinds.
        floor: Minimum precision rank.

    Yields:
        Hits.
    """
    for compiled in plan.patterns:
        precision = gate(compiled.spec, src)
        if precision is not None and PRECISION_RANK[precision] >= floor:
            yield from pattern_hits(compiled, src, precision)
    for check, rules in plan.checks:
        wanted = frozenset(r.id for r in rules if gate(r, src) is not None)
        needles = tuple(n for r in rules if r.id in wanted for n in r.needles)
        if wanted and src.has_any(needles):
            yield from (h for h in CHECKS[check](src, wanted) if h.rule_id in wanted)


MINIFIED_LINE_CHARS = 400
"""Lines longer than this count as minified code."""

MINIFIED_MIN_LINES = 3
"""A bundle has at least this many minified lines (and they are 10% of all lines)."""


def is_minified(src: Source) -> bool:
    """Tell whether a source is a minified or bundled script.

    Vendored bundles are third-party code: only secret detection runs on them.

    Args:
        src: Source.

    Returns:
        ``True`` for JS/HTML sources where at least 10% of the lines (and three or more)
        exceed 400 characters.
    """
    long_lines = sum(len(line) > MINIFIED_LINE_CHARS for line in src.lines)
    bundle = long_lines >= MINIFIED_MIN_LINES and long_lines * 10 >= len(src.lines)
    return bundle and bool(src.kinds & {"js", "html"})


def _secrets_only(plan: Plan) -> Plan:
    """Restrict a plan to secret detection.

    Args:
        plan: Full plan.

    Returns:
        A plan running only the ``secrets`` check.
    """
    return Plan((), tuple(c for c in plan.checks if c[0] == "secrets"))


def scan(path: str, text: str, *, min_precision: str = "L") -> tuple[Finding, ...]:
    """Scan one text with every applicable content rule.

    Args:
        path: Repository-relative path (decides the file kinds and path context).
        text: File content.
        min_precision: Lowest precision tier to report (``H``, ``M`` or ``L``).

    Returns:
        Findings sorted by path, line and rule id.

    Raises:
        ValueError: When ``min_precision`` is not ``H``, ``M`` or ``L``.
    """
    floor = precision_rank(min_precision)
    src = make_source(path, text)
    if not src.kinds:
        return ()
    plan = plan_for(src.kinds, min_precision)
    if is_minified(src):
        plan = _secrets_only(plan)
    return to_findings(src, _hits(src, plan, floor), floor)

"""Security rule catalogue (Registry; rules are data, Book Step 8).

Every rule is a :class:`SecurityRule`: the shared :class:`~pragmatic_arch.core.rules.Rule`
(id, category, severity, remedy, the paraphrased scenario and misconception) plus the
scanner metadata the engine needs:

* ``kinds`` - file kinds it applies to (``*`` = every text file); see
  :func:`~pragmatic_arch.analyzers.security.source.file_kinds`;
* ``precision`` - ``H`` (safe to block in PreToolUse), ``M`` (warn) or ``L`` (report);
* exactly one detector: a line ``pattern`` (Python ``re``) or a ``check`` id naming a
  multi-line, AST or repository-level detector (``posture`` rules run on the snapshot);
* ``needles`` (on the Rule) - lowercase substrings, at least one of which must occur in a
  line (pattern rules) or in the file (checks) before the expensive work runs;
* optional gates: ``line_requires``/``line_excludes`` (regex on the same line),
  ``file_any``/``file_none``/``downgrade_any`` (lowercase substrings of the whole file),
  ``path_any`` (globs) and ``context_none`` (path contexts that skip the rule);
* ``cwe`` - the CWE id (mandatory for ``security-other``).

Patterns keep every quantifier that follows a non-literal bounded (``{0,N}``) so a
regex never needs more than linear time on the 4,000-character windows the engine feeds
it (R4: ReDoS defence).

The four-part shape of each finding follows the book: scenario, why it happens, how to
prevent it (``remedy``) and a common misconception.

Examples:
    >>> RULES_BY_ID["SEC-SQLI-001"].rule.category
    'sql-injection'
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from types import MappingProxyType

from pragmatic_arch.analyzers.security.source import Precision
from pragmatic_arch.core.model import Confidence, Severity
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import tokens

STEP = 8
"""Book step of every security rule."""

CONFIDENCE_OF: Mapping[str, Confidence] = MappingProxyType({"H": "high", "M": "medium", "L": "low"})
"""Finding confidence per precision tier."""

POSTURE = "posture"
"""Check id of repository-level rules (run by ``posture.py``, never by the engine)."""


@dataclass(frozen=True)
class Guide:
    """Book-grounded text shared by every rule of one category.

    Attributes:
        cwe: Default CWE id.
        scenario: Paraphrased attack scenario.
        misconception: Paraphrased misconception the book corrects.
        remedy: Paraphrased prevention (one to three sentences).
    """

    cwe: str
    scenario: str
    misconception: str
    remedy: str


GUIDES: Mapping[str, Guide] = MappingProxyType(
    {
        "idor": Guide(
            "CWE-639",
            "A caller swaps the id in a request and reads another customer's records "
            "because the handler never checks that the resource belongs to them.",
            "Hard-to-guess ids such as UUIDs are not authorization; they leak through "
            "other pages, links and e-mails.",
            "Check on every request that the caller may access that specific resource "
            "(policy, middleware or a tenant filter in the repository) and add "
            "cross-tenant tests expecting 401/403/404.",
        ),
        "dos-exposure": Guide(
            "CWE-770",
            "A flood far above the designed capacity takes the service down, and "
            "uncapped autoscaling turns the attack into a large bill.",
            "Being a small product does not keep a system off attackers' lists.",
            "Layer the defences: monitoring first, then rate limiting at the gateway, "
            "then an edge service or WAF; cap autoscaling and request sizes and add "
            "budget alerts.",
        ),
        "unnecessary-public-endpoint": Guide(
            "CWE-306",
            "An anonymous endpoint meant only for your own front end is scripted by "
            "others for heavy, costly work or exposes internal data.",
            "Public does not mean unlimited: most public endpoints exist only for "
            "your own clients.",
            "Justify every anonymous endpoint; gate the ones meant for your own clients "
            "with a vault-held API key checked by the API or gateway, add rate limiting "
            "and keep admin and ops surfaces off the internet.",
        ),
        "path-traversal": Guide(
            "CWE-22",
            "A download endpoint takes a file path from the request, so a crafted path "
            "returns configuration or system files.",
            "One generic retrieve-any-file helper is convenient, but it becomes a hole "
            "everywhere it is reused.",
            "Never accept a file path from the request: look files up by id and serve "
            "them from object storage with its own access control.",
        ),
        "unencrypted-sensitive-data": Guide(
            "CWE-311",
            "A stolen database or backup exposes card, medical or personal data in readable form.",
            "A secured API does not make encryption at rest unnecessary: hosting "
            "mistakes and leaked access still expose the data.",
            "Classify sensitive fields and encrypt them at rest with AES through an ORM "
            "converter, keep keys in a vault and enable storage-level encryption.",
        ),
        "sensitive-data-in-logs": Guide(
            "CWE-532",
            "A temporary debug log captures card numbers or passwords and the log "
            "archive later leaks.",
            "Logs are not just a developer tool: attackers target them too.",
            "Never log sensitive data; mask or encrypt it when unavoidable, have a "
            "second person review every new log statement and protect log storage.",
        ),
        "supply-chain": Guide(
            "CWE-1104",
            "A vulnerable or hijacked dependency version reaches production because "
            "nobody watches updates or pins what is installed.",
            "A version that is stable today does not stay safe forever.",
            "Automate dependency updates (e.g. Dependabot) and still review them, pin "
            "and lock versions, plan painful upgrades early and replace dead packages.",
        ),
        "xss": Guide(
            "CWE-79",
            "User-supplied text is rendered as HTML, so a stored or reflected script "
            "runs in other users' browsers.",
            "Internal users and tools need the same protection; their accounts and "
            "laptops get compromised too.",
            "Validate every user-definable input strictly and keep output encoding on "
            "when rendering; apply the same rules to internal applications.",
        ),
        "sql-injection": Guide(
            "CWE-89",
            "Input concatenated into a query changes its structure, letting an attacker "
            "read other tables or destroy data.",
            "Stored procedures are not automatically safe; they need bound parameters too.",
            "Always use parameterised queries, including inside stored procedures; use "
            "an allowlist for dynamic identifiers such as sort columns.",
        ),
        "infra-misconfiguration": Guide(
            "CWE-16",
            "A storage bucket left public or a machine with remote access open to the "
            "internet is found and abused.",
            "Cloud and framework defaults favour convenience, not security.",
            "Define infrastructure as code, run an analyzer in the pipeline that breaks "
            "the build on insecure settings, use four-eyes review for manual changes "
            "and override insecure defaults explicitly.",
        ),
        "exposed-secret": Guide(
            "CWE-798",
            "A credential committed to the repository is copied from history or a "
            "shared screen and used against production.",
            "Deleting the file later does not help: the secret stays in history until "
            "it is rotated.",
            "Remove the secret from the code, rotate it, and load it at runtime from a "
            "secret store or the environment.",
        ),
        "password-storage": Guide(
            "CWE-916",
            "A leaked user table with plaintext, Base64 or fast unsalted hashes is "
            "reversed in minutes with precomputed tables.",
            "Encoding is not protection, and a fast hash without a per-user salt is barely better.",
            "Delegate authentication to an identity provider; otherwise hash passwords "
            "with a currently recommended slow algorithm (Argon2id, scrypt, bcrypt or "
            "PBKDF2) and a unique per-user salt, and migrate legacy storage.",
        ),
        "security-other": Guide(
            "CWE-20",
            "Untrusted input reaches an interpreter, parser or verifier that trusts it "
            "(templates, YAML, tokens, URLs, shells).",
            "Library defaults are not safe for every input.",
            "Treat the input as untrusted: use the safe API variant (safe loaders, "
            "verified tokens, sandboxed templates, allowlisted URLs, argument lists) and "
            "keep framework protections on.",
        ),
    }
)
"""Scenario, misconception, remedy and default CWE per security category."""


@dataclass(frozen=True)
class SecurityRule:
    """A rule plus the metadata the security scanner needs.

    Attributes:
        rule: Shared rule record (findings are built with ``rule.at``).
        kinds: File kinds the rule applies to (``*`` = all text files).
        precision: Default precision tier of a match.
        cwe: CWE identifier.
        pattern: Line regular expression (empty for check-based rules).
        check: Detector id (empty for pattern rules).
        flags: Extra ``re`` flags for ``pattern``.
        line_requires: Regex that must also match the line.
        line_excludes: Regex that vetoes a matching line.
        file_any: Lowercase substrings; one must occur in the file.
        file_none: Lowercase substrings; none may occur in the file.
        downgrade_any: Lowercase substrings that lower the precision one tier.
        path_any: Globs; the file path must match one.
        context_none: Path contexts in which the rule is skipped.
        skip_comments: Ignore whole-line comments.
        once_per_file: Report only the first match in a file.
    """

    rule: Rule
    kinds: frozenset[str]
    precision: Precision
    cwe: str
    pattern: str = ""
    check: str = ""
    flags: int = 0
    line_requires: str = ""
    line_excludes: str = ""
    file_any: tuple[str, ...] = ()
    file_none: tuple[str, ...] = ()
    downgrade_any: tuple[str, ...] = ()
    path_any: tuple[str, ...] = ()
    context_none: frozenset[str] = frozenset()
    skip_comments: bool = True
    once_per_file: bool = False

    @property
    def id(self) -> str:
        """Return the rule id.

        Returns:
            The id, e.g. ``SEC-SQLI-001``.
        """
        return self.rule.id

    @property
    def needles(self) -> tuple[str, ...]:
        """Return the lowercase prefilter needles.

        Returns:
            The rule's needles.
        """
        return self.rule.needles


def _rule(  # noqa: PLR0913 - a flat keyword builder keeps the catalogue readable
    rule_id: str,
    category: str,
    severity: str,
    precision: Precision,
    message: str,
    *,
    kinds: tuple[str, ...] = (),
    needles: tuple[str, ...] = (),
    pattern: str = "",
    check: str = "",
    cwe: str = "",
    remedy: str = "",
    added: bool = False,
    flags: int = 0,
    line_requires: str = "",
    line_excludes: str = "",
    file_any: tuple[str, ...] = (),
    file_none: tuple[str, ...] = (),
    downgrade_any: tuple[str, ...] = (),
    path_any: tuple[str, ...] = (),
    context_none: tuple[str, ...] = (),
    skip_comments: bool = True,
    once_per_file: bool = False,
) -> SecurityRule:
    """Build one catalogue entry, filling book text from the category guide.

    Args:
        rule_id: ``SEC-...`` id.
        category: Security category.
        severity: ``high``, ``medium`` or ``low``.
        precision: Default precision tier.
        message: One-sentence description.
        kinds: File kinds.
        needles: Lowercase prefilter substrings.
        pattern: Line regex.
        check: Detector id.
        cwe: CWE id overriding the category default.
        remedy: Remedy overriding the category default.
        added: Plugin addition rather than the book's own guidance.
        flags: ``re`` flags.
        line_requires: Regex the line must also match.
        line_excludes: Regex vetoing the line.
        file_any: Substrings, one required in the file.
        file_none: Substrings forbidden in the file.
        downgrade_any: Substrings lowering precision.
        path_any: Path globs.
        context_none: Path contexts that skip the rule.
        skip_comments: Ignore comment lines.
        once_per_file: Report the first match only.

    Returns:
        The rule.
    """
    guide = GUIDES[category]
    return SecurityRule(
        rule=Rule(
            rule_id,
            category,
            Severity(severity),
            STEP,
            message,
            remedy or guide.remedy,
            confidence=CONFIDENCE_OF[precision],
            scenario=guide.scenario,
            misconception=guide.misconception,
            added=added,
            needles=needles,
        ),
        kinds=frozenset(kinds),
        precision=precision,
        cwe=cwe or guide.cwe,
        pattern=pattern,
        check=check,
        flags=flags,
        line_requires=line_requires,
        line_excludes=line_excludes,
        file_any=file_any,
        file_none=file_none,
        downgrade_any=downgrade_any,
        path_any=path_any,
        context_none=frozenset(context_none),
        skip_comments=skip_comments,
        once_per_file=once_per_file,
    )


_I = re.IGNORECASE
_CODE = ("python", "js", "java", "csharp", "go")
_SANITIZERS = (
    "dompurify",
    "sanitize-html",
    "sanitizehtml",
    "bleach.clean",
    "jsoup.clean",
    "htmlsanitizer",
)
_PASSWORD_WORD = r"(?i)pass(?:word|wd|phrase)?\b|\bpwd\b|password"  # noqa: S105 - a regex, not a password
_STRONG_HASHERS = (
    "bcrypt",
    "argon2",
    "scrypt",
    "pbkdf2",
    "passwordhasher",
    "rfc2898derivebytes",
    "passlib",
)
_SENSITIVE_COLUMNS = (
    r"card_?(?:number|no|num)|cc_?num(?:ber)?|ccn|cvv2?|cvc|ssn|social_security_number|iban"
    r"|account_number|routing_number|tax_id|passport_(?:number|no)|national_id|diagnosis"
    r"|medical_(?:history|record)"
)
_SENSITIVE_NEEDLES = (
    "card",
    "cc_",
    "ccn",
    "cvv",
    "cvc",
    "ssn",
    "social_security",
    "iban",
    "account_number",
    "accountnumber",
    "routing_number",
    "routingnumber",
    "tax_id",
    "taxid",
    "passport",
    "national_id",
    "nationalid",
    "diagnosis",
    "medical",
)

_INJECTION: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-SQLI-001",
        "sql-injection",
        "high",
        "H",
        "SQL built with an f-string, concatenation, % or .format() is passed to an "
        "execute/raw/text call.",
        kinds=("python",),
        check="py_ast",
        needles=("execute", "raw(", "text(", "read_sql", "extra("),
    ),
    _rule(
        "SEC-SQLI-002",
        "sql-injection",
        "high",
        "H",
        "A template literal with ${...} interpolation is passed to a query/raw call.",
        kinds=("js",),
        check="js_sql_template",
        needles=("query(", "execute(", "raw(", "unsafe("),
    ),
    _rule(
        "SEC-SQLI-003",
        "sql-injection",
        "high",
        "H",
        "A SQL string is concatenated with a variable inside a query call.",
        kinds=("js",),
        needles=("query(", "execute(", "raw("),
        pattern=r"\.(?:query|execute|raw)\(\s*([\"'])"
        r"(?=[^\"'\n]{0,400}\b(?:select|insert|update|delete|where)\b)[^\"'\n]{0,400}\1"
        r"\s*\+\s*[A-Za-z_$]",
        flags=_I,
    ),
    _rule(
        "SEC-SQLI-004",
        "sql-injection",
        "high",
        "H",
        "A SQL string is concatenated with a variable inside a JDBC/JPA/Spring query call.",
        kinds=("java",),
        needles=("execute", "prepare", "createquery(", "createnativequery(", "query", "update("),
        pattern=r"\.(?:executeQuery|executeUpdate|executeLargeUpdate|execute|addBatch"
        r"|prepareStatement|prepareCall|createQuery|createNativeQuery|createSQLQuery|query"
        r"|queryForObject|queryForList|queryForMap|queryForRowSet|update|batchUpdate)\(\s*\""
        r"(?=[^\"\n]{0,400}\b(?i:select|insert|update|delete|where|from)\b)"
        r"[^\"\n]{0,400}\"\s*\+\s*[A-Za-z_]",
    ),
    _rule(
        "SEC-SQLI-005",
        "sql-injection",
        "high",
        "M",
        "SQL text is built with String.format(), which inserts values unescaped.",
        kinds=("java",),
        needles=("string.format(",),
        pattern=r"\bString\.format\(\s*\"\s*(?i:select|insert|update|delete)\b",
    ),
    _rule(
        "SEC-SQLI-006",
        "sql-injection",
        "high",
        "M",
        "A MyBatis mapper uses ${...} substitution, which is not a bound parameter.",
        kinds=("xml",),
        needles=("${",),
        pattern=r"\$\{\s*\w{1,64}\s*\}",
        file_any=("<mapper",),
    ),
    _rule(
        "SEC-SQLI-007",
        "sql-injection",
        "high",
        "H",
        "An ADO.NET or EF Core raw-SQL API receives an interpolated or concatenated string.",
        kinds=("csharp",),
        needles=("command(", "commandtext", "fromsqlraw(", "executesqlraw", "sqlqueryraw("),
        pattern=r"(?:\bnew\s+\w{0,20}Command\(|\.CommandText\s*=|\.(?:FromSqlRaw"
        r"|ExecuteSqlRaw|ExecuteSqlRawAsync|SqlQueryRaw)\()\s*(?:\$@?\"[^\"\n]{0,400}"
        r"\{[A-Za-z_]|@\$\"[^\"\n]{0,400}\{[A-Za-z_]|@?\"[^\"\n]{0,400}\"\s*\+\s*[A-Za-z_]"
        r"|string\.Format\()",
    ),
    _rule(
        "SEC-SQLI-008",
        "sql-injection",
        "high",
        "H",
        "A Dapper query receives an interpolated string instead of parameters.",
        kinds=("csharp",),
        needles=("query", "execute"),
        pattern=r"\.(?:Query|QueryAsync|QueryFirst\w{0,20}|QuerySingle\w{0,20}"
        r"|QueryMultiple\w{0,10}|Execute|ExecuteAsync|ExecuteScalar\w{0,10}"
        r"|ExecuteReader\w{0,10})(?:<[^>\n]{1,80}>)?\(\s*(?:\$@?|@\$)\"[^\"\n]{0,400}"
        r"\{[A-Za-z_]",
    ),
    _rule(
        "SEC-SQLI-009",
        "sql-injection",
        "high",
        "H",
        "A database/sql call receives SQL built with fmt.Sprintf or concatenation.",
        kinds=("go",),
        needles=("query", "exec", "prepare"),
        pattern=r"\.(?:Query|QueryRow|QueryContext|QueryRowContext|Exec|ExecContext"
        r"|Prepare|PrepareContext)\(\s*(?:ctx\s*,\s*)?(?:fmt\.Sprintf\(|\"[^\"\n]{0,400}\""
        r"\s*\+\s*[A-Za-z_])",
    ),
    _rule(
        "SEC-SQLI-010",
        "sql-injection",
        "high",
        "M",
        "A T-SQL procedure executes a dynamic statement built by concatenation.",
        kinds=("sql",),
        needles=("exec",),
        pattern=r"\bEXEC(?:UTE)?\s*\(\s*@\w{1,64}\s*\)|\bsp_executesql\s+@\w{1,64}",
        flags=_I,
        file_any=("+ @", "+@"),
    ),
    _rule(
        "SEC-SQLI-011",
        "sql-injection",
        "high",
        "M",
        "A PL/pgSQL or PL/SQL block executes a concatenated statement without USING.",
        kinds=("sql",),
        needles=("execute",),
        pattern=r"\bEXECUTE\s+(?:IMMEDIATE\s+)?'[^'\n]{0,300}'\s*\|\|",
        flags=_I,
        line_excludes=r"(?i)\bUSING\b",
    ),
)

_XSS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-XSS-001",
        "xss",
        "high",
        "H",
        "Markup is written through innerHTML/outerHTML/insertAdjacentHTML/document.write.",
        kinds=("js", "html"),
        needles=("innerhtml", "outerhtml", "insertadjacenthtml", "document.write"),
        pattern=r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)|\binsertAdjacentHTML\s*\("
        r"|\bdocument\.write(?:ln)?\s*\(",
        line_excludes=r"(?:innerHTML|outerHTML)\s*=\s*([\"'`])[^\"'`$+\n]{0,300}\1\s*;?\s*$",
        downgrade_any=_SANITIZERS,
    ),
    _rule(
        "SEC-XSS-002",
        "xss",
        "high",
        "H",
        "Raw HTML is rendered with dangerouslySetInnerHTML, v-html or {@html}.",
        kinds=("js", "html"),
        needles=("dangerouslysetinnerhtml", "v-html", "{@html"),
        pattern=r"\bdangerouslySetInnerHTML\b|\sv-html\s*=|\{@html\s",
        downgrade_any=_SANITIZERS,
    ),
    _rule(
        "SEC-XSS-003",
        "xss",
        "high",
        "H",
        "Angular's sanitizer is bypassed with bypassSecurityTrust*().",
        kinds=("js",),
        needles=("bypasssecuritytrust",),
        pattern=r"\bbypassSecurityTrust(?:Html|Script|Style|Url|ResourceUrl)\(",
    ),
    _rule(
        "SEC-XSS-004",
        "xss",
        "high",
        "M",
        "jQuery .html() inserts a non-empty value as markup.",
        kinds=("js", "html"),
        needles=(".html(",),
        pattern=r"\$\([^)\n]{1,200}\)\.html\(\s*[^)\s]",
        downgrade_any=_SANITIZERS,
    ),
    _rule(
        "SEC-XSS-005",
        "xss",
        "high",
        "H",
        "A template disables auto-escaping (|safe or autoescape off).",
        kinds=("html",),
        needles=("safe", "autoescape"),
        pattern=r"\|\s*safe\b|\{%-?\s*autoescape\s+(?:false|off)\b",
    ),
    _rule(
        "SEC-XSS-006",
        "xss",
        "high",
        "H",
        "Markup() wraps a string formatted from variables, so it is never escaped.",
        kinds=("python",),
        needles=("markup(",),
        pattern=r"\bMarkup\(\s*f[\"']|\bMarkup\([^)\n]{0,200}(?:%|\.format\()",
    ),
    _rule(
        "SEC-XSS-007",
        "xss",
        "high",
        "M",
        "mark_safe() marks a non-literal value as safe HTML.",
        kinds=("python",),
        needles=("mark_safe(",),
        pattern=r"\bmark_safe\(\s*(?![\"'])\S",
    ),
    _rule(
        "SEC-XSS-008",
        "xss",
        "high",
        "H",
        "HTML built from request data is returned without escaping (reflected XSS).",
        kinds=("python",),
        check="py_ast",
        needles=("request",),
    ),
    _rule(
        "SEC-XSS-009",
        "xss",
        "high",
        "H",
        "A Jinja Environment is created with autoescape=False.",
        kinds=("python",),
        needles=("autoescape",),
        pattern=r"\bEnvironment\([^)\n]{0,300}autoescape\s*=\s*False",
    ),
    _rule(
        "SEC-XSS-010",
        "xss",
        "high",
        "H",
        "A request parameter is written straight into the page.",
        kinds=("java", "html"),
        needles=("getparameter(",),
        pattern=r"<%=\s*request\.getParameter|getWriter\(\)\.(?:write|print|println|printf)"
        r"\([^)\n]{0,200}getParameter\(",
    ),
    _rule(
        "SEC-XSS-011",
        "xss",
        "high",
        "M",
        "Thymeleaf th:utext renders unescaped text.",
        kinds=("html",),
        needles=("th:utext",),
        pattern=r"\bth:utext\s*=",
    ),
    _rule(
        "SEC-XSS-012",
        "xss",
        "high",
        "M",
        "Razor/Blazor renders raw markup (Html.Raw, HtmlString or MarkupString).",
        kinds=("csharp", "html"),
        needles=("html.raw(", "htmlstring(", "markupstring"),
        pattern=r"@?Html\.Raw\(|\bnew\s+HtmlString\(|\(MarkupString\)",
    ),
    _rule(
        "SEC-XSS-013",
        "xss",
        "high",
        "M",
        "Go's html/template trust types wrap a non-literal value.",
        kinds=("go",),
        needles=("template.html(", "template.js(", "template.url(", "template.htmlattr("),
        pattern=r"\btemplate\.(?:HTML|JS|URL|HTMLAttr)\(\s*[^)\"`\s]",
    ),
)

_PATHS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-PATH-001",
        "path-traversal",
        "high",
        "H",
        "A file path taken from the request reaches open/send_file/remove.",
        kinds=("python",),
        check="py_ast",
        needles=("request", "open(", "send_file", "fileresponse"),
    ),
    _rule(
        "SEC-PATH-002",
        "path-traversal",
        "high",
        "M",
        "A route or URL carries a file path or file name as a parameter.",
        kinds=("python", "js", "java", "csharp", "go", "html", "yaml"),
        needles=("path", "file", "dir=", "folder="),
        pattern=r"[?&](?:full_?path|file_?path|path|file|file_?name|dir|folder)="
        r"|<(?:path|string):(?:full_?path|file_?path|path|file_?name|file)>"
        r"|<(?:full_?path|file_?path|file_?name)>"
        r"|/:(?:fullPath|filePath|fileName|filename|path|file)\b"
        r"|\{(?:fullPath|filePath|fileName|filename|fullpath|filepath)\}",
    ),
    _rule(
        "SEC-PATH-003",
        "path-traversal",
        "high",
        "H",
        "Express sends, reads or deletes a file named by req.query/params/body.",
        kinds=("js",),
        needles=("sendfile(", "download(", "fs."),
        pattern=r"(?:\bres\.(?:sendFile|download)|\bfs\.(?:promises\.)?(?:readFile"
        r"|readFileSync|createReadStream|unlink|unlinkSync|writeFile|writeFileSync|rm|rmSync"
        r"|readdir|readdirSync))\([^)\n]{0,200}req\.(?:query|params|body)",
        downgrade_any=(".startswith(",),
    ),
    _rule(
        "SEC-PATH-004",
        "path-traversal",
        "high",
        "H",
        "A servlet request parameter is used directly as a file path.",
        kinds=("java",),
        needles=("getparameter(",),
        pattern=r"(?:\bnew\s+File(?:InputStream|Reader|OutputStream)?|Paths\.get|Path\.of"
        r"|new\s+FileSystemResource|new\s+UrlResource)\([^)\n]{0,200}getParameter\(",
    ),
    _rule(
        "SEC-PATH-005",
        "path-traversal",
        "high",
        "M",
        "A @RequestParam path/file string feeds file-system APIs in this controller.",
        kinds=("java",),
        needles=("@requestparam",),
        pattern=r"@RequestParam(?:\([^)\n]{0,100}\))?\s+String\s+(?:path|file|fileName"
        r"|filename|fullPath|filePath|filepath)\b",
        file_any=(
            "paths.get(",
            "path.of(",
            "new file(",
            "fileinputstream(",
            "filesystemresource(",
            "urlresource(",
        ),
    ),
    _rule(
        "SEC-PATH-006",
        "path-traversal",
        "high",
        "M",
        "A path/file string bound from the request feeds System.IO in this controller.",
        kinds=("csharp",),
        needles=("[from",),
        pattern=r"\[From(?:Query|Route|Form|Body)\]\s*string\s+(?:path|fullPath|filePath"
        r"|fileName|filename|file)\b",
        file_any=(
            "file.readallbytes(",
            "file.readalltext(",
            "file.readalllines(",
            "file.openread(",
            "file.open(",
            "file.delete(",
            "physicalfile(",
            "new filestream(",
        ),
        downgrade_any=("path.getfilename(",),
    ),
    _rule(
        "SEC-PATH-007",
        "path-traversal",
        "high",
        "H",
        "A Go handler opens or serves a file named by a query or form value.",
        kinds=("go",),
        needles=("servefile(", "os.open(", "os.readfile(", "os.remove(", "os.create("),
        pattern=r"\b(?:http\.ServeFile|os\.(?:Open|ReadFile|Remove|Create))\([^)\n]{0,200}"
        r"(?:r\.URL\.Query\(\)|r\.FormValue\()",
    ),
    _rule(
        "SEC-PATH-008",
        "path-traversal",
        "medium",
        "M",
        "A web server lists directories or serves the file-system root.",
        kinds=("config", "js", "text"),
        needles=("autoindex", "alias", "express.static("),
        pattern=r"\bautoindex\s+on\b|\balias\s+/\s*;|express\.static\(\s*['\"]/['\"]",
    ),
)

_ACCESS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-IDOR-001",
        "idor",
        "medium",
        "M",
        "A route loads a resource by id without checking that it belongs to the caller.",
        kinds=("python",),
        check="py_ast",
        needles=("route", "get(", "post(", "put(", "delete(", "patch("),
    ),
    _rule(
        "SEC-IDOR-002",
        "idor",
        "low",
        "L",
        "An Express route uses req.params ids with no reference to the caller.",
        kinds=("js",),
        check="js_idor",
        needles=("req.params",),
    ),
    _rule(
        "SEC-IDOR-003",
        "idor",
        "low",
        "L",
        "A Spring endpoint takes an {id} and the controller has no ownership check.",
        kinds=("java",),
        needles=("mapping(",),
        pattern=r"@(?:Get|Put|Delete|Patch|Request)Mapping\([^)\n]{0,200}\{\w{0,40}[iI]d\}",
        file_none=(
            "@preauthorize",
            "@postauthorize",
            "@secured",
            "@rolesallowed",
            "principal",
            "authentication",
        ),
    ),
    _rule(
        "SEC-IDOR-004",
        "idor",
        "low",
        "L",
        "An ASP.NET endpoint takes an {id} and the controller never consults the user.",
        kinds=("csharp",),
        needles=("[http",),
        pattern=r"\[Http(?:Get|Put|Delete|Patch|Post)\(\s*\"[^\"\n]{0,200}\{\w{0,40}[iI]d"
        r"(?::\w{1,20})?\}",
        file_none=("user.", "claimsprincipal", "authorizeasync(", "[authorize(policy"),
    ),
    _rule(
        "SEC-PUB-001",
        "unnecessary-public-endpoint",
        "high",
        "H",
        "Spring Security permits every request without authentication.",
        kinds=("java",),
        needles=("permitall(",),
        pattern=r"\banyRequest\(\)\s*\.permitAll\(\)|\b(?:requestMatchers|antMatchers"
        r"|mvcMatchers)\(\s*\"/\*\*\"\s*\)\s*\.permitAll\(\)",
    ),
    _rule(
        "SEC-PUB-002",
        "unnecessary-public-endpoint",
        "low",
        "L",
        "An endpoint is opened to anonymous callers (inventory item to justify).",
        kinds=("java",),
        needles=("permitall(", "ignoring("),
        pattern=r"\.permitAll\(\)|\bweb\.ignoring\(\)",
        line_excludes=r"anyRequest\(\)|\"/\*\*\"",
    ),
    _rule(
        "SEC-PUB-003",
        "unnecessary-public-endpoint",
        "low",
        "L",
        "An ASP.NET endpoint allows anonymous access (inventory item to justify).",
        kinds=("csharp",),
        needles=("allowanonymous",),
        pattern=r"\[AllowAnonymous\]|\.AllowAnonymous\(\)",
    ),
    _rule(
        "SEC-PUB-004",
        "unnecessary-public-endpoint",
        "low",
        "L",
        "A Django REST Framework view allows any caller (inventory item to justify).",
        kinds=("python",),
        needles=("allowany",),
        pattern=r"permission_classes\s*=\s*[\[(]\s*AllowAny\b"
        r"|@permission_classes\(\s*[\[(]\s*AllowAny\b",
    ),
    _rule(
        "SEC-PUB-005",
        "unnecessary-public-endpoint",
        "low",
        "L",
        "A NestJS handler is marked public (inventory item to justify).",
        kinds=("js",),
        needles=("@public(", "@skipauth(", "@allowanonymous(", "@ispublic("),
        pattern=r"@(?:Public|SkipAuth|AllowAnonymous|IsPublic)\(\)",
    ),
    _rule(
        "SEC-PUB-006",
        "unnecessary-public-endpoint",
        "high",
        "H",
        "Every Spring Boot actuator endpoint is exposed over the web.",
        kinds=("config", "yaml"),
        needles=("include",),
        pattern=r"management\.endpoints\.web\.exposure\.include\s*[=:]\s*[\"']?\*"
        r"|^\s*include:\s*[\"']?\*[\"']?\s*$",
        file_any=("management", "actuator"),
    ),
    _rule(
        "SEC-PUB-007",
        "unnecessary-public-endpoint",
        "medium",
        "M",
        "Swagger/OpenAPI UI is enabled outside an IsDevelopment() guard.",
        kinds=("csharp",),
        needles=("useswagger", "mapopenapi"),
        pattern=r"\bapp\.UseSwagger(?:UI)?\(|\bapp\.MapOpenApi\(",
        file_none=("isdevelopment",),
    ),
    _rule(
        "SEC-PUB-008",
        "unnecessary-public-endpoint",
        "medium",
        "M",
        "A Kubernetes Service of type LoadBalancer is reachable from anywhere.",
        kinds=("yaml",),
        needles=("loadbalancer",),
        pattern=r"^\s*type:\s*[\"']?LoadBalancer\b",
        file_none=("loadbalancersourceranges",),
    ),
    _rule(
        "SEC-PUB-009",
        "unnecessary-public-endpoint",
        "medium",
        "M",
        "An ingress or route exposes an admin, debug or ops path.",
        kinds=("yaml",),
        needles=("path:",),
        pattern=r"^\s*-?\s*path:\s*[\"']?/(?:admin|actuator|metrics|debug|swagger|_debug"
        r"|console|h2-console|phpmyadmin|management)\b",
    ),
    _rule(
        "SEC-PUB-010",
        "unnecessary-public-endpoint",
        "medium",
        "M",
        "A debug, internal or admin route has no authentication or authorization check.",
        kinds=("python",),
        check="py_ast",
        needles=("route", "get(", "post("),
    ),
    _rule(
        "SEC-PUB-011",
        "unnecessary-public-endpoint",
        "low",
        "L",
        "An Express route registers a debug, internal or admin path.",
        kinds=("js",),
        needles=("/debug", "/internal", "/admin", "/actuator", "/metrics", "/console"),
        pattern=r"\b(?:app|router|server)\.(?:get|post|put|all|use)\(\s*[\"'`]/(?:debug"
        r"|internal|admin|actuator|metrics|_debug|console)\b",
    ),
    _rule(
        "SEC-PUB-012",
        "unnecessary-public-endpoint",
        "medium",
        "M",
        "An OpenAPI operation declares an empty security requirement (anonymous).",
        kinds=("yaml", "json"),
        needles=("security",),
        pattern=r"^\s*security:\s*\[\s*\]|\"security\"\s*:\s*\[\s*\]",
    ),
)

_DOS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-DOS-001",
        "dos-exposure",
        "high",
        "H",
        "A bucket policy lets anyone upload objects (mass-upload and cost abuse).",
        kinds=("json", "hcl", "yaml"),
        needles=("principal",),
        pattern=r"\"Principal\"\s*:\s*(?:\"\*\"|\{\s*\"AWS\"\s*:\s*\"\*\"\s*\})"
        r"|\bPrincipal\s*[=:]\s*[\"']\*[\"']",
        file_any=("s3:putobject", "s3:*"),
    ),
    _rule(
        "SEC-DOS-002",
        "dos-exposure",
        "high",
        "H",
        "Anonymous users (allUsers) are granted write access to a storage bucket.",
        kinds=("json", "hcl", "yaml"),
        needles=("allusers",),
        pattern=r"\ballUsers\b",
        file_any=("objectcreator", "objectadmin", "storage.admin", "legacybucketwriter"),
    ),
    _rule(
        "SEC-DOS-003",
        "dos-exposure",
        "medium",
        "M",
        "Autoscaling may grow to 50 or more instances, an unbounded cost amplifier.",
        kinds=("yaml", "hcl"),
        needles=("maxreplicas", "max_size", "max_capacity", "max_instance_count"),
        pattern=r"\bmaxReplicas:\s*(?:[5-9]\d|[1-9]\d{2,6})\b|\b(?:max_size|max_capacity"
        r"|maximum_capacity|max_instance_count)\s*=\s*(?:[5-9]\d|[1-9]\d{2,6})\b",
        added=True,
    ),
    _rule(
        "SEC-DOS-004",
        "dos-exposure",
        "medium",
        "M",
        "The caller controls the page size and the default is huge (no pagination cap).",
        kinds=("python",),
        needles=("request.",),
        pattern=r"request\.(?:args|values|GET|query_params)\.get\(\s*[\"'](?:limit|page_size"
        r"|pagesize|per_page|size|count|max|top|take)[\"']\s*,\s*[\"']?\d{4,}",
        line_excludes=r"\bmin\(",
        added=True,
    ),
    _rule(
        "SEC-DOS-005",
        "dos-exposure",
        "low",
        "L",
        "The caller controls the page size with no visible upper bound.",
        kinds=("js",),
        needles=("req.query.",),
        pattern=r"\breq\.query\.(?:limit|pageSize|size|count|take|top)\b",
        line_excludes=r"Math\.min|clamp",
        added=True,
    ),
    _rule(
        "SEC-DOS-006",
        "dos-exposure",
        "medium",
        "M",
        "An upload is read into memory whole and no request-size limit is configured.",
        kinds=("python",),
        check="py_ast",
        needles=("request.files",),
    ),
    _rule(
        "SEC-DOS-007",
        "dos-exposure",
        "medium",
        "M",
        "Kubernetes containers run without resource limits.",
        kinds=("yaml",),
        needles=("containers:",),
        pattern=r"^\s*containers:\s*$",
        file_any=("apiversion:",),
        file_none=("limits:",),
        once_per_file=True,
    ),
    _rule(
        "SEC-DOS-008",
        "dos-exposure",
        "low",
        "L",
        "A serverless function has no concurrency or instance cap.",
        kinds=("hcl",),
        needles=("aws_lambda_function", "google_cloud_run"),
        pattern=r"resource\s+\"(?:aws_lambda_function|google_cloud_run_(?:v2_)?service)\"",
        file_none=("reserved_concurrent_executions", "max_instance_count", "maxscale"),
    ),
)

_DATA: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-CRYPT-001",
        "unencrypted-sensitive-data",
        "high",
        "M",
        "A schema stores card, identity or medical data in a plain text column.",
        kinds=("sql",),
        needles=_SENSITIVE_NEEDLES,
        pattern=r"^\s*(?:ALTER\s+TABLE\s+\S{1,128}\s+ADD\s+(?:COLUMN\s+)?)?[\"`\[]?(?:"
        + _SENSITIVE_COLUMNS
        + r")[\"`\]]?\s+(?:n?varchar2?|n?char|text|clob|string)\b",
        flags=_I,
    ),
    _rule(
        "SEC-CRYPT-002",
        "unencrypted-sensitive-data",
        "high",
        "M",
        "An ORM model maps card, identity or medical data to a plain string column.",
        kinds=("python",),
        needles=_SENSITIVE_NEEDLES,
        pattern=r"^\s*(?:" + _SENSITIVE_COLUMNS + r")\s*(?::\s*[\w\[\]. ]{1,60})?=\s*"
        r"(?:db\.|sa\.|sqlalchemy\.|orm\.)?(?:Column\(\s*(?:db\.|sa\.)?(?:String|Text|Unicode)"
        r"|mapped_column\(\s*(?:sa\.)?(?:String|Text)|models\.(?:CharField|TextField))",
        flags=_I,
        line_excludes=r"(?i)encrypt",
    ),
    _rule(
        "SEC-CRYPT-003",
        "unencrypted-sensitive-data",
        "high",
        "M",
        "A Prisma model stores card, identity or medical data as a plain String.",
        kinds=("prisma",),
        needles=_SENSITIVE_NEEDLES,
        pattern=r"^\s*(?:cardNumber|ccn|cvv|cvc|ssn|iban|accountNumber|routingNumber|taxId"
        r"|passportNumber|nationalId|diagnosis|medicalHistory)\s+String\b",
        line_excludes=r"@encrypted",
    ),
    _rule(
        "SEC-CRYPT-004",
        "unencrypted-sensitive-data",
        "medium",
        "L",
        "A persisted entity holds card, identity or medical data as a plain string.",
        kinds=("java", "csharp"),
        needles=_SENSITIVE_NEEDLES,
        pattern=r"\b(?:String|string)\s+(?:cardNumber|CardNumber|ccn|cvv|Cvv|ssn|Ssn|iban"
        r"|Iban|accountNumber|AccountNumber|taxId|TaxId|passportNumber|PassportNumber"
        r"|nationalId|NationalId|diagnosis|Diagnosis)\b",
        file_any=("@entity", "@table", "dbset<", "[table(", "modelbuilder", "@column"),
        file_none=("@convert", "encrypt", "hasconversion"),
    ),
    _rule(
        "SEC-CRYPT-005",
        "unencrypted-sensitive-data",
        "high",
        "H",
        "Storage-level encryption is explicitly switched off.",
        kinds=("hcl", "yaml", "json"),
        needles=("encrypt",),
        pattern=r"\b(?:storage_encrypted|encrypted|transparent_data_encryption_enabled"
        r"|encryption_enabled|enable_encryption|kms_encrypted)\s*=\s*false\b"
        r"|\b(?:StorageEncrypted|Encrypted):\s*[\"']?false\b"
        r"|\"(?:StorageEncrypted|Encrypted)\"\s*:\s*(?:false|\"false\")",
    ),
    _rule(
        "SEC-CRYPT-006",
        "unencrypted-sensitive-data",
        "high",
        "H",
        "A broken cipher or mode (ECB, DES, RC4, default AES) protects data.",
        kinds=("python", "java", "csharp", "js", "go"),
        needles=("ecb", "getinstance(", ".create(", "createcipheriv(", "des.new(", "arc4.new("),
        pattern=r"\bAES\.MODE_ECB\b|[\"']AES/ECB/|\bCipherMode\.ECB\b|\baes-\d{3}-ecb\b"
        r"|\bCipher\.getInstance\(\s*\"AES\"\s*\)"
        r"|\bCipher\.getInstance\(\s*\"(?:DES|DESede|RC4|RC2|Blowfish|ARCFOUR)\b"
        r"|\b(?:DES|TripleDES|RC2)\.Create\(|createCipheriv\(\s*['\"](?:des|des-ede3?|rc4|rc2"
        r"|bf)(?:-[\w-]{1,12})?['\"]|\b(?:DES|ARC4)\.new\(",
        cwe="CWE-327",
        added=True,
    ),
    _rule(
        "SEC-CRYPT-007",
        "unencrypted-sensitive-data",
        "medium",
        "M",
        "A database connection disables transport encryption or certificate checks.",
        kinds=("*",),
        needles=("sslmode", "usessl", "encrypt", "trustservercertificate"),
        pattern=r"\bsslmode=disable\b|\buseSSL=false\b|\bEncrypt\s*=\s*(?:False|no)\b"
        r"|\bTrustServerCertificate\s*=\s*(?:True|yes)\b",
        flags=_I,
        line_excludes=r"localhost|127\.0\.0\.1|host\.docker\.internal",
        context_none=("test", "dev", "example", "fixture"),
        cwe="CWE-319",
        added=True,
    ),
)

_LOGS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-LOG-001",
        "sensitive-data-in-logs",
        "high",
        "H",
        "A log call writes a password, secret, token, card or identity value.",
        kinds=("python",),
        check="py_ast",
        needles=("log", "print("),
    ),
    _rule(
        "SEC-LOG-002",
        "sensitive-data-in-logs",
        "high",
        "M",
        "A log call writes whole request headers or bodies.",
        kinds=("python",),
        check="py_ast",
        needles=("request", "content"),
    ),
    _rule(
        "SEC-LOG-003",
        "sensitive-data-in-logs",
        "high",
        "M",
        "A log call writes the whole request body, headers or cookies.",
        kinds=("js",),
        needles=("req.body", "req.headers", "request.body", "request.headers", "req.cookies"),
        pattern=r"\b(?:console|logger|log|winston|pino|bunyan)\.(?:log|info|warn|error|debug"
        r"|trace)\([^\n]{0,300}\breq(?:uest)?\.(?:body|headers|cookies)\b",
    ),
    _rule(
        "SEC-LOG-004",
        "sensitive-data-in-logs",
        "high",
        "H",
        "A log call writes a password, secret, token, card or identity value.",
        kinds=("js", "java", "csharp", "go"),
        check="log_tier_a",
        needles=("log", "console", "print", "write"),
    ),
    _rule(
        "SEC-LOG-005",
        "sensitive-data-in-logs",
        "medium",
        "M",
        "Framework logging of SQL bind values or HTTP payloads is switched on.",
        kinds=("config", "yaml", "java", "csharp"),
        needles=("hibernate", "httploggingfields", "setincludepayload"),
        pattern=r"logging\.level\.org\.hibernate\.(?:SQL|orm\.jdbc\.bind"
        r"|type\.descriptor\.sql\.BasicBinder|type)\s*[=:]\s*(?:DEBUG|TRACE)"
        r"|HttpLoggingFields\.(?:RequestBody|All)\b|setIncludePayload\(\s*true\s*\)",
    ),
    _rule(
        "SEC-LOG-006",
        "sensitive-data-in-logs",
        "low",
        "L",
        "Application logging is configured at DEBUG level globally.",
        kinds=("python",),
        needles=("basicconfig(",),
        pattern=r"\bbasicConfig\([^)\n]{0,200}level\s*=\s*(?:logging\.)?DEBUG\b",
        context_none=("test",),
    ),
    _rule(
        "SEC-LOG-007",
        "sensitive-data-in-logs",
        "medium",
        "M",
        "A production configuration logs at Debug/Trace level.",
        kinds=("json", "yaml", "config", "env"),
        needles=("debug", "trace"),
        pattern=r"\"(?:Default|Microsoft|System)\"\s*:\s*\"(?:Debug|Trace)\""
        r"|^\s*(?:logging\.)?level(?:\.root)?\s*[=:]\s*[\"']?(?:DEBUG|TRACE)\b"
        r"|^\s*LOG_LEVEL\s*[=:]\s*[\"']?(?:debug|trace)\b",
        flags=_I,
        path_any=(
            "**/*[Pp]roduction*",
            "**/*-prod.*",
            "**/*_prod.*",
            "**/*.prod.*",
            "**/values-prod*",
        ),
    ),
)

_SUPPLY: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-SUPPLY-001",
        "supply-chain",
        "high",
        "H",
        "A remote script is downloaded and piped straight into a shell.",
        kinds=("ci", "dockerfile", "shell"),
        needles=("curl", "wget"),
        pattern=r"\b(?:curl|wget)\b[^\n|]{0,400}\|\s*(?:sudo\s+(?:-\S{1,20}\s+){0,4})?"
        r"(?:ba|z|da|k)?sh\b",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-002",
        "supply-chain",
        "low",
        "L",
        "GitHub Actions are referenced by a movable tag instead of a commit SHA.",
        kinds=("ci",),
        needles=("uses:",),
        pattern=r"^\s*-?\s*uses:\s*[\"']?(?!\./|docker://)[\w.-]{1,100}/[\w./-]{1,200}@"
        r"(?![0-9a-f]{40}\b)[\w.-]{1,100}",
        once_per_file=True,
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-003",
        "supply-chain",
        "low",
        "L",
        "CI installs with npm install instead of the lockfile-exact npm ci.",
        kinds=("ci",),
        needles=("npm i",),
        pattern=r"\bnpm\s+(?:install|i)\b(?!\s+(?:-g|--global)\b)",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-004",
        "supply-chain",
        "high",
        "H",
        "Packages are installed from a registry over plain HTTP.",
        kinds=("requirements", "config", "ci", "dockerfile", "shell"),
        needles=("http://",),
        pattern=r"--(?:extra-)?index-url[ =]http://|^\s*(?:index-url|extra-index-url"
        r"|registry)\s*=\s*http://",
        line_excludes=r"localhost|127\.0\.0\.1",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-005",
        "supply-chain",
        "medium",
        "M",
        "An extra package index or trusted host invites dependency confusion.",
        kinds=("requirements", "config", "ci", "dockerfile", "shell"),
        needles=("extra-index-url", "trusted-host"),
        pattern=r"--extra-index-url\b|--trusted-host\b|^\s*(?:extra-index-url|trusted-host)\s*=",
        line_excludes=r"http://",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-006",
        "supply-chain",
        "medium",
        "M",
        "A dependency is installed from a VCS URL at a moving branch or tag.",
        kinds=("requirements", "json", "config"),
        needles=("git+", "github:", "git://"),
        pattern=r"\bgit\+(?:https?|ssh|git|file)://\S{1,300}|[\"'](?:github:|git\+https?://"
        r"|git://)[^\"'\s]{1,300}[\"']",
        line_excludes=r"[@#][0-9a-f]{40}\b",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-007",
        "supply-chain",
        "medium",
        "M",
        "A Docker base image is untagged or uses :latest.",
        kinds=("dockerfile",),
        check="docker_from",
        needles=("from",),
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-008",
        "supply-chain",
        "medium",
        "M",
        "A container image is untagged or uses :latest.",
        kinds=("yaml",),
        needles=("image:",),
        pattern=r"^\s*-?\s*image:\s*[\"']?[\w./-]{1,250}(?::latest)?[\"']?\s*(?:#.*)?$",
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-009",
        "supply-chain",
        "medium",
        "M",
        "A Dockerfile ADDs a remote URL without checksum verification.",
        kinds=("dockerfile",),
        needles=("add",),
        pattern=r"^\s*ADD\s+(?:--\S{1,60}\s+){0,4}https?://",
        flags=_I,
        added=True,
    ),
)

_INFRA: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-INFRA-001",
        "infra-misconfiguration",
        "high",
        "H",
        "Cloud storage is configured for public access.",
        kinds=("hcl", "yaml", "json", "bicep"),
        needles=(
            "public",
            "allusers",
            "allauthenticatedusers",
            "container_access_type",
            "accesscontrol",
        ),
        pattern=r"\bacl\s*=\s*\"public-read(?:-write)?\"|\b(?:block_public_acls"
        r"|block_public_policy|ignore_public_acls|restrict_public_buckets)\s*=\s*false\b"
        r"|\b(?:allow_nested_items_to_be_public|allow_blob_public_access)\s*=\s*true\b"
        r"|\bcontainer_access_type\s*=\s*\"(?:blob|container)\"|\bAccessControl:\s*PublicRead"
        r"|\ballowBlobPublicAccess:\s*true\b|\"allAuthenticatedUsers\"|\"allUsers\"",
    ),
    _rule(
        "SEC-INFRA-002",
        "infra-misconfiguration",
        "high",
        "H",
        "A firewall rule opens a management or database port to the whole internet.",
        kinds=("hcl", "yaml", "json"),
        check="iac_open_ports",
        needles=("0.0.0.0/0", "::/0", '"*"', "internet", "cidrip"),
    ),
    _rule(
        "SEC-INFRA-003",
        "infra-misconfiguration",
        "high",
        "H",
        "A database is publicly accessible.",
        kinds=("hcl", "yaml", "json"),
        needles=("publicly", "255.255.255.255"),
        pattern=r"\bpublicly_accessible\s*=\s*true\b|\bPubliclyAccessible:\s*[\"']?true\b"
        r"|\"PubliclyAccessible\"\s*:\s*(?:true|\"true\")"
        r"|\bend_ip_address\s*=\s*\"255\.255\.255\.255\"",
    ),
    _rule(
        "SEC-INFRA-004",
        "infra-misconfiguration",
        "medium",
        "M",
        "A managed service accepts traffic from public networks.",
        kinds=("hcl", "bicep"),
        needles=("public_network_access_enabled", "publicnetworkaccess"),
        pattern=r"\bpublic_network_access_enabled\s*=\s*true\b"
        r"|\bpublicNetworkAccess:\s*'?Enabled",
    ),
    _rule(
        "SEC-INFRA-005",
        "infra-misconfiguration",
        "high",
        "H",
        "A container runs privileged or shares the host's network/PID/IPC namespace.",
        kinds=("yaml",),
        needles=("privileged", "hostnetwork", "hostpid", "hostipc"),
        pattern=r"^\s*(?:-\s*)?(?:privileged|hostNetwork|hostPID|hostIPC):\s*true\b",
    ),
    _rule(
        "SEC-INFRA-006",
        "infra-misconfiguration",
        "high",
        "H",
        "A ClusterRoleBinding grants cluster-admin.",
        kinds=("yaml",),
        needles=("cluster-admin",),
        pattern=r"^\s*name:\s*[\"']?cluster-admin[\"']?\s*$",
        file_any=("clusterrolebinding",),
    ),
    _rule(
        "SEC-INFRA-007",
        "infra-misconfiguration",
        "medium",
        "M",
        "A pod runs as root, allows privilege escalation or mounts a host path.",
        kinds=("yaml",),
        needles=("allowprivilegeescalation", "runasuser", "hostpath"),
        pattern=r"^\s*(?:-\s*)?(?:allowPrivilegeEscalation:\s*true\b|runAsUser:\s*0\b"
        r"|hostPath:)",
    ),
    _rule(
        "SEC-INFRA-008",
        "infra-misconfiguration",
        "medium",
        "M",
        "A container image exposes SSH (port 22).",
        kinds=("dockerfile",),
        needles=("expose",),
        pattern=r"^\s*EXPOSE\s+(?:\d{1,5}(?:/\w{3})?\s+){0,10}22(?:/tcp)?\b",
        flags=_I,
    ),
    _rule(
        "SEC-INFRA-009",
        "infra-misconfiguration",
        "medium",
        "M",
        "Settings enable DEBUG or accept any host.",
        kinds=("python",),
        needles=("debug", "allowed_hosts"),
        pattern=r"^\s*DEBUG\s*=\s*True\b|^\s*ALLOWED_HOSTS\s*=\s*\[\s*[\"']\*[\"']",
        path_any=("**/settings.py", "**/settings/*.py", "**/*settings*.py"),
        context_none=("test", "dev", "example"),
    ),
    _rule(
        "SEC-INFRA-010",
        "infra-misconfiguration",
        "high",
        "H",
        "The app runs with the interactive debugger on (debug=True), allowing remote code.",
        kinds=("python",),
        check="py_ast",
        needles=("debug",),
    ),
    _rule(
        "SEC-INFRA-011",
        "infra-misconfiguration",
        "medium",
        "M",
        "Detailed error pages or stack traces are shown outside development.",
        kinds=("csharp", "config", "yaml"),
        needles=("usedeveloperexceptionpage", "include-stacktrace"),
        pattern=r"\bapp\.UseDeveloperExceptionPage\(\)|server\.error\.include-stacktrace\s*"
        r"[=:]\s*always",
        file_none=("isdevelopment",),
    ),
    _rule(
        "SEC-INFRA-012",
        "infra-misconfiguration",
        "high",
        "H",
        "CORS allows any origin together with credentials.",
        kinds=("python", "js", "csharp", "java", "config"),
        needles=("allowanyorigin", "origin", "cors_"),
        pattern=r"\bAllowAnyOrigin\(\)|\borigin\s*:\s*['\"]\*['\"]|\ballow_origins\s*=\s*\["
        r"\s*[\"']\*[\"']\s*\]|\bCORS_(?:ORIGIN_ALLOW_ALL|ALLOW_ALL_ORIGINS)\s*=\s*True\b"
        r"|\ballowedOrigins\(\s*\"\*\"\s*\)",
        file_any=(
            "allowcredentials(",
            "credentials: true",
            "credentials:true",
            "allow_credentials=true",
            "allow_credentials = true",
            "cors_allow_credentials = true",
            "supports_credentials=true",
            "supports_credentials = true",
        ),
    ),
    _rule(
        "SEC-INFRA-013",
        "infra-misconfiguration",
        "high",
        "H",
        "TLS certificate or hostname verification is disabled.",
        kinds=("python", "js", "java", "csharp", "go", "ci", "shell", "config", "yaml", "env"),
        needles=(
            "verify",
            "rejectunauthorized",
            "node_tls_reject_unauthorized",
            "servercertificatecustomvalidationcallback",
            "insecureskipverify",
            "unverified_context",
            "cert_none",
            "check_hostname",
            "hostnameverifier",
            "strict",
            "insecure",
            " -k",
        ),
        pattern=r"\bverify\s*=\s*False\b|\brejectUnauthorized\s*:\s*false\b"
        r"|\bNODE_TLS_REJECT_UNAUTHORIZED\s*[=:]\s*[\"']?0\b"
        r"|ServerCertificateCustomValidationCallback\s*=[^\n]{0,200}=>\s*true\b"
        r"|\bInsecureSkipVerify\s*:\s*true\b|\b_create_unverified_context\b"
        r"|\bcert_reqs\s*=\s*(?:ssl\.)?CERT_NONE\b|\bcheck_hostname\s*=\s*False\b"
        r"|\bNoopHostnameVerifier\b|\bALLOW_ALL_HOSTNAME_VERIFIER\b|\bstrict-?ssl\s*[=:]\s*false\b"
        r"|\bcurl\s[^\n|]{0,200}(?:\s-k\b|--insecure\b)",
        flags=_I,
        line_excludes=r"jwt|decode\(",
        context_none=("test", "fixture"),
        cwe="CWE-295",
        added=True,
    ),
    _rule(
        "SEC-INFRA-018",
        "infra-misconfiguration",
        "medium",
        "M",
        "SMTP STARTTLS without an SSL context does not verify the server certificate.",
        kinds=("python",),
        needles=("starttls",),
        # smtplib falls back to an unverified context when none is passed, so the mail
        # password travels over TLS that any man in the middle can terminate.
        pattern=r"\.starttls\((?![^)\n]{0,200}\bcontext\b)[^)\n]{0,200}\)",
        file_any=("smtplib",),
        context_none=("test", "fixture"),
        cwe="CWE-295",
        remedy="Pass context=ssl.create_default_context() to starttls() (and to SMTP_SSL) "
        "so the server certificate and host name are verified.",
        added=True,
    ),
    _rule(
        "SEC-INFRA-014",
        "infra-misconfiguration",
        "medium",
        "M",
        "A security scanner in CI is configured not to fail the build.",
        kinds=("ci",),
        check="ci_nonblocking",
        needles=("continue-on-error", "soft_fail", "|| true", "--exit-code 0", "allow_failure"),
    ),
)

_CREDENTIALS: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-PWD-001",
        "password-storage",
        "high",
        "H",
        "Passwords are hashed with a fast hash (MD5/SHA-x), unsalted.",
        kinds=("python",),
        check="py_ast",
        needles=("hashlib",),
    ),
    _rule(
        "SEC-PWD-002",
        "password-storage",
        "high",
        "H",
        "Passwords are hashed with a fast hash (MD5/SHA-x) instead of a slow KDF.",
        kinds=("js", "java", "csharp", "go"),
        needles=("createhash(", "messagedigest", "md5", "sha1", "sha256", "sha512"),
        pattern=r"\bcreateHash\(\s*['\"](?:md5|sha1|sha256|sha512)['\"]"
        r"|\bMessageDigest\.getInstance\(\s*\"(?:MD5|SHA-?1|SHA-?256|SHA-?512)\""
        r"|\b(?:MD5|SHA1|SHA256|SHA512)\.(?:Create|HashData)\(|\b(?:md5|sha1)\.Sum\("
        r"|\bsha256\.Sum256\(",
        line_requires=_PASSWORD_WORD,
        file_none=_STRONG_HASHERS,
    ),
    _rule(
        "SEC-PWD-003",
        "password-storage",
        "high",
        "H",
        "A password is Base64-encoded, which is reversible encoding, not hashing.",
        kinds=("python",),
        check="py_ast",
        needles=("b64encode", "encodebytes"),
    ),
    _rule(
        "SEC-PWD-004",
        "password-storage",
        "high",
        "H",
        "A password is Base64-encoded, which is reversible encoding, not hashing.",
        kinds=("js", "java", "csharp", "go"),
        needles=("btoa(", "base64", "tobase64string("),
        pattern=r"\bbtoa\(|Buffer\.from\([^)\n]{0,200}\)\.toString\(\s*['\"]base64"
        r"|Base64\.getEncoder\(\)\.encodeToString\(|\bConvert\.ToBase64String\("
        r"|\bbase64\.StdEncoding\.EncodeToString\(",
        line_requires=_PASSWORD_WORD,
    ),
    _rule(
        "SEC-PWD-005",
        "password-storage",
        "high",
        "H",
        "A password is compared or looked up in plaintext.",
        kinds=("python",),
        check="py_ast",
        needles=("password", "passwd", "pwd"),
    ),
    _rule(
        "SEC-PWD-006",
        "password-storage",
        "high",
        "H",
        "A password is compared in plaintext.",
        kinds=("js", "java", "csharp", "go"),
        needles=(".password",),
        pattern=r"\.password\s*(?:===?|!==?)\s*(?!null\b|undefined\b|\"\"|'')[\w\"'$]"
        r"|\.password\.equals\(|\.Password\s*==\s*(?!null\b)[\w\"]",
        line_excludes=r"(?i)confirm|repeat|again|hash|digest|length",
    ),
    _rule(
        "SEC-PWD-007",
        "password-storage",
        "high",
        "H",
        "A SQL statement matches a plaintext password column.",
        kinds=("python", "sql", "js", "java", "csharp", "go"),
        needles=("where",),
        pattern=r"\bWHERE\b[^\n]{0,200}\b(?:password|passwd|pwd)\s*=\s*(?:\?|%s|%\(|:\w|@\w"
        r"|\$\d|')",
        flags=_I,
    ),
    _rule(
        "SEC-PWD-008",
        "password-storage",
        "high",
        "H",
        "Spring is configured with the no-op (plaintext) password encoder.",
        kinds=("java", "config", "yaml"),
        needles=("noop",),
        pattern=r"\bNoOpPasswordEncoder\b|[\"']\{noop\}",
    ),
    _rule(
        "SEC-PWD-009",
        "password-storage",
        "high",
        "H",
        "A static, hard-coded salt is shared by every password.",
        kinds=("python", "js", "java", "csharp", "go", "php", "config", "env"),
        needles=("salt",),
        pattern=r"\b\w{0,30}salt\w{0,10}[\"']?\s*[:=]\s*(?:[bu])?[\"'][^\"'\n]{4,200}[\"']",
        flags=_I,
        line_excludes=r"(?i)salt_?(?:len|length|size|rounds|bytes|bits|chars)",
        cwe="CWE-760",
    ),
)

_SECRET_NEEDLES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "SEC-SECRET-001": ("private key",),
        "SEC-SECRET-002": ("akia", "asia"),
        "SEC-SECRET-003": ("aws_secret", "secret_access_key", "secretaccesskey"),
        "SEC-SECRET-004": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "glpat-"),
        "SEC-SECRET-005": ("xox", "hooks.slack.com"),
        "SEC-SECRET-006": ("_live_",),
        "SEC-SECRET-007": ("aiza",),
        "SEC-SECRET-008": ("sk-",),
        "SEC-SECRET-009": (
            "sg.",
            "npm_",
            "pypi-",
            "shpat_",
            "shpss_",
            "dop_v1_",
            "hvs.",
            "accountkey=",
            "sig=",
        ),
        "SEC-SECRET-010": ("://",),
        "SEC-SECRET-011": ("pass", "pwd", "secret", "token", "key", "credential"),
        "SEC-SECRET-012": ("eyj",),
    }
)

_SECRET_MESSAGES: Mapping[str, tuple[str, Precision, bool]] = MappingProxyType(
    {
        "SEC-SECRET-001": ("A private key is committed in the source.", "H", True),
        "SEC-SECRET-002": ("An AWS access key id is hard-coded.", "H", True),
        "SEC-SECRET-003": ("An AWS secret access key is hard-coded.", "H", True),
        "SEC-SECRET-004": ("A GitHub or GitLab access token is hard-coded.", "H", True),
        "SEC-SECRET-005": ("A Slack token or webhook URL is hard-coded.", "H", True),
        "SEC-SECRET-006": ("A live payment-provider API key is hard-coded.", "H", True),
        "SEC-SECRET-007": ("A Google API key is hard-coded.", "H", True),
        "SEC-SECRET-008": ("An AI-provider API key is hard-coded.", "H", True),
        "SEC-SECRET-009": ("A cloud or SaaS access token is hard-coded.", "H", True),
        "SEC-SECRET-010": ("A connection URL embeds a username and password.", "H", False),
        "SEC-SECRET-011": (
            "A password, secret, token or API key is assigned a literal value.",
            "H",
            False,
        ),
        "SEC-SECRET-012": ("A signed JWT is embedded in the source.", "M", True),
    }
)

_SECRETS: tuple[SecurityRule, ...] = (
    *(
        _rule(
            rule_id,
            "exposed-secret",
            "high" if precision == "H" else "medium",
            precision,
            message,
            kinds=("*",),
            check="secrets",
            needles=_SECRET_NEEDLES[rule_id],
            added=added,
            skip_comments=False,
        )
        for rule_id, (message, precision, added) in _SECRET_MESSAGES.items()
    ),
    _rule(
        "SEC-SECRET-013",
        "exposed-secret",
        "high",
        "H",
        "An encryption key is hard-coded next to the cipher that uses it.",
        kinds=("python", "java", "csharp", "js"),
        needles=("secretkeyspec(", "aes.new(", ".key", "createcipheriv("),
        pattern=r"\bSecretKeySpec\(\s*\"[^\"\n]{1,200}\"\.getBytes|\bAES\.new\(\s*b?[\"']"
        r"|\.Key\s*=\s*Encoding\.\w{1,20}\.GetBytes\(\s*\"|createCipheriv\(\s*['\"][^'\"\n]{1,40}"
        r"['\"]\s*,\s*(?:Buffer\.from\(\s*)?['\"]",
        cwe="CWE-321",
        added=True,
        skip_comments=False,
    ),
)

_OTHER: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-OTHER-001",
        "security-other",
        "high",
        "H",
        "A template is rendered from a string built with request data (server-side "
        "template injection).",
        kinds=("python",),
        check="py_ast",
        needles=("render_template_string", "template(", "from_string("),
        cwe="CWE-1336",
        added=True,
    ),
    _rule(
        "SEC-OTHER-002",
        "security-other",
        "high",
        "H",
        "yaml.load() without a safe loader can construct arbitrary Python objects.",
        kinds=("python",),
        check="py_ast",
        needles=("yaml.",),
        cwe="CWE-502",
        added=True,
    ),
    _rule(
        "SEC-OTHER-003",
        "security-other",
        "high",
        "M",
        "Data is deserialized with a format that can instantiate arbitrary types.",
        kinds=("python", "csharp", "java", "js"),
        needles=(
            "pickle",
            "dill.",
            "marshal.",
            "shelve.",
            "jsonpickle",
            "binaryformatter",
            "typenamehandling",
            "losformatter",
            "netdatacontractserializer",
            "objectinputstream(",
            "xmldecoder(",
            "yaml(",
            "node-serialize",
            "unserialize(",
        ),
        pattern=r"\b(?:c?[pP]ickle|dill|marshal)\.loads?\(|\bshelve\.open\(|\bjsonpickle\.decode\("
        r"|\bnew\s+BinaryFormatter\(|\bTypeNameHandling\s*=\s*TypeNameHandling\.(?:All|Auto"
        r"|Objects|Arrays)\b|\bLosFormatter\b|\bNetDataContractSerializer\b"
        r"|\bnew\s+ObjectInputStream\(|\bnew\s+XMLDecoder\(|\bnew\s+Yaml\(\s*\)"
        r"|\bnode-serialize\b|\bunserialize\(",
        cwe="CWE-502",
        added=True,
    ),
    _rule(
        "SEC-OTHER-004",
        "security-other",
        "high",
        "H",
        "JWT signature or expiry verification is disabled.",
        kinds=("python", "js"),
        needles=("verify", "algorithms", "ignoreexpiration"),
        pattern=r"\bjwt\.decode\([^)\n]{0,300}verify\s*=\s*False|[\"']verify_signature[\"']\s*:"
        r"\s*False|\balgorithms\s*[=:]\s*\[\s*[\"']none[\"']|\bignoreExpiration\s*:\s*true\b"
        r"|[\"']verify_exp[\"']\s*:\s*False",
        flags=_I,
        cwe="CWE-347",
        added=True,
    ),
    _rule(
        "SEC-OTHER-005",
        "security-other",
        "medium",
        "M",
        "An XML parser may resolve external entities (XXE).",
        kinds=("python", "csharp", "java"),
        needles=(
            "xmlparser(",
            "make_parser(",
            "minidom",
            "pulldom",
            "dtdprocessing",
            "xmlresolver",
            "factory.newinstance(",
            "xmlinputfactory",
        ),
        pattern=r"\betree\.XMLParser\([^)\n]{0,200}resolve_entities\s*=\s*True"
        r"|\bxml\.sax\.make_parser\(|\bxml\.dom\.(?:minidom|pulldom)\.parse(?:String)?\("
        r"|\bDtdProcessing\s*=\s*DtdProcessing\.Parse\b|\bXmlResolver\s*=\s*new\s+XmlUrlResolver"
        r"|\b(?:DocumentBuilderFactory|SAXParserFactory)\.newInstance\(\)"
        r"|\bXMLInputFactory\.new(?:Factory|Instance)\(\)",
        file_none=(
            "disallow-doctype-decl",
            "external-general-entities",
            "feature_secure_processing",
            "is_supporting_external_entities",
            "support_dtd",
            "defusedxml",
        ),
        cwe="CWE-611",
        added=True,
    ),
    _rule(
        "SEC-OTHER-006",
        "security-other",
        "medium",
        "M",
        "An outbound HTTP request goes to a URL taken from the request (SSRF).",
        kinds=("python",),
        check="py_ast",
        needles=("requests.", "httpx.", "urlopen("),
        cwe="CWE-918",
        added=True,
    ),
    _rule(
        "SEC-OTHER-007",
        "security-other",
        "medium",
        "M",
        "An outbound HTTP request goes to a URL taken from the request (SSRF).",
        kinds=("js",),
        needles=("req.query", "req.body", "req.params"),
        pattern=r"\b(?:fetch|axios(?:\.(?:get|post|put|delete|request))?|got|superagent\.get"
        r"|https?\.get)\(\s*(?:`[^`\n]{0,200}\$\{\s*)?req\.(?:query|body|params)\b",
        cwe="CWE-918",
        added=True,
    ),
    _rule(
        "SEC-OTHER-008",
        "security-other",
        "medium",
        "M",
        "A shell command is built from non-literal input.",
        kinds=("python",),
        check="py_ast",
        needles=("subprocess", "os.system(", "os.popen("),
        cwe="CWE-78",
        added=True,
    ),
    _rule(
        "SEC-OTHER-009",
        "security-other",
        "medium",
        "M",
        "A shell command is built from non-literal input.",
        kinds=("js", "java", "csharp", "go"),
        needles=("exec(", "execsync(", "getruntime()", "process.start(", "exec.command("),
        pattern=r"\b(?:child_process\.)?exec(?:Sync)?\(\s*(?:`[^`\n]{0,300}\$\{"
        r"|[^,)\n]{0,200}\+\s*[A-Za-z_])|Runtime\.getRuntime\(\)\.exec\(\s*(?:\"[^\"\n]{0,200}"
        r"\"\s*\+|[A-Za-z_])|\bProcess\.Start\(\s*(?:\"[^\"\n]{0,200}\"\s*\+|\$\")"
        r"|\bexec\.Command\(\s*\"(?:sh|bash|cmd)\"\s*,\s*\"(?:-c|/c)\"\s*,\s*[^\")\s]",
        cwe="CWE-78",
        added=True,
    ),
    _rule(
        "SEC-OTHER-010",
        "security-other",
        "medium",
        "M",
        "eval()/exec() runs a non-literal string as code.",
        kinds=("python",),
        check="py_ast",
        needles=("eval(", "exec("),
        cwe="CWE-95",
        added=True,
    ),
    _rule(
        "SEC-OTHER-011",
        "security-other",
        "medium",
        "M",
        "eval()/new Function() runs a non-literal string as code.",
        kinds=("js",),
        needles=("eval(", "new function("),
        pattern=r"(?<![\w.])eval\(\s*[^)\s\"'`]|\bnew\s+Function\(",
        cwe="CWE-95",
        added=True,
    ),
    _rule(
        "SEC-OTHER-012",
        "security-other",
        "medium",
        "M",
        "A secret, token or signature is compared with == (not constant time).",
        kinds=_CODE,
        needles=("token", "secret", "signature", "hmac", "api_key", "apikey"),
        pattern=r"\b\w{0,40}(?:api_?key|apikey|token|secret|signature|hmac)\w{0,20}\s*"
        r"(?:===?|!==?)\s*\w{0,40}(?:api_?key|apikey|token|secret|signature|hmac|expected)"
        r"\w{0,20}\b",
        flags=_I,
        line_excludes=r"(?i)(?:===?|!==?)\s*(?:null|none|undefined|nil)\b|typeof|\.length"
        r"|\blen\(|\.count\b|_type\b|_count\b",
        cwe="CWE-208",
        added=True,
    ),
    _rule(
        "SEC-OTHER-013",
        "security-other",
        "medium",
        "M",
        "A non-cryptographic random generator produces a secret value.",
        kinds=("python", "js", "java", "csharp"),
        needles=("random",),
        pattern=r"\brandom\.(?:random|randint|choice|choices|randrange|getrandbits)\("
        r"|\bMath\.random\(|\bnew\s+Random\(",
        line_requires=r"(?i)token|password|secret|otp|nonce|salt|api_?key|session|reset|csrf",
        cwe="CWE-330",
        added=True,
    ),
)

_POSTURE: tuple[SecurityRule, ...] = (
    _rule(
        "SEC-SUPPLY-010",
        "supply-chain",
        "medium",
        "H",
        "No dependency-update automation (Dependabot or Renovate) is configured.",
        check=POSTURE,
    ),
    _rule(
        "SEC-SUPPLY-011",
        "supply-chain",
        "low",
        "M",
        "Dependency-update automation does not cover every ecosystem in the repository.",
        check=POSTURE,
    ),
    _rule(
        "SEC-SUPPLY-012",
        "supply-chain",
        "medium",
        "M",
        "A package.json has no lockfile, so builds resolve different versions over time.",
        check=POSTURE,
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-013",
        "supply-chain",
        "medium",
        "M",
        "Python requirements are unpinned and there is no lockfile.",
        check=POSTURE,
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-014",
        "supply-chain",
        "low",
        "M",
        "A dependency floats on '*' or 'latest'.",
        check=POSTURE,
        added=True,
    ),
    _rule(
        "SEC-SUPPLY-015",
        "supply-chain",
        "low",
        "M",
        "CI runs no dependency vulnerability scan (SCA).",
        check=POSTURE,
        added=True,
    ),
    _rule(
        "SEC-INFRA-015",
        "infra-misconfiguration",
        "medium",
        "H",
        "Infrastructure is defined as code but no IaC analyzer runs in CI.",
        check=POSTURE,
    ),
    _rule(
        "SEC-INFRA-016",
        "infra-misconfiguration",
        "medium",
        "M",
        "The container runs as root (no USER instruction in the final stage).",
        check=POSTURE,
        remedy="Create an unprivileged user and switch to it with USER before the "
        "entry point; never let image defaults decide security.",
    ),
    _rule(
        "SEC-INFRA-017",
        "infra-misconfiguration",
        "medium",
        "M",
        "COPY . . copies the whole build context and there is no .dockerignore.",
        check=POSTURE,
        remedy="Add a .dockerignore that excludes .env files, keys, .git and build "
        "output, or copy only the paths the image needs.",
        added=True,
    ),
    _rule(
        "SEC-SECRET-014",
        "exposed-secret",
        "high",
        "H",
        "An environment file with real values is committed or not git-ignored.",
        check=POSTURE,
    ),
    _rule(
        "SEC-SECRET-015",
        "exposed-secret",
        "medium",
        "M",
        ".gitignore does not exclude .env files although the project uses them.",
        check=POSTURE,
    ),
    _rule(
        "SEC-DOS-009",
        "dos-exposure",
        "low",
        "M",
        "A web application has no rate-limiting signal in code or configuration.",
        check=POSTURE,
    ),
    _rule(
        "SEC-OTHER-014",
        "security-other",
        "low",
        "H",
        "CI runs no static analysis or secret scanning.",
        check=POSTURE,
        cwe="CWE-693",
        remedy="Add SAST and secret scanning to the pipeline early and let them break "
        "the build on new high-severity findings; schedule regular penetration tests.",
    ),
)

RULES: tuple[SecurityRule, ...] = (
    *_INJECTION,
    *_XSS,
    *_PATHS,
    *_ACCESS,
    *_DOS,
    *_DATA,
    *_LOGS,
    *_SUPPLY,
    *_INFRA,
    *_CREDENTIALS,
    *_SECRETS,
    *_OTHER,
    *_POSTURE,
)
"""Every security rule, content rules first, then repository posture rules."""

RULES_BY_ID: Mapping[str, SecurityRule] = MappingProxyType({r.id: r for r in RULES})
"""Rule lookup by id."""

SECRET_RULE_IDS: frozenset[str] = frozenset(
    r.id for r in RULES if r.rule.category == "exposed-secret" and r.check != POSTURE
)
"""Content rules that detect secret material (what the pre-write hook may deny)."""


# ----------------------------------------------------------------------- shared lexicon

_TIER_A_WORDS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "passphrase",
        "secret",
        "token",
        "cvv",
        "cvc",
        "cvv2",
        "ssn",
        "iban",
        "ccn",
        "bearer",
        "authorization",
        "otp",
        "passport",
        "diagnosis",
        "apikey",
    }
)
_TIER_A_PAIRS = frozenset(
    {
        ("api", "key"),
        ("card", "number"),
        ("card", "no"),
        ("card", "num"),
        ("credit", "card"),
        ("cc", "num"),
        ("cc", "number"),
        ("social", "security"),
        ("account", "number"),
        ("routing", "number"),
        ("private", "key"),
        ("secret", "key"),
        ("access", "key"),
        ("tax", "id"),
        ("national", "id"),
        ("medical", "history"),
        ("medical", "record"),
        ("patient", "record"),
    }
)
_NOT_SENSITIVE = frozenset(
    {
        "hash",
        "hashed",
        "digest",
        "length",
        "len",
        "count",
        "mask",
        "masked",
        "last4",
        "last",
        "redacted",
        "policy",
        "field",
        "label",
        "url",
        "uri",
        "link",
        "expiry",
        "expires",
        "expiration",
        "ttl",
        "type",
        "prompt",
        "hint",
        "valid",
        "required",
        "min",
        "max",
        "regex",
        "pattern",
        "template",
        "strength",
        "changed",
        "updated",
        "name",
        "path",
        "file",
        "header",
        "endpoint",
    }
)


@lru_cache(maxsize=8192)
def is_sensitive_identifier(identifier: str) -> bool:
    """Tell whether an identifier names Tier-A sensitive data (Book Step 8 lexicon).

    Identifiers are split into lowercase words (snake, camel, kebab) so ``classname``
    never matches ``ssn``; words such as ``hash``, ``length`` or ``masked`` mark derived,
    non-sensitive values.

    Args:
        identifier: Variable, attribute or key name.

    Returns:
        ``True`` for names like ``password``, ``cardNumber`` or ``api_key``.

    Examples:
        >>> is_sensitive_identifier("cardNumber"), is_sensitive_identifier("password_hash")
        (True, False)
    """
    words = tokens(identifier)
    if not words or _NOT_SENSITIVE.intersection(words):
        return False
    if _TIER_A_WORDS.intersection(words):
        return True
    return any(pair in _TIER_A_PAIRS for pair in pairwise(words))

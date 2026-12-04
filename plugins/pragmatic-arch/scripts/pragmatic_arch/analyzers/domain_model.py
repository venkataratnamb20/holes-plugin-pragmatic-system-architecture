r"""Domain-model smells: anemic entities, ifology, multi-aggregate writes, primitive PII.

Book Step 7, Stage 4 "Focus on complexity": when business rules pile up in one module,
entities that only carry data while several services change them, methods full of
conditionals, and use cases that save several aggregates at once are the signals that
the module has outgrown its pattern. The book is just as clear that Transaction Script
is the *right* pattern for CRUD-like modules (07b D7, pitfall 10), so the anemic smell
is stage- and module-aware: ``DOM-ANEMIC`` fires only for modules whose complexity is
``complex`` (from ``.pragmatic-arch.json``, the facts' module map, or the ``domain``
block of the architecture docs), is INFO with low confidence when the complexity is
unknown, and never fires for ``crud`` or ``complicated`` modules.

Extraction is a Strategy registry keyed by language:

* Python is parsed with :mod:`ast` (fields, behaviour methods, mutations with light
  type inference from annotations, constructors and variable names);
* Java, C#, TypeScript and JavaScript use a regex-lite scanner over text whose comments
  and string literals have been blanked (:func:`mask_code`), with brace matching to find
  class members and method bodies.

Every extractor returns immutable :class:`FileFacts`; the rules (``_RULE_CHECKS``) are
pure functions over all files' facts, so cross-file signals (an entity mutated from two
services) need one pass over the repository.

Examples:
    >>> facts = python_facts("shop/domain/order.py", "class Order:\n    status: str\n")
    >>> [(c.name, c.domain, c.data_holder) for c in facts.classes]
    [('Order', True, True)]
"""

from __future__ import annotations

import ast
import json
import re
import warnings
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from types import MappingProxyType

from pragmatic_arch.core.artifacts import CONTEXT_MAP_FILENAME, parse_blocks
from pragmatic_arch.core.config import COMPLEXITIES, Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.metrics import DomainModelMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import line_index, line_text, safe_evidence, tokens

NAME = "domain_model"
MAX_ERRORS = 20
"""File-level parse errors reported individually; the rest are summarised."""

THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {
        "max_conditionals": 8,  # plugin default (07c: ifology), overridable
        "anemic_min_mutators": 2,  # "several services mutate one object" (07c section 7)
    }
)
"""Default thresholds of this analyzer."""

# --------------------------------------------------------------------------- rules

ANEMIC = Rule(
    "DOM-ANEMIC",
    "anemic-domain-model",
    Severity.MEDIUM,
    7,
    "An entity in a complex module only carries data while several services change it.",
    "Run a design-level Event Storming for the module, name its invariants and move the "
    "state changes behind guarded methods of an aggregate root (value objects for rules). "
    "Keep Transaction Script where the module is really CRUD.",
    confidence="medium",
    misconception="Anemic classes are always wrong; for CRUD modules they are fine.",
)
_ANEMIC_UNKNOWN = replace(ANEMIC, severity=Severity.INFO, confidence="low")
"""Same rule when the module's complexity is unknown (R3 P0: never assume complex)."""

COMPLEX_METHOD = Rule(
    "DOM-COMPLEX-METHOD",
    "tech-debt",
    Severity.LOW,
    7,
    "A method is full of conditionals (ifology).",
    "In a complex module turn the checks into invariants of aggregates and value objects "
    "(Domain Model); in a CRUD-like module split the overgrown transaction script into "
    "smaller handlers. The limit is a plugin default (thresholds.max_conditionals).",
    added=True,
)

MULTI_AGGREGATE_TX = Rule(
    "DOM-MULTI-AGGREGATE-TX",
    "anemic-domain-model",
    Severity.MEDIUM,
    7,
    "One use case saves several aggregates in the same transaction.",
    "Redraw the aggregate boundaries so a use case changes one aggregate; propagate the "
    "other changes through domain events (eventual consistency inside the module).",
    confidence="medium",
)

PRIMITIVE_SENSITIVE = Rule(
    "DOM-PRIMITIVE-SENSITIVE",
    "unencrypted-sensitive-data",
    Severity.LOW,
    8,
    "Sensitive data is stored as a plain string field.",
    "Wrap it in a value object that validates the format, and encrypt (or tokenise) "
    "sensitive identifiers at rest; keep only what the business needs (e.g. last 4 digits).",
    confidence="low",
)

RULES: tuple[Rule, ...] = (ANEMIC, COMPLEX_METHOD, MULTI_AGGREGATE_TX, PRIMITIVE_SENSITIVE)

# --------------------------------------------------------------------------- vocabularies

PYTHON = "python"
CLIKE = "clike"

_DOMAIN_TOKENS = frozenset(
    {"domain", "domains", "model", "models", "entity", "entities", "aggregate", "aggregates"}
)
_NOT_DOMAIN_SEGMENT = frozenset(
    {"view", "views", "read", "api", "dto", "dtos", "request", "response", "test", "tests"}
)
_CLIENT_SEGMENT = frozenset({"client", "frontend", "ui", "mobile", "maui"})
"""Client-side code: its "models" are view state, not the domain model."""
_TEST_TOKENS = frozenset(
    {"test", "tests", "spec", "specs", "testing", "testdata", "fixtures", "mocks", "e2e"}
)
_GENERATED_SEGMENTS = frozenset(
    {"migrations", "migration", "wwwroot", "third_party", "generated", "static"}
)
_GENERATED_SUFFIXES = (
    ".designer.cs",
    ".g.cs",
    ".g.i.cs",
    "modelsnapshot.cs",
    ".d.ts",
    ".min.js",
    ".bundle.js",
)
_EXCLUDED_NAME_TOKENS = frozenset(
    {
        "error", "exception", "dto", "request", "response", "command", "query", "event",
        "message", "schema", "serializer", "form", "settings", "config", "configuration",
        "options", "payload", "params", "args", "filter", "result", "view", "viewmodel",
        "spec", "specification", "mixin", "meta", "test", "tests", "factory", "repository",
        "repo", "service", "handler", "controller", "manager", "builder", "mapper",
        "adapter", "client", "gateway", "port", "protocol", "interface", "create", "update",
        "public", "base", "read", "snapshot", "projection",
    }
)  # fmt: skip
_VIEW_MODEL_PREFIXES = frozenset({"view", "read", "input", "output", "page", "api"})
_EXCLUDED_BASES = frozenset(
    {
        "Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "Exception", "BaseException",
        "Protocol", "TypedDict", "NamedTuple", "ABC", "BaseSettings", "TestCase", "Warning",
    }
)  # fmt: skip
_ORM_BASES = frozenset(
    {"Model", "Base", "DeclarativeBase", "Document", "Entity", "AggregateRoot", "Aggregate"}
)
_SERVICE_SUFFIXES = frozenset(
    {
        "service", "services", "handler", "controller", "manager", "processor", "interactor",
        "usecase", "endpoint", "endpoints", "view", "viewset", "resource", "router",
        "workflow", "saga", "orchestrator", "coordinator", "facade", "job", "task", "worker",
        "consumer", "listener", "subscriber", "api",
    }
)  # fmt: skip
_SERVICE_FILE_TOKENS = frozenset(
    {
        "service", "services", "handler", "handlers", "view", "views", "route", "routes",
        "controller", "controllers", "endpoint", "endpoints", "api", "usecase", "usecases",
        "commands", "tasks", "jobs", "worker", "workers", "consumer", "consumers",
        "listener", "listeners", "subscriber", "subscribers",
    }
)  # fmt: skip
_ROUTE_DECORATORS = frozenset(
    {
        "route", "get", "post", "put", "patch", "delete", "api_view", "action", "websocket",
        "task", "shared_task", "receiver", "handler", "subscribe", "subscriber", "listener",
        "on_event", "command", "consumer", "job",
    }
)  # fmt: skip
_SAVE_VERBS = frozenset(
    {"save", "add", "insert", "update", "persist", "store", "upsert", "put", "create", "merge"}
)
_REPO_TOKENS = frozenset({"repo", "repos", "repository", "repositories"})
_UOW_NAMES = frozenset({"uow", "unitofwork"})
_SELF_NAMES = frozenset({"self", "cls", "this", "base", "super", "me"})
_SERIALISATION_PREFIXES = ("to_", "from_", "as_")
_SERIALISATION_NAMES = frozenset({"dict", "json", "serialize", "deserialize", "copy", "clone"})
_STRING_COLUMN_TYPES = frozenset(
    {"String", "Text", "Unicode", "UnicodeText", "VARCHAR", "CHAR", "NVARCHAR", "CLOB"}
)
_STRING_FIELD_CALLS = frozenset({"CharField", "TextField", "EmailField", "SlugField"})
_COLUMN_CALLS = frozenset({"Column", "mapped_column", "Field", "relationship"})

_SENSITIVE_EXCLUDE = frozenset(
    {
        "hash", "hashed", "digest", "encrypted", "enc", "cipher", "ciphertext", "token",
        "tokenized", "masked", "mask", "last", "4", "suffix", "fingerprint", "hmac",
        "verified", "confirmed",
    }
)  # fmt: skip
_SENSITIVE_PATTERNS: tuple[tuple[tuple[str, ...], str, Severity], ...] = (
    (("ssn",), "a government id", Severity.LOW),
    (("social", "security"), "a government id", Severity.LOW),
    (("national", "id"), "a government id", Severity.LOW),
    (("tax", "id"), "a government id", Severity.LOW),
    (("passport",), "a government id", Severity.LOW),
    (("iban",), "bank account data", Severity.LOW),
    (("bank", "account"), "bank account data", Severity.LOW),
    (("account", "number"), "bank account data", Severity.LOW),
    (("routing", "number"), "bank account data", Severity.LOW),
    (("card", "number"), "payment card data", Severity.LOW),
    (("credit", "card"), "payment card data", Severity.LOW),
    (("cvv",), "payment card data", Severity.LOW),
    (("cvc",), "payment card data", Severity.LOW),
    (("email",), "an e-mail address", Severity.INFO),
    (("phone",), "a phone number", Severity.INFO),
    (("mobile",), "a phone number", Severity.INFO),
)
"""Field-name word patterns; government ids and payment data outrank contact details."""

# --------------------------------------------------------------------------- value objects


@dataclass(frozen=True)
class FieldInfo:
    """One stored field of a class.

    Attributes:
        name: Field name.
        line: 1-based line of its declaration.
        plain_string: ``True`` when it is declared as a plain string.
        evidence: Redacted declaration line.
    """

    name: str
    line: int
    plain_string: bool
    evidence: str = ""


@dataclass(frozen=True)
class ClassInfo:
    """What the rules need to know about one class.

    Attributes:
        name: Class name.
        path: Repository-relative path.
        line: 1-based line of the class name.
        family: ``python`` or ``clike`` (Java, C#, TS, JS share one name space).
        fields: Stored fields.
        has_behaviour: ``True`` when it has methods beyond construction, accessors and
            serialisation.
        mutable: ``True`` when outside code can change its state.
        domain: ``True`` for entity candidates (domain/model path or ORM entity) that are
            not DTOs, events, enums, exceptions or services.
        evidence: Redacted declaration line.
    """

    name: str
    path: str
    line: int
    family: str
    fields: tuple[FieldInfo, ...]
    has_behaviour: bool
    mutable: bool
    domain: bool
    evidence: str = ""

    @property
    def data_holder(self) -> bool:
        """Tell whether the class only carries mutable data (the anemic shape).

        Returns:
            ``True`` for mutable domain classes with fields and no behaviour.
        """
        return self.domain and self.mutable and bool(self.fields) and not self.has_behaviour


@dataclass(frozen=True)
class Mutation:
    """Code in a service-like unit that changes another object's state.

    Attributes:
        family: Language family of the code.
        candidates: Class names the mutated object may have.
        unit: Service, handler or route that performs the change.
    """

    family: str
    candidates: frozenset[str]
    unit: str


@dataclass(frozen=True)
class Method:
    """One method or function body.

    Attributes:
        path: Repository-relative path.
        line: 1-based line of its name.
        qualname: ``Class.method`` or function name.
        conditionals: Decision points (if/elif, ternary, boolean operators, cases,
            comprehension filters).
        repositories: Distinct repositories it saves to.
        evidence: Redacted declaration line.
    """

    path: str
    line: int
    qualname: str
    conditionals: int
    repositories: tuple[str, ...] = ()
    evidence: str = ""


@dataclass(frozen=True)
class FileFacts:
    """Everything the rules use from one file.

    Attributes:
        classes: Classes declared in the file.
        mutations: State changes performed by its service-like code.
        methods: Its methods and functions.
    """

    classes: tuple[ClassInfo, ...] = ()
    mutations: tuple[Mutation, ...] = ()
    methods: tuple[Method, ...] = ()


# --------------------------------------------------------------------------- path helpers


def _segments(path: str) -> list[str]:
    """Split a path into directory segments plus the file stem.

    Args:
        path: Repository-relative POSIX path.

    Returns:
        Directories followed by the file name without its last extension.
    """
    parts = path.split("/")
    return [*parts[:-1], parts[-1].rsplit(".", 1)[0]]


def _stem(path: str) -> str:
    """Return the file name without its extension.

    Args:
        path: Repository-relative path.

    Returns:
        The stem.
    """
    return _segments(path)[-1]


def is_domain_path(path: str) -> bool:
    """Tell whether a path looks like domain-model code (``domain/``, ``models.py`` ...).

    The deepest segment that says anything decides, so ``Models/AccountViewModels/x``
    is a view model while ``Ordering.API/Model/Order.cs`` is an entity; client-side
    code (``ClientApp``, ``frontend``) never is.

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` when the deciding segment names a domain/model/entity folder or file.

    Examples:
        >>> is_domain_path("src/Ordering.Domain/Order.cs"), is_domain_path("web/ViewModels/x.cs")
        (True, False)
    """
    segments = [frozenset(tokens(segment)) for segment in _segments(path)]
    if any(words & _CLIENT_SEGMENT for words in segments):
        return False
    for words in reversed(segments):
        if words & _NOT_DOMAIN_SEGMENT:
            return False
        if words & _DOMAIN_TOKENS:
            return True
    return False


def is_skipped_path(path: str) -> bool:
    """Tell whether a file is a test, generated or vendored file (never analysed).

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` for tests (folders or file-name conventions), migrations and generated
        or minified files.

    Examples:
        >>> is_skipped_path("tests/unit/test_x.py"), is_skipped_path("src/order.py")
        (True, False)
    """
    lower = path.lower()
    if lower.endswith(_GENERATED_SUFFIXES) or lower.rsplit("/", 1)[-1] == "conftest.py":
        return True
    *dirs, name = path.split("/")
    for segment in dirs:
        words = frozenset(tokens(segment))
        if words & _TEST_TOKENS or words & _GENERATED_SEGMENTS:
            return True
    stem, _, suffixes = name.partition(".")
    stem_words = tokens(stem)
    return bool(stem_words) and (
        stem_words[0] == "test"
        or stem_words[-1] in {"test", "tests", "spec"}
        or bool(frozenset(tokens(suffixes)) & {"test", "spec"})
    )


def _norm(name: str) -> str:
    """Normalise a module, context or folder name for comparison.

    Args:
        name: Name such as ``Patient Treatment`` or ``patient_treatment``.

    Returns:
        Lowercase words joined without separators (``patienttreatment``).
    """
    return "".join(tokens(name))


def _pascal(identifier: str) -> str:
    """Guess a class name from a variable name (``_order_line`` → ``OrderLine``).

    Args:
        identifier: Variable or attribute name.

    Returns:
        The PascalCase form.
    """
    return "".join(word.capitalize() for word in tokens(identifier))


def _service_like_class(name: str) -> bool:
    """Tell whether a class name denotes a service, handler, controller or use case.

    Args:
        name: Class name.

    Returns:
        ``True`` for names such as ``PaymentService`` or ``ReopenUseCase``.
    """
    words = tokens(name)
    return bool(words) and (words[-1] in _SERVICE_SUFFIXES or tuple(words[-2:]) == ("use", "case"))


def _excluded_name(name: str) -> bool:
    """Tell whether a class name marks a non-entity (DTO, event, error, view model ...).

    Args:
        name: Class name.

    Returns:
        ``True`` when the class is not an entity candidate.
    """
    words = tokens(name)
    return (
        not words
        or name in {"Meta", "Config"}
        or words[-1] in _EXCLUDED_NAME_TOKENS
        or (words[-1] == "model" and len(words) > 1 and words[-2] in _VIEW_MODEL_PREFIXES)
    )


def _is_repository(name: str) -> bool:
    """Tell whether an identifier names a repository.

    Args:
        name: Identifier such as ``_orderRepository``.

    Returns:
        ``True`` when one of its words is repo/repository.
    """
    return bool(frozenset(tokens(name)) & _REPO_TOKENS)


def _sensitive_kind(field_name: str) -> tuple[str, Severity] | None:
    """Classify a field name as sensitive data.

    Args:
        field_name: Field or property name.

    Returns:
        ``(description, severity)`` or ``None`` when it is not sensitive (or is a hash,
        token, mask or last-four-digits field).
    """
    words = frozenset(tokens(field_name))
    if words & _SENSITIVE_EXCLUDE:
        return None
    for pattern, what, severity in _SENSITIVE_PATTERNS:
        if words.issuperset(pattern):
            return what, severity
    return None


# --------------------------------------------------------------------------- python


@dataclass(frozen=True)
class _PyFunc:
    """A Python function with its lexical context.

    Attributes:
        node: The definition.
        qualname: Dotted name inside the file.
        owner: Nearest enclosing class, if any.
        top: Outermost enclosing module-level function name.
        routed: ``True`` when that module-level function carries a route/handler decorator.
    """

    node: ast.FunctionDef | ast.AsyncFunctionDef
    qualname: str
    owner: str | None
    top: str
    routed: bool


_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _last_name(node: ast.AST | None) -> str:
    """Return the last identifier of a name, attribute chain or call.

    Args:
        node: Expression.

    Returns:
        ``b`` for ``a.b``, ``f`` for ``f(...)``, ``""`` otherwise.
    """
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _routed(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Tell whether a function is registered as a route, task or event handler.

    Args:
        func: Function definition.

    Returns:
        ``True`` when a decorator ends in ``route``, ``post``, ``task`` ...
    """
    return any(_last_name(d) in _ROUTE_DECORATORS for d in func.decorator_list)


def _python_scopes(tree: ast.Module) -> tuple[list[ast.ClassDef], list[_PyFunc]]:
    """Collect every class and function with its lexical context (iteratively).

    Args:
        tree: Parsed module.

    Returns:
        ``(classes, functions)``.
    """
    classes: list[ast.ClassDef] = []
    funcs: list[_PyFunc] = []
    stack: list[tuple[ast.AST, str, str | None, str, bool]] = [(tree, "", None, "", False)]
    while stack:
        node, prefix, owner, top, routed = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                classes.append(child)
                stack.append((child, f"{prefix}{child.name}.", child.name, top, routed))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                outer = top or child.name
                is_routed = routed if top else (owner is None and _routed(child))
                funcs.append(_PyFunc(child, prefix + child.name, owner, outer, is_routed))
                stack.append((child, f"{prefix}{child.name}.", owner, outer, is_routed))
            else:
                stack.append((child, prefix, owner, top, routed))
    return classes, funcs


def _local_nodes(func: ast.AST) -> list[ast.AST]:
    """List the nodes of a body without descending into nested functions or classes.

    Args:
        func: Function definition.

    Returns:
        Nodes in no particular order (nested definitions themselves are included).
    """
    out: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        out.append(node)
        if not isinstance(node, _NESTED_SCOPES):
            stack.extend(ast.iter_child_nodes(node))
    return out


def _is_wildcard(pattern: ast.pattern) -> bool:
    """Tell whether a match-case pattern is irrefutable (``case _`` / ``case x``).

    Args:
        pattern: Case pattern.

    Returns:
        ``True`` for a capture or wildcard without a sub-pattern (it acts like ``else``).
    """
    return isinstance(pattern, ast.MatchAs) and pattern.pattern is None


def count_conditionals(nodes: Iterable[ast.AST]) -> int:
    """Count decision points: if/elif, ternaries, extra boolean operands, cases, filters.

    Args:
        nodes: Nodes of one function body (see ``_local_nodes``).

    Returns:
        The number of conditionals (``else`` and wildcard cases are not decisions).

    Examples:
        >>> count_conditionals(ast.walk(ast.parse("x = a if b and c else d")))
        2
    """
    count = 0
    for node in nodes:
        if isinstance(node, (ast.If, ast.IfExp)):
            count += 1
        elif isinstance(node, ast.BoolOp):
            count += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            count += len(node.ifs)
        elif isinstance(node, ast.match_case) and not _is_wildcard(node.pattern):
            count += 1
    return count


def _type_names(annotation: ast.AST | None) -> set[str]:
    """Collect capitalised names mentioned by an annotation (string annotations too).

    Args:
        annotation: Annotation expression.

    Returns:
        Candidate class names.
    """
    names: set[str] = set()
    if annotation is None:
        return names
    for sub in ast.walk(annotation):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            names.update(_IDENT.findall(sub.value))
        else:
            names.add(_last_name(sub))
    return {n for n in names if n[:1].isupper()}


def _bindings(
    func: ast.FunctionDef | ast.AsyncFunctionDef, nodes: Sequence[ast.AST]
) -> dict[str, set[str]]:
    """Infer candidate classes of local names from annotations and constructor calls.

    Args:
        func: Function definition.
        nodes: Its local nodes.

    Returns:
        Variable name to candidate class names.
    """
    env: dict[str, set[str]] = defaultdict(set)
    args = func.args
    extra = [a for a in (args.vararg, args.kwarg) if a is not None]
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, *extra):
        env[arg.arg] |= _type_names(arg.annotation)
    for node in nodes:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            env[node.target.id] |= _type_names(node.annotation)
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            call = node.value.func
            ctor = _last_name(call)
            if isinstance(call, ast.Attribute) and isinstance(call.value, ast.Name):
                ctor = call.value.id if call.value.id[:1].isupper() else ctor  # Order.create()
            if ctor[:1].isupper():
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        env[target.id].add(ctor)
    return env


def _assigned(target: ast.AST) -> Iterator[ast.AST]:
    """Yield the objects whose attributes an assignment target writes.

    Args:
        target: Assignment target (possibly a tuple/list unpacking).

    Yields:
        The ``obj`` of every ``obj.attr`` target.
    """
    stack = [target]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Tuple, ast.List)):
            stack.extend(node.elts)
        elif isinstance(node, ast.Starred):
            stack.append(node.value)
        elif isinstance(node, ast.Attribute):
            yield node.value


def _mutated_objects(nodes: Sequence[ast.AST]) -> Iterator[ast.AST]:
    """Yield objects whose state a body changes (assignments, setattr, setter calls).

    Args:
        nodes: Local nodes of one function.

    Yields:
        The mutated object expressions.
    """
    for node in nodes:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                yield from _assigned(target)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            yield from _assigned(node.target)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "setattr" and node.args:
                yield node.args[0]
            elif isinstance(func, ast.Attribute) and re.match(r"set(?:_|[A-Z])", func.attr):
                yield func.value


def _candidates(obj: ast.AST, env: Mapping[str, set[str]]) -> frozenset[str]:
    """Guess the classes a mutated object may belong to.

    Args:
        obj: Mutated object expression.
        env: Local bindings.

    Returns:
        Candidate class names (empty for ``self``/``cls`` and complex expressions).
    """
    if isinstance(obj, ast.Name):
        if obj.id in _SELF_NAMES:
            return frozenset()
        return frozenset({*env.get(obj.id, set()), _pascal(obj.id)})
    if isinstance(obj, ast.Attribute):
        return frozenset({_pascal(obj.attr)})
    return frozenset()


def _repositories(nodes: Sequence[ast.AST]) -> tuple[str, ...]:
    """Find the distinct repositories a body writes to.

    Args:
        nodes: Local nodes of one function.

    Returns:
        Sorted repository names (``order_repo``; ``products`` for ``uow.products``).
    """
    found: set[str] = set()
    for node in nodes:
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        verb = tokens(node.func.attr)
        if not verb or verb[0] not in _SAVE_VERBS:
            continue
        receiver = node.func.value
        name = _last_name(receiver)
        if _is_repository(name):
            found.add(name.strip("_"))
        elif (
            isinstance(receiver, ast.Attribute) and _norm(_last_name(receiver.value)) in _UOW_NAMES
        ):
            found.add(receiver.attr)
    return tuple(sorted(found))


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> set[str]:
    """Return the last identifiers of a definition's decorators.

    Args:
        node: Definition.

    Returns:
        Names such as ``property``, ``setter`` or ``dataclass``.
    """
    return {_last_name(d) for d in node.decorator_list}


def _trivial_accessor(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Tell whether ``get_x``/``set_x`` only reads or writes one attribute.

    Args:
        func: Method definition.

    Returns:
        ``True`` for one-statement getters and setters.
    """
    body = [
        s for s in func.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]
    if not re.match(r"(?:get|set)_", func.name) or len(body) != 1:
        return False
    stmt = body[0]
    return isinstance(stmt, (ast.Return, ast.Assign)) and not any(
        isinstance(n, (ast.If, ast.IfExp, ast.Call)) for n in ast.walk(stmt)
    )


def _is_behaviour(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Tell whether a method is domain behaviour (not construction/access/serialisation).

    Args:
        func: Method definition.

    Returns:
        ``True`` for real behaviour methods.
    """
    name = func.name
    decorators = _decorator_names(func)
    return not (
        (name.startswith("__") and name.endswith("__"))
        or decorators & {"property", "cached_property", "setter", "getter", "deleter"}
        or name.startswith(_SERIALISATION_PREFIXES)
        or name in _SERIALISATION_NAMES
        or _trivial_accessor(func)
    )


def _frozen(node: ast.ClassDef) -> bool:
    """Tell whether a class is immutable (frozen dataclass/attrs/pydantic).

    Args:
        node: Class definition.

    Returns:
        ``True`` when declared frozen.
    """
    for decorator in node.decorator_list:
        if _last_name(decorator) == "frozen":
            return True
        if isinstance(decorator, ast.Call) and _frozen_keyword(decorator):
            return True
    return any(
        isinstance(stmt, ast.Assign)
        and isinstance(stmt.value, ast.Call)
        and _frozen_keyword(stmt.value)
        for stmt in node.body
    )


def _frozen_keyword(call: ast.Call) -> bool:
    """Tell whether a call passes ``frozen=True``.

    Args:
        call: Call expression.

    Returns:
        ``True`` when it does.
    """
    return any(
        kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in call.keywords
    )


def _string_column(call: ast.Call) -> bool:
    """Tell whether an ORM field call declares a string column.

    Args:
        call: ``Column(String)``, ``models.CharField()`` ...

    Returns:
        ``True`` for string-typed columns.
    """
    name = _last_name(call)
    if name in _STRING_FIELD_CALLS:
        return True
    return any(_last_name(arg) in _STRING_COLUMN_TYPES for arg in call.args)


def _plain_string(annotation: ast.AST) -> bool:
    """Tell whether an annotation is a plain ``str`` (``Optional[str]``, ``Mapped[str]``).

    Args:
        annotation: Annotation expression.

    Returns:
        ``True`` when ``str`` appears in it.
    """
    for sub in ast.walk(annotation):
        if isinstance(sub, ast.Name) and sub.id == "str":
            return True
        if (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and "str" in _IDENT.findall(sub.value)
        ):
            return True
    return False


def _class_fields(node: ast.ClassDef, lines: Sequence[str]) -> list[FieldInfo]:
    """Collect stored fields: annotations, ORM columns and ``self.x`` in ``__init__``.

    Args:
        node: Class definition.
        lines: File lines for evidence.

    Returns:
        Fields in declaration order.
    """
    fields: list[FieldInfo] = []

    def add(name: str, line: int, plain: bool) -> None:
        text = lines[line - 1] if 0 < line <= len(lines) else ""
        fields.append(FieldInfo(name, line, plain, safe_evidence(text)))

    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if "ClassVar" not in _type_names(stmt.annotation):
                add(stmt.target.id, stmt.lineno, _plain_string(stmt.annotation))
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
            and (
                _last_name(stmt.value) in _COLUMN_CALLS or _last_name(stmt.value).endswith("Field")
            )
        ):
            add(stmt.targets[0].id, stmt.lineno, _string_column(stmt.value))
        elif isinstance(stmt, ast.FunctionDef) and stmt.name == "__init__":
            for sub in ast.walk(stmt):
                if isinstance(sub, (ast.Assign, ast.AnnAssign)):
                    targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                    for target in targets:
                        if (
                            isinstance(target, ast.Attribute)
                            and isinstance(target.value, ast.Name)
                            and target.value.id == "self"
                        ):
                            add(target.attr, sub.lineno, False)
    return fields


def _python_class(
    node: ast.ClassDef, path: str, domain_path: bool, lines: Sequence[str]
) -> ClassInfo:
    """Describe one Python class.

    Args:
        node: Class definition.
        path: File path.
        domain_path: Whether the file lives in a domain/model location.
        lines: File lines for evidence.

    Returns:
        The class facts.
    """
    bases = {_last_name(b) for b in node.bases}
    table = any(
        kw.arg == "table" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in node.keywords
    )
    excluded = (
        _excluded_name(node.name)
        or bool(bases & _EXCLUDED_BASES)
        or any(b.endswith(("Error", "Exception")) for b in bases)
    )
    orm = table or bool(bases & _ORM_BASES)
    methods = [s for s in node.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))]
    line = node.lineno
    return ClassInfo(
        name=node.name,
        path=path,
        line=line,
        family=PYTHON,
        fields=tuple(_class_fields(node, lines)),
        has_behaviour=any(_is_behaviour(m) for m in methods),
        mutable=not _frozen(node),
        domain=(domain_path or orm) and not excluded,
        evidence=safe_evidence(lines[line - 1]) if line <= len(lines) else "",
    )


def _python_unit(func: _PyFunc, stem: str) -> str | None:
    """Name the service-like unit a function belongs to.

    Args:
        func: Function with context.
        stem: File stem.

    Returns:
        The class name for methods of service-like classes, ``stem.function`` for routed
        functions or functions in service-like files, else ``None``.
    """
    if func.owner is not None:
        return func.owner if _service_like_class(func.owner) else None
    if func.routed or frozenset(tokens(stem)) & _SERVICE_FILE_TOKENS:
        return f"{stem}.{func.top}"
    return None


def python_facts(path: str, text: str) -> FileFacts:
    """Extract domain-model facts from a Python file.

    Args:
        path: Repository-relative path.
        text: Source text.

    Returns:
        The file's facts.

    Raises:
        SyntaxError: When the file does not parse.
        ValueError: When the source contains NUL bytes (Python < 3.12).
        RecursionError: When the source is nested beyond the parser's limits.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # invalid escapes etc. are the project's business
        tree = ast.parse(text)
    lines = text.splitlines()
    classes, funcs = _python_scopes(tree)
    domain_path = is_domain_path(path)
    stem = _stem(path)
    mutations: list[Mutation] = []
    methods: list[Method] = []
    for func in funcs:
        nodes = _local_nodes(func.node)
        line = func.node.lineno
        evidence = safe_evidence(lines[line - 1]) if line <= len(lines) else ""
        methods.append(
            Method(
                path, line, func.qualname, count_conditionals(nodes), _repositories(nodes), evidence
            )
        )
        unit = _python_unit(func, stem)
        if unit is None:
            continue
        env = _bindings(func.node, nodes)
        for obj in _mutated_objects(nodes):
            found = _candidates(obj, env)
            if found:
                mutations.append(Mutation(PYTHON, found, unit))
    infos = tuple(_python_class(c, path, domain_path, lines) for c in classes)
    return FileFacts(infos, tuple(mutations), tuple(methods))


# --------------------------------------------------------------------------- C-like (regex-lite)

_LITERALS = re.compile(
    r"""
      //[^\n]*
    | /\*[\s\S]*?(?:\*/|\Z)
    | \"\"\"[\s\S]*?(?:\"\"\"|\Z)
    | (?:@\$?|\$@)"(?:[^"]|"")*"?
    | "(?:\\.|[^"\\\n])*"?
    | '(?:\\.|[^'\\\n])*'?
    | `(?:\\[\s\S]|[^`\\])*`?
    """,
    re.VERBOSE,
)
_BLANKABLE = re.compile(r"\[[^\[\]\n]*\]|@[A-Za-z_][\w.]*\s*(?:\([^()]*\))?|^[ \t]*#[^\n]*", re.M)
_TYPE_DECL = re.compile(
    r"\b(?:(record)\s+(?:class|struct)|(class|interface|record|struct|enum))\s+([A-Za-z_$][\w$]*)"
)
_SCAN = re.compile(r"[(){};]")
_BODY_START = re.compile(r"[{;]")
_ASSIGN = re.compile(r"(?<![=!<>+\-*/%&|^?])=(?![=>])")
_TRAILING_IDENT = re.compile(r"([#A-Za-z_$][\w$]*)\s*$")
_TS_ACCESSOR = re.compile(r"(?:^|\s)(get|set)\s+[#A-Za-z_$][\w$]*\s*$")
_JAVA_GETTER = re.compile(r"(?:get|is|has)[A-Z0-9_]")
_JAVA_SETTER = re.compile(r"set[A-Z0-9_]")
_PUBLIC_SET = re.compile(r"(?<!private )(?<!protected )(?<!internal )\bset\b")
_FLOW = re.compile(r"\b(?:if|for|foreach|while|switch|throw|try)\b")
_TYPED_DECL = re.compile(r"\b([A-Z][\w]*)(?:<[^<>;(){}]*>)?\??\s+([a-z_$][\w$]*)\s*(?=[,)=;:])")
# ``(?<![\w$])`` starts a name only at an identifier boundary; without it every suffix of a
# long identifier is re-scanned (quadratic on minified or generated code).
_TS_TYPED = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*\??\s*:\s*([A-Z][\w$]*)")
_NEW_BINDING = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*=\s*(?:await\s+)?new\s+([A-Z][\w$]*)")
_MEMBER_WRITE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*[A-Za-z_$][\w$]*\s*[-+*/%]?=(?![=>])")
_SETTER_CALL = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*set[A-Z_][\w$]*\s*\(")
_REPO_CALL = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*\.\s*"
    r"(?i:add|save|insert|update|persist|store|upsert|put|create|merge)[\w$]*\s*\("
)
_CONDITIONAL = re.compile(r"\bif\b|\bcase\b|&&|\|\||(?<=\s)\?(?=\s)")
_FUNCTION = re.compile(r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(")
_ENTITY_BASE = re.compile(r"\b(?:Entity|BaseEntity|AggregateRoot|IAggregateRoot|Aggregate)\b")
_MODIFIERS = frozenset(
    {
        "public", "private", "protected", "internal", "static", "readonly", "final", "const",
        "volatile", "transient", "abstract", "override", "virtual", "sealed", "new",
        "required", "declare", "async", "partial", "unsafe", "extern", "default", "get",
        "set", "let", "var",
    }
)  # fmt: skip
_TYPE_KEYWORDS = frozenset({"class", "struct", "interface", "enum", "record", "namespace", "event"})
_PLAIN_STRING_TYPE = re.compile(r"(?:string|String|str)\??")


def _blank(text: str) -> str:
    """Replace every character except newlines with a space (keeps offsets and lines).

    Args:
        text: Text to blank.

    Returns:
        Text of the same length.
    """
    return "\n".join(" " * len(part) for part in text.split("\n"))


def mask_code(text: str) -> str:
    """Blank comments and string/char/template literals of C-like source.

    Offsets and line breaks are preserved so positions in the masked text map back to
    the original. Unterminated literals are blanked to the end of the line (or file for
    block comments, text blocks and template literals); the scan is linear.

    Args:
        text: Java, C#, TypeScript or JavaScript source.

    Returns:
        The masked text.

    Examples:
        >>> mask_code('if (a) { s = "}"; } // }')
        'if (a) { s =    ; }     '
    """
    return _LITERALS.sub(lambda m: _blank(m.group()), text)


def _pairs(text: str, opening: str, closing: str) -> dict[int, int]:
    """Match brackets in one pass (unmatched openings are left out).

    Args:
        text: Masked source.
        opening: Opening bracket.
        closing: Closing bracket.

    Returns:
        Offset of each opening bracket to its closing bracket.
    """
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for index, char in enumerate(text):
        if char == opening:
            stack.append(index)
        elif char == closing and stack:
            pairs[stack.pop()] = index
    return pairs


@dataclass(frozen=True)
class _Member:
    """One member of a C-like class body.

    Attributes:
        kind: ``field``, ``property``, ``method``, ``ctor``, ``accessor`` or ``setter``.
        name: Member name.
        offset: Absolute offset of the name.
        span: ``(start, end)`` of the whole member text (header and body).
        mutable: Whether outside code can set it (fields, properties, setters).
        plain_string: Whether a field/property is declared as a plain string.
    """

    kind: str
    name: str
    offset: int
    span: tuple[int, int]
    mutable: bool = False
    plain_string: bool = False


def _split_assign(header: str) -> tuple[str, str | None]:
    """Split a member header at its initialiser ``=`` (not ``==``, ``=>``, ``<=``).

    Args:
        header: Member header.

    Returns:
        ``(before, after)``; ``after`` is ``None`` without an initialiser.
    """
    match = _ASSIGN.search(header)
    if match is None:
        return header, None
    return header[: match.start()], header[match.end() :]


def _modifiers(text: str) -> set[str]:
    """Return the modifier keywords present in a header.

    Args:
        text: Header text.

    Returns:
        Modifiers found.
    """
    return {word for word in re.findall(r"[A-Za-z]+", text) if word in _MODIFIERS}


def _declared(pre: str, language: str) -> tuple[str, str, int] | None:
    """Parse ``[modifiers] Type name`` (Java/C#) or ``name?: Type`` (TS/JS).

    Args:
        pre: Header part before any initialiser.
        language: Source language.

    Returns:
        ``(name, type text, offset of name in pre)`` or ``None``.
    """
    if language in {"typescript", "javascript"}:
        left, _, type_text = pre.partition(":")
        match = _TRAILING_IDENT.search(left.rstrip("?! \t\n"))
    else:
        match = _TRAILING_IDENT.search(pre)
        type_text = ""
        if match is not None:
            words = [w for w in pre[: match.start()].split() if w not in _MODIFIERS]
            type_text = words[-1] if words else ""
    if match is None or match.group(1) in _MODIFIERS:
        return None
    return match.group(1), type_text.strip(), match.start(1)


def _callable_name(pre: str) -> tuple[str, int] | None:
    """Find the name in front of a member's parameter list.

    Args:
        pre: Header part containing ``(``.

    Returns:
        ``(name, offset)`` or ``None``.
    """
    before = pre[: pre.index("(")].rstrip()
    if before.endswith(">") and "<" in before:
        before = before[: before.rindex("<")].rstrip()
    match = _TRAILING_IDENT.search(before)
    return (match.group(1), match.start(1)) if match else None


@dataclass(frozen=True)
class _Scope:
    """The class whose body is being split into members.

    Attributes:
        masked: Whole masked file.
        class_name: Class name.
        language: Source language.
    """

    masked: str
    class_name: str
    language: str


def _head(header: str) -> tuple[str, str]:
    """Locate a member's declaration part and its shape.

    Args:
        header: Member header.

    Returns:
        ``(declaration, shape)``: ``arrow`` for function-valued fields (behaviour),
        ``getter`` for C# expression-bodied properties, ``plain`` otherwise.
    """
    pre, init = _split_assign(header)
    arrow = header.find("=>")
    if init is not None and (arrow == -1 or len(pre) < arrow):
        is_function = "=>" in init or re.match(r"\s*(?:async\s+)?function\b", init)
        return pre, "arrow" if is_function else "plain"
    if arrow != -1:
        pre = header[:arrow]
        return pre, "plain" if "(" in pre else "getter"
    return pre, "plain"


def _classify(
    header: str, start: int, body: tuple[int, int] | None, scope: _Scope
) -> _Member | None:
    """Classify one class member from its (attribute-blanked) header and optional body.

    Args:
        header: Member header with attributes/annotations blanked.
        start: Absolute offset of the header.
        body: ``(open, close)`` brace offsets of its body, if any.
        scope: Enclosing class.

    Returns:
        The member, or ``None`` for nested types, initialiser tails, expression-bodied
        getters (neither state nor behaviour) and noise.
    """
    stripped = header.strip()
    pre, shape = _head(header)
    if (
        not stripped
        or stripped.startswith("=")
        or _TYPE_KEYWORDS & set(stripped.split())
        or shape == "getter"
    ):
        return None
    span = (start, body[1] + 1 if body else start + len(header))
    block = scope.masked[body[0] + 1 : body[1]] if body else None
    if shape == "arrow":
        named = _TRAILING_IDENT.search(pre)
        return _Member("method", named.group(1), start + named.start(1), span) if named else None
    if "(" in pre:
        return _callable(pre, start, span, block, scope.class_name)
    return _state(pre, start, span, block, scope.language)


def _state(
    pre: str, start: int, span: tuple[int, int], block: str | None, language: str
) -> _Member | None:
    """Classify a field (Java/TS/JS, C# fields) or a C# property.

    Args:
        pre: Declaration part of the header.
        start: Absolute offset of the header.
        span: Member span.
        block: Masked accessor block (C# properties), if any.
        language: Source language.

    Returns:
        The member, or ``None`` for static/const members and unparseable headers.
    """
    declared = _declared(pre, language)
    mods = _modifiers(pre)
    if declared is None or "static" in mods or "const" in mods:
        return None
    name, type_text, offset = declared
    plain = bool(_PLAIN_STRING_TYPE.fullmatch(type_text))
    if block is not None and language == "csharp":
        settable = bool(_PUBLIC_SET.search(block)) and not mods & {"private", "protected"}
        return _Member("property", name, start + offset, span, settable, plain)
    if language in {"typescript", "javascript"}:
        settable = not (mods & {"readonly", "private", "protected"} or name.startswith("#"))
    else:
        settable = "public" in mods and not mods & {"readonly", "final"}
    return _Member("field", name, start + offset, span, settable, plain)


def _callable(
    pre: str, start: int, span: tuple[int, int], block: str | None, class_name: str
) -> _Member | None:
    """Classify a member with a parameter list (method, constructor or accessor).

    Args:
        pre: Header part before the initialiser.
        start: Absolute offset of the header.
        span: Member span.
        block: Masked body, if any.
        class_name: Enclosing class name.

    Returns:
        The member, or ``None`` when no name is found.
    """
    found = _callable_name(pre)
    if found is None:
        return None
    name, offset = found
    absolute = start + offset
    before = pre[:offset]
    trivial = block is not None and block.count(";") <= 1 and not _FLOW.search(block)
    hidden = bool(re.search(r"\b(?:private|protected)\b", before))
    if name in {class_name, "constructor"}:
        return _Member("ctor", name, absolute, span)
    accessor = _TS_ACCESSOR.search(pre[: offset + len(name)])
    if accessor:
        is_set = accessor.group(1) == "set"
        return _Member(
            "setter" if is_set else "accessor", name, absolute, span, is_set and not hidden
        )
    if trivial and _JAVA_GETTER.match(name):
        return _Member("accessor", name, absolute, span)
    if trivial and _JAVA_SETTER.match(name):
        return _Member("setter", name, absolute, span, not hidden)
    return _Member("method", name, absolute, span)


def _members(scope: _Scope, body: tuple[int, int], pairs: Mapping[int, int]) -> list[_Member]:
    """Split a class body into members (fields end at ``;``, blocks at their ``}``).

    Braces inside parentheses (annotation arrays, lambdas in arguments) do not end a
    member header.

    Args:
        scope: The class.
        body: ``(open, close)`` brace offsets of the class body.
        pairs: Brace pairs of the file.

    Returns:
        Members in source order.
    """
    masked = scope.masked
    members: list[_Member] = []
    head = body[0] + 1
    depth = 0
    pos = head
    while True:
        match = _SCAN.search(masked, pos, body[1])
        if match is None:
            break
        char, index = match.group(), match.start()
        pos = index + 1
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "{":
            close = min(pairs.get(index, body[1]), body[1])
            if depth == 0:
                header = _BLANKABLE.sub(lambda m: _blank(m.group()), masked[head:index])
                member = _classify(header, head, (index, close), scope)
                members.extend([member] if member else [])
                head = close + 1
            pos = close + 1
        elif char == ";" and depth == 0:
            header = _BLANKABLE.sub(lambda m: _blank(m.group()), masked[head:index])
            member = _classify(header, head, None, scope)
            members.extend([member] if member else [])
            head = index + 1
    return members


def _clike_bindings(text: str) -> dict[str, set[str]]:
    """Infer candidate classes of variables in a C-like method.

    Args:
        text: Masked header and body of one method.

    Returns:
        Variable name to candidate class names.
    """
    env: dict[str, set[str]] = defaultdict(set)
    for type_name, var in _TYPED_DECL.findall(text):
        env[var].add(type_name)
    for var, type_name in _TS_TYPED.findall(text):
        env[var].add(type_name)
    for var, type_name in _NEW_BINDING.findall(text):
        env[var].add(type_name)
    return env


def _clike_mutations(text: str, unit: str) -> list[Mutation]:
    """Find writes to other objects' members in one service method.

    Args:
        text: Masked header and body of the method.
        unit: Service class name.

    Returns:
        Mutations (one per write).
    """
    env = _clike_bindings(text)
    found: list[Mutation] = []
    for regex in (_MEMBER_WRITE, _SETTER_CALL):
        for var in regex.findall(text):
            if var not in _SELF_NAMES:
                found.append(Mutation(CLIKE, frozenset({*env.get(var, set()), _pascal(var)}), unit))
    return found


def _clike_repositories(text: str) -> tuple[str, ...]:
    """Find the distinct repositories a C-like method writes to.

    Args:
        text: Masked method body.

    Returns:
        Sorted repository names without leading underscores.
    """
    return tuple(sorted({r.strip("_") for r in _REPO_CALL.findall(text) if _is_repository(r)}))


@dataclass(frozen=True)
class _Source:
    """One C-like file being scanned.

    Attributes:
        path: Repository-relative path.
        text: Original text (evidence).
        masked: Masked text (analysis).
        line_of: Offset-to-line function.
    """

    path: str
    text: str
    masked: str
    line_of: Callable[[int], int]

    def evidence(self, offset: int) -> tuple[int, str]:
        """Return the line and redacted evidence at an offset.

        Args:
            offset: Absolute offset.

        Returns:
            ``(line, evidence)``.
        """
        line = self.line_of(offset)
        return line, safe_evidence(line_text(self.text, line))

    def method(self, qualname: str, member: _Member) -> Method:
        """Measure one method body.

        Args:
            qualname: ``Class.method`` or function name.
            member: The member (its span covers header and body).

        Returns:
            The method facts.
        """
        body = self.masked[member.span[0] : member.span[1]]
        line, evidence = self.evidence(member.offset)
        conditionals = len(_CONDITIONAL.findall(body))
        return Method(self.path, line, qualname, conditionals, _clike_repositories(body), evidence)


def _type_declarations(
    src: _Source, braces: Mapping[int, int]
) -> Iterator[tuple[str, str, int, tuple[int, int] | None, bool]]:
    """Yield ``(kind, name, name offset, body, entity marker)`` for each type declaration.

    Args:
        src: File being scanned.
        braces: Brace pairs.

    Yields:
        Declarations in source order.
    """
    masked = src.masked
    for match in _TYPE_DECL.finditer(masked):
        name = match.group(3)
        if name in _TYPE_KEYWORDS or name in {"extends", "implements"}:
            continue
        kind = "record" if match.group(1) else match.group(2)
        opener = _BODY_START.search(masked, match.end())
        body = None
        if opener is not None and opener.group() == "{":
            body = (opener.start(), braces.get(opener.start(), len(masked)))
        head_end = opener.start() if opener else len(masked)
        lead = masked[max(0, match.start() - 300) : match.start()]
        lead = lead[max(lead.rfind("}"), lead.rfind(";")) + 1 :]
        marker = bool(_ENTITY_BASE.search(masked[match.end() : head_end])) or "@Entity" in lead
        yield kind, name, match.start(3), body, marker


def clike_facts(path: str, text: str, language: str) -> FileFacts:
    """Extract domain-model facts from Java, C#, TypeScript or JavaScript (regex-lite).

    Args:
        path: Repository-relative path.
        text: Source text.
        language: ``java``, ``csharp``, ``typescript`` or ``javascript``.

    Returns:
        The file's facts.
    """
    masked = mask_code(text)
    src = _Source(path, text, masked, line_index(masked))
    braces = _pairs(masked, "{", "}")
    domain_path = is_domain_path(path)
    classes: list[ClassInfo] = []
    mutations: list[Mutation] = []
    methods: list[Method] = []
    for kind, name, offset, body, marker in _type_declarations(src, braces):
        if kind in {"interface", "enum"}:
            continue
        members = _members(_Scope(masked, name, language), body, braces) if body else []
        behaviours = [m for m in members if m.kind == "method"]
        callables = [m for m in members if m.kind in {"method", "ctor", "accessor", "setter"}]
        methods.extend(src.method(f"{name}.{m.name}", m) for m in callables if m.span[1] > m.offset)
        if _service_like_class(name):
            for member in behaviours:
                mutations.extend(_clike_mutations(masked[member.span[0] : member.span[1]], name))
        fields = tuple(
            FieldInfo(
                m.name, *src.evidence(m.offset)[:1], m.plain_string, src.evidence(m.offset)[1]
            )
            for m in members
            if m.kind in {"field", "property"}
        )
        line, evidence = src.evidence(offset)
        classes.append(
            ClassInfo(
                name=name,
                path=path,
                line=line,
                family=CLIKE,
                fields=fields,
                has_behaviour=bool(behaviours),
                mutable=kind == "class" and any(m.mutable for m in members),
                domain=(domain_path or marker) and not _excluded_name(name),
                evidence=evidence,
            )
        )
    if language in {"typescript", "javascript"}:
        methods.extend(_functions(src, braces))
    return FileFacts(tuple(classes), tuple(mutations), tuple(methods))


def _functions(src: _Source, braces: Mapping[int, int]) -> Iterator[Method]:
    """Measure ``function name(...) {...}`` declarations (TypeScript/JavaScript).

    Args:
        src: File being scanned.
        braces: Brace pairs.

    Yields:
        One method per declaration with a body.
    """
    parens = _pairs(src.masked, "(", ")")
    for match in _FUNCTION.finditer(src.masked):
        close = parens.get(match.end() - 1)
        opener = _BODY_START.search(src.masked, close) if close is not None else None
        if opener is None or opener.group() != "{":
            continue
        end = braces.get(opener.start(), len(src.masked))
        member = _Member("method", match.group(1), match.start(1), (match.start(), end))
        yield src.method(match.group(1), member)


_EXTRACTORS: Mapping[str, Callable[[str, str], FileFacts]] = MappingProxyType(
    {
        "python": python_facts,
        "java": partial(clike_facts, language="java"),
        "csharp": partial(clike_facts, language="csharp"),
        "typescript": partial(clike_facts, language="typescript"),
        "javascript": partial(clike_facts, language="javascript"),
    }
)
"""Extraction Strategy per language (Registry)."""

# --------------------------------------------------------------------------- complexity


@dataclass(frozen=True)
class ComplexityIndex:
    """Resolves a file's module complexity (``crud``, ``complicated``, ``complex``).

    Sources, most explicit first: modules declared in ``.pragmatic-arch.json``, the
    facts' module map, then bounded contexts of the docs' ``domain`` block matched by
    module or folder name.

    Attributes:
        declared: Modules declared in configuration.
        discovered: Module map from ``ctx.facts``.
        by_module: Module name to complexity (configuration wins).
        by_context: Normalised context name to complexity.
    """

    declared: ModuleMap
    discovered: ModuleMap
    by_module: Mapping[str, str]
    by_context: Mapping[str, str]

    def of(self, path: str) -> str | None:
        """Return the complexity of the module owning a path.

        Args:
            path: Repository-relative path.

        Returns:
            The complexity, or ``None`` when unknown.
        """
        for modules in (self.declared, self.discovered):
            name = modules.module_of(path)
            if name is not None:
                found = self.by_module.get(name) or self.by_context.get(_norm(name))
                if found:
                    return found
        for segment in reversed(path.split("/")[:-1]):
            found = self.by_context.get(_norm(segment))
            if found:
                return found
        return None


def _domain_documents(snap: RepoSnapshot, docs_dir: str) -> Iterator[Mapping[str, object]]:
    """Yield the ``domain`` data of architecture docs (Markdown blocks, context-map.json).

    Args:
        snap: Snapshot.
        docs_dir: Artifacts directory.

    Yields:
        Decoded domain objects in path order.
    """
    prefix = docs_dir.strip("/") + "/"
    for file in snap.files:
        if not file.path.startswith(prefix):
            continue
        if file.path.rsplit("/", 1)[-1] == CONTEXT_MAP_FILENAME:
            try:
                data = json.loads(snap.read(file.path))
            except ValueError:
                continue
            if isinstance(data, dict):
                yield data
        elif file.language == "markdown":
            for block in parse_blocks(snap.read(file.path), path=file.path):
                if block.kind == "domain" and block.data is not None:
                    yield block.data


def _context_complexities(documents: Iterable[Mapping[str, object]]) -> dict[str, str]:
    """Map normalised bounded-context names to their declared complexity.

    Args:
        documents: Domain objects (``contexts: [{name, complexity}]``).

    Returns:
        First declaration wins; invalid entries are ignored.
    """
    found: dict[str, str] = {}
    for data in documents:
        contexts = data.get("contexts")
        for item in contexts if isinstance(contexts, list) else ():
            if not isinstance(item, Mapping):
                continue
            name, level = item.get("name"), item.get("complexity")
            if isinstance(name, str) and level in COMPLEXITIES and _norm(name):
                found.setdefault(_norm(name), str(level))
    return found


def complexity_index(snap: RepoSnapshot, cfg: Config, ctx: Context) -> ComplexityIndex:
    """Build the complexity resolver for one review.

    Args:
        snap: Snapshot (docs are read from it).
        cfg: Configuration.
        ctx: Context (``facts.module_map()``).

    Returns:
        The resolver.
    """
    declared = ModuleMap.from_config(cfg)
    discovered = ctx.facts.module_map()
    by_module = {**dict(discovered.complexity), **dict(declared.complexity)}
    by_context = _context_complexities(_domain_documents(snap, cfg.docs_dir))
    return ComplexityIndex(
        declared, discovered, MappingProxyType(by_module), MappingProxyType(by_context)
    )


# --------------------------------------------------------------------------- rules over facts


def _threshold(cfg: Config, key: str) -> float:
    """Resolve a threshold from configuration or this analyzer's defaults.

    Args:
        cfg: Configuration.
        key: Threshold name.

    Returns:
        The value.
    """
    return cfg.thresholds.get(key, THRESHOLDS[key])


def _anemic(
    facts: Sequence[FileFacts], cfg: Config, complexity: ComplexityIndex
) -> Iterator[Finding]:
    """DOM-ANEMIC: data-only entities changed by several services, in complex modules.

    Args:
        facts: All files' facts.
        cfg: Configuration.
        complexity: Module complexity resolver.

    Yields:
        Findings (INFO/low confidence when the complexity is unknown; none for CRUD).
    """
    mutators: dict[tuple[str, str], set[str]] = defaultdict(set)
    for file in facts:
        for mutation in file.mutations:
            for name in mutation.candidates:
                mutators[(mutation.family, name)].add(mutation.unit)
    needed = max(1, int(_threshold(cfg, "anemic_min_mutators")))
    for cls in (c for file in facts for c in file.classes if c.data_holder):
        units = sorted(mutators.get((cls.family, cls.name), set()) - {cls.name})
        level = complexity.of(cls.path)
        if len(units) < needed or level in {"crud", "complicated"}:
            continue
        shown = ", ".join(units[:3]) + (f" and {len(units) - 3} more" if len(units) > 3 else "")
        message = (
            f"{cls.name} only carries data ({len(cls.fields)} fields, no behaviour) while "
            f"{len(units)} services/handlers change its state: {shown}."
        )
        rule = ANEMIC
        if level is None:
            rule = _ANEMIC_UNKNOWN
            message += (
                " Module complexity is unknown: this matters only if the module is complex;"
                " CRUD modules are fine as Transaction Scripts."
            )
        yield rule.at(cls.path, cls.line, evidence=cls.evidence, key=cls.name, message=message)


def _complex_methods(facts: Sequence[FileFacts], cfg: Config) -> list[Finding]:
    """DOM-COMPLEX-METHOD: methods with more conditionals than ``max_conditionals``.

    Args:
        facts: All files' facts.
        cfg: Configuration.

    Returns:
        Findings.
    """
    limit = _threshold(cfg, "max_conditionals")
    return [
        COMPLEX_METHOD.at(
            m.path,
            m.line,
            evidence=m.evidence,
            key=m.qualname,
            message=f"{m.qualname} has {m.conditionals} conditionals (limit {limit:g}).",
        )
        for file in facts
        for m in file.methods
        if m.conditionals > limit
    ]


def _multi_aggregate(facts: Sequence[FileFacts], complexity: ComplexityIndex) -> Iterator[Finding]:
    """DOM-MULTI-AGGREGATE-TX: one use case saving two or more repositories.

    Args:
        facts: All files' facts.
        complexity: Module complexity resolver.

    Yields:
        Findings (MEDIUM in complex modules, LOW elsewhere, none for CRUD modules where
        a transaction script may legitimately write several tables).
    """
    for method in (m for file in facts for m in file.methods if len(m.repositories) >= 2):
        level = complexity.of(method.path)
        if level == "crud":
            continue
        yield MULTI_AGGREGATE_TX.at(
            method.path,
            method.line,
            evidence=method.evidence,
            key=method.qualname,
            message=(
                f"{method.qualname} saves {len(method.repositories)} repositories in one use "
                f"case ({', '.join(method.repositories)})."
            ),
            severity=Severity.MEDIUM if level == "complex" else Severity.LOW,
        )


def _primitive_sensitive(facts: Sequence[FileFacts]) -> Iterator[Finding]:
    """DOM-PRIMITIVE-SENSITIVE: ids, card/bank data or contact details as plain strings.

    Args:
        facts: All files' facts.

    Yields:
        Findings (LOW for ids and payment data, INFO for e-mail and phone).
    """
    for cls in (c for file in facts for c in file.classes if c.domain):
        for item in cls.fields:
            kind = _sensitive_kind(item.name) if item.plain_string else None
            if kind is None:
                continue
            what, severity = kind
            yield PRIMITIVE_SENSITIVE.at(
                cls.path,
                item.line,
                evidence=item.evidence,
                key=f"{cls.name}.{item.name}",
                message=f"{cls.name}.{item.name} stores {what} as a plain string.",
                severity=severity,
            )


def _metrics(
    facts: Sequence[FileFacts], complex_methods: int, partial_run: bool
) -> DomainModelMetrics:
    """Compute the analyzer's metrics.

    Args:
        facts: All files' facts.
        complex_methods: Number of methods over the conditional limit.
        partial_run: Whether the deadline stopped the scan.

    Returns:
        ``domain_classes``, ``anemic_ratio`` (data-only share of domain classes, ``None``
        without domain classes) and ``complex_methods``.
    """
    domain = [c for file in facts for c in file.classes if c.domain]
    holders = sum(1 for c in domain if c.data_holder)
    metrics: DomainModelMetrics = {
        "domain_classes": len(domain),
        "anemic_ratio": round(holders / len(domain), 3) if domain else None,
        "complex_methods": complex_methods,
    }
    if partial_run:
        metrics["partial"] = True
    return metrics


def _minified(text: str) -> bool:
    """Tell whether a file is minified or bundled (very long average line).

    Args:
        text: File content.

    Returns:
        ``True`` for files over 1 kB whose lines average more than 200 characters.
    """
    return len(text) > 1000 and len(text) / (text.count("\n") + 1) > 200


def _describe(path: str, exc: Exception) -> str:
    """Describe a file that could not be analysed.

    Args:
        path: File path.
        exc: The parse failure.

    Returns:
        One-line message.
    """
    line = getattr(exc, "lineno", None)
    where = f" line {line}" if line else ""
    return f"{path}: cannot parse{where} ({type(exc).__name__})"


def _capped(errors: Sequence[str]) -> list[str]:
    """Keep the first :data:`MAX_ERRORS` messages and summarise the rest.

    Args:
        errors: File-level messages.

    Returns:
        At most ``MAX_ERRORS + 1`` messages.
    """
    if len(errors) <= MAX_ERRORS:
        return list(errors)
    return [*errors[:MAX_ERRORS], f"{len(errors) - MAX_ERRORS} more file(s) could not be parsed"]


def analyze(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Run the domain-model analysis (Pipeline: extract per file → rules → metrics).

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context (facts, deadline).

    Returns:
        Findings sorted by path, line and rule id, plus metrics and non-fatal errors.
    """
    complexity = complexity_index(snap, cfg, ctx)
    facts: list[FileFacts] = []
    errors: list[str] = []
    partial_run = False
    for file in snap.files:
        extract = _EXTRACTORS.get(file.language)
        if extract is None or is_skipped_path(file.path):
            continue
        if ctx.expired():
            partial_run = True
            break
        text = snap.read(file.path)
        if _minified(text):
            continue
        try:
            facts.append(extract(file.path, text))
        except (SyntaxError, ValueError, RecursionError) as exc:
            errors.append(_describe(file.path, exc))
    complex_found = _complex_methods(facts, cfg)
    findings = [
        *_anemic(facts, cfg, complexity),
        *complex_found,
        *_multi_aggregate(facts, complexity),
        *_primitive_sensitive(facts),
    ]
    messages = _capped(errors)
    if partial_run:
        messages.append(f"deadline reached after {len(facts)} file(s); results are partial")
    return AnalyzerResult(
        NAME,
        sort_findings(findings),
        _metrics(facts, len(complex_found), partial_run),
        tuple(messages),
    )


ANALYZER = AnalyzerSpec(
    name=NAME,
    steps=(7,),
    rules=RULES,
    run=analyze,
    thresholds=THRESHOLDS,
)
"""The ``domain_model`` analyzer (Book Step 7, Stage 4 signals)."""

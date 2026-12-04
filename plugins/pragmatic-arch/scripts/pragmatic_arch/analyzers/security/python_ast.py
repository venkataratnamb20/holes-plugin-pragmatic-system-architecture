r"""Python AST detectors with a light, per-function taint model (Book Step 8).

The module is parsed once (warnings silenced, so Python 2 escapes never print) and every
node is filed under its enclosing function (module-level code forms one more scope).
Within a scope, *tainted* names are those assigned - directly or through other tainted
names - from request data (``request.args``, ``request.json``, ``request.files``...) plus
the route's path parameters that are not ``int``/``float``/``uuid`` converted; FastAPI
style handlers (``@app.get``) taint every plain parameter.

Detectors (Strategy registry :data:`DETECTORS`):

* SQL built with f-strings, ``+``, ``%`` or ``.format()`` passed to
  ``execute``/``raw``/``text`` (directly or through one variable);
* HTML assembled from request data and returned (reflected XSS);
* request-derived paths reaching ``open``/``send_file``/``os.remove``... without a
  sanitiser (``secure_filename``, ``realpath``, ``safe_join``...) in the function;
* routes taking an id that load data without any ownership check (IDOR heuristic: M when
  the handler knows the caller but only checks that someone is logged in, L otherwise);
* uploads read whole without ``MAX_CONTENT_LENGTH``; debug/internal routes without auth;
* logger calls carrying Tier-A identifiers or whole requests; ``app.run(debug=True)``;
* passwords hashed with fast hashes, Base64-encoded or compared in plaintext;
* template injection, unsafe ``yaml.load``, SSRF, shell commands and ``eval``.

When the text does not parse (Python 2, fragments written by a hook), a small set of
regex fallbacks keeps the high-precision checks alive.

Examples:
    >>> from pragmatic_arch.analyzers.security.source import make_source
    >>> src = make_source("a.py", 'cur.execute(f"SELECT * FROM t WHERE id = {x}")\n')
    >>> [h.rule_id for h in ast_hits(src, frozenset({SQLI}))]
    ['SEC-SQLI-001']
"""

from __future__ import annotations

import ast
import bisect
import re
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from types import MappingProxyType
from typing import Any, TypeGuard

from pragmatic_arch.analyzers.security.rules import RULES_BY_ID, is_sensitive_identifier
from pragmatic_arch.analyzers.security.source import MAX_LINE_CHARS, Hit, Precision, Source
from pragmatic_arch.core.model import Severity
from pragmatic_arch.core.textutil import tokens

SQLI = "SEC-SQLI-001"
REFLECTED_XSS = "SEC-XSS-008"
PATH = "SEC-PATH-001"
IDOR = "SEC-IDOR-001"
UPLOAD = "SEC-DOS-006"
OPS_ROUTE = "SEC-PUB-010"
LOG_SENSITIVE = "SEC-LOG-001"
LOG_REQUEST = "SEC-LOG-002"
DEBUG_RUN = "SEC-INFRA-010"
FAST_HASH = "SEC-PWD-001"
BASE64_PASSWORD = "SEC-PWD-003"  # noqa: S105 - a rule id, not a password
PLAIN_PASSWORD = "SEC-PWD-005"  # noqa: S105 - a rule id, not a password
SSTI = "SEC-OTHER-001"
UNSAFE_YAML = "SEC-OTHER-002"
SSRF = "SEC-OTHER-006"
SHELL = "SEC-OTHER-008"
EVAL = "SEC-OTHER-010"

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

_REQUEST_ATTRS = frozenset(
    {
        "args",
        "form",
        "values",
        "json",
        "data",
        "files",
        "headers",
        "cookies",
        "GET",
        "POST",
        "FILES",
        "query_params",
        "path_params",
        "query",
        "body",
        "get_json",
        "get_data",
        "params",
        "url",
        "path",
        "full_path",
        "base_url",
        "url_root",
        "query_string",
        "stream",
    }
)
_WHOLE_BODY = frozenset({"json", "form", "data", "body", "values", "get_json", "get_data"})
_REQUEST_NAMES = frozenset({"request", "req"})
_SAFE_CONVERTERS = frozenset({"int", "float", "uuid"})
_FASTAPI_VERBS = frozenset({"get", "post", "put", "patch", "delete", "api_route"})
_ROUTE_VERBS = frozenset({"route", *_FASTAPI_VERBS})
_NOT_INPUT_PARAMS = frozenset({"self", "cls", "request", "db", "session", "background_tasks"})
_ROUTE_PARAM = re.compile(r"<(?:(\w+):)?(\w+)>|\{(\w+)(?::[^}]*)?\}")
_SQL_KEYWORD = re.compile(
    r"\b(?:select|insert|update|delete|where|from|order\s+by|values|drop|create|alter"
    r"|truncate|exec|union|set)\b",
    re.IGNORECASE,
)
_SQL_STATEMENT = re.compile(
    r"\b(?:select|insert|update|delete|drop|create|alter|truncate|exec)\b", re.IGNORECASE
)
_HTML_TAG = re.compile(r"<[a-zA-Z/!]")
_SQL_SINKS = frozenset(
    {"execute", "executemany", "executescript", "raw", "extra", "read_sql", "read_sql_query"}
)
_CONSTANT_NAME = re.compile(r"_*[A-Z][A-Z0-9_]*")
"""Naming convention of constants (``MODULE_SCHEMAS``, ``self._INVOICES``)."""
_SAFE_SQL_CALLS = frozenset(
    {
        "int",
        "float",
        "bool",
        "len",
        "quote_ident",
        "quote_identifier",
        "quote_name",
        "escape_identifier",
        "Identifier",
        "Literal",
        "Placeholder",
    }
)
"""Calls whose result cannot carry injected SQL (numbers, quoted identifiers)."""
_TRANSPARENT_CALLS = frozenset({"str", "join", "format", "upper", "lower", "strip"})
"""Calls that are constant when their receiver and arguments are."""
_CONSTANT_DEPTH = 8
"""How many local assignments deep a constant is followed (deeper chains count as dynamic)."""
_PATH_SINKS = frozenset(
    {
        "open",
        "io.open",
        "codecs.open",
        "send_file",
        "flask.send_file",
        "FileResponse",
        "os.remove",
        "os.unlink",
        "os.rmdir",
        "shutil.rmtree",
        "shutil.copy",
        "shutil.copyfile",
        "shutil.copy2",
        "shutil.move",
    }
)
_PATH_METHODS = frozenset(
    {"read_text", "read_bytes", "write_text", "write_bytes", "unlink", "open"}
)
_SANITIZERS = frozenset(
    {
        "realpath",
        "abspath",
        "resolve",
        "is_relative_to",
        "commonpath",
        "safe_join",
        "secure_filename",
        "basename",
        "normpath",
    }
)
_ID_WORDS = frozenset({"id", "pk", "uuid"})
_PRINCIPAL_WORDS = frozenset(
    {"owner", "user", "tenant", "customer", "account", "org", "company", "principal", "member"}
)
_PRINCIPAL_NAMES = frozenset({"current_user", "session", "g"})
_OWNERSHIP_CALLS = (
    "authoriz",
    "permission",
    "can_access",
    "check_access",
    "has_perm",
    "has_access",
    "ensure_owner",
    "verify_owner",
    "check_owner",
    "is_owner",
    "owns",
    "policy",
)
_OWNERSHIP_SQL = ("owner_id", "user_id", "tenant_id", "customer_id", "account_id", "org_id")
_OPS_PATH = re.compile(
    r"^/(?:debug|internal|admin|_debug|actuator|metrics|_internal|ops|console|env|config"
    r"|phpinfo|management)(?:/|$|<|\{)"
)
_CRITICAL_OPS = ("debug", "config", "env", "console")
_AUTH_HINTS = (
    "login",
    "auth",
    "permission",
    "role",
    "admin_required",
    "jwt",
    "token",
    "require",
    "protect",
    "staff",
    "superuser",
    "api_key",
    "apikey",
    "verify",
    "session",
    "current_user",
    "compare_digest",
)
_LOG_METHODS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
)
_LOGGER_NAMES = frozenset({"logging", "log", "logger", "_log", "_logger"})
_FAST_HASHES = frozenset({"md5", "sha1", "sha224", "sha256", "sha384", "sha512"})
_B64 = frozenset(
    {"b64encode", "urlsafe_b64encode", "standard_b64encode", "encodebytes", "b32encode"}
)
_PASSWORD_WORDS = frozenset({"password", "passwd", "pwd", "passphrase"})
_NOT_PLAIN = frozenset(
    {"hash", "hashed", "digest", "confirm", "confirmation", "repeat", "again", "length", "len"}
)
_CONFIRMATION = frozenset({"confirm", "confirmation", "repeat", "again", "retype", "2"})
_HASH_CALL = ("hash", "digest", "crypt", "encode", "check_password", "make_password", "verify")
_LOOKUP_CALLS = frozenset(
    {
        "filter_by",
        "filter",
        "get",
        "get_or_none",
        "find_one",
        "find",
        "where",
        "first",
        "one",
        "select",
        "exists",
        "get_object_or_404",
    }
)
_SSRF_PREFIXES = ("requests.", "httpx.", "urllib.request.", "aiohttp.")
_SHELL_FUNCS = frozenset(
    {
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.check_output",
        "subprocess.Popen",
        "subprocess.getoutput",
        "subprocess.getstatusoutput",
    }
)
_SYSTEM_FUNCS = frozenset({"os.system", "os.popen"})


def dotted(node: ast.AST) -> str:
    """Render a call target as a dotted name (``?`` stands for a computed base).

    Args:
        node: Expression (usually ``Call.func``).

    Returns:
        Names such as ``request.args.get`` or ``?.cursor.execute``.

    Examples:
        >>> dotted(ast.parse("a.b.c", mode="eval").body)
        'a.b.c'
    """
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "?")
    return ".".join(reversed(parts))


def _last(name: str) -> str:
    """Return the last segment of a dotted name.

    Args:
        name: Dotted name.

    Returns:
        The final attribute.
    """
    return name.rsplit(".", 1)[-1]


def _str_value(node: ast.AST | None) -> str | None:
    """Return the value of a string literal.

    Args:
        node: Expression or ``None``.

    Returns:
        The string, or ``None`` when ``node`` is not a string constant.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_constant(node: ast.AST) -> bool:
    """Tell whether an expression is a literal (or a tuple/list of literals).

    Args:
        node: Expression.

    Returns:
        ``True`` for constants and literal collections.
    """
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(_is_constant(e) for e in node.elts)
    return isinstance(node, ast.JoinedStr) and _dynamic_part(node) is None


def _strings(node: ast.AST) -> Iterator[str]:
    """Yield every string literal inside an expression.

    Args:
        node: Expression.

    Yields:
        String constants.
    """
    for child in ast.walk(node):
        text = _str_value(child)
        if text is not None:
            yield text


def _identifiers(node: ast.AST) -> Iterator[str]:
    """Yield the identifiers an expression reads (names, attributes, string keys).

    String literals are skipped (they are labels), except subscript and dict keys.

    Args:
        node: Expression.

    Yields:
        Identifier-like strings.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            yield child.id
        elif isinstance(child, ast.Attribute):
            yield child.attr
        elif isinstance(child, ast.Subscript):
            key = _str_value(child.slice)
            if key is not None:
                yield key
        elif isinstance(child, ast.keyword) and child.arg:
            yield child.arg
        elif isinstance(child, ast.Dict):
            yield from (k for k in map(_str_value, child.keys) if k is not None)


def _flatten_add(node: ast.AST) -> list[ast.AST]:
    """Flatten a chain of ``+`` into its operands.

    Iterative on purpose: generated code can concatenate thousands of operands, which
    would overflow the interpreter stack with a recursive walk.

    Args:
        node: Expression.

    Returns:
        Operands left to right.

    Examples:
        >>> [ast.unparse(o) for o in _flatten_add(ast.parse("'a' + b + (c + d)").body[0].value)]
        ["'a'", 'b', 'c', 'd']
    """
    operands: list[ast.AST] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Add):
            stack.extend((current.right, current.left))
        else:
            operands.append(current)
    return operands


def _stringy(node: ast.AST) -> bool:
    """Tell whether an operand is a string literal or an f-string.

    Args:
        node: Expression.

    Returns:
        ``True`` for ``"..."`` and ``f"..."``.
    """
    return _str_value(node) is not None or isinstance(node, ast.JoinedStr)


def _dynamic_part(
    node: ast.AST, constant: Callable[[ast.AST], bool] = _is_constant
) -> ast.AST | None:
    """Find the non-constant piece of a string built by formatting or concatenation.

    Args:
        node: Expression.
        constant: Tells which pieces are constant (default: literals only).

    Returns:
        The first interpolated/concatenated non-constant node, or ``None``.

    Examples:
        >>> query = ast.parse("f'SELECT {TABLE} WHERE {x}'").body[0].value
        >>> ast.unparse(_dynamic_part(query))
        '{TABLE}'
        >>> upper = lambda node: isinstance(node, ast.Name) and node.id.isupper()
        >>> ast.unparse(_dynamic_part(query, upper))
        '{x}'
    """
    if isinstance(node, ast.JoinedStr):
        return next(
            (v for v in node.values if isinstance(v, ast.FormattedValue) and not constant(v.value)),
            None,
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return node.right if _stringy(node.left) and not constant(node.right) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        operands = _flatten_add(node)
        if not any(_stringy(o) for o in operands):
            return None
        return next((o for o in operands if not constant(o)), None)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
        and _str_value(node.func.value) is not None
    ):
        values = [*node.args, *(k.value for k in node.keywords)]
        return node if any(not constant(v) for v in values) else None
    return None


def _binop_parts(node: ast.BinOp) -> list[ast.AST]:
    """Pieces of a binary operation (``"?" * n`` and ``["?"] * n`` are constant).

    Args:
        node: Binary operation.

    Returns:
        ``[]`` for repeated literals, otherwise both operands.
    """
    repeated = isinstance(node.op, ast.Mult) and (
        _stringy(node.left) or isinstance(node.left, (ast.List, ast.Tuple))
    )
    return [] if repeated else [node.left, node.right]


def _call_parts(node: ast.Call) -> list[ast.AST] | None:
    """Pieces of a call: none for safe calls, receiver and arguments for transparent ones.

    Args:
        node: Call.

    Returns:
        ``[]`` for :data:`_SAFE_SQL_CALLS`, the pieces of :data:`_TRANSPARENT_CALLS`,
        ``None`` (dynamic) for any other call.
    """
    name = _last(dotted(node.func))
    if name in _SAFE_SQL_CALLS:
        return []
    if name not in _TRANSPARENT_CALLS:
        return None
    receiver = [node.func.value] if isinstance(node.func, ast.Attribute) else []
    return [*receiver, *node.args, *(k.value for k in node.keywords)]


def _comprehension_parts(node: ast.GeneratorExp | ast.ListComp | ast.SetComp) -> list[ast.AST]:
    """Pieces of a comprehension (its iterables matter only when the element uses them).

    Args:
        node: Comprehension.

    Returns:
        The element, plus the iterables when the element reads a loop variable.
    """
    names = _comprehension_names(node)
    uses = any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(node.elt))
    return [node.elt, *(g.iter for g in node.generators)] if uses else [node.elt]


_PARTS: Mapping[type[ast.AST], Callable[[Any], list[ast.AST] | None]] = MappingProxyType(
    {
        ast.JoinedStr: lambda n: list(n.values),
        ast.FormattedValue: lambda n: [n.value],
        ast.BinOp: _binop_parts,
        ast.Tuple: lambda n: list(n.elts),
        ast.List: lambda n: list(n.elts),
        ast.Set: lambda n: list(n.elts),
        ast.IfExp: lambda n: [n.body, n.orelse],
        ast.Subscript: lambda n: [n.value],
        ast.Call: _call_parts,
        ast.GeneratorExp: _comprehension_parts,
        ast.ListComp: _comprehension_parts,
        ast.SetComp: _comprehension_parts,
    }
)
"""How each composite expression splits into the pieces that decide constancy."""


def _constant_parts(node: ast.AST) -> list[ast.AST] | None:
    """Split an expression into the pieces that decide whether it is constant.

    Args:
        node: Expression.

    Returns:
        ``[]`` when the node is constant whatever its operands (``"?" * n``, ``int(x)``),
        the pieces to check for composite nodes, or ``None`` for a leaf.

    Examples:
        >>> [ast.unparse(p) for p in _constant_parts(ast.parse("A if c else b").body[0].value)]
        ['A', 'b']
    """
    split = _PARTS.get(type(node))
    return None if split is None else split(node)


def _comprehension_names(node: ast.AST) -> frozenset[str]:
    """Return the loop variables a comprehension binds.

    Args:
        node: Expression.

    Returns:
        Names bound by its ``for`` clauses (empty for other nodes).
    """
    if not isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
        return frozenset()
    return frozenset(
        n.id for g in node.generators for n in ast.walk(g.target) if isinstance(n, ast.Name)
    )


def _request_attr(node: ast.AST) -> str | None:
    """Return the request attribute an expression reads (``args``, ``json``...).

    Args:
        node: Expression node.

    Returns:
        The attribute name, or ``None`` when ``node`` is not ``request.<attr>``.
    """
    if not isinstance(node, ast.Attribute) or node.attr not in _REQUEST_ATTRS:
        return None
    base = node.value
    name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
    return node.attr if name in _REQUEST_NAMES else None


def _reads_request(node: ast.AST) -> bool:
    """Tell whether an expression reads request data directly.

    Args:
        node: Expression.

    Returns:
        ``True`` when a ``request.<attr>`` node occurs inside it.
    """
    return any(_request_attr(child) for child in ast.walk(node))


def _request_attr_in(node: ast.AST, attr: str) -> bool:
    """Tell whether an expression reads ``request.<attr>``.

    Args:
        node: Expression.
        attr: Request attribute.

    Returns:
        ``True`` when it does.
    """
    return any(_request_attr(child) == attr for child in ast.walk(node))


def _whole_request(node: ast.AST) -> str | None:
    """Tell whether an expression *is* a whole request body/headers object.

    Args:
        node: Expression.

    Returns:
        ``"headers"`` (headers or cookies), ``"body"`` or ``None``.
    """
    target = node.func if isinstance(node, ast.Call) else node
    attr = _request_attr(target)
    if attr in {"headers", "cookies"}:
        return "headers"
    return "body" if attr in _WHOLE_BODY else None


@dataclass(frozen=True)
class Route:
    """Route metadata read from a handler's decorators.

    Attributes:
        path: Route path literal.
        line: Line of the route decorator.
        params: Path parameter name to converter (``""`` when none).
        fastapi: ``True`` for ``@x.get(...)`` style decorators.
    """

    path: str
    line: int
    params: Mapping[str, str]
    fastapi: bool


def route_of(func: FunctionNode) -> Route | None:
    """Read the first route decorator of a function.

    Args:
        func: Function definition.

    Returns:
        The route, or ``None`` when the function is not a route handler.
    """
    for decorator in func.decorator_list:
        if not isinstance(decorator, ast.Call) or not decorator.args:
            continue
        verb = _last(dotted(decorator.func))
        path = _str_value(decorator.args[0])
        if verb not in _ROUTE_VERBS or path is None:
            continue
        params = {m[2] or m[3]: m[1] or "" for m in _ROUTE_PARAM.finditer(path)}
        return Route(path, decorator.lineno, MappingProxyType(params), verb in _FASTAPI_VERBS)
    return None


@dataclass
class _Bucket:
    """Mutable accumulator used while filing nodes under their scope."""

    calls: list[ast.Call] = field(default_factory=list)
    returns: list[ast.Return] = field(default_factory=list)
    compares: list[ast.Compare] = field(default_factory=list)
    assigns: dict[str, list[ast.AST]] = field(default_factory=dict)


def _record_assignment(bucket: _Bucket, targets: Iterable[ast.AST], value: ast.AST) -> None:
    """File ``target = value`` (tuple targets pair up when the value is a tuple).

    Args:
        bucket: Scope accumulator.
        targets: Assignment targets.
        value: Assigned expression.
    """
    for target in targets:
        if isinstance(target, ast.Name):
            bucket.assigns.setdefault(target.id, []).append(value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            paired = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(
                target.elts
            )
            for index, element in enumerate(target.elts):
                part = value.elts[index] if paired else value  # type: ignore[attr-defined]
                _record_assignment(bucket, [element], part)


def _record(bucket: _Bucket, node: ast.AST) -> None:
    """File one node into its scope's accumulator.

    Args:
        bucket: Scope accumulator.
        node: Any AST node.
    """
    kind = type(node)
    if kind is ast.Call:
        bucket.calls.append(node)  # type: ignore[arg-type]
    elif kind is ast.Return:
        bucket.returns.append(node)  # type: ignore[arg-type]
    elif kind is ast.Compare:
        bucket.compares.append(node)  # type: ignore[arg-type]
    elif kind is ast.Assign:
        _record_assignment(bucket, node.targets, node.value)  # type: ignore[attr-defined]
    elif kind in _TARGETED and node.value is not None:  # type: ignore[attr-defined]
        _record_assignment(bucket, [node.target], node.value)  # type: ignore[attr-defined]
    elif kind in _LOOPS:
        _record_assignment(bucket, [node.target], node.iter)  # type: ignore[attr-defined]


_TARGETED = frozenset({ast.AnnAssign, ast.AugAssign, ast.NamedExpr})
_LOOPS = frozenset({ast.For, ast.AsyncFor})


@dataclass(frozen=True)
class Scope:
    """Everything detectors need about one function (or the module body).

    Attributes:
        node: The function definition, or ``None`` for module-level code.
        calls: Calls made in the scope.
        returns: Return statements.
        compares: Comparisons.
        assigns: Name to assigned expressions.
        route: Route metadata when the function is a handler.
    """

    node: FunctionNode | None
    calls: tuple[ast.Call, ...]
    returns: tuple[ast.Return, ...]
    compares: tuple[ast.Compare, ...]
    assigns: Mapping[str, tuple[ast.AST, ...]]
    route: Route | None

    @cached_property
    def tainted(self) -> frozenset[str]:
        """Names holding request-derived data (fixed point over the assignments).

        Returns:
            Tainted names.
        """
        found = set(self._input_params())
        changed = True
        while changed:
            changed = False
            for name, values in self.assigns.items():
                if name not in found and any(_mentions(v, found) for v in values):
                    found.add(name)
                    changed = True
        return frozenset(found)

    @cached_property
    def identifiers(self) -> frozenset[str]:
        """Every name and attribute the function reads (module scope: none).

        Returns:
            Identifiers.
        """
        if self.node is None:
            return frozenset()
        return frozenset(
            n.id if isinstance(n, ast.Name) else n.attr
            for n in ast.walk(self.node)
            if isinstance(n, (ast.Name, ast.Attribute))
        )

    @cached_property
    def strings(self) -> tuple[str, ...]:
        """Lowercased string literals of the function, truncated (module scope: none).

        Returns:
            Strings.
        """
        if self.node is None:
            return ()
        return tuple(t.lower()[:500] for t in _strings(self.node))

    @cached_property
    def whole_bodies(self) -> frozenset[str]:
        """Names assigned a whole request body (``content = request.json``).

        Returns:
            Names.
        """
        return frozenset(
            name
            for name, values in self.assigns.items()
            if any(_whole_request(v) == "body" for v in values)
        )

    @cached_property
    def has_sanitizer(self) -> bool:
        """Tell whether the scope calls a path sanitiser.

        Returns:
            ``True`` when ``secure_filename``/``realpath``/... is called.
        """
        return any(_last(dotted(c.func)) in _SANITIZERS for c in self.calls)

    @cached_property
    def parameters(self) -> frozenset[str]:
        """Every parameter name of the function (module scope: none).

        Returns:
            Parameter names, ``*args``/``**kwargs`` included.
        """
        if self.node is None:
            return frozenset()
        arguments = self.node.args
        named = (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
        rest = tuple(a for a in (arguments.vararg, arguments.kwarg) if a is not None)
        return frozenset(a.arg for a in (*named, *rest))

    @cached_property
    def _constant_memo(self) -> dict[str, bool]:
        """Memo of :meth:`constant_name`, filled lazily.

        Returns:
            Name to verdict.
        """
        return {}

    def constant_name(self, name: str, depth: int = 0) -> bool:
        """Tell whether a name only ever holds a constant.

        Constants are UPPER_CASE names and local names bound only to constant values
        (loop variables over constants included); parameters never are.

        Args:
            name: Identifier read in this scope.
            depth: Assignments already followed (stops at :data:`_CONSTANT_DEPTH`).

        Returns:
            ``True`` when every value the name can hold is constant.
        """
        if name in self.parameters:
            return False
        if _CONSTANT_NAME.fullmatch(name):
            return True
        memo = self._constant_memo
        if name in memo:
            return memo[name]
        if depth >= _CONSTANT_DEPTH:
            return False
        values = self.assigns.get(name, ())
        memo[name] = False  # a cycle is not a constant
        memo[name] = bool(values) and all(self.constant_value(v, depth + 1) for v in values)
        return memo[name]

    def constant_value(self, node: ast.AST, depth: int = 0) -> bool:
        """Tell whether an expression only combines constants (iterative walk).

        Args:
            node: Expression.
            depth: Assignments already followed.

        Returns:
            ``True`` for literals, constant names and attributes (``self._TABLE``), safe
            calls (``int(x)``, ``quote_ident(x)``, ``"?" * n``) and combinations of them.
        """
        stack: list[tuple[ast.AST, frozenset[str]]] = [(node, frozenset())]
        while stack:
            current, bound = stack.pop()
            parts = _constant_parts(current)
            if parts is not None:
                inner = bound | _comprehension_names(current)
                stack.extend((part, inner) for part in parts)
            elif isinstance(current, ast.Name):
                if current.id not in bound and not self.constant_name(current.id, depth):
                    return False
            elif isinstance(current, ast.Attribute):
                if not _CONSTANT_NAME.fullmatch(current.attr):
                    return False
            elif not isinstance(current, ast.Constant):
                return False
        return True

    def _input_params(self) -> Iterator[str]:
        """Yield the function parameters that carry user input.

        Yields:
            Parameter names.
        """
        if self.node is None or self.route is None:
            return
        arguments = self.node.args
        for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
            converter = self.route.params.get(arg.arg)
            if converter is not None:
                if converter not in _SAFE_CONVERTERS:
                    yield arg.arg
            elif self.route.fastapi and arg.arg not in _NOT_INPUT_PARAMS:
                yield arg.arg

    def mentions_input(self, node: ast.AST) -> bool:
        """Tell whether an expression carries request-derived data.

        Args:
            node: Expression.

        Returns:
            ``True`` when it reads the request or a tainted name.
        """
        return _mentions(node, self.tainted)


def _mentions(node: ast.AST, tainted: Iterable[str]) -> bool:
    """Tell whether an expression reads request data or one of the given names.

    Args:
        node: Expression.
        tainted: Names known to be tainted.

    Returns:
        ``True`` when it does.
    """
    names = frozenset(tainted)
    return any(
        _request_attr(child) or (isinstance(child, ast.Name) and child.id in names)
        for child in ast.walk(node)
    )


def _touches(func: FunctionNode, relevant: list[int]) -> bool:
    """Tell whether a function's lines (decorators included) contain a relevant line.

    Args:
        func: Function definition.
        relevant: Sorted relevant line numbers.

    Returns:
        ``True`` when one of them lies within the function.
    """
    start = min([d.lineno for d in func.decorator_list] + [func.lineno])
    end = func.end_lineno or func.lineno
    index = bisect.bisect_left(relevant, start)
    return index < len(relevant) and relevant[index] <= end


_LEAVES = (
    ast.Name,
    ast.Constant,
    ast.expr_context,
    ast.operator,
    ast.unaryop,
    ast.cmpop,
    ast.boolop,
    ast.alias,
)
"""Node types the scope walk skips: they have no children and file nothing."""


def _walked(value: object) -> TypeGuard[ast.AST]:
    """Tell whether the scope walk descends into a field value.

    Args:
        value: A node field (node, list item, identifier string or ``None``).

    Returns:
        ``True`` for AST nodes other than :data:`_LEAVES`.
    """
    return isinstance(value, ast.AST) and not isinstance(value, _LEAVES)


def build_scopes(tree: ast.Module, relevant: list[int] | None = None) -> tuple[Scope, ...]:
    """File every node of a module under its enclosing function (iterative walk).

    Args:
        tree: Parsed module.
        relevant: Sorted lines worth analysing; functions without any are skipped
            (``None`` analyses every function).

    Returns:
        One scope for module-level code (first) plus one per analysed function.
    """
    buckets: dict[int, tuple[FunctionNode | None, _Bucket]] = {id(tree): (None, _Bucket())}
    stack: list[tuple[ast.AST, int]] = [(tree, id(tree))]
    while stack:
        node, owner = stack.pop()
        _record(buckets[owner][1], node)
        inner = owner
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if relevant is not None and not _touches(node, relevant):
                continue
            inner = id(node)
            buckets[inner] = (node, _Bucket())
        for attribute in node._fields:
            value = getattr(node, attribute, None)
            if isinstance(value, list):
                stack.extend((v, inner) for v in value if _walked(v))
            elif _walked(value):
                stack.append((value, inner))
    return tuple(
        Scope(
            node=func,
            calls=tuple(b.calls),
            returns=tuple(b.returns),
            compares=tuple(b.compares),
            assigns=MappingProxyType({k: tuple(v) for k, v in b.assigns.items()}),
            route=route_of(func) if func is not None else None,
        )
        for func, b in buckets.values()
    )


def _hit(
    rule_id: str,
    node: ast.AST,
    *,
    key: str = "",
    precision: Precision | None = None,
    severity: Severity | None = None,
) -> Hit:
    """Build a hit anchored at an AST node.

    Args:
        rule_id: Rule id.
        node: Anchor node (``lineno``/``col_offset``).
        key: Finding key.
        precision: Precision override.
        severity: Severity override.

    Returns:
        The hit.
    """
    line = getattr(node, "lineno", 1)
    start = getattr(node, "col_offset", 0)
    same_line = getattr(node, "end_lineno", line) == line
    end = getattr(node, "end_col_offset", start) if same_line else start
    return Hit(rule_id, line, span=(start, end), key=key, precision=precision, severity=severity)


# --------------------------------------------------------------------------- detectors


def _sql_anchor(arg: ast.AST, scope: Scope, keyword: re.Pattern[str]) -> ast.AST | None:
    """Locate dynamic SQL in a query argument (directly or through one variable).

    Only non-constant pieces count: table names held in ``UPPER_CASE`` constants,
    loop variables over constant lists and quoted identifiers are not injection.

    Args:
        arg: First argument of the sink.
        scope: Enclosing scope.
        keyword: SQL keyword pattern the literal parts must contain.

    Returns:
        The node to report, or ``None``.
    """
    constant = scope.constant_value
    if isinstance(arg, ast.Name):
        values = scope.assigns.get(arg.id, ())
        dynamic = any(_dynamic_part(v, constant) is not None for v in values)
        keyworded = any(keyword.search(t) for v in values for t in _strings(v))
        return arg if dynamic and keyworded else None
    part = _dynamic_part(arg, constant)
    keyworded = any(keyword.search(t) for t in _strings(arg))
    return part if part is not None and keyworded else None


def detect_sqli(scope: Scope) -> Iterator[Hit]:
    """SQL built from variables reaches an execute/raw/text call (``SEC-SQLI-001``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        name = _last(dotted(call.func))
        if not call.args or (name not in _SQL_SINKS and name != "text"):
            continue
        keyword = _SQL_STATEMENT if name == "text" else _SQL_KEYWORD
        anchor = _sql_anchor(call.args[0], scope, keyword)
        if anchor is not None:
            yield _hit(SQLI, anchor, key=name)


def _html_value(node: ast.AST | None) -> ast.AST | None:
    """Unwrap ``return html, status`` tuples and response wrappers.

    Args:
        node: Returned expression.

    Returns:
        The HTML-carrying expression, or ``None``.
    """
    if isinstance(node, ast.Tuple) and node.elts:
        node = node.elts[0]
    if isinstance(node, ast.Call) and node.args:
        wrapper = _last(dotted(node.func))
        node = node.args[0] if wrapper in {"make_response", "HTMLResponse", "Response"} else node
    return node


def detect_reflected_xss(scope: Scope) -> Iterator[Hit]:
    """HTML assembled from request data is returned (``SEC-XSS-008``).

    Args:
        scope: Scope (route handlers only).

    Yields:
        Hits.
    """
    if scope.route is None:
        return
    for ret in scope.returns:
        value = _html_value(ret.value)
        if value is None or _dynamic_part(value) is None:
            continue
        html = any(_HTML_TAG.search(text) for text in _strings(value))
        if html and scope.mentions_input(value):
            yield _hit(REFLECTED_XSS, ret, key="return")


def _path_argument(call: ast.Call) -> ast.AST | None:
    """Return the path argument of a file-system sink call.

    Args:
        call: Call node.

    Returns:
        The path expression, or ``None`` when ``call`` is not a sink.
    """
    name = dotted(call.func)
    if name in _PATH_SINKS or _last(name) == "send_file":
        return call.args[0] if call.args else None
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call):
        builder = func.value
        path_like = _last(dotted(builder.func)) in {"Path", "PurePath"}
        if path_like and func.attr in _PATH_METHODS and builder.args:
            return builder.args[0]
    return None


def detect_path_traversal(scope: Scope) -> Iterator[Hit]:
    """A request-derived path reaches a file-system sink (``SEC-PATH-001``).

    Args:
        scope: Scope.

    Yields:
        Hits (H when the request is read inline, M through a variable).
    """
    if scope.has_sanitizer:
        return
    for call in scope.calls:
        arg = _path_argument(call)
        if arg is None or not scope.mentions_input(arg):
            continue
        precision: Precision = "H" if _reads_request(arg) else "M"
        yield _hit(PATH, call, key=_last(dotted(call.func)), precision=precision)


@lru_cache(maxsize=4096)
def _principal(identifier: str) -> bool:
    """Tell whether an identifier refers to the calling principal.

    Args:
        identifier: Name or attribute.

    Returns:
        ``True`` for ``owner_id``, ``current_user``, ``session``, ``user``...
    """
    return identifier in _PRINCIPAL_NAMES or bool(frozenset(tokens(identifier)) & _PRINCIPAL_WORDS)


def _uses_name(node: ast.AST, name: str) -> bool:
    """Tell whether an expression reads a given name.

    Args:
        node: Expression.
        name: Variable name.

    Returns:
        ``True`` when ``name`` occurs.
    """
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node))


def _call_values(call: ast.Call) -> list[ast.AST]:
    """List a call's positional and keyword argument values.

    Args:
        call: Call node.

    Returns:
        Argument expressions.
    """
    return [*call.args, *(k.value for k in call.keywords)]


def _ownership_compare(compare: ast.Compare) -> bool:
    """Tell whether a comparison checks a principal against something other than None.

    Args:
        compare: Comparison node.

    Returns:
        ``True`` for ownership checks such as ``appt.owner_id != owner_id``.
    """
    operands = [compare.left, *compare.comparators]
    if any(isinstance(o, ast.Constant) and o.value is None for o in operands):
        return False
    return any(_principal(i) for o in operands for i in _identifiers(o))


def _has_ownership_check(scope: Scope, param: str) -> bool:
    """Look for any sign that the handler scopes data to the caller.

    Args:
        scope: Handler scope.
        param: The id parameter.

    Returns:
        ``True`` when a comparison, a scoped query, a policy call or a decorator checks
        ownership.
    """
    if any(_ownership_compare(c) for c in scope.compares):
        return True
    if any(owner in text for text in scope.strings for owner in _OWNERSHIP_SQL):
        return True
    for call in scope.calls:
        name = dotted(call.func).lower()
        if any(word in name for word in _OWNERSHIP_CALLS):
            return True
        values = _call_values(call)
        uses_param = any(_uses_name(v, param) for v in values)
        if uses_param and any(_principal(i) for v in values for i in _identifiers(v)):
            return True
    decorators = scope.node.decorator_list if scope.node else []
    names = [dotted(d.func if isinstance(d, ast.Call) else d).lower() for d in decorators]
    return any(word in name for name in names for word in _OWNERSHIP_CALLS)


def detect_idor(scope: Scope) -> Iterator[Hit]:
    """A route loads data by id with no ownership check (``SEC-IDOR-001``).

    Args:
        scope: Scope (route handlers only).

    Yields:
        Hits: M when the handler references the caller (authenticated but not
        authorized), L otherwise.
    """
    if scope.route is None or scope.node is None:
        return
    for param in scope.route.params:
        if not frozenset(tokens(param)) & _ID_WORDS:
            continue
        loads = any(_uses_name(v, param) for c in scope.calls for v in _call_values(c))
        if not loads or _has_ownership_check(scope, param):
            continue
        knows_caller = any(_principal(i) for i in scope.identifiers)
        precision: Precision = "M" if knows_caller else "L"
        severity = Severity.MEDIUM if knows_caller else Severity.LOW
        yield _hit(IDOR, scope.node, key=param, precision=precision, severity=severity)


def detect_unbounded_upload(scope: Scope, *, limited: bool) -> Iterator[Hit]:
    """An uploaded file is read whole without a request-size limit (``SEC-DOS-006``).

    Args:
        scope: Scope.
        limited: ``True`` when the file configures ``MAX_CONTENT_LENGTH``.

    Yields:
        Hits.
    """
    reads = [
        call
        for call in scope.calls
        if isinstance(call.func, ast.Attribute) and call.func.attr == "read" and not call.args
    ]
    if limited or not reads:
        return
    uploads = {
        name
        for name, values in scope.assigns.items()
        if any(_request_attr_in(v, "files") for v in values)
    }
    for call in reads:
        base = call.func.value  # type: ignore[attr-defined]
        if (isinstance(base, ast.Name) and base.id in uploads) or _request_attr_in(base, "files"):
            yield _hit(UPLOAD, call, key="read")


def detect_ops_route(scope: Scope) -> Iterator[Hit]:
    """A debug/internal/admin route has no authentication (``SEC-PUB-010``).

    Args:
        scope: Scope (route handlers only).

    Yields:
        Hits anchored at the route decorator.
    """
    route = scope.route
    if route is None or scope.node is None or not _OPS_PATH.match(route.path):
        return
    decorators = " ".join(
        dotted(d.func if isinstance(d, ast.Call) else d).lower() for d in scope.node.decorator_list
    )
    words = " ".join(sorted(scope.identifiers)).lower() + " " + " ".join(scope.strings)
    if any(hint in decorators or hint in words for hint in _AUTH_HINTS):
        return
    critical = any(word in route.path for word in _CRITICAL_OPS)
    severity = Severity.HIGH if critical else Severity.MEDIUM
    yield Hit(OPS_ROUTE, route.line, key=route.path, severity=severity)


def _logger_kind(call: ast.Call) -> str | None:
    """Classify a call as a logger call, ``print`` or neither.

    Args:
        call: Call node.

    Returns:
        ``"logger"``, ``"print"`` or ``None``.
    """
    func = call.func
    if isinstance(func, ast.Name):
        return "print" if func.id == "print" else None
    if not isinstance(func, ast.Attribute) or func.attr not in _LOG_METHODS:
        return None
    receiver = _last(dotted(func.value)).lower()
    known = receiver in _LOGGER_NAMES or receiver.endswith(("logger", "log"))
    return "logger" if known else None


def detect_sensitive_logs(scope: Scope, wanted: frozenset[str]) -> Iterator[Hit]:
    """Logger calls carrying Tier-A identifiers (``SEC-LOG-001``) or whole requests.

    Args:
        scope: Scope.
        wanted: Rule ids requested (``SEC-LOG-001`` and/or ``SEC-LOG-002``).

    Yields:
        Hits.
    """
    for call in scope.calls:
        kind = _logger_kind(call)
        if kind is None:
            continue
        values = _call_values(call)
        sensitive = next(
            (i for v in values for i in _identifiers(v) if is_sensitive_identifier(i)), None
        )
        if sensitive is not None:
            if LOG_SENSITIVE in wanted:
                precision: Precision = "H" if kind == "logger" else "M"
                yield _hit(LOG_SENSITIVE, call, key=sensitive, precision=precision)
            continue
        whole = next((w for v in values for n in ast.walk(v) if (w := _whole_request(n))), None)
        named = any(_uses_name(v, n) for v in values for n in scope.whole_bodies)
        if LOG_REQUEST in wanted and (whole or named):
            level: Precision = "H" if whole == "headers" else "M"
            yield _hit(
                LOG_REQUEST, call, key=whole or "body", precision=level if kind == "logger" else "L"
            )


def detect_debug_run(scope: Scope) -> Iterator[Hit]:
    """``app.run(debug=True)`` exposes the interactive debugger (``SEC-INFRA-010``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        if not isinstance(call.func, ast.Attribute) or call.func.attr != "run":
            continue
        if any(
            k.arg == "debug" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in call.keywords
        ):
            yield _hit(DEBUG_RUN, call, key="debug")


@lru_cache(maxsize=4096)
def _password_ident(identifier: str) -> bool:
    """Tell whether an identifier names a plaintext password.

    Args:
        identifier: Name, attribute or key.

    Returns:
        ``True`` for ``password``/``passwd``/``pwd`` that are not hashes or confirmations.
    """
    words = frozenset(tokens(identifier))
    return bool(words & _PASSWORD_WORDS) and not words & _NOT_PLAIN


def _mentions_password(node: ast.AST) -> bool:
    """Tell whether an expression reads a password value.

    Args:
        node: Expression.

    Returns:
        ``True`` when a password identifier occurs.
    """
    return any(_password_ident(i) for i in _identifiers(node))


def detect_password_hashing(scope: Scope, wanted: frozenset[str]) -> Iterator[Hit]:
    """Fast hashes and Base64 applied to passwords (``SEC-PWD-001``/``SEC-PWD-003``).

    Args:
        scope: Scope.
        wanted: Rule ids requested.

    Yields:
        Hits (fast hash: H unsalted, M salted).
    """
    for call in scope.calls:
        name = dotted(call.func)
        last = _last(name)
        data = _call_values(call)
        algorithm = _str_value(call.args[0]) if name == "hashlib.new" and call.args else None
        if algorithm is not None:
            last, data = algorithm.lower(), data[1:]
        if last not in _FAST_HASHES and last not in _B64:
            continue
        if not any(_mentions_password(d) for d in data):
            continue
        fast = last in _FAST_HASHES and (name.startswith("hashlib") or name == last)
        if fast and FAST_HASH in wanted:
            salted = any("salt" in tokens(i) for d in data for i in _identifiers(d))
            yield _hit(
                FAST_HASH,
                call,
                key=last,
                precision="M" if salted else "H",
                severity=Severity.MEDIUM if salted else None,
            )
        if last in _B64 and BASE64_PASSWORD in wanted:
            yield _hit(BASE64_PASSWORD, call, key=last)


def _hash_call(node: ast.AST) -> bool:
    """Tell whether an expression is a call to a hashing/verification helper.

    Args:
        node: Expression.

    Returns:
        ``True`` for ``hash_password(...)``, ``make_password(...)``...
    """
    return isinstance(node, ast.Call) and any(
        word in dotted(node.func).lower() for word in _HASH_CALL
    )


def _plain_operand(node: ast.AST) -> bool:
    """Tell whether a comparison operand can be a plaintext password value.

    Args:
        node: Operand.

    Returns:
        ``False`` for None/empty literals, hash calls and confirmation fields.
    """
    if isinstance(node, ast.Constant):
        return bool(_str_value(node))
    confirmation = any(frozenset(tokens(i)) & _CONFIRMATION for i in _identifiers(node))
    return not _hash_call(node) and not confirmation


def detect_plaintext_password(scope: Scope) -> Iterator[Hit]:
    """Passwords compared or looked up in plaintext (``SEC-PWD-005``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for compare in scope.compares:
        if not all(isinstance(op, (ast.Eq, ast.NotEq)) for op in compare.ops):
            continue
        left, right = compare.left, compare.comparators[0]
        for side, other in ((left, right), (right, left)):
            direct = isinstance(side, (ast.Name, ast.Attribute, ast.Subscript))
            if direct and _mentions_password(side) and _plain_operand(other):
                yield _hit(PLAIN_PASSWORD, compare, key="compare")
                break
    for call in scope.calls:
        if _last(dotted(call.func)) not in _LOOKUP_CALLS:
            continue
        if any(
            keyword.arg
            and _password_ident(keyword.arg)
            and not isinstance(keyword.value, ast.Constant)
            and not _hash_call(keyword.value)
            for keyword in call.keywords
        ):
            yield _hit(PLAIN_PASSWORD, call, key="lookup")


def _template_source(arg: ast.AST, scope: Scope) -> bool:
    """Tell whether a template string is built dynamically or from the request.

    Args:
        arg: Template argument.
        scope: Enclosing scope.

    Returns:
        ``True`` when it is formatted/concatenated (directly or via one variable) or
        reads request data.
    """
    if scope.mentions_input(arg) or _dynamic_part(arg) is not None:
        return True
    if isinstance(arg, ast.Name):
        return any(_dynamic_part(v) is not None for v in scope.assigns.get(arg.id, ()))
    return False


def detect_ssti(scope: Scope) -> Iterator[Hit]:
    """Templates rendered from strings built with data (``SEC-OTHER-001``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        name = dotted(call.func)
        sink = _last(name) in {"render_template_string", "from_string"} or name in {
            "jinja2.Template",
            "Template",
        }
        if sink and call.args and _template_source(call.args[0], scope):
            yield _hit(SSTI, call, key=_last(name))


def detect_unsafe_yaml(scope: Scope) -> Iterator[Hit]:
    """``yaml.load`` without a safe loader (``SEC-OTHER-002``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        name = dotted(call.func)
        if name == "yaml.unsafe_load":
            yield _hit(UNSAFE_YAML, call, key="unsafe_load")
            continue
        if name not in {"yaml.load", "yaml.load_all"}:
            continue
        loaders = [k.value for k in call.keywords if k.arg == "Loader"] + list(call.args[1:2])
        if not any(word in dotted(loader) for loader in loaders for word in ("Safe", "Base")):
            yield _hit(UNSAFE_YAML, call, key="load")


def detect_ssrf(scope: Scope) -> Iterator[Hit]:
    """Outbound requests to request-controlled URLs (``SEC-OTHER-006``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        name = dotted(call.func)
        if not (name.startswith(_SSRF_PREFIXES) or name == "urlopen"):
            continue
        position = 1 if _last(name) == "request" else 0
        urls = [k.value for k in call.keywords if k.arg == "url"]
        urls.extend(call.args[position : position + 1])
        if any(scope.mentions_input(url) for url in urls):
            yield _hit(SSRF, call, key=_last(name))


def detect_shell(scope: Scope) -> Iterator[Hit]:
    """Shell commands built from non-literal input (``SEC-OTHER-008``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        name = dotted(call.func)
        if not call.args or _is_constant(call.args[0]):
            continue
        shell = any(
            k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in call.keywords
        )
        if (name in _SHELL_FUNCS and shell) or name in _SYSTEM_FUNCS:
            yield _hit(SHELL, call, key=_last(name))


def detect_eval(scope: Scope) -> Iterator[Hit]:
    """``eval``/``exec`` of non-literal strings (``SEC-OTHER-010``).

    Args:
        scope: Scope.

    Yields:
        Hits.
    """
    for call in scope.calls:
        func = call.func
        named = isinstance(func, ast.Name) and func.id in {"eval", "exec"}
        if named and call.args and not _is_constant(call.args[0]):
            yield _hit(EVAL, call, key=dotted(func))


Detector = Callable[[Scope, frozenset[str], Source], Iterator[Hit]]


def _plain(fn: Callable[[Scope], Iterator[Hit]]) -> Detector:
    """Adapt a scope-only detector to the registry signature.

    Args:
        fn: Detector taking a scope.

    Returns:
        A registry detector.
    """
    return lambda scope, _wanted, _src: fn(scope)


def _upload(scope: Scope, _wanted: frozenset[str], src: Source) -> Iterator[Hit]:
    """Registry adapter for :func:`detect_unbounded_upload`.

    Args:
        scope: Scope.
        _wanted: Requested rule ids (unused).
        src: Source (its text decides whether a size limit exists).

    Returns:
        The detector's hits.
    """
    return detect_unbounded_upload(scope, limited="max_content_length" in src.lower)


DETECTORS: Mapping[str, Detector] = MappingProxyType(
    {
        SQLI: _plain(detect_sqli),
        REFLECTED_XSS: _plain(detect_reflected_xss),
        PATH: _plain(detect_path_traversal),
        IDOR: _plain(detect_idor),
        UPLOAD: _upload,
        OPS_ROUTE: _plain(detect_ops_route),
        LOG_SENSITIVE: lambda scope, wanted, _src: detect_sensitive_logs(scope, wanted),
        DEBUG_RUN: _plain(detect_debug_run),
        FAST_HASH: lambda scope, wanted, _src: detect_password_hashing(scope, wanted),
        PLAIN_PASSWORD: _plain(detect_plaintext_password),
        SSTI: _plain(detect_ssti),
        UNSAFE_YAML: _plain(detect_unsafe_yaml),
        SSRF: _plain(detect_ssrf),
        SHELL: _plain(detect_shell),
        EVAL: _plain(detect_eval),
    }
)
"""Detector per primary rule id (Registry)."""

_COMPANIONS: Mapping[str, str] = MappingProxyType(
    {LOG_REQUEST: LOG_SENSITIVE, BASE64_PASSWORD: FAST_HASH}
)
"""Rules produced by another rule's detector."""

AST_RULE_IDS: frozenset[str] = frozenset({*DETECTORS, *_COMPANIONS})
"""Every rule implemented in this module."""


def parse(text: str) -> ast.Module | None:
    """Parse Python source quietly.

    Args:
        text: Source text.

    Returns:
        The module, or ``None`` when it does not parse (syntax errors, NUL bytes,
        pathological nesting).
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return ast.parse(text)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None


_FALLBACKS: tuple[tuple[str, re.Pattern[str], re.Pattern[str] | None], ...] = (
    (SQLI, re.compile(r"\.(?:execute|executemany|raw)\(\s*f[\"']"), None),
    (DEBUG_RUN, re.compile(r"\.run\([^)\n]{0,200}\bdebug\s*=\s*True"), None),
    (
        UNSAFE_YAML,
        re.compile(r"\byaml\.(?:load|load_all|unsafe_load)\("),
        re.compile(r"Loader\s*=\s*(?:yaml\.)?C?(?:Safe|Base)Loader"),
    ),
    (
        FAST_HASH,
        re.compile(r"\bhashlib\.(?:md5|sha1|sha224|sha256|sha384|sha512)\([^\n]{0,200}passw"),
        None,
    ),
    (BASE64_PASSWORD, re.compile(r"\bb64encode\([^\n]{0,200}passw"), None),
    (
        SSTI,
        re.compile(r"\brender_template_string\(\s*(?:f[\"']|[^)\n]{0,200}(?:%|\.format\())"),
        None,
    ),
    (
        LOG_SENSITIVE,
        re.compile(
            r"\b(?:logging|log|logger|LOG|_log|_logger)\.(?:debug|info|warning|warn|error"
            r"|exception|critical)\([^\n]{0,300}\b(?:password|passwd|secret|token|api_?key"
            r"|card_?number|cvv|ssn)\b",
            re.IGNORECASE,
        ),
        None,
    ),
)


def _fallback_hits(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Regex stand-ins for the H detectors when the text does not parse.

    Args:
        src: Source.
        wanted: Requested rule ids.

    Yields:
        Hits.
    """
    for rule_id, regex, veto in _FALLBACKS:
        if rule_id not in wanted:
            continue
        for number, line in enumerate(src.lines, start=1):
            window = line[:MAX_LINE_CHARS]
            match = regex.search(window)
            if match and not src.is_comment(number) and not (veto and veto.search(window)):
                yield Hit(rule_id, number, span=match.span())


def ast_hits(src: Source, wanted: frozenset[str]) -> Iterator[Hit]:
    """Run the requested AST detectors over a Python source.

    Args:
        src: Source (Python).
        wanted: Rule ids to report.

    Yields:
        Hits of the wanted rules.
    """
    tree = parse(src.text)
    if tree is None:
        yield from _fallback_hits(src, wanted)
        return
    primaries = {_COMPANIONS.get(w, w) for w in wanted}
    selected = [detector for rule_id, detector in DETECTORS.items() if rule_id in primaries]
    needles = tuple(dict.fromkeys(n for w in sorted(wanted) for n in RULES_BY_ID[w].needles))
    for scope in build_scopes(tree, src.lines_with(needles)):
        for detector in selected:
            yield from (h for h in detector(scope, wanted, src) if h.rule_id in wanted)

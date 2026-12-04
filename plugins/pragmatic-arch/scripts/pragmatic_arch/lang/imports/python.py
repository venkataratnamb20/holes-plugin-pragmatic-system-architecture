r"""Python import strategy: ``ast`` first, a line regex when the file does not parse.

What is recorded (kinds of :class:`~pragmatic_arch.core.facts.ImportEdge`):

* ``import`` / ``from``: ordinary absolute imports; ``relative``: ``from .x import y``;
* ``type-only``: imports inside ``if TYPE_CHECKING:`` (still a design dependency);
* ``dynamic``: ``importlib.import_module("pkg.mod")`` / ``__import__("pkg")`` with a literal;
* ``private``: ``from mod import _name`` or ``alias._name`` where ``alias`` was bound by an
  import. Book Step 4 (module boundaries): reaching for another module's underscore names
  is the Python form of using its internals instead of its facade.

Files over :data:`MAX_AST_CHARS` and files that fail to parse use the regex fallback (no
``type-only``/``dynamic``/``private`` detection there). A ``from P import a, b`` statement
yields one edge per name that is a submodule (``P/a.py``) plus one edge to ``P`` for the
other names, so module attribution follows the file actually imported.

Resolution searches the snapshot's Python source roots (directories above top-level
packages, the repository root, ``src`` and project-manifest directories), nearest to the
importing file first, falling back to the longest existing package prefix.

Examples:
    >>> [(i.target, i.kind) for i in parse("a.py", "import os\nfrom . import b\n").imports]
    [('os', 'import'), ('', 'relative')]
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator

from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.lang.imports.resolve import (
    EMPTY_PARSE,
    ParsedFile,
    RawImport,
    RepoIndex,
    join_inside,
    parent_dir,
    under,
)

LANGUAGES: frozenset[str] = frozenset({"python"})
MAX_AST_CHARS = 256 * 1024
"""Larger files are scanned with the regex fallback only (R2: AST only up to 256 KB)."""

_NEEDLE = "import"
_FROM = re.compile(r"^[ \t]*from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+\(?([^#\n]*)", re.MULTILINE)
_IMPORT = re.compile(r"^[ \t]*import[ \t]+([\w.][\w. \t,]*)", re.MULTILINE)
_DYNAMIC_CALLS = frozenset({"import_module", "__import__"})
_MANIFESTS = frozenset({"pyproject.toml", "setup.py", "setup.cfg"})


def _names(text: str) -> tuple[str, ...]:
    r"""Split the name list of a ``from … import`` line (regex fallback).

    Args:
        text: Text after ``import`` (may hold ``(``, ``\\`` or ``as`` aliases).

    Returns:
        Imported names in order.
    """
    cleaned = text.replace("(", " ").replace(")", " ").replace("\\", " ")
    out = []
    for chunk in cleaned.split(","):
        words = chunk.split()
        if words:
            out.append(words[0])
    return tuple(out)


def _regex_parse(text: str) -> ParsedFile:
    """Extract imports with line regexes (fallback for unparsable or huge files).

    Args:
        text: File content.

    Returns:
        The parsed imports.
    """
    found: list[RawImport] = []
    for match in _FROM.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        level = len(match.group(1))
        kind = "relative" if level else "from"
        found.append(RawImport(match.group(2), line, kind, _names(match.group(3)), level))
    for match in _IMPORT.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        for chunk in match.group(1).split(","):
            words = chunk.split()
            if words:
                found.append(RawImport(words[0], line, "import"))
    return ParsedFile(tuple(sorted(found, key=lambda r: (r.line, r.target))))


def _is_type_checking(test: ast.expr) -> bool:
    """Tell whether an ``if`` test is ``TYPE_CHECKING`` / ``typing.TYPE_CHECKING``.

    Args:
        test: The ``if`` condition.

    Returns:
        ``True`` for a type-checking guard.
    """
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _walk(tree: ast.AST) -> Iterator[tuple[ast.AST, bool]]:
    """Visit every node once, flagging those inside a ``TYPE_CHECKING`` block.

    Args:
        tree: Parsed module.

    Yields:
        ``(node, typing_only)`` pairs (iterative: no recursion limit on deep files).
    """
    stack: list[tuple[ast.AST, bool]] = [(tree, False)]
    while stack:
        node, typing_only = stack.pop()
        yield node, typing_only
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            stack.extend((child, True) for child in node.body)
            stack.extend((child, typing_only) for child in node.orelse)
        else:
            stack.extend((child, typing_only) for child in ast.iter_child_nodes(node))


def _is_private(name: str) -> bool:
    """Tell whether a name is private by convention (``_x`` but not ``__x__``).

    Args:
        name: Identifier.

    Returns:
        ``True`` for single-underscore or name-mangled identifiers.
    """
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _dynamic(node: ast.Call) -> str | None:
    """Return the literal module of ``import_module("x")`` / ``__import__("x")`` calls.

    Args:
        node: Call node.

    Returns:
        The absolute module name, or ``None`` when the call is something else.
    """
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    if name not in _DYNAMIC_CALLS or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        value = first.value
        return value if value and not value.startswith(".") else None
    return None


def _bind_import(node: ast.Import, bindings: dict[str, tuple[str, int]]) -> list[RawImport]:
    """Record an ``import a.b [as c]`` statement and the names it binds.

    Args:
        node: Import node.
        bindings: Alias to ``(module, level)`` (mutated).

    Returns:
        One raw import per imported module.
    """
    out = []
    for alias in node.names:
        out.append(RawImport(alias.name, node.lineno, "import"))
        if alias.asname:
            bindings[alias.asname] = (alias.name, 0)
        else:
            head = alias.name.split(".")[0]
            bindings[head] = (head, 0)
    return out


def _bind_from(node: ast.ImportFrom, bindings: dict[str, tuple[str, int]]) -> list[RawImport]:
    """Record a ``from P import n`` statement, its private names and its bindings.

    Args:
        node: ImportFrom node.
        bindings: Alias to ``(module, level)`` (mutated).

    Returns:
        The import plus one ``private`` access per underscore name.
    """
    module, level = node.module or "", node.level or 0
    names = tuple(a.name for a in node.names)
    out = [RawImport(module, node.lineno, "relative" if level else "from", names, level)]
    for alias in node.names:
        if alias.name == "*":
            continue
        bindings[alias.asname or alias.name] = (
            f"{module}.{alias.name}" if module else alias.name,
            level,
        )
        if _is_private(alias.name):
            out.append(RawImport(module, node.lineno, "private", (alias.name,), level))
    return out


def _ast_parse(tree: ast.AST, text: str) -> ParsedFile:
    """Extract imports, type-only imports, dynamic imports and private accesses.

    Args:
        tree: Parsed module.
        text: Source (used only for the cheap private-access needle).

    Returns:
        The parsed imports.
    """
    bindings: dict[str, tuple[str, int]] = {}
    found: list[RawImport] = []
    attributes: list[tuple[str, str, int]] = []
    for node, typing_only in _walk(tree):
        batch: list[RawImport] = []
        if isinstance(node, ast.Import):
            batch = _bind_import(node, bindings)
        elif isinstance(node, ast.ImportFrom):
            batch = _bind_from(node, bindings)
        elif isinstance(node, ast.Call):
            module = _dynamic(node)
            if module is not None:
                batch = [RawImport(module, node.lineno, "dynamic")]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            attributes.append((node.value.id, node.attr, node.lineno))
        for raw in batch:
            plain = typing_only and raw.kind != "private"
            found.append(
                RawImport(raw.target, raw.line, "type-only", raw.names, raw.level) if plain else raw
            )
    if "._" in text:
        for alias, attr, line in attributes:
            bound = bindings.get(alias)
            if bound is not None and _is_private(attr):
                found.append(RawImport(bound[0], line, "private", (attr,), bound[1]))
    unique = {(r.line, r.kind, r.level, r.target, r.names): r for r in found}
    return ParsedFile(tuple(unique[k] for k in sorted(unique)))


def parse(path: str, text: str) -> ParsedFile:
    """Parse one Python file's imports.

    Args:
        path: Repository-relative path (unused; part of the strategy protocol).
        text: File content.

    Returns:
        Imports in line order; :data:`EMPTY_PARSE` when the file mentions no import.
    """
    del path
    if _NEEDLE not in text:
        return EMPTY_PARSE
    if len(text) > MAX_AST_CHARS:
        return _regex_parse(text)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _regex_parse(text)
    return _ast_parse(tree, text)


def source_roots(files: frozenset[str]) -> tuple[str, ...]:
    """Find directories that Python absolute imports are resolved from.

    A root is the parent of every top-level package (a directory with ``__init__.py``
    whose parent has none), plus the repository root, ``src`` and the directories of
    Python project manifests (and their ``src``).

    Args:
        files: Listed paths.

    Returns:
        Sorted root directories (``""`` is the repository root).
    """
    packages = {parent_dir(f) for f in files if f.rsplit("/", 1)[-1] == "__init__.py"}
    roots = {"", "src"}
    for package in packages:
        top = package
        while top and parent_dir(top) in packages:
            top = parent_dir(top)
        roots.add(parent_dir(top) if top else "")
    for manifest in (f for f in files if f.rsplit("/", 1)[-1] in _MANIFESTS):
        base = parent_dir(manifest)
        roots.update({base, f"{base}/src" if base else "src"})
    return tuple(sorted(roots))


def _ordered_roots(path: str, roots: tuple[str, ...]) -> tuple[str, ...]:
    """Order roots for one importing file: enclosing roots (deepest first), then others.

    Args:
        path: Importing file.
        roots: All Python roots.

    Returns:
        Roots in search order.
    """
    enclosing = sorted((r for r in roots if under(path, r)), key=len, reverse=True)
    return (*enclosing, *(r for r in roots if not under(path, r)))


def _candidates(base: str) -> tuple[str | None, ...]:
    """Files that can implement a module whose path (without suffix) is ``base``.

    Args:
        base: Repository-relative module path (``""`` is the root package).

    Returns:
        Candidate paths.
    """
    if not base:
        return ("__init__.py",)
    return (f"{base}.py", f"{base}/__init__.py", f"{base}.pyi")


def _relative_base(path: str, level: int) -> str | None:
    """Return the package directory a relative import with ``level`` dots starts from.

    Args:
        path: Importing file.
        level: Number of leading dots (>= 1).

    Returns:
        Directory, or ``None`` when the import climbs above the repository root.
    """
    base = parent_dir(path)
    for _ in range(level - 1):
        if not base:
            return None
        base = parent_dir(base)
    return base


def _module_path(base: str | None, dotted: str) -> str | None:
    """Join a dotted module name below a directory.

    Args:
        base: Directory (``None`` when unresolvable).
        dotted: Dotted module name (may be empty).

    Returns:
        Path without suffix, or ``None``.
    """
    if base is None:
        return None
    if not dotted:
        return base
    return join_inside(base, dotted.replace(".", "/"))


def _exact(
    index: RepoIndex, path: str, dotted: str, level: int, roots: tuple[str, ...]
) -> str | None:
    """Resolve a module name exactly (no prefix fallback).

    Args:
        index: Repository index.
        path: Importing file.
        dotted: Dotted module name.
        level: Relative-import level (0 for absolute).
        roots: Ordered Python roots.

    Returns:
        The implementing file, or ``None``.
    """
    if level:
        base = _module_path(_relative_base(path, level), dotted)
        return None if base is None else index.first(_candidates(base))
    return index.first(c for root in roots for c in _candidates(_module_path(root, dotted) or ""))


def _longest(
    index: RepoIndex, path: str, dotted: str, level: int, roots: tuple[str, ...]
) -> str | None:
    """Resolve a module name, falling back to its longest existing package prefix.

    Args:
        index: Repository index.
        path: Importing file.
        dotted: Dotted module name.
        level: Relative-import level.
        roots: Ordered Python roots.

    Returns:
        The implementing file, or ``None`` (third-party or missing).
    """
    parts = dotted.split(".") if dotted else []
    for depth in range(len(parts), 0, -1):
        found = _exact(index, path, ".".join(parts[:depth]), level, roots)
        if found is not None:
            return found
    return _exact(index, path, "", level, roots) if level else None


def _display(dotted: str, level: int) -> str:
    """Render a module name with its relative dots.

    Args:
        dotted: Module name.
        level: Relative level.

    Returns:
        Text such as ``..billing.api``.
    """
    return "." * level + dotted


def _join_name(dotted: str, name: str) -> str:
    """Append an imported name to a module name.

    Args:
        dotted: Module (possibly empty for ``from . import x``).
        name: Imported name.

    Returns:
        Dotted name.
    """
    return f"{dotted}.{name}" if dotted else name


def resolve_file(path: str, parsed: ParsedFile, index: RepoIndex) -> tuple[ImportEdge, ...]:
    """Resolve one file's imports to repository files.

    Args:
        path: Importing file.
        parsed: Its parsed imports.
        index: Repository index.

    Returns:
        Edges (``resolved`` is ``None`` for third-party or missing modules).
    """
    roots = _ordered_roots(path, index.python_roots)
    edges: list[ImportEdge] = []
    for raw in parsed.imports:
        if raw.kind == "private":
            sub = _exact(index, path, _join_name(raw.target, raw.names[0]), raw.level, roots)
            resolved = sub or _longest(index, path, raw.target, raw.level, roots)
            target = _display(_join_name(raw.target, raw.names[0]), raw.level)
            edges.append(ImportEdge(path, target, raw.line, raw.kind, resolved))
            continue
        rest = False
        for name in (n for n in raw.names if n != "*"):
            sub_name = _join_name(raw.target, name)
            sub = _exact(index, path, sub_name, raw.level, roots)
            if sub is None:
                rest = True
            else:
                edges.append(
                    ImportEdge(path, _display(sub_name, raw.level), raw.line, raw.kind, sub)
                )
        if rest or not raw.names or "*" in raw.names:
            resolved = _longest(index, path, raw.target, raw.level, roots)
            edges.append(
                ImportEdge(path, _display(raw.target, raw.level), raw.line, raw.kind, resolved)
            )
    return tuple(dict.fromkeys(edges))


def _guess_bases(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, ...]:
    """Candidate module directories for a hook-time import (no repository listing).

    Args:
        path: Importing file.
        raw: Parsed import.
        roots: Literal module root directories.

    Returns:
        Module paths without suffix (best match first; empty when unknown).
    """
    if raw.level:
        base = _module_path(_relative_base(path, raw.level), raw.target)
        return () if base is None else (base,)
    best: tuple[int, int, str] | None = None
    for root in roots:
        parts = root.split("/")
        for split in range(len(parts)):
            prefix, suffix = "/".join(parts[:split]), ".".join(parts[split:])
            if not under(path, prefix):
                continue
            if raw.target == suffix or raw.target.startswith(suffix + "."):
                rest = raw.target[len(suffix) :].lstrip(".")
                candidate = (len(suffix), len(prefix), _module_path(root, rest) or root)
                best = candidate if best is None or candidate[:2] > best[:2] else best
    return () if best is None else (best[2],)


def guess(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Guess the files an import may refer to, from module roots alone (hook mode).

    Args:
        path: Importing file.
        raw: Parsed import.
        roots: Literal module root directories.

    Returns:
        ``(target as written, candidate files)``; every candidate lies inside the root.
    """
    bases = _guess_bases(path, raw, roots)
    names = raw.names if raw.kind != "private" else ()
    found: list[str] = []
    for base in bases:
        for name in (n for n in names if n != "*"):
            found.extend(c for c in _candidates(_module_path(base, name) or "") if c)
        found.extend(c for c in _candidates(base) if c)
    target = raw.target if raw.kind != "private" else _join_name(raw.target, raw.names[0])
    return _display(target, raw.level), tuple(dict.fromkeys(found))

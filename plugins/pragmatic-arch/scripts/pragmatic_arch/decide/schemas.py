"""JSON schemas of the ``decide`` answers files and a small, data-driven validator.

The schemas are the public contract of ``pa decide deployment|release --answers FILE``:
they are printed in ``--help`` and validated before any scoring so users get every
problem at once, each with a JSON path (``$.factors.MS1: must be <= 2``).

The validator implements the subset of JSON Schema the contracts use (``type``,
``properties``, ``required``, ``additionalProperties: false``, ``enum``, numeric bounds,
``minLength``, ``items``, ``anyOf`` and local ``$ref`` into ``$defs``). Each keyword is a
small checker in a registry (Strategy + Registry), so adding one never touches the walk.

Examples:
    >>> validate({"instances": 0}, RELEASE_ANSWERS_SCHEMA)
    ('$.instances: must be >= 1',)
"""

from __future__ import annotations

import json
import math
import operator
import re
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import cast

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.render import to_json

FACTOR_IDS: tuple[str, ...] = ("MS1", "MS2", "MS3", "MS4", "MS5", "MS6")
"""Matrix A: the book's six microservice factors (Step 4)."""
MODULE_FACTOR_IDS: tuple[str, ...] = ("MS2", "MS3", "MS4", "MS5")
"""Factors that can be scored per module (scope module or system/module)."""
COUNTER_FORCE_IDS: tuple[str, ...] = ("MM1", "MM2", "MM3", "MM4", "MM5", "MM6", "MM7")
"""Matrix B: counter-forces toward a single deployment unit."""
GATE_IDS: tuple[str, ...] = ("RG1", "RG2", "RG3", "RG4", "RG5", "RG6", "RG7", "RG8")
"""Matrix C: readiness gates for distribution."""
STRATEGIES: tuple[str, ...] = ("basic", "blue-green", "rolling", "canary")
"""Deployment strategies of Step 5, simplest first."""
AUTOMATIONS: tuple[str, ...] = ("continuous-delivery", "continuous-deployment")
"""Automation levels of Step 5, simplest first."""
SKILL_KEYS: tuple[str, ...] = STRATEGIES + AUTOMATIONS
"""Rows of the Step 5 team skill matrix."""
PLATFORMS: tuple[str, ...] = ("kubernetes", "ecs", "app-service", "vm", "paas-single", "unknown")
"""Where production runs (``decide release`` answer ``platform``)."""
MAX_ERRORS = 20
"""Validation stops collecting after this many problems (keeps messages readable)."""

Schema = Mapping[str, object]
_IDENT = re.compile(r"^[A-Za-z_$][A-Za-z0-9_-]*$")


def _freeze(value: object) -> object:
    """Deep-freeze decoded JSON (dicts become read-only mappings, lists tuples).

    Args:
        value: JSON-like value.

    Returns:
        An immutable equivalent.
    """
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_freeze(v) for v in value)
    return value


def _schema(data: Mapping[str, object]) -> Schema:
    """Freeze a schema literal.

    Args:
        data: Schema as plain dicts and lists.

    Returns:
        The read-only schema.
    """
    return cast(Schema, _freeze(data))


def _object(properties: Mapping[str, object], *, required: Sequence[str] = ()) -> dict[str, object]:
    """Build a closed object schema.

    Args:
        properties: Property schemas.
        required: Required keys.

    Returns:
        The schema (not yet frozen).
    """
    schema: dict[str, object] = {
        "type": "object",
        "additionalProperties": False,
        "properties": dict(properties),
    }
    if required:
        schema["required"] = list(required)
    return schema


def _keyed(ids: Sequence[str], ref: str) -> dict[str, object]:
    """Build an object whose keys are catalogue ids sharing one value schema.

    Args:
        ids: Allowed keys.
        ref: ``$defs`` name of the value schema.

    Returns:
        The schema (not yet frozen).
    """
    return _object({i: {"$ref": f"#/$defs/{ref}"} for i in ids})


_SCORE = {"type": "integer", "minimum": 0, "maximum": 2}
_TEXT = {"type": "string"}
_FLAG = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 0}

DEPLOYMENT_ANSWERS_SCHEMA: Schema = _schema(
    {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "pa decide deployment answers",
        "description": (
            "Step 4 matrices. Omitted entries score 0 / fail and are listed as unanswered. "
            "Book rule: at least 2 factors present -> extraction often pays off."
        ),
        "$defs": {
            "score": {
                "description": (
                    "0 absent, 1 indirect evidence, 2 measured evidence (scale is a plugin default)"
                ),
                "anyOf": [
                    _SCORE,
                    _object({"score": _SCORE, "evidence": _TEXT}, required=("score",)),
                ],
            },
            "gate": {
                "description": "readiness gate passes (true) or fails (false)",
                "anyOf": [_FLAG, _object({"pass": _FLAG, "evidence": _TEXT}, required=("pass",))],
            },
        },
        **_object(
            {
                "$schema": _TEXT,
                "notes": _TEXT,
                "factors": _keyed(FACTOR_IDS, "score"),
                "counter_forces": _keyed(COUNTER_FORCE_IDS, "score"),
                "readiness": _keyed(GATE_IDS, "gate"),
                "heavy_operations": {
                    "type": "boolean",
                    "description": "few users but long, heavy operations (book exception)",
                },
                "modules": {
                    "type": "array",
                    "items": _object(
                        {
                            "name": {"type": "string", "minLength": 1},
                            "factors": _keyed(MODULE_FACTOR_IDS, "score"),
                            "chatty_with": {"type": "array", "items": _TEXT},
                        },
                        required=("name",),
                    ),
                },
            }
        ),
    }
)
"""Schema of ``pa decide deployment --answers`` files."""

RELEASE_ANSWERS_SCHEMA: Schema = _schema(
    {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "pa decide release answers",
        "description": "Step 5 facts. Omitted keys are unanswered and their rules do not fire.",
        **_object(
            {
                "$schema": _TEXT,
                "notes": _TEXT,
                "instances": {"type": "integer", "minimum": 1},
                "sla": {
                    "type": "number",
                    "minimum": 50,
                    "exclusiveMaximum": 100,
                    "description": "availability target in percent, e.g. 99.5",
                },
                "users": _COUNT,
                "time_zones": {"type": "integer", "minimum": 1},
                "off_hours_window": _FLAG,
                "existing_infra": _FLAG,
                "team_size": {"type": "integer", "minimum": 1},
                "skills": _object(dict.fromkeys(SKILL_KEYS, _COUNT)),
                "compliance": _FLAG,
                "risk_averse": _FLAG,
                "db_changes": _FLAG,
                "canary_business_gain": _FLAG,
                "observability": _FLAG,
                "deploys_per_month": {"type": "number", "minimum": 0},
                "downtime_per_deploy_min": {"type": "number", "minimum": 0},
                "platform": {
                    "type": "string",
                    "enum": list(PLATFORMS),
                    "description": (
                        "where production runs; kubernetes, ecs and app-service roll "
                        "instances natively"
                    ),
                },
                "operating_window": {
                    **_object(
                        {
                            "hours_per_day": {
                                "type": "number",
                                "exclusiveMinimum": 0,
                                "maximum": 24,
                            },
                            "days_per_week": {
                                "type": "number",
                                "exclusiveMinimum": 0,
                                "maximum": 7,
                            },
                        }
                    ),
                    "description": (
                        "hours the SLA covers (defaults 24 and 7); downtime outside them "
                        "does not count"
                    ),
                },
                "deploy_outside_window": {
                    "type": "boolean",
                    "description": "basic deploys run outside the operating window",
                },
            }
        ),
    }
)
"""Schema of ``pa decide release --answers`` files (skills = people rated OK or expert)."""


class AnswersError(ConfigError):
    """Answers that do not match their schema (the CLI maps it to exit code 2).

    Attributes:
        problems: Every problem found, each prefixed with its JSON path.
    """

    def __init__(self, what: str, problems: Sequence[str], path: str | None = None) -> None:
        """Build the error.

        Args:
            what: Which answers (``deployment`` or ``release``).
            problems: Problems found.
            path: Answers file, when known.
        """
        self.problems = tuple(problems)
        super().__init__(f"invalid {what} answers: " + "; ".join(self.problems), path)


# --------------------------------------------------------------------------- validator

_TYPE_CHECKS: Mapping[str, Callable[[object], bool]] = MappingProxyType(
    {
        "object": lambda v: isinstance(v, Mapping),
        "array": lambda v: isinstance(v, list | tuple),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }
)


def _type_name(value: object) -> str:
    """Name a decoded JSON value's type the way JSON Schema does.

    Args:
        value: Decoded value.

    Returns:
        ``object``, ``array``, ``string``, ``boolean``, ``integer``, ``number`` or ``null``.
    """
    order = ("boolean", "integer", "number", "string", "array", "object", "null")
    return next((t for t in order if _TYPE_CHECKS[t](value)), type(value).__name__)


def _types(schema: Schema) -> tuple[str, ...]:
    """Return the declared types of a schema (empty when untyped).

    Args:
        schema: Schema node.

    Returns:
        Declared type names.
    """
    declared = schema.get("type")
    if isinstance(declared, str):
        return (declared,)
    return tuple(str(t) for t in declared) if isinstance(declared, Sequence) else ()


def _child(path: str, key: str) -> str:
    """Append an object key to a JSON path.

    Args:
        path: Parent path.
        key: Member name.

    Returns:
        ``$.a.b`` for identifiers, ``$["a b"]`` otherwise.
    """
    return f"{path}.{key}" if _IDENT.match(key) else f"{path}[{json.dumps(key)}]"


Checker = Callable[[object, Schema, str, Schema], list[str]]


def _check_properties(value: object, schema: Schema, path: str, root: Schema) -> list[str]:
    """Validate members, required keys and closed objects.

    Args:
        value: Instance (an object).
        schema: Schema node.
        path: JSON path of the instance.
        root: Root schema (for ``$ref``).

    Returns:
        Problems.
    """
    members = cast(Mapping[str, object], value)
    properties = cast(Mapping[str, object], schema.get("properties", {}))
    errors: list[str] = []
    for key in cast(Sequence[str], schema.get("required", ())):
        if key not in members:
            errors.append(f"{path}: missing required key {key!r}")
    for key, item in members.items():
        if key in properties:
            errors += _walk(item, properties[key], _child(path, str(key)), root)
        elif schema.get("additionalProperties") is False:
            allowed = ", ".join(properties)
            errors.append(f"{path}: unknown key {str(key)!r} (allowed: {allowed})")
    return errors


def _check_items(value: object, schema: Schema, path: str, root: Schema) -> list[str]:
    """Validate every array item.

    Args:
        value: Instance (an array).
        schema: Schema node with ``items``.
        path: JSON path.
        root: Root schema.

    Returns:
        Problems.
    """
    items = cast(Sequence[object], value)
    return [
        error
        for i, item in enumerate(items)
        for error in _walk(item, schema["items"], f"{path}[{i}]", root)
    ]


_BOUNDS: tuple[tuple[str, Callable[[float, float], bool], str], ...] = (
    ("minimum", operator.ge, ">="),
    ("maximum", operator.le, "<="),
    ("exclusiveMinimum", operator.gt, ">"),
    ("exclusiveMaximum", operator.lt, "<"),
)


def _check_bounds(value: object, schema: Schema, path: str, _root: Schema) -> list[str]:
    """Validate numeric bounds.

    Args:
        value: Instance.
        schema: Schema node.
        path: JSON path.
        _root: Unused.

    Returns:
        Problems.
    """
    if not _TYPE_CHECKS["number"](value):
        return []
    number = float(cast(float, value))
    return [
        f"{path}: must be {symbol} {schema[key]}"
        for key, holds, symbol in _BOUNDS
        if key in schema and not holds(number, float(cast(float, schema[key])))
    ]


def _check_enum(value: object, schema: Schema, path: str, _root: Schema) -> list[str]:
    """Validate an enumeration.

    Args:
        value: Instance.
        schema: Schema node with ``enum``.
        path: JSON path.
        _root: Unused.

    Returns:
        Problems.
    """
    choices = cast(Sequence[object], schema["enum"])
    if value in choices:
        return []
    return [f"{path}: must be one of {', '.join(repr(c) for c in choices)}"]


def _check_min_length(value: object, schema: Schema, path: str, _root: Schema) -> list[str]:
    """Validate a non-empty string.

    Args:
        value: Instance.
        schema: Schema node with ``minLength``.
        path: JSON path.
        _root: Unused.

    Returns:
        Problems.
    """
    if isinstance(value, str) and len(value.strip()) < cast(int, schema["minLength"]):
        return [f"{path}: must not be empty"]
    return []


_KEYWORDS: tuple[tuple[frozenset[str], Checker], ...] = (
    (frozenset({"properties", "required", "additionalProperties"}), _check_properties),
    (frozenset({"items"}), _check_items),
    (frozenset({"enum"}), _check_enum),
    (frozenset({"minLength"}), _check_min_length),
    (frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}), _check_bounds),
)
"""Registry: checker per keyword group, run after a successful type check."""


def _resolve(schema: Schema, root: Schema) -> Schema | None:
    """Follow a local ``#/$defs/<name>`` reference.

    Args:
        schema: Schema node, possibly a reference.
        root: Root schema.

    Returns:
        The referenced schema, the node itself, or ``None`` when unresolvable.
    """
    ref = schema.get("$ref")
    if ref is None:
        return schema
    defs = root.get("$defs", {})
    name = str(ref).removeprefix("#/$defs/")
    target = defs.get(name) if isinstance(defs, Mapping) else None
    return target if isinstance(target, Mapping) else None


def _any_of(value: object, branches: Sequence[Schema], path: str, root: Schema) -> list[str]:
    """Validate against alternatives; report the closest branch's problems.

    Args:
        value: Instance.
        branches: Alternative schemas.
        path: JSON path.
        root: Root schema.

    Returns:
        Empty when one branch matches, else the problems of the first branch whose type
        matches, else a type message naming every branch type.
    """
    outcomes = [(_walk(value, b, path, root), b) for b in branches]
    if any(not errors for errors, _ in outcomes):
        return []
    typed = [errors for errors, b in outcomes if any(_TYPE_CHECKS[t](value) for t in _types(b))]
    if typed:
        return typed[0]
    names = " or ".join(t for _, b in outcomes for t in _types(b))
    return [f"{path}: expected {names}, got {_type_name(value)}"]


def _walk(value: object, node: object, path: str, root: Schema) -> list[str]:
    """Validate one instance node against one schema node.

    Args:
        value: Instance node.
        node: Schema node.
        path: JSON path of the instance node.
        root: Root schema.

    Returns:
        Problems (unbounded; the caller caps them).
    """
    schema = _resolve(cast(Schema, node), root)
    if schema is None:
        return [f"{path}: unresolvable schema reference {cast(Schema, node).get('$ref')!r}"]
    if "anyOf" in schema:
        return _any_of(value, cast(Sequence[Schema], schema["anyOf"]), path, root)
    declared = _types(schema)
    if declared and not any(_TYPE_CHECKS[t](value) for t in declared):
        return [f"{path}: expected {' or '.join(declared)}, got {_type_name(value)}"]
    if isinstance(value, float) and not math.isfinite(value):
        return [f"{path}: must be a finite number"]
    errors: list[str] = []
    for keywords, check in _KEYWORDS:
        if keywords.intersection(schema):
            errors += check(value, schema, path, root)
    return errors


def validate(instance: object, schema: Schema) -> tuple[str, ...]:
    """Validate decoded JSON against one of the answers schemas.

    Args:
        instance: Decoded JSON value.
        schema: Root schema.

    Returns:
        At most :data:`MAX_ERRORS` problems, each prefixed with a JSON path; empty when
        the instance is valid.
    """
    return tuple(_walk(instance, schema, "$", schema)[:MAX_ERRORS])


def require_valid(
    instance: object, schema: Schema, *, what: str, path: str | None = None
) -> Mapping[str, object]:
    """Return the instance when valid, else raise with every problem.

    Args:
        instance: Decoded JSON value.
        schema: Root schema.
        what: Which answers, for the message.
        path: Source file, for the message.

    Returns:
        The instance, typed as a mapping.

    Raises:
        AnswersError: When the instance does not match the schema.
    """
    problems = validate(instance, schema)
    if problems:
        raise AnswersError(what, problems, path)
    return cast(Mapping[str, object], instance)


def schema_json(schema: Schema) -> str:
    """Render a schema as indented, stable JSON (for ``--help`` and the skills).

    Args:
        schema: Schema.

    Returns:
        JSON text.
    """
    return to_json(schema, indent=2)

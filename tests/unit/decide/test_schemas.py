"""Unit tests for pragmatic_arch.decide.schemas (answers schemas and the mini validator)."""

from __future__ import annotations

import json

import pytest

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.decide import schemas
from pragmatic_arch.decide.schemas import (
    DEPLOYMENT_ANSWERS_SCHEMA,
    RELEASE_ANSWERS_SCHEMA,
    AnswersError,
    require_valid,
    schema_json,
    validate,
)


def test_valid_deployment_answers_have_no_errors() -> None:
    answers = {
        "$schema": "x",
        "factors": {"MS1": 2, "MS3": {"score": 1, "evidence": "git churn"}},
        "counter_forces": {"MM3": 2},
        "readiness": {"RG1": True, "RG2": {"pass": False, "evidence": "no timeouts"}},
        "heavy_operations": False,
        "modules": [{"name": "billing", "factors": {"MS3": 2}, "chatty_with": []}],
        "notes": "clinic case",
    }
    assert validate(answers, DEPLOYMENT_ANSWERS_SCHEMA) == ()


@pytest.mark.parametrize(
    ("answers", "fragment"),
    [
        ([], "$: expected object, got array"),
        ({"factors": {"MS1": 3}}, "$.factors.MS1: must be <= 2"),
        ({"factors": {"MS1": -1}}, "$.factors.MS1: must be >= 0"),
        ({"factors": {"MS1": True}}, "$.factors.MS1: expected integer or object, got boolean"),
        ({"factors": {"MS1": 1.5}}, "$.factors.MS1: expected integer or object, got number"),
        ({"factors": {"MS7": 1}}, "$.factors: unknown key 'MS7' (allowed: MS1, MS2"),
        ({"factors": {"MS1": {"evidence": "x"}}}, "$.factors.MS1: missing required key 'score'"),
        ({"readiness": {"RG1": "yes"}}, "$.readiness.RG1: expected boolean or object, got string"),
        ({"modules": [{"factors": {}}]}, "$.modules[0]: missing required key 'name'"),
        ({"modules": [{"name": ""}]}, "$.modules[0].name: must not be empty"),
        ({"modules": [{"name": "a", "factors": {"MS1": 1}}]}, "unknown key 'MS1'"),
        ({"modules": {"name": "a"}}, "$.modules: expected array, got object"),
        ({"heavy_operations": None}, "$.heavy_operations: expected boolean, got null"),
        ({"wat": 1}, "$: unknown key 'wat'"),
    ],
)
def test_invalid_deployment_answers_are_reported_with_json_paths(
    answers: object, fragment: str
) -> None:
    errors = validate(answers, DEPLOYMENT_ANSWERS_SCHEMA)
    assert any(fragment in e for e in errors), errors


def test_release_schema_bounds_and_enums() -> None:
    valid = {"sla": 99.5, "instances": 1, "skills": {"canary": 2}}
    assert validate(valid, RELEASE_ANSWERS_SCHEMA) == ()
    errors = validate(
        {"sla": 100, "instances": 0, "skills": {"chaos": 1}, "time_zones": 0},
        RELEASE_ANSWERS_SCHEMA,
    )
    joined = "\n".join(errors)
    assert "$.sla: must be < 100" in joined
    assert "$.instances: must be >= 1" in joined
    assert "$.skills: unknown key 'chaos'" in joined
    assert "$.time_zones: must be >= 1" in joined
    assert validate({"sla": 0.995}, RELEASE_ANSWERS_SCHEMA) == ("$.sla: must be >= 50",)


def test_non_finite_numbers_and_odd_keys() -> None:
    assert validate({"sla": float("nan")}, RELEASE_ANSWERS_SCHEMA) == (
        "$.sla: must be a finite number",
    )
    errors = validate({"skills": {"a b": 1}}, RELEASE_ANSWERS_SCHEMA)
    allowed = "basic, blue-green, rolling, canary, continuous-delivery, continuous-deployment"
    assert errors == (f"$.skills: unknown key 'a b' (allowed: {allowed})",)


def test_enum_exclusive_minimum_and_items_keywords() -> None:
    schema = {
        "type": "object",
        "properties": {
            "kind": {"enum": ["a", "b"]},
            "ratio": {"type": "number", "exclusiveMinimum": 0},
            "tags": {"type": "array", "items": {"type": "string"}},
            "any": {"type": ["string", "null"]},
        },
    }
    assert validate({"kind": "a", "ratio": 1, "tags": ["x"], "any": None}, schema) == ()
    errors = validate({"kind": "c", "ratio": 0, "tags": [1], "any": 3}, schema)
    assert errors == (
        "$.kind: must be one of 'a', 'b'",
        "$.ratio: must be > 0",
        "$.tags[0]: expected string, got integer",
        "$.any: expected string or null, got integer",
    )


def test_any_of_with_no_branch_of_matching_type_uses_branch_types() -> None:
    schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert validate("x", schema) == ()
    assert validate([1], schema) == ("$: expected string or integer, got array",)


def test_any_of_falls_back_to_first_typed_branch_errors() -> None:
    schema = {"anyOf": [{"type": "integer", "minimum": 5}, {"type": "integer", "maximum": 1}]}
    assert validate(3, schema) == ("$: must be >= 5",)


def test_unknown_ref_is_reported() -> None:
    expected = ("$: unresolvable schema reference '#/$defs/missing'",)
    assert validate(1, {"$ref": "#/$defs/missing"}) == expected


def test_error_count_is_capped() -> None:
    answers = {"factors": {f"X{i}": 1 for i in range(50)}}
    assert len(validate(answers, DEPLOYMENT_ANSWERS_SCHEMA)) == schemas.MAX_ERRORS


def test_require_valid_returns_mapping_or_raises_config_error() -> None:
    valid = require_valid({"instances": 2}, RELEASE_ANSWERS_SCHEMA, what="release")
    assert valid == {"instances": 2}
    with pytest.raises(AnswersError) as info:
        require_valid({"instances": 0}, RELEASE_ANSWERS_SCHEMA, what="release", path="a.json")
    assert isinstance(info.value, ConfigError)
    assert str(info.value) == "a.json: invalid release answers: $.instances: must be >= 1"
    assert info.value.problems == ("$.instances: must be >= 1",)


def test_schema_json_round_trips_and_documents_ids() -> None:
    text = schema_json(DEPLOYMENT_ANSWERS_SCHEMA)
    data = json.loads(text)
    assert data["properties"]["factors"]["properties"].keys() == set(schemas.FACTOR_IDS)
    assert "plugin default" in data["$defs"]["score"]["description"]
    release = json.loads(schema_json(RELEASE_ANSWERS_SCHEMA))
    assert set(release["properties"]["skills"]["properties"]) == set(schemas.SKILL_KEYS)


def test_schemas_are_immutable() -> None:
    with pytest.raises(TypeError):
        DEPLOYMENT_ANSWERS_SCHEMA["type"] = "array"  # type: ignore[index]


def test_open_objects_and_bounds_on_untyped_values() -> None:
    open_schema = {"type": "object", "properties": {"a": {"type": "integer"}}}
    assert validate({"a": 1, "extra": True}, open_schema) == ()
    assert validate("text", {"minimum": 1}) == ()

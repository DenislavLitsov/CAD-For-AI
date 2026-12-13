"""The schema registry and validator of section 7.5: register_schema / get_schema / schema_names, and validate,
which checks the subset the generators emit (type, required, properties, enum, minimum/maximum, items,
additionalProperties, plus const, anyOf, prefixItems, min/maxItems, pattern, min/maxLength), ignores annotations,
and reports every problem at once with its JSON path in E_SCHEMA_INVALID, E_PIPELINE_INVALID or
E_PROFILE_INVALID."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import forget_extension
from cad_for_ai.core.schemas import get_schema, problems, register_schema, schema_names, validate

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "a test format",
    "type": "object",
    "required": ["name", "steps"],
    "properties": {
        "name": {"type": "string", "pattern": "^[a-z0-9_-]+$", "description": "ignored annotation"},
        "count": {"type": "integer", "minimum": 1, "maximum": 10, "x-unit": "count"},
        "ratio": {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1},
        "mode": {"enum": ["a", "b"]},
        "point": {
            "type": "array",
            "prefixItems": [{"type": "number"}, {"type": "number"}],
            "minItems": 2,
            "maxItems": 2,
        },
        "tags": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "steps": {"type": "object", "additionalProperties": {"type": "object", "required": ["op"]}},
        "workers": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "enum": ["auto"]}]},
        "version": {"const": 1},
    },
    "additionalProperties": False,
}

GOOD = {
    "name": "plate",
    "count": 3,
    "ratio": 0.5,
    "mode": "a",
    "point": [1, 2.5],
    "tags": ["x"],
    "steps": {"s1": {"op": "mesh.box"}},
    "workers": "auto",
    "version": 1,
}


def test_a_valid_document_has_no_problems() -> None:
    assert problems(GOOD, SCHEMA) == []
    validate(GOOD, SCHEMA)
    assert problems({**GOOD, "workers": 4, "count": 3.0}, SCHEMA) == []  # 3.0 is an integer in JSON Schema


def test_every_problem_is_listed_with_its_path() -> None:
    bad = {
        "name": "Plate!",
        "count": 0,
        "ratio": 1,
        "mode": "c",
        "point": [1, "x", 3],
        "tags": [""],
        "steps": {"s1": {"with": {}}},
        "workers": 0,
        "version": 2,
        "colour": "red",
        "flag": True,
    }
    found = problems(bad, SCHEMA)
    expected = [
        "$.name: 'Plate!' does not match ^[a-z0-9_-]+$",
        "$.count: 0 is below the minimum 1",
        "$.ratio: 1 must be < 1",
        "$.mode: expected one of 'a', 'b', got 'c'",
        "$.point: takes at most 2 items, got 3",
        "$.point[1]: expected number, got 'x'",
        "$.tags[0]: shorter than 1 characters",
        "$.steps.s1.op: missing",
        "$.workers: expected integer or one of 'auto', got 0",
        "$.version: expected 1, got 2",
        "$.colour: unknown key",
        "$.flag: unknown key",
    ]
    assert found == expected
    assert problems({}, SCHEMA) == ["$.name: missing", "$.steps: missing"]
    assert problems([], SCHEMA) == ["$: expected object, got an array of 0"]
    assert problems(True, {"type": "integer"}) == ["$: expected integer, got True"]  # booleans are not numbers
    assert problems({"nmae": 1}, {"type": "object", "properties": {"name": {}}, "additionalProperties": False}) == [
        "$.nmae: unknown key (did you mean name?)"
    ]


def test_validate_raises_one_error_with_every_problem() -> None:
    with pytest.raises(CadError) as info:
        validate({"count": "x", "extra": 1}, SCHEMA, code="E_PIPELINE_INVALID", source="plate.cadforai.json")
    err = info.value
    assert err.code == "E_PIPELINE_INVALID"
    assert err.msg.startswith("plate.cadforai.json: ")
    assert "$.name: missing" in err.msg and "$.count: expected integer" in err.msg and "$.extra: unknown key" in err.msg
    assert err.fix == "fix the listed problems of the pipeline file"
    many = {"type": "object", "properties": {f"k{i}": {"type": "string"} for i in range(30)}}
    with pytest.raises(CadError) as info:
        validate({f"k{i}": i for i in range(30)}, many)
    assert info.value.msg.endswith("; and 18 more")


def test_registry_of_schemas() -> None:
    def fn() -> dict:
        return {"type": "object", "required": ["a"]}

    try:
        register_schema("xtest-format-1", fn)
        assert "xtest-format-1" in schema_names()
        assert get_schema("xtest-format-1") == {"type": "object", "required": ["a"]}
        get_schema("xtest-format-1")["required"].append("b")  # callers get a copy
        assert get_schema("xtest-format-1")["required"] == ["a"]
        with pytest.raises(CadError) as info:
            validate({}, "xtest-format-1", source="x.json")
        assert info.value.code == "E_SCHEMA_INVALID" and info.value.msg == "x.json: $.a: missing"
        register_schema("xtest-format-1", fn)  # the owner may register again (reloads)
        with pytest.raises(ValueError):
            register_schema("Bad Name", fn)
    finally:
        forget_extension("schema", "xtest-format-1")
    with pytest.raises(CadError) as info:
        get_schema("xtest-format-1")
    assert info.value.code == "E_SCHEMA_INVALID"
    assert {"config-1", "profile-printer-1", "profile-material-1", "profile-sheet-1"} <= set(schema_names())

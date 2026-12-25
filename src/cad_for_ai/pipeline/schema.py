"""JSON Schemas of the file formats this package reads (section 7.5), registered with register_schema when this
module is imported: pipeline-1 (section 5.2), composite-1 (a pipeline with an op header, inputs and returns),
regression-1 (checks.cadforai.json and tests/regression/cases/R-*.json) and rules-1 (rule packs run by check.rules;
core.resources validates every rule pack against it on load). tools/gen_schemas.py writes them to schemas/.
"""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.schemas import register_schema

__all__ = ["composite_schema", "pipeline_schema", "regression_schema", "rules_schema"]

_DRAFT = "https://json-schema.org/draft/2020-12/schema"
_STRINGS = {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}


def _step() -> dict[str, Any]:
    return {
        "type": "object",
        "description": "one step: an op call with params, assertions and options",
        "required": ["op"],
        "properties": {
            "op": {"type": "string", "minLength": 1, "description": "op name, optionally name@major"},
            "with": {"type": "object", "description": "params; '$ref' strings and '=expr' strings are resolved"},
            "assert": dict(_STRINGS, description="expressions over the step's result (bare names read data.<name>)"),
            "needs": dict(_STRINGS, description="extra dependencies (step ids)"),
            "foreach": {
                "type": "object",
                "description": "var -> list (or a $vars ref): the step expands to id[0], id[1], ...",
                "additionalProperties": {"anyOf": [{"type": "array", "minItems": 1}, {"type": "string"}]},
            },
            "when": {"type": "string", "description": "expression; false -> skipped; has_baseline is defined"},
            "save": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$", "description": "workspace name"},
            "timeout_s": {"type": "number", "exclusiveMinimum": 0},
            "retries": {"type": "integer", "minimum": 0, "description": "idempotent ops only"},
            "repeat": {"type": "integer", "minimum": 1, "description": "run N times uncached and compare outputs"},
            "continue": {"type": "boolean", "description": "default true: other branches run after a failure"},
        },
        "additionalProperties": False,
    }


def _body_properties() -> dict[str, Any]:
    return {
        "cadforai": {"const": 1, "description": "format version"},
        "description": {"type": "string"},
        "vars": {"type": "object"},
        "defaults": {
            "type": "object",
            "description": "timeout_s and retries set step options; other keys default op params",
        },
        "matrix": {
            "type": "object",
            "description": "var -> list: the whole pipeline runs once per combination (row-major order)",
            "additionalProperties": {"type": "array", "minItems": 1},
        },
        "baseline": {"type": "string", "description": "last | none | <baseline name> | r:<run id>"},
        "plugins": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "object", "additionalProperties": _step(), "description": "step id -> step"},
        "outputs": {"type": "object", "description": "name -> $ref"},
    }


def pipeline_schema() -> dict[str, Any]:
    """pipeline-1: a *.cadforai.json|yaml pipeline file (section 5.2)."""
    props = _body_properties()
    props["name"] = {"type": "string", "pattern": "^[a-z0-9_-]+$"}
    return {
        "$schema": _DRAFT,
        "title": "CAD_For_AI pipeline, format 1",
        "type": "object",
        "required": ["cadforai", "name", "steps"],
        "properties": props,
        "additionalProperties": False,
    }


def composite_schema() -> dict[str, Any]:
    """composite-1: a pipeline file with an op header, inputs and returns (section 7.5)."""
    props = _body_properties()
    props["name"] = {"type": "string", "pattern": "^[a-z0-9_-]+$"}
    props["op"] = {
        "type": "object",
        "required": ["name", "version"],
        "properties": {
            "name": {"type": "string", "pattern": "^x\\.[a-z][a-z0-9_]*\\.[a-z][a-z0-9_]*$"},
            "version": {"type": "string", "pattern": "^\\d+\\.\\d+\\.\\d+$"},
            "summary": {"type": "string", "maxLength": 90},
            "stability": {"enum": ["experimental", "beta", "stable", "deprecated"]},
            "keywords": {"type": "array", "items": {"type": "string"}},
        },
        "additionalProperties": False,
    }
    props["inputs"] = {
        "type": "object",
        "additionalProperties": {
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"enum": ["ref", "float", "int", "str", "bool", "list", "dict"]},
                "kinds": {"type": "array", "items": {"type": "string"}},
                "unit": {"type": "string"},
                "default": {},
                "doc": {"type": "string"},
            },
            "additionalProperties": False,
        },
    }
    props["returns"] = {
        "type": "object",
        "additionalProperties": {
            "type": "object",
            "required": ["from"],
            "properties": {"from": {"type": "string"}, "unit": {"type": "string"}, "doc": {"type": "string"}},
            "additionalProperties": False,
        },
    }
    return {
        "$schema": _DRAFT,
        "title": "CAD_For_AI composite op, format 1",
        "type": "object",
        "required": ["cadforai", "op", "steps"],
        "properties": props,
        "additionalProperties": False,
    }


def regression_schema() -> dict[str, Any]:
    """regression-1: checks.cadforai.json and tests/regression/cases/R-*.json (section 8.15)."""
    case = {
        "type": "object",
        "required": ["id", "op", "assert"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "title": {"type": "string"},
            "op": {"type": "string", "minLength": 1},
            "with": {"type": "object"},
            "assert": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            "near_policy": {"enum": ["warn", "fail"], "description": "default fail"},
            "source": {"type": "string"},
            "pinned": {"type": "boolean", "description": "name@vN in with is meant: newer versions do not matter"},
        },
    }
    return {
        "$schema": _DRAFT,
        "title": "CAD_For_AI regression cases, format 1",
        "type": "object",
        "required": ["cadforai", "cases"],
        "properties": {
            "cadforai": {"const": 1},
            "description": {"type": "string"},
            "cases": {"type": "array", "items": case},
        },
        "additionalProperties": False,
    }


def rules_schema() -> dict[str, Any]:
    """rules-1: a rule pack (section 7.5) run by check.rules."""
    rule = {
        "type": "object",
        "required": ["id", "op", "assert"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "op": {"type": "string", "minLength": 1},
            "with": {"type": "object"},
            "assert": _STRINGS,
            "sev": {"enum": ["fail", "warn"]},
            "why": {"type": "string"},
        },
    }
    return {
        "$schema": _DRAFT,
        "title": "CAD_For_AI rule pack, format 1",
        "type": "object",
        "required": ["rules", "checks"],
        "properties": {
            "rules": {"type": "string", "minLength": 1},
            "version": {"type": "string"},
            "source": {"type": "string"},
            "description": {"type": "string"},
            "checks": {"type": "array", "items": rule},
        },
    }


register_schema("pipeline-1", pipeline_schema)
register_schema("composite-1", composite_schema)
register_schema("regression-1", regression_schema)
register_schema("rules-1", rules_schema)

"""JSON Schemas of the extension file formats (section 7.5) and the small validator every loader uses.

Schemas: pipeline-1, composite-1, rules-1, regression-1, config-1, std-table-1, plugin-index-1 and profile-<kind>-1
for each registered profile kind. Packages contribute them with `register_schema(name, fn)`; tools/gen_schemas.py
writes them to schemas/. `validate` supports the subset the generators emit (type, required, properties, enum,
minimum/maximum, items, additionalProperties) plus const, anyOf/oneOf, prefixItems, minItems/maxItems, pattern and
minLength/maxLength, ignores every other keyword (descriptions, x-* annotations, if/then), and reports every problem
at once with its JSON path.

Registration follows the other extension points: the schema function is recorded in the process-wide extension store
(kind "schema"), so the manifest's extension index finds the owner module lazily; the same module may replace its
own schema, another module taking a registered name raises ValueError.
"""

from __future__ import annotations

import contextlib
import copy
import difflib
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = ["get_schema", "problems", "register_schema", "schema_names", "validate"]

_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]*-[0-9]+$")  # "pipeline-1", "profile-printer-1"
_MAX_LISTED = 12  # problems spelled out in one error message (the rest are counted)
_FIXES = {
    "E_SCHEMA_INVALID": "fix the listed problems of the file",
    "E_PROFILE_INVALID": "fix the listed keys of the profile file",
    "E_PIPELINE_INVALID": "fix the listed problems of the pipeline file",
}


def register_schema(name: str, fn: Callable[[], Mapping[str, Any]]) -> None:
    """Register schema `name` ("pipeline-1"); `fn` builds the JSON Schema 2020-12 document on demand."""
    _register(name, fn, str(sys._getframe(1).f_globals.get("__name__", "")))


def _register(name: str, fn: Callable[[], Mapping[str, Any]], module: str) -> None:
    """register_schema with an explicit owner module (profile kinds register their schema for their own module)."""
    from cad_for_ai.core.extensions import extension_owner, record_extension

    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"register_schema: name {name!r} must look like '<format>-<major>', e.g. 'pipeline-1'")
    if not callable(fn):
        raise TypeError(f"register_schema({name!r}): fn must be a callable returning the schema document")
    owner = extension_owner("schema", name)
    if owner is not None and owner != module:
        raise ValueError(f"register_schema: schema {name!r} is already registered by {owner!r}")
    record_extension("schema", name, fn, module=module)


def _builtins() -> None:
    """Import the core modules that register the core's schemas (config-1, profile-<kind>-1)."""
    import cad_for_ai.core.config
    import cad_for_ai.core.profiles  # noqa: F401


def _schema_fn(name: str) -> Callable[[], Mapping[str, Any]] | None:
    from cad_for_ai.core.extensions import lookup_extension

    _builtins()
    fn = lookup_extension("schema", name)
    if fn is None:
        try:
            from cad_for_ai.core.registry import active

            fn = active().extension("schema", name)
        except Exception:  # noqa: BLE001 - a broken manifest must not hide the not-found error raised below
            fn = None
    return fn if callable(fn) else None


def get_schema(name: str) -> dict[str, Any]:
    """The JSON Schema document `name` (built by its registered function); unknown -> E_SCHEMA_INVALID."""
    fn = _schema_fn(name)
    if fn is None:
        known = schema_names()
        raise CadError(
            "E_SCHEMA_INVALID",
            f"no schema named {name!r}",
            "use one of the registered schema names (allowed)",
            allowed=known,
            did_you_mean=difflib.get_close_matches(str(name), known, n=3, cutoff=0.6),
        )
    doc = fn()
    if not isinstance(doc, Mapping):
        raise CadError("E_INTERNAL", f"schema {name!r} is not a JSON object", "report it: fix the schema function")
    return copy.deepcopy(dict(doc))


def schema_names() -> list[str]:
    """Every registered schema name, sorted (this process's registrations and the manifest's extension index)."""
    from cad_for_ai.core.extensions import extension_records

    _builtins()
    names = {key for _, key, _ in extension_records("schema")}
    with contextlib.suppress(Exception):  # a broken manifest: this process's schemas are still listed
        from cad_for_ai.core.registry import active

        names |= set(active().extension_keys("schema"))
    return sorted(names)


def validate(data: Any, schema: str | Mapping[str, Any], *, code: str = "E_SCHEMA_INVALID", source: str = "") -> None:
    """Validate `data` against a schema (name or document); raise CadError `code` (E_SCHEMA_INVALID,
    E_PIPELINE_INVALID or E_PROFILE_INVALID) listing every problem with its JSON path, prefixed by `source`."""
    doc = get_schema(schema) if isinstance(schema, str) else schema
    found = problems(data, doc)
    if not found:
        return
    shown = found[:_MAX_LISTED]
    text = "; ".join(shown)
    if len(found) > len(shown):
        text += f"; and {len(found) - len(shown)} more"
    prefix = f"{source}: " if source else ""
    raise CadError(code, prefix + text, _FIXES.get(code, "fix the listed problems"))


def problems(data: Any, schema: Mapping[str, Any], path: str = "$") -> list[str]:
    """Every problem of `data` against `schema` as "<json path>: <problem>" (empty when valid)."""
    out: list[str] = []
    _check(data, schema, path, out)
    return out


# ---------------------------------------------------------------------------------------------------------------
# the validator


def _brief(value: Any) -> str:
    text = repr(value) if not isinstance(value, str) else f"'{value}'"
    if isinstance(value, Mapping):
        text = "an object"
    elif isinstance(value, (list, tuple)):
        text = f"an array of {len(value)}"
    return text if len(text) <= 40 else text[:37] + "..."


def _type_ok(value: Any, t: str) -> bool:
    if t == "object":
        return isinstance(value, Mapping)
    if t == "array":
        return isinstance(value, (list, tuple))
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    if isinstance(value, bool):
        return False
    if t == "integer":
        return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value) and value.is_integer())
    if t == "number":
        return isinstance(value, (int, float)) and (not isinstance(value, float) or math.isfinite(value))
    return True  # an unknown type name constrains nothing


def _same(a: Any, b: Any) -> bool:
    """JSON equality: booleans never equal numbers, 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _describe(schema: Mapping[str, Any]) -> str:
    if "enum" in schema:
        return "one of " + ", ".join(_brief(v) for v in schema["enum"])
    if "const" in schema:
        return _brief(schema["const"])
    t = schema.get("type")
    if isinstance(t, list):
        return " or ".join(str(x) for x in t)
    if isinstance(t, str):
        return t
    members = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(members, list):
        return " or ".join(_describe(m) for m in members if isinstance(m, Mapping))
    return "a valid value"


def _check(value: Any, schema: Any, path: str, out: list[str]) -> None:
    if schema is True or schema is None:
        return
    if schema is False:
        out.append(f"{path}: not allowed")
        return
    if not isinstance(schema, Mapping):
        return
    members = schema.get("anyOf", schema.get("oneOf"))
    if (
        isinstance(members, Sequence)
        and not isinstance(members, str)
        and not any(not problems(value, m, path) for m in members)
    ):
        out.append(f"{path}: expected {_describe(schema)}, got {_brief(value)}")
        return
    if "const" in schema and not _same(value, schema["const"]):
        out.append(f"{path}: expected {_brief(schema['const'])}, got {_brief(value)}")
        return
    if "enum" in schema and not any(_same(value, v) for v in schema["enum"]):
        out.append(f"{path}: expected one of {', '.join(_brief(v) for v in schema['enum'])}, got {_brief(value)}")
        return
    t = schema.get("type")
    if t is not None:
        types = [t] if isinstance(t, str) else list(t)
        if types and not any(_type_ok(value, x) for x in types):
            out.append(f"{path}: expected {' or '.join(str(x) for x in types)}, got {_brief(value)}")
            return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        _check_number(value, schema, path, out)
    elif isinstance(value, str):
        _check_string(value, schema, path, out)
    elif isinstance(value, (list, tuple)):
        _check_array(value, schema, path, out)
    elif isinstance(value, Mapping):
        _check_object(value, schema, path, out)


def _check_number(value: float, schema: Mapping[str, Any], path: str, out: list[str]) -> None:
    if "minimum" in schema and value < schema["minimum"]:
        out.append(f"{path}: {value:g} is below the minimum {schema['minimum']:g}")
    if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
        out.append(f"{path}: {value:g} must be > {schema['exclusiveMinimum']:g}")
    if "maximum" in schema and value > schema["maximum"]:
        out.append(f"{path}: {value:g} is above the maximum {schema['maximum']:g}")
    if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
        out.append(f"{path}: {value:g} must be < {schema['exclusiveMaximum']:g}")


def _check_string(value: str, schema: Mapping[str, Any], path: str, out: list[str]) -> None:
    if "minLength" in schema and len(value) < int(schema["minLength"]):
        out.append(f"{path}: shorter than {schema['minLength']} characters")
    if "maxLength" in schema and len(value) > int(schema["maxLength"]):
        out.append(f"{path}: longer than {schema['maxLength']} characters")
    pattern = schema.get("pattern")
    if isinstance(pattern, str):
        try:
            matched = re.search(pattern, value) is not None
        except re.error:
            matched = True
        if not matched:
            out.append(f"{path}: {_brief(value)} does not match {pattern}")


def _check_array(value: Sequence[Any], schema: Mapping[str, Any], path: str, out: list[str]) -> None:
    if "minItems" in schema and len(value) < int(schema["minItems"]):
        out.append(f"{path}: needs at least {schema['minItems']} items, got {len(value)}")
    if "maxItems" in schema and len(value) > int(schema["maxItems"]):
        out.append(f"{path}: takes at most {schema['maxItems']} items, got {len(value)}")
    prefix = schema.get("prefixItems")
    start = 0
    if isinstance(prefix, Sequence) and not isinstance(prefix, str):
        for i, sub in enumerate(prefix):
            if i < len(value):
                _check(value[i], sub, f"{path}[{i}]", out)
        start = len(prefix)
    items = schema.get("items")
    if isinstance(items, Mapping):
        for i in range(start, len(value)):
            _check(value[i], items, f"{path}[{i}]", out)
    elif items is False and len(value) > start:
        out.append(f"{path}: takes at most {start} items")


def _check_object(value: Mapping[str, Any], schema: Mapping[str, Any], path: str, out: list[str]) -> None:
    for key in schema.get("required") or ():
        if key not in value:
            out.append(f"{_join(path, key)}: missing")
    props = schema.get("properties") or {}
    extra = schema.get("additionalProperties", True)
    for key, sub in value.items():
        if key in props:
            _check(sub, props[key], _join(path, key), out)
        elif extra is False:
            close = difflib.get_close_matches(str(key), [str(k) for k in props], n=1, cutoff=0.6)
            hint = f" (did you mean {close[0]}?)" if close else ""
            out.append(f"{_join(path, key)}: unknown key{hint}")
        elif isinstance(extra, Mapping):
            _check(sub, extra, _join(path, key), out)


def _join(path: str, key: Any) -> str:
    text = str(key)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        return f"{path}.{text}"
    return f"{path}[{text!r}]"

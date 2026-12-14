"""Standard table shapes understood by Ctx.table, and checked reads of dimensional fields."""

from __future__ import annotations

import math
import re
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.schemas import register_schema


def table_schema() -> dict[str, Any]:
    """Accept keyed records, a list of records, or rows indexed by the first of their named columns."""
    text = {"type": "string", "minLength": 1}
    records = {"type": "object", "additionalProperties": {"type": "object"}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Standard table",
        "anyOf": [
            records,
            {"type": "array", "items": {"type": "object"}},
            {"type": "object", "required": ["rows"], "properties": {"source": text, "rows": records}},
            {
                "type": "object",
                "required": ["cols", "rows"],
                "properties": {
                    "source": text,
                    "cols": {"type": "array", "items": text, "minItems": 1},
                    "rows": {"type": "array", "items": {"type": "array", "minItems": 1}},
                },
            },
        ],
    }


register_schema("std-table-1", table_schema)


def table_name(name: str) -> str:
    """Canonical spelling of ISO tables. Keep plugin names case sensitive."""
    name = name.strip()
    iso = re.fullmatch(r"ISO\s*(\d+)", name, re.IGNORECASE)
    return f"iso{iso[1]}" if iso else name


def size_row(ctx: Ctx, table: str, size: str, *, param: str = "size") -> dict[str, Any]:
    """Load one row through the cache-aware resolver. A local override can change any of these tables."""
    try:
        row = ctx.table(table, size)
    except CadError as exc:
        if exc.code != "E_REF_NOT_FOUND" or exc.allowed is None:
            raise
        raise CadError(
            "E_PARAM_RANGE",
            f"{table} has no row for {size!r}",
            "choose a listed bearing designation, e.g. 608" if param == "designation" else "choose a listed size",
            param=param,
            allowed=exc.allowed,
            did_you_mean=exc.did_you_mean,
        ) from exc
    if not isinstance(row, dict):
        raise CadError("E_SCHEMA_INVALID", f"{table} {size} needs a record", f"check the {table}.json override")
    return row


def dimensions(ctx: Ctx, table: str, size: str, *fields: str) -> tuple[float, ...]:
    """Positive dimensions in caller order."""
    row = size_row(ctx, table, size)
    values = []
    for field in fields:
        value = row.get(field)
        if type(value) not in (int, float) or not 0 < value < math.inf:
            raise CadError(
                "E_SCHEMA_INVALID",
                f"{table} {size} needs a positive number for {field}",
                f"check the {table}.json override",
            )
        values.append(float(value))
    return tuple(values)

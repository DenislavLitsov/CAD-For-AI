"""Query a standards table through the normal workspace, plugin and package resolver."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.std import tables


def _as_table(raw: Any) -> dict[str, list[Any]]:
    """Convert all supported table shapes to compact columns and rows, retaining the lookup key."""
    if isinstance(raw, dict) and "cols" in raw and isinstance(raw.get("rows"), list):
        cols, rows = raw["cols"], raw["rows"]
        if len(set(cols)) != len(cols) or any(len(row) != len(cols) for row in rows):
            raise CadError("E_SCHEMA_INVALID", "inconsistent table columns", "supply one value per unique column")
        return {"cols": cols, "rows": rows}
    records = raw.get("rows", raw) if isinstance(raw, dict) else raw
    keyed = isinstance(records, dict)
    items = list(records.items()) if keyed else list(enumerate(records))
    cols = list(dict.fromkeys(k for _, row in items for k in row))
    rows = [[row.get(c) for c in cols] for _, row in items]
    if keyed:
        key_name = "key"
        while key_name in cols:
            key_name = "_" + key_name
        return {"cols": [key_name, *cols], "rows": [[k, *row] for (k, _), row in zip(items, rows)]}
    return {"cols": cols, "rows": rows}


@op(
    "std.lookup",
    version="1.0.0",
    returns={
        "row": Metric("table", "one record for key", "map", priority=0),
        "rows": Metric("table", "the whole table when key is omitted", "table"),
        "source": Metric("str", "source of the selected record or table", priority=0),
    },
    cost="instant",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_REF_SYNTAX", "E_SCHEMA_INVALID"),
    keywords=("metric screw dimensions", "sheet gauge", "bolt grades", "standard parts", "catalogue", "bearing"),
    validated_by=(
        "tests/ops/std/test_lookup.py::test_grade",
        "tests/ops/std/test_lookup.py::test_plugin_formats",
    ),
    examples=[
        Example({"table": "iso4762", "key": "M4"}, expect={"row.head_d_mm": (7, 0)}),
        Example({"table": "bolt_grades", "key": "8.8"}, expect={"row.proof_mpa": (580, 0)}),
        Example({"table": "iso7089"}, expect={"rows[0].d1_mm": (2.2, 0)}),
    ],
)
def lookup(ctx: Ctx, table: str, key: str | None = None) -> Result:
    """Get sourced dimensions or properties without constructing a model.

    Args:
        table: table name, e.g. ISO4762, iso261, bolt_grades, sheet_gauges or bearings_ball.
        key: first column, e.g. M6, 8.8, 16 or 608. Omit for all rows.
    """
    name = tables.table_name(table)
    raw = ctx.table(name)
    source = raw.get("source") if isinstance(raw, dict) else None
    if key is not None:
        row = ctx.table(name, key)
        if not isinstance(row, dict):
            raise CadError("E_REF_NOT_FOUND", f"{key!r} is not a row", "omit key to see available rows", param="key")
        source = row.get("source", source)
        data = {"row": row}
        summary = f"{name} row {key}"
    else:
        tab = _as_table(raw)
        data = {"rows": tab}
        summary = f"{name}, {len(tab['rows'])} rows"
    data["source"] = source if isinstance(source, str) else "unspecified"
    return Result(data=data, summary=summary[:155], method="analytic", accuracy={"rel": 0.0})

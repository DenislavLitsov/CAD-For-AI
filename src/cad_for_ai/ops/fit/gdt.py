"""Signed dimension chains with projected position zones."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result


@op(
    "fit.gdt_stack",
    version="1.0.0",
    returns={
        "nominal_mm": Metric("mm", "nominal stack"),
        "std_mm": Metric("mm", "standard deviation of the stack"),
        "contributions": Metric("table", "link and share of worst-case width or variance", shape="table"),
        "zones": Metric("table", "position zone and projected allowance", shape="table"),
        "min_mm": Metric("mm", "lower limit of the stack", priority=0),
        "max_mm": Metric("mm", "upper limit of the stack", priority=0),
        "range_mm": Metric("mm", "upper limit minus lower limit"),
    },
    acceptance=[
        Case(
            {
                "chain": [
                    {"name": "a", "nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
                    {"name": "b", "nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
                    {"name": "position", "position_d_mm": 0.2},
                ],
            },
            {"min_mm": (19.7, 1e-6), "max_mm": (20.3, 1e-6), "range_mm": (0.6, 1e-6)},
            "worst case at nominal 20 mm, each side adds 0.1 + 0.1 + 0.2 / 2 = 0.3 mm",
        )
    ],
    stability="stable",
    cost="fast",
    errors=["E_PARAM_MISSING", "E_PARAM_TYPE", "E_PARAM_CONFLICT", "E_PARAM_RANGE", "E_TOO_LARGE"],
    keywords=["tolerance chain", "geometric tolerances", "position diameter", "GD&T", "RSS", "worst case"],
    validated_by=["tests/ops/fit/test_gdt.py::test_position_radius", "tests/ops/fit/test_gdt.py::test_invalid_zone"],
)
def gdt_stack(ctx: Ctx, chain: list[dict], method: Literal["worst", "rss"] = "worst") -> Result:
    """Combine dimensional and geometric tolerances in a linear stack.

    Args:
        chain: dimension links as in fit.stackup or position links with position_d_mm, the diameter of the
            tolerance zone. A position link contributes its radius along the stack.
        method: worst case or root sum of squares.

    Notes:
        Each position diameter is projected onto the stack as a symmetric radial allowance.
        RSS uses the fit.stackup distribution assumptions. Datum shifts and material modifiers are excluded.
    """
    from cad_for_ai.lib.fits.stackup import evaluate, parse_chain

    if not chain:
        raise CadError("E_PARAM_MISSING", "empty chain", "add dimension or position links", param="chain")
    if len(chain) > 10000:
        raise CadError("E_TOO_LARGE", "too many links", "use at most 10,000 links")
    links = []
    zones = []
    for i, row in enumerate(chain):
        if "position_d_mm" not in row:
            links.append(row)
            continue
        path = f"chain[{i}].position_d_mm"
        if set(row) - {"name", "position_d_mm", "dir", "dist"}:
            raise CadError(
                "E_PARAM_CONFLICT",
                "ambiguous position link",
                "give dimensions and position zones in separate links",
                param=path,
            )
        value = row["position_d_mm"]
        if type(value) not in (int, float, str):
            raise CadError("E_PARAM_TYPE", "position diameter must be a length", "supply a length in mm", param=path)
        radius = ctx.convert(value, "mm", path) / 2
        if not 0 <= radius < math.inf:
            raise CadError("E_PARAM_RANGE", "invalid position diameter", "use a nonnegative diameter", param=path)
        links.append(
            {
                **{k: v for k, v in row.items() if k != "position_d_mm"},
                "nominal_mm": 0,
                "minus_mm": radius,
                "plus_mm": radius,
            }
        )
        zones.append([row.get("name", str(i + 1)), 2 * radius, radius])
    data = evaluate(ctx, parse_chain(ctx, links), method, 1000, 0, 3.0)
    data["zones"] = {"cols": ["name", "position_d_mm", "radius_mm"], "rows": zones}
    return Result(
        data=data,
        method="analytic",
        summary=f"{method} stack {data['min_mm']:.6g} to {data['max_mm']:.6g} mm, {len(zones)} position zones",
    )

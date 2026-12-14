"""Starting fits for common mechanical purposes."""

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.lib.fits.iso286 import band, limits

# Common hole- and shaft-basis pairs from ANSI B4.2-1978. A fit name alone
# cannot guarantee interference at all sizes, so return the signed limits.
_PAIRS = {
    "running": ("H8/f7", "H9/e8", "H11/c11"),
    "sliding": ("H7/g6", "G7/h6"),
    "locational_clearance": ("H7/h6", "H8/h7"),
    "locational_transition": ("H7/k6", "H7/n6"),
    "press": ("H7/p6", "H7/s6"),
    "shrink": ("H7/u6", "U7/h6"),
}


@op(
    "fit.suggest",
    version="1.0.0",
    returns={
        "rows": Metric("table", "fit, clearance_min_mm and clearance_max_mm", "table", priority=0),
        "count": Metric("count", "number of candidate fits"),
    },
    cost="instant",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID"),
    keywords=("pick a tolerance", "slip fit", "running fit", "press fit", "shrink fit", "shaft and hole"),
    validated_by=("tests/ops/fit/test_suggest.py::test_sliding",),
    examples=[Example({"nominal_mm": 25, "purpose": "sliding"}, expect={"count": (2, 0)})],
)
def suggest(
    ctx: Ctx,
    nominal_mm: PosLength,
    purpose: Literal["running", "sliding", "locational_clearance", "locational_transition", "press", "shrink"],
) -> Result:
    """List candidate ISO fits and signed gaps. Check loads and temperature separately.

    Args:
        nominal_mm: basic diameter up to 500 mm.
        purpose: intended motion or location.
    """
    row = band(ctx, nominal_mm)
    rows = []
    for fit in _PAIRS[purpose]:
        hole, shaft = fit.split("/")
        pair = limits(row, nominal_mm, hole, shaft)
        rows.append([fit, pair["clearance_min_mm"], pair["clearance_max_mm"]])
    return Result(
        data={"rows": {"cols": ["fit", "clearance_min_mm", "clearance_max_mm"], "rows": rows}, "count": len(rows)},
        method="analytic",
        accuracy={"rel": 0},
        summary=f"{purpose} at {nominal_mm:g} mm: {', '.join(_PAIRS[purpose])}",
    )

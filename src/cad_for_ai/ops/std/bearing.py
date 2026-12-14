"""Radial ball bearing envelopes and catalogue loads."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.std import fasteners, tables


@op(
    "std.bearing",
    version="1.0.0",
    produces="any",
    cost="fast",
    stability="stable",
    returns={
        "d_mm": Metric("mm", "bore diameter", priority=0),
        "outer_d_mm": Metric("mm", "outer diameter", priority=0),
        "width_mm": Metric("mm", "axial width", priority=0),
        "cr_n": Metric("n", "dynamic radial rating"),
        "c0r_n": Metric("n", "static radial rating"),
        "mass_g": Metric("g", "catalogue mass"),
    },
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_DEP_MISSING", "E_TOO_LARGE", "E_GEOM_OP_FAILED"),
    keywords=("deep groove ball bearing", "press fit", "radial bearing", "608"),
    examples=[Example({"kernel": "mesh"}, expect={"d_mm": (8, 0), "outer_d_mm": (22, 0), "width_mm": (7, 0)})],
    validated_by=("tests/ops/std/test_bearing.py::test_608",),
)
def bearing(ctx: Ctx, designation: str = "608", kernel: Literal["brep", "mesh"] = "brep") -> Result:
    """Build a deep-groove bearing envelope and look up its catalogue mass and load ratings.

    Args:
        designation: code such as 608 or 6202, see std.lookup table=bearings_ball.
        kernel: B-rep or triangle mesh.

    Notes:
        The envelope is an annulus on +Z from z=0. Ratings depend on the supplier.
    """
    designation = designation.strip()
    row = tables.size_row(ctx, "bearings_ball", designation, param="designation")
    data = {
        field: fasteners.positive(row, field) for field in ("d_mm", "outer_d_mm", "width_mm", "cr_n", "c0r_n", "mass_g")
    }
    d, D, b = data["d_mm"], data["outer_d_mm"], data["width_mm"]
    form, model = fasteners.ring(ctx, kernel, d, D, b)
    return form.result(model, data, f"{designation} envelope {d:g} x {D:g} x {b:g} mm, catalogue {data['mass_g']:g} g")

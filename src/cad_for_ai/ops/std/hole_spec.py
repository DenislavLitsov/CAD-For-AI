"""Metric holes for screw shanks, tapped holes, recessed heads and heat-set inserts."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.std.tables import dimensions


@op(
    "std.hole_spec",
    version="1.0.0",
    returns={
        "diameter_mm": Metric("mm", "drill or through diameter", priority=0),
        "tap_drill_mm": Metric("mm", "cutting tap drill"),
        "cbore_d_mm": Metric("mm", "counterbore diameter"),
        "cbore_depth_mm": Metric("mm", "counterbore depth"),
        "csk_d_mm": Metric("mm", "countersink mouth diameter"),
        "csk_angle_deg": Metric("deg", "included angle"),
        "heatset_d_mm": Metric("mm", "insert pocket diameter"),
        "heatset_depth_mm": Metric("mm", "blind pocket depth"),
    },
    cost="instant",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID"),
    keywords=(
        "clearance hole",
        "screw shank",
        "tap drill size",
        "counterbored hole",
        "countersink",
        "heat-set insert",
        "ISO 273",
    ),
    validated_by=(
        "tests/ops/std/test_hole_spec.py::test_clearance_series",
        "tests/ops/std/test_hole_spec.py::test_tap_drills",
        "tests/ops/std/test_hole_spec.py::test_recesses",
        "tests/ops/std/test_hole_spec.py::test_heatset",
    ),
    examples=[
        Example({"size": "M8"}, expect={"diameter_mm": (9, 0)}),
        Example({"size": "M6", "kind": "tap"}, expect={"tap_drill_mm": (5, 0)}),
        Example({"kind": "cbore"}, expect={"cbore_d_mm": (11, 0), "cbore_depth_mm": (6.4, 0)}),
        Example({"kind": "csk"}, expect={"csk_d_mm": (13.7, 0), "csk_angle_deg": (90, 0)}),
        Example({"kind": "heatset", "size": "M3"}, expect={"heatset_d_mm": (4, 0), "heatset_depth_mm": (6.7, 0)}),
    ],
)
def hole_spec(
    ctx: Ctx,
    size: str = "M6",
    kind: Literal["clearance", "tap", "cbore", "csk", "heatset"] = "clearance",
    fit: Literal["fine", "medium", "coarse"] = "medium",
    head: str = "auto",
) -> Result:
    """Look up a metric screw hole or insert pocket.

    Args:
        size: metric size without pitch, e.g. M3.
        kind: tap uses coarse pitch. Heatset assumes a CNC Kitchen standard insert.
        fit: ISO 273 shank clearance series.
        head: auto selects ISO4762 for cbore, ISO10642 for csk.
    """
    size = size.strip().upper()
    head = head.strip().upper().replace(" ", "")
    expected = {"cbore": "ISO4762", "csk": "ISO10642"}.get(kind)
    if head != "AUTO" and head != expected:
        raise CadError(
            "E_PARAM_RANGE",
            f"head {head!r} is incompatible with {kind}",
            f"use head={expected or 'auto'}",
            param="head",
            retry={"head": expected or "auto"},
        )

    if kind == "tap":
        (diameter,) = dimensions(ctx, "tap_drills", size, "drill_mm")
        data = {"diameter_mm": diameter, "tap_drill_mm": diameter}
        summary = f"{size} coarse tap drill {diameter:g} mm"
    elif kind == "heatset":
        diameter, depth = dimensions(ctx, "heatset_generic", size, "heatset_d_mm", "heatset_depth_mm")
        data = {"diameter_mm": diameter, "heatset_d_mm": diameter, "heatset_depth_mm": depth}
        summary = f"{size} CNC Kitchen standard insert, pocket {diameter:g} mm x {depth:g} mm deep"
    else:
        (diameter,) = dimensions(ctx, "iso273", size, f"{fit}_mm")
        data = {"diameter_mm": diameter}
        summary = f"{size} {fit} clearance {diameter:g} mm"
        if kind == "cbore":
            bore, depth = dimensions(ctx, "din974_1", size, "cbore_d_mm", "cbore_depth_mm")
            if bore <= diameter:
                raise CadError(
                    "E_SCHEMA_INVALID",
                    f"{size} counterbore must be wider than its {diameter:g} mm hole",
                    "check the din974_1 and iso273 tables",
                )
            data.update(cbore_d_mm=bore, cbore_depth_mm=depth)
            summary += f", ISO4762 counterbore {bore:g} mm x {depth:g} mm deep"
        elif kind == "csk":
            mouth, angle = dimensions(ctx, "din74_f", size, "csk_d_mm", "csk_angle_deg")
            if mouth <= diameter or angle >= 180:
                raise CadError(
                    "E_SCHEMA_INVALID",
                    f"{size} countersink needs a mouth wider than {diameter:g} mm and angle below 180 deg",
                    "check the din74_f and iso273 tables",
                )
            data.update(csk_d_mm=mouth, csk_angle_deg=angle)
            summary += f", ISO10642 countersink {mouth:g} mm at {angle:g} deg"

    return Result(data=data, summary=summary, method="analytic", accuracy={"rel": 0.0})

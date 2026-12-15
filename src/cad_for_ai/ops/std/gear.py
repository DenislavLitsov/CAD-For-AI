"""Generate involute gears and straight racks."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, NonNegLength, PosLength
from cad_for_ai.lib.std import gears


@op(
    "std.gear",
    version="1.1.0",
    produces="any",
    cost="slow",
    stability="beta",
    returns={
        "pitch_d_mm": Metric("mm", "spur pitch diameter", priority=0),
        "tip_d_mm": Metric("mm", "spur outside diameter", priority=0),
        "root_d_mm": Metric("mm", "spur root diameter"),
        "base_d_mm": Metric("mm", "spur base circle"),
        "tooth_thickness_mm": Metric("mm", "thickness at reference pitch"),
        "pitch_mm": Metric("mm", "circular or linear pitch"),
        "length_mm": Metric("mm", "rack length"),
        "base_pitch_mm": Metric("mm", "pitch along the line of action"),
        "tip_width_mm": Metric("mm", "tooth width across the rack tip or arc length at the spur tip"),
        "root_gap_mm": Metric("mm", "space between teeth at the root, measured along the rack or root circle"),
    },
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"),
    keywords=("involute gear", "pinion", "rack", "profile shift", "spur gear"),
    validated_by=(
        "tests/ops/std/test_gear.py::test_spur",
        "tests/ops/std/test_gear.py::test_rack",
        "tests/ops/std/test_gear.py::test_mating_pair_rolls_without_overlap",
    ),
    examples=[
        Example(
            {"module_mm": 2},
            expect={"pitch_d_mm": (40, 0), "tip_d_mm": (44, 0), "root_d_mm": (35, 0), "base_d_mm": (37.5877, 0.0001)},
        ),
        Example({"kind": "rack", "teeth": 5}, expect={"length_mm": (15.708, 0.001)}),
    ],
)
def gear(
    ctx: Ctx,
    kind: Literal["spur", "rack"] = "spur",
    module_mm: PosLength = 1,
    teeth: int = 20,
    width_mm: PosLength = 5,
    pressure_deg: Angle = 20,
    profile_shift: float = 0,
    backlash_mm: NonNegLength = 0,
    bore_mm: NonNegLength = 0,
    kernel: Literal["mesh", "brep"] = "mesh",
) -> Result:
    """Extrude a spur gear or matching rack with ideal flanks and sharp roots.

    Args:
        kind: spur on Z or rack along X.
        module_mm: transverse module.
        teeth: tooth count.
        width_mm: face width along +Z.
        pressure_deg: reference pressure angle.
        profile_shift: displacement in modules.
        backlash_mm: pitch thickness removed from this gear.
        bore_mm: spur shaft hole diameter.
        kernel: triangle mesh or B-rep.
    """
    rack = kind == "rack"
    g = gears.Gear.make(module_mm, teeth, pressure_deg, profile_shift, backlash_mm, bore_mm, rack)
    model, tol = gears.solid(ctx, g, width_mm, bore_mm, rack, kernel)
    data = {"tooth_thickness_mm": g.thickness, "pitch_mm": g.pitch, "base_pitch_mm": g.pitch * math.cos(g.pressure)}
    if rack:
        data["length_mm"] = g.pitch * teeth
        tip, root = g.rack_widths()
        data.update(tip_width_mm=2 * tip, root_gap_mm=g.pitch - 2 * root)
    else:
        start, end = g.range()
        data.update(
            tip_width_mm=2 * g.tip * g.half_angle(end),
            root_gap_mm=g.root * (math.tau / teeth - 2 * g.half_angle(start)),
        )
        data.update(pitch_d_mm=module_mm * teeth, base_d_mm=2 * g.base, tip_d_mm=2 * g.tip, root_d_mm=2 * g.root)
    return Result(
        data=data,
        models={"out": model},
        method="tess" if kernel == "mesh" else "exact_brep",
        accuracy={"abs_mm": tol},
        summary=f"{kind}, {teeth} teeth, module {module_mm:g} mm, pitch {g.pitch:g} mm",
    )

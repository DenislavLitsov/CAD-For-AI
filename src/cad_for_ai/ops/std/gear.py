"""Generate involute gears and straight racks."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Angle, NonNegLength, PosLength
from cad_for_ai.lib.std import gears


@op(
    "std.gear",
    version="1.3.0",
    produces="any",
    cost="slow",
    stability="stable",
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
        "rim_mm": Metric("mm", "nominal radial material between a supplied bore and the tooth root"),
        "rim_lower_mm": Metric("mm", "radial material after allowing for the root interpolation tolerance"),
    },
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"),
    keywords=("involute gear", "pinion", "rack", "profile shift", "spur gear"),
    validated_by=(
        "tests/ops/std/test_gear.py::test_spur",
        "tests/ops/std/test_gear.py::test_rack",
        "tests/ops/std/test_gear.py::test_mating_pair_rolls_without_overlap",
        "tests/ops/std/test_gear.py::test_spur_flank_sampling_bound",
        "tests/ops/std/test_gear.py::test_thin_rim_stays_connected_and_bounded",
    ),
    examples=[
        Example(
            {"module_mm": 2},
            expect={"pitch_d_mm": (40, 0), "tip_d_mm": (44, 0), "root_d_mm": (35, 0), "base_d_mm": (37.5877, 0.0001)},
        ),
        Example({"kind": "rack", "teeth": 5}, expect={"length_mm": (15.708, 0.001)}),
        Example(
            {"teeth": 36, "module_mm": 1, "bore_mm": 5, "flank_tol_mm": 0.0001},
            expect={"pitch_d_mm": (36, 0), "tip_d_mm": (38, 0)},
            note="A demonstration gear with a lighter mesh and the same nominal diameters.",
        ),
        Example(
            {"teeth": 20, "module_mm": 1, "bore_mm": 15, "min_rim_mm": 1.5},
            expect={"rim_mm": (1.25, 1e-8), "root_d_mm": (17.5, 1e-8)},
            note="The gear fits its bore but fails the specified radial rim requirement.",
        ),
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
    flank_tol_mm: PosLength | None = None,
    min_rim_mm: NonNegLength | None = None,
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
        flank_tol_mm: mesh spur flank interpolation target. Defaults to 0.000001 mm, capped by the mesh tolerance.
        min_rim_mm: minimum radial material required from bore to root, including the interpolation allowance.

    Notes:
        Read accuracy.flank_tol_mm for the spur target. Thin rims reduce the mesh tolerance automatically.
        The radial check concerns ideal geometry. It excludes root fillets, cutter undercut and loading.
    """
    rack = kind == "rack"
    if min_rim_mm is not None and (rack or not bore_mm):
        raise CadError(
            "E_PARAM_CONFLICT",
            "The rim check needs a spur bore.",
            "Supply a positive bore_mm on a spur gear.",
            param="min_rim_mm",
        )
    g = gears.Gear.make(module_mm, teeth, pressure_deg, profile_shift, backlash_mm, bore_mm, rack)
    if flank_tol_mm is not None and (rack or kernel != "mesh"):
        raise CadError(
            "E_PARAM_CONFLICT",
            "flank_tol_mm applies only to a mesh spur gear.",
            "Omit flank_tol_mm for racks and B-reps.",
            param="flank_tol_mm",
        )
    flank = gears.FLANK_TOL_MM if flank_tol_mm is None else float(flank_tol_mm)
    model, tol = gears.solid(ctx, g, width_mm, bore_mm, rack, kernel, flank)
    data = {"tooth_thickness_mm": g.thickness, "pitch_mm": g.pitch, "base_pitch_mm": g.pitch * math.cos(g.pressure)}
    accuracy = {"abs_mm": tol}
    checks = []
    if rack:
        data["length_mm"] = g.pitch * teeth
        tip, root = g.rack_widths()
        data.update(tip_width_mm=2 * tip, root_gap_mm=g.pitch - 2 * root)
    else:
        accuracy["flank_tol_mm"] = min(flank, tol)
        start, end = g.range()
        data.update(
            tip_width_mm=2 * g.tip * g.half_angle(end),
            root_gap_mm=g.root * (math.tau / teeth - 2 * g.half_angle(start)),
        )
        data.update(pitch_d_mm=module_mm * teeth, base_d_mm=2 * g.base, tip_d_mm=2 * g.tip, root_d_mm=2 * g.root)
        if bore_mm:
            rim = g.root - bore_mm / 2
            data.update(rim_mm=rim, rim_lower_mm=max(0.0, rim - tol))
            if min_rim_mm is not None:
                checks.append(Check("std.rim_lower_mm", data["rim_lower_mm"], min_rim_mm, ">=", "mm", tol=0))
    return Result(
        data=data,
        models={"out": model},
        checks=checks,
        method="tess" if kernel == "mesh" else "exact_brep",
        accuracy=accuracy,
        summary=f"{kind}, {teeth} teeth, module {module_mm:g} mm, pitch {g.pitch:g} mm",
    )

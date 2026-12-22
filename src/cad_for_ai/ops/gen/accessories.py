"""Printable storage, cable management, controls and a hinged clamshell."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, Point3, PosLength, ProfileRef

_PI = 3.141592653589793


@op(
    "gen.knob",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the knob", priority=0),
        "bore_mm": Metric("mm", "inscribed bore diameter"),
        "grip_depth_mm": Metric("mm", "maximum radial grip depth"),
        "repeats": Metric("count", "grip repeats around one ring"),
        "min_wall_mm": Metric("mm", "lower wall estimate between bore and grip"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"d_mm": 20, "h_mm": 10, "shaft_d_mm": 6},
            {"volume_mm3": (_PI * (10.0**2 - 3.0**2) * 10.0, 1e-3)},
            "a plain d20 h10 cylinder with a d6 bore: pi (10^2 - 3^2) 10 = 2858.849 mm3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_OP_FAILED", "E_TOO_LARGE"],
    keywords=["knurled handle", "fluted dial", "control knob", "through bore", "diamond grip"],
    validated_by=[
        "tests/ops/gen/test_accessories.py::test_knob",
        "tests/ops/gen/test_accessories.py::test_invalid_sizes",
    ],
)
def knob(
    ctx: Ctx, d_mm: PosLength, h_mm: PosLength, shaft_d_mm: PosLength, grip: Literal["none", "knurl", "flutes"] = "none"
) -> Result:
    """A knob for a round shaft, plain, knurled or fluted.

    Args:
        d_mm: outer diameter.
        h_mm: height.
        shaft_d_mm: bore diameter (through).
        grip: none, knurl (a diamond pattern) or flutes (axial grooves).

    Notes:
        The upper envelope is d_mm. The through bore is vertical. Include the desired diametral fit in shaft_d_mm.
    """
    from cad_for_ai.lib.gen.accessories import knob

    out, stats = knob(ctx.feature, float(d_mm), float(h_mm), float(shaft_d_mm), grip)
    return Result(data=stats, models={"out": out}, method="exact_mesh", accuracy={"abs_mm": 1e-6})


@op(
    "gen.cable_clip",
    version="1.0.0",
    returns={
        "inner_d_mm": Metric("mm", "inner diameter of the clip", priority=0),
        "volume_mm3": Metric("mm3", "volume of the clip", priority=0),
        "opening_mm": Metric("mm", "minimum opening between the lips"),
        "mount_d_mm": Metric("mm", "mounting bore diameter"),
        "mount_center_mm": Metric("mm", "mounting bore centre at the bottom of the foot", shape="vec3"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"cable_d_mm": 6, "clearance_mm": 0.2},
            {"inner_d_mm": (6.4, 1e-9)},
            "inner diameter = cable d + 2 clearance = 6 + 2 x 0.2 = 6.400",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_OP_FAILED"],
    keywords=["wire holder", "snap ring", "cable organizer", "screw mount", "cord clip"],
    validated_by=[
        "tests/ops/gen/test_accessories.py::test_clip",
        "tests/ops/gen/test_accessories.py::test_invalid_sizes",
    ],
)
def cable_clip(
    ctx: Ctx, cable_d_mm: PosLength, wall_mm: PosLength = 1.5, width_mm: PosLength = 8, clearance_mm: NonNegLength = 0.2
) -> Result:
    """A snap-in clip that holds a round cable.

    Args:
        cable_d_mm: cable diameter.
        wall_mm: wall thickness of the ring.
        width_mm: width along the cable.
        clearance_mm: radial room round the cable.

    Notes:
        A C-shaped ring with tapered lips and a mounting foot. Check cable retention and flexibility in your material.
    """
    from cad_for_ai.lib.gen.accessories import clip

    out, stats = clip(ctx.feature, float(cable_d_mm), float(wall_mm), float(width_mm), float(clearance_mm))
    return Result(data=stats, models={"out": out}, method="exact_mesh", accuracy={"abs_mm": 1e-6})


@op(
    "gen.grid_bin",
    version="1.0.0",
    returns={
        "outer_mm": Metric("mm", "outer size x, y, z", shape="vec3", priority=0),
        "volume_mm3": Metric("mm3", "volume of the bin", priority=0),
        "inner_mm": Metric("mm", "clear cavity extents above the floor", shape="vec3"),
        "feet": Metric("count", "number of locating feet"),
        "wall_mm": Metric("mm", "side wall thickness"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"units_x": 2, "units_y": 1, "units_z": 3},
            {"outer_mm[0]": (83.5, 1e-9), "outer_mm[1]": (41.5, 1e-9)},
            "footprint = n x grid - clearance: 2 x 42 - 0.5 = 83.5 and 1 x 42 - 0.5 = 41.5",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_OP_FAILED", "E_TOO_LARGE"],
    keywords=["modular storage", "parts bin", "drawer organizer", "grid box", "stacking bin"],
    validated_by=[
        "tests/ops/gen/test_accessories.py::test_bin",
        "tests/ops/gen/test_accessories.py::test_invalid_sizes",
    ],
)
def grid_bin(
    ctx: Ctx,
    units_x: int,
    units_y: int,
    units_z: int,
    grid_mm: PosLength = 42,
    height_unit_mm: PosLength = 7,
    clearance_mm: NonNegLength = 0.5,
) -> Result:
    """A storage bin sized in grid units for a modular base plate.

    Args:
        units_x: grid units along x.
        units_y: grid units along y.
        units_z: height units.
        grid_mm: grid pitch.
        height_unit_mm: height of one unit.
        clearance_mm: total play per side pair (the footprint is n x grid - clearance).

    Notes:
        Generic grid, with a locating foot per cell, rounded walls and an open top.
        Footprint is pitch times count minus total clearance. Check your base plate before printing.
    """
    from cad_for_ai.lib.gen.accessories import grid_bin

    out, stats = grid_bin(
        ctx.feature, units_x, units_y, units_z, float(grid_mm), float(height_unit_mm), float(clearance_mm)
    )
    return Result(data=stats, models={"out": out}, method="exact_mesh", accuracy={"abs_mm": 1e-6})


@op(
    "gen.hinge_box",
    version="1.0.1",
    returns={
        "outer_mm": Metric("mm", "closed tray size excluding the hinge", shape="vec3", priority=0),
        "range_max_deg": Metric("deg", "how far the lid opens", priority=0),
        "joint": Metric("str", "name of the lid joint in models.assembly"),
        "pin_gap_mm": Metric("mm", "minimum clearance intent including facet loss"),
        "rim_gap_mm": Metric("mm", "closed separation of tray rims"),
        "print_size_mm": Metric("mm", "printed size including the hinge", shape="vec3"),
        "closed_size_mm": Metric("mm", "closed envelope including hardware", shape="vec3"),
        "volume_mm3": Metric("mm3", "volume of both connected halves"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"inner_mm": [50, 30, 20], "wall_mm": 2.0},
            {"outer_mm[0]": (54.0, 1e-9), "outer_mm[1]": (34.0, 1e-9), "outer_mm[2]": (24.0, 1e-9)},
            "outer = inner + 2 wall; the hinge's clearance intent is print.pip_hinge's guaranteed gap: the printer's "
            "fit.pip_radial_mm less the pins' facet loss and 0.002 mm",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_OP_FAILED", "E_PROFILE_INVALID"],
    keywords=["clamshell", "hinged enclosure", "print in place", "attached lid", "pin", "moving box"],
    validated_by=[
        "tests/ops/gen/test_accessories.py::test_hinge_box",
        "tests/ops/gen/test_accessories.py::test_hinge_fit",
        "tests/ops/gen/test_accessories.py::test_missing_hinge_target_is_an_error",
        "tests/integration/test_generated_accessories.py::test_assembly_reopens",
    ],
)
def hinge_box(
    ctx: Ctx, inner_mm: Point3, wall_mm: PosLength = 2.0, printer: ProfileRef = "printer:fdm_generic_0.4"
) -> Result:
    """A print-in-place box whose lid turns on a print.pip_hinge.

    Args:
        inner_mm: inner space x, y, z.
        wall_mm: wall, floor and lid thickness.
        printer: printer profile (pip fits).

    Notes:
        Print models.out flat at 180 degrees. Open models.assembly to move lid_open from 0 to 180.
        outer_mm describes the closed trays. closed_size_mm includes the hinge. Verify clearances with a gauge.
        A resolved component warning means a single tray cannot check the full hinge. Verify the print
        using check.intent on models.out with the sliced toolpath.
    """
    from cad_for_ai.lib.gen.hinged import build

    models, stats = build(ctx, tuple(float(x) for x in inner_mm), float(wall_mm), printer)
    return Result(data=stats, models=models, method="exact_mesh", accuracy={"abs_mm": 1e-6})

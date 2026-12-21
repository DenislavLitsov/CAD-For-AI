"""Helical and bevel gears, timing pulleys, chain sprockets and worm gearing."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, NonNegLength, PosLength


@op(
    "std.gear_helical",
    version="1.0.0",
    produces="any",
    returns={
        "pitch_d_mm": Metric("mm", "transverse pitch diameter", priority=0),
        "lead_mm": Metric("mm", "axial advance for one turn of a tooth"),
        "transverse_module_mm": Metric("mm", "module in the radial section"),
        "transverse_pressure_deg": Metric("deg", "pressure angle in the radial section"),
        "root_d_mm": Metric("mm", "root diameter"),
        "tip_d_mm": Metric("mm", "tip diameter"),
        "twist_deg": Metric("deg", "signed rotation between end faces"),
        "volume_mm3": Metric("mm3", "volume of the finished gear"),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "teeth": 20, "helix_deg": 20, "width_mm": 10},
            {"pitch_d_mm": (42.567110899, 1e-6)},
            "normal module times tooth count divided by cos(beta) = 40 / cos(20 deg) mm",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"],
    keywords=["helical gear", "involute", "normal pitch", "helix angle", "signed lead", "left hand"],
    validated_by=[
        "tests/ops/std/test_transmission.py::test_helical",
        "tests/ops/std/test_transmission.py::test_helical_brep",
        "tests/ops/std/test_transmission.py::test_invalid",
    ],
)
def gear_helical(
    ctx: Ctx,
    module_mm: PosLength,
    teeth: int,
    helix_deg: Angle,
    width_mm: PosLength,
    pressure_deg: Angle = 20,
    kernel: Literal["mesh", "brep"] = "mesh",
    bore_mm: NonNegLength = 0,
) -> Result:
    """Make a helical gear from its normal module and helix angle.

    Args:
        module_mm: normal module.
        teeth: tooth count.
        helix_deg: signed helix angle at the pitch cylinder.
        width_mm: axial face width.
        pressure_deg: normal pressure angle.
        kernel: mesh or B-rep output.
        bore_mm: optional cylindrical through bore.

    Notes:
        Positive helix turns counterclockwise as Z rises. Lead is signed, null for a straight tooth.
        Uses transverse involutes with normal-system tooth heights and sharp root extensions.
    """
    from cad_for_ai.lib.std.transmission import helical

    model, data = helical(ctx, module_mm, teeth, helix_deg, width_mm, pressure_deg, kernel, bore_mm)
    return Result(
        data=data,
        models={"out": model},
        method="tess" if kernel == "mesh" else "brep_sweep",
        accuracy={"abs_mm": float(ctx.settings.tess_tol_mm) if kernel == "mesh" else 0.0001},
    )


@op(
    "std.gear_bevel",
    version="1.0.0",
    produces="mesh",
    returns={
        "pitch_d_mm": Metric("mm", "pitch diameter at the large end", priority=0),
        "pitch_angle_deg": Metric("deg", "pitch cone half-angle", priority=0),
        "mate_angle_deg": Metric("deg", "pitch cone half-angle of mate"),
        "cone_distance_mm": Metric("mm", "slant distance to the pitch apex"),
        "small_pitch_d_mm": Metric("mm", "pitch diameter at the small end"),
        "axial_width_mm": Metric("mm", "face width projected along the shaft"),
        "root_d_mm": Metric("mm", "large-end root diameter"),
        "tip_d_mm": Metric("mm", "large-end tip diameter"),
        "volume_mm3": Metric("mm3", "finished gear volume"),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "teeth": 20, "mate_teeth": 40},
            {"pitch_angle_deg": (26.565051177, 1e-6), "pitch_d_mm": (40, 1e-6)},
            "at right angles the pitch cone angle is atan(20/40), diameter = 2 x 20 mm",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_TOO_LARGE", "E_GEOM_OP_FAILED"],
    keywords=["straight bevel gear", "miter gear", "pitch cone", "shaft angle", "gear pair"],
    validated_by=["tests/ops/std/test_transmission.py::test_bevel", "tests/ops/std/test_transmission.py::test_invalid"],
)
def gear_bevel(
    ctx: Ctx,
    module_mm: PosLength,
    teeth: int,
    mate_teeth: int,
    shaft_angle_deg: Angle = 90,
    width_mm: PosLength = 10,
    bore_mm: NonNegLength = 0,
) -> Result:
    """Make one bevel gear for a specified shaft angle and mating gear.

    Args:
        module_mm: module at the large end.
        teeth: tooth count of this gear.
        mate_teeth: tooth count of its mate.
        shaft_angle_deg: included angle of the two axes.
        width_mm: face width measured along the pitch cone.
        bore_mm: optional cylindrical through bore.

    Notes:
        Straight teeth from a 20-degree virtual spur profile on the back cone, with flat end trims.
        Use the paired cone angles and common cone distance for layout. Check fit before cutting.
    """
    from cad_for_ai.lib.std.transmission import bevel

    model, data = bevel(ctx, module_mm, teeth, mate_teeth, shaft_angle_deg, width_mm, bore_mm)
    return Result(
        data=data, models={"out": model}, method="back_cone", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)}
    )


@op(
    "std.worm",
    version="1.0.0",
    returns={
        "lead_angle_deg": Metric("deg", "lead angle at the pitch cylinder", priority=0),
        "ratio": Metric("factor", "worm speed divided by wheel speed", priority=0),
        "lead_mm": Metric("mm", "axial advance per turn of the worm"),
        "axial_pitch_mm": Metric("mm", "axial distance between adjacent threads"),
        "wheel_pitch_d_mm": Metric("mm", "reference pitch diameter of the wheel"),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "starts": 1, "d_mm": 20, "wheel_teeth": 30},
            {"lead_angle_deg": (5.7105931375, 1e-6), "ratio": (30, 0), "lead_mm": (6.28318530718, 1e-6)},
            "one start gives lead 2 pi mm, angle atan(2/20) and reduction 30/1",
        )
    ],
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE"],
    keywords=["worm gear", "lead angle", "speed reduction", "gear ratio", "axial pitch"],
    validated_by=["tests/ops/std/test_transmission.py::test_worm", "tests/ops/std/test_transmission.py::test_invalid"],
)
def worm(ctx: Ctx, module_mm: PosLength, starts: int, d_mm: PosLength, wheel_teeth: int) -> Result:
    """Calculate the lead and reduction ratio of a worm and wheel.

    Args:
        module_mm: axial module of the worm.
        starts: number of thread starts.
        d_mm: worm pitch diameter.
        wheel_teeth: tooth count of the wheel.

    Notes:
        Nominal geometry and speed ratio only. Does not determine efficiency, load rating or self-locking.
    """
    import math

    from cad_for_ai.core.errors import CadError

    if starts < 1 or wheel_teeth < 1:
        raise CadError(
            "E_PARAM_RANGE",
            "the starts and wheel teeth must be positive",
            "supply positive integer counts",
            param="starts" if starts < 1 else "wheel_teeth",
        )
    pitch = math.pi * module_mm
    lead = pitch * starts
    return Result(
        data={
            "lead_mm": lead,
            "lead_angle_deg": math.degrees(math.atan2(lead, math.pi * d_mm)),
            "ratio": wheel_teeth / starts,
            "axial_pitch_mm": pitch,
            "wheel_pitch_d_mm": wheel_teeth * module_mm,
        },
        method="analytic",
        accuracy={"rel": 1e-12},
    )


@op(
    "std.pulley",
    version="1.0.0",
    produces="mesh",
    returns={
        "pitch_d_mm": Metric("mm", "diameter of the belt pitch circle", priority=0),
        "pitch_mm": Metric("mm", "belt tooth spacing"),
        "outside_d_mm": Metric("mm", "pulley land diameter"),
        "root_d_mm": Metric("mm", "groove bottom diameter"),
        "profile_name": Metric("str", "normalized belt profile"),
        "source": Metric("str", "pitch and depth reference"),
        "volume_mm3": Metric("mm3", "pulley volume"),
    },
    acceptance=[
        Case(
            {"profile": "GT2", "teeth": 20},
            {"pitch_d_mm": (12.7323954474, 1e-6)},
            "20 pitches of 2 mm give circumference 40 mm and diameter 40 / pi mm",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_TOO_LARGE", "E_GEOM_OP_FAILED"],
    keywords=["timing pulley", "belt drive", "synchronous pulley", "GT2", "2GT", "3GT", "2MR", "3MR"],
    validated_by=[
        "tests/ops/std/test_transmission.py::test_timing_pulley",
        "tests/ops/std/test_transmission.py::test_invalid",
    ],
)
def pulley(
    ctx: Ctx, profile: str = "GT2", teeth: int = 20, width_mm: PosLength = 6, bore_mm: NonNegLength = 5
) -> Result:
    """Make a synchronous belt pulley with a round bore.

    Args:
        profile: belt profile and pitch designation.
        teeth: number of teeth.
        width_mm: belt face width.
        bore_mm: shaft bore diameter, zero for a solid hub.

    Notes:
        GT2 means 2GT. Also accepts 3GT. Pitch, outside and root dimensions follow the cited table.
        The smooth grooves approximate tooth space for layout. Check the supplier profile before production.
    """
    from cad_for_ai.lib.std.transmission import pulley as build

    model, data = build(ctx, profile, teeth, width_mm, bore_mm)
    return Result(
        data=data, models={"out": model}, method="pulley_envelope", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)}
    )


@op(
    "std.sprocket",
    version="1.0.0",
    produces="mesh",
    returns={
        "pitch_d_mm": Metric("mm", "diameter through the chain roller centres", priority=0),
        "pitch_mm": Metric("mm", "chord between neighbouring rollers"),
        "roller_d_mm": Metric("mm", "nominal roller diameter"),
        "seat_r_mm": Metric("mm", "roller seating radius"),
        "outside_d_mm": Metric("mm", "tip circle diameter"),
        "root_d_mm": Metric("mm", "tooth root circle diameter"),
        "width_mm": Metric("mm", "tooth face width"),
        "source": Metric("str", "chain dimension reference"),
        "volume_mm3": Metric("mm3", "sprocket volume"),
    },
    acceptance=[
        Case(
            {"chain": "08B", "teeth": 20},
            {"pitch_d_mm": (81.184155913, 1e-6)},
            "ISO 606 08B pitch 12.7 mm is a chord of the pitch circle, d = 12.7 / sin(180 deg / 20)",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_TOO_LARGE", "E_GEOM_OP_FAILED"],
    keywords=["roller chain sprocket", "chain wheel", "06B", "08B", "10B", "12B", "16B", "simplex"],
    validated_by=[
        "tests/ops/std/test_transmission.py::test_sprocket",
        "tests/ops/std/test_transmission.py::test_invalid",
    ],
)
def sprocket(
    ctx: Ctx, chain: str = "08B", teeth: int = 20, bore_mm: NonNegLength = 0, width_mm: PosLength | None = None
) -> Result:
    """Make a roller-chain sprocket from a chain designation.

    Args:
        chain: roller chain size designation.
        teeth: number of teeth.
        bore_mm: optional cylindrical through bore.
        width_mm: optional width inside the inner link clearance.

    Notes:
        Simplex B-series chain. The tooth form uses tangential seat and flank arcs with a tip land.
        Default tooth width is 90 percent of the inner link width. Check side clearance and wear separately.
    """
    from cad_for_ai.lib.std.transmission import sprocket as build

    model, data = build(ctx, chain, teeth, bore_mm, width_mm)
    return Result(
        data=data, models={"out": model}, method="roller_seat", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)}
    )

"""Metric thread solids with ISO 724 design dimensions."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, PosLength
from cad_for_ai.lib.std import threads


@op(
    "std.thread",
    version="1.1.0",
    returns={
        "d_mm": Metric("mm", "major diameter", priority=0),
        "pitch_mm": Metric("mm", "axial pitch", priority=0),
        "d2_mm": Metric("mm", "pitch diameter"),
        "d1_mm": Metric("mm", "internal minor diameter"),
        "d3_mm": Metric("mm", "external minor diameter"),
        "surface_major_mm": Metric("mm", "modelled major diameter after radial allowance"),
        "surface_minor_mm": Metric("mm", "modelled minor diameter after radial allowance"),
        "surface_pitch_d_mm": Metric("mm", "modelled pitch diameter after radial allowance"),
        "turns": Metric("factor", "number of pitches along the model"),
        "internal": Metric("bool", "true for a bore cutter, false for a rod"),
    },
    produces="any",
    cost="slow",
    stability="beta",
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_DEP_MISSING", "E_TOO_LARGE", "E_GEOM_OP_FAILED"),
    keywords=("metric screw thread", "pitch diameter", "threaded rod", "ISO 724", "tap cutter", "helix"),
    validated_by=(
        "tests/ops/std/test_thread.py::test_m6_basic_dimensions",
        "tests/ops/std/test_thread.py::test_thread_volume",
        "tests/ops/std/test_thread.py::test_brep_thread",
        "tests/ops/std/test_thread.py::test_thread_pair_follows_screw_motion",
        "tests/integration/test_imported_mesh_limits.py::test_reopened_screw_and_thread_follow_a_pitch_per_turn",
    ),
    examples=[
        Example(
            {"spec": "M6x1", "length_mm": 2},
            expect={
                "d_mm": (6, 0),
                "pitch_mm": (1, 0),
                "d2_mm": (5.350, 0.0005),
                "d1_mm": (4.917, 0.0005),
                "d3_mm": (4.773, 0.0005),
            },
        ),
    ],
)
def thread(
    ctx: Ctx,
    spec: str = "M6x1",
    length_mm: PosLength = 10,
    internal: bool = False,
    allowance_mm: NonNegLength = 0,
    kernel: Literal["mesh", "brep"] = "mesh",
) -> Result:
    """Make a right-hand metric thread or bore cutter along +Z and return its basic diameters.

    Args:
        spec: size and pitch in mm, e.g. M6x1. Omit pitch for coarse.
        length_mm: height from z=0.
        internal: return the solid to subtract for a threaded bore.
        allowance_mm: radial offset, shrinking a rod or enlarging a bore. Basic dimensions stay nominal.
        kernel: tessellated mesh or swept B-rep.

    Notes:
        The ISO 68-1 profile has a rounded external root and a flat internal crest. No end chamfer or runout.
    """
    profile = threads.metric(ctx, spec, internal, float(allowance_mm))
    length = float(length_mm)
    if kernel == "brep":
        ctx.require("brep")
        model = threads.brep_thread(profile, length, ctx.feature)
        method, tol = "exact_brep", 0.0001
    else:
        tol = float(ctx.settings.tess_tol_mm)
        model, tol = threads.mesh_thread(profile, length, ctx.feature, tol, int(ctx.settings.max_tris))
        method = "tess"
    kind = "bore cutter" if internal else "thread"
    data = profile.dimensions()
    data.update(
        surface_major_mm=2 * profile.radius(0),
        surface_minor_mm=2 * profile.radius(0.5),
        surface_pitch_d_mm=data["d2_mm"] + 2 * profile.offset,
        turns=length / profile.pitch,
        internal=internal,
    )
    return Result(
        data=data,
        models={"out": model},
        method=method,
        accuracy={"abs_mm": tol},
        summary=f"M{profile.d:g}x{profile.pitch:g} {kind}, {length:g} mm long, radial offset {profile.offset:g} mm",
    )

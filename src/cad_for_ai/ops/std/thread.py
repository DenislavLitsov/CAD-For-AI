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
    version="1.2.0",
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
        "hand": Metric("enum", "right or left helix"),
        "lead_mm": Metric("mm", "signed axial advance for one positive revolution around +Z"),
    },
    produces="any",
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_DEP_MISSING", "E_TOO_LARGE", "E_GEOM_OP_FAILED"),
    keywords=("metric screw thread", "pitch diameter", "threaded rod", "ISO 724", "tap cutter", "helix", "left hand"),
    validated_by=(
        "tests/ops/std/test_thread.py::test_m6_basic_dimensions",
        "tests/ops/std/test_thread.py::test_thread_volume",
        "tests/ops/std/test_thread.py::test_brep_thread",
        "tests/ops/std/test_thread.py::test_thread_pair_follows_screw_motion",
        "tests/ops/std/test_thread.py::test_left_hand_phase_and_volume",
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
        Example(
            {"spec": "M8x1", "length_mm": 1.5, "internal": True, "hand": "left", "allowance_mm": 0.05},
            expect={"lead_mm": (-1, 0), "turns": (1.5, 1e-10), "surface_major_mm": (8.1, 1e-8)},
            note="Left-hand bore cutter with a 0.05 mm radial allowance.",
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
    hand: Literal["right", "left"] = "right",
) -> Result:
    """Make a metric thread or bore cutter along +Z and return diameters and signed lead.

    Args:
        spec: size and pitch in mm, e.g. M6x1. Omit pitch for coarse.
        length_mm: height from z=0.
        internal: return the solid to subtract for a threaded bore.
        allowance_mm: radial offset, shrinking a rod or enlarging a bore. Basic dimensions stay nominal.
        kernel: tessellated mesh or swept B-rep.
        hand: right advances along +Z for a positive turn. Left advances along -Z.

    Notes:
        The ISO 68-1 profile has a rounded external root and a flat internal crest. No end chamfer or runout.
    """
    profile = threads.metric(ctx, spec, internal, float(allowance_mm))
    length = float(length_mm)
    if kernel == "brep":
        ctx.require("brep")
        model = threads.brep_thread(profile, length, ctx.feature, left_hand=hand == "left")
        method, tol = "exact_brep", 0.0001
    else:
        tol = float(ctx.settings.tess_tol_mm)
        model, tol = threads.mesh_thread(
            profile, length, ctx.feature, tol, int(ctx.settings.max_tris), left_hand=hand == "left"
        )
        method = "tess"
    kind = "bore cutter" if internal else "thread"
    data = profile.dimensions()
    data.update(
        surface_major_mm=2 * profile.radius(0),
        surface_minor_mm=2 * profile.radius(0.5),
        surface_pitch_d_mm=data["d2_mm"] + 2 * profile.offset,
        turns=length / profile.pitch,
        internal=internal,
        hand=hand,
        lead_mm=profile.pitch if hand == "right" else -profile.pitch,
    )
    return Result(
        data=data,
        models={"out": model},
        method=method,
        accuracy={"abs_mm": tol},
        summary=f"M{profile.d:g}x{profile.pitch:g} {hand}-hand {kind}, {length:g} mm long, radial offset {profile.offset:g} mm",
    )

"""Free-state helical spring geometry."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.lib.std.springs import Spring


@op(
    "std.spring",
    version="1.1.0",
    produces="any",
    cost="slow",
    stability="beta",
    returns={
        "solid_length_mm": Metric("mm", "length at coil bind", priority=0),
        "pitch_mm": Metric("mm", "nominal axial rise per active turn", priority=0),
        "total_coils": Metric("factor", "active and end turns", priority=0),
        "free_length_mm": Metric("mm", "unloaded axial length"),
        "travel_mm": Metric("mm", "free length minus solid length"),
        "outer_d_mm": Metric("mm", "nominal outside diameter"),
        "inner_d_mm": Metric("mm", "nominal diameter inside the wire"),
        "active_pitch_mm": Metric("mm", "modelled rise per active turn after end separation"),
    },
    errors=("E_PARAM_RANGE", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"),
    keywords=("compression spring", "helix", "coil spring", "ground ends", "wire"),
    validated_by=(
        "tests/ops/std/test_spring.py::test_geometry",
        "tests/ops/std/test_spring.py::test_small_ground_spring_has_trimmed_bounds",
    ),
    examples=[
        Example(
            {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20},
            expect={"solid_length_mm": (12, 0), "pitch_mm": (1.8, 1e-6), "total_coils": (12, 0)},
        )
    ],
)
def spring(
    ctx: Ctx,
    wire_d_mm: PosLength,
    mean_d_mm: PosLength,
    free_length_mm: PosLength,
    active_coils: float,
    ends: Literal["closed_ground", "closed", "open"] = "closed_ground",
    kernel: Literal["mesh", "brep"] = "mesh",
) -> Result:
    """Make a compression spring at free length along +Z. Use calc.spring for rate.

    Args:
        wire_d_mm: round wire diameter.
        mean_d_mm: coil centerline diameter.
        free_length_mm: unloaded length above coil bind.
        active_coils: deflecting turns.
        ends: closed ends add two inactive turns.
        kernel: triangle mesh or swept B-rep.
    """
    s = Spring.make(wire_d_mm, mean_d_mm, free_length_mm, active_coils, ends)
    model = s.mesh(ctx) if kernel == "mesh" else s.brep(ctx)
    turns, start, end = s.spans()[0 if ends == "open" else 1]
    return Result(
        data={
            "solid_length_mm": s.solid,
            "pitch_mm": s.pitch,
            "total_coils": s.total,
            "free_length_mm": s.length,
            "travel_mm": s.length - s.solid,
            "outer_d_mm": s.mean + s.wire,
            "inner_d_mm": s.mean - s.wire,
            "active_pitch_mm": (end - start) / turns,
        },
        models={"out": model},
        method="tess" if kernel == "mesh" else "exact_brep",
        accuracy={"abs_mm": (ctx.settings.tess_tol_mm if kernel == "mesh" else 0.0001) + 0.001},
        summary=f"{s.total:g} turns, {s.pitch:g} mm pitch, {s.length:g} mm free, {s.solid:g} mm solid",
    )

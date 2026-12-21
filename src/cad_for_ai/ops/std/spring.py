"""Helical spring geometry at a specified working height."""

from __future__ import annotations

from math import ulp
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import NonNegLength, PosLength
from cad_for_ai.lib.std.springs import Spring


@op(
    "std.spring",
    version="1.3.0",
    produces="any",
    cost="slow",
    stability="stable",
    returns={
        "solid_length_mm": Metric("mm", "length at coil bind", priority=0),
        "pitch_mm": Metric("mm", "nominal axial rise per active turn", priority=0),
        "total_coils": Metric("factor", "active and end turns", priority=0),
        "free_length_mm": Metric("mm", "unloaded axial length"),
        "travel_mm": Metric("mm", "free length minus solid length"),
        "working_length_mm": Metric("mm", "height of the generated spring", priority=0),
        "remaining_travel_mm": Metric("mm", "working length minus solid length"),
        "outer_d_mm": Metric("mm", "nominal outside diameter"),
        "inner_d_mm": Metric("mm", "nominal diameter inside the wire"),
        "active_pitch_mm": Metric("mm", "modelled rise per active turn after end separation"),
        "guide_gap_mm": Metric("mm", "nominal radial gap from the guide rod to the wire"),
        "pocket_gap_mm": Metric("mm", "nominal radial gap from the wire to the pocket"),
        "active_gap_mm": Metric("mm", "modelled active pitch minus wire diameter"),
    },
    errors=("E_PARAM_RANGE", "E_PARAM_MISSING", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"),
    keywords=("compression spring", "helix", "coil spring", "ground ends", "wire", "installed height"),
    validated_by=(
        "tests/ops/std/test_spring.py::test_geometry",
        "tests/ops/std/test_spring.py::test_small_ground_spring_has_trimmed_bounds",
        "tests/ops/std/test_spring.py::test_guide_and_pocket_screen",
        "tests/ops/calc/test_mechanical_envelopes.py::test_installed_spring_height_and_force_against_coil_count",
    ),
    examples=[
        Example(
            {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20},
            expect={
                "solid_length_mm": (12, 0),
                "pitch_mm": (1.8, 1e-6),
                "total_coils": (12, 0),
                "working_length_mm": (20, 0),
            },
        ),
        Example(
            {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20, "compression_mm": 3},
            expect={"working_length_mm": (17, 0), "pitch_mm": (1.5, 1e-6), "remaining_travel_mm": (5, 0)},
            note="Check the installed envelope with 3 mm of travel already used.",
        ),
        Example(
            {
                "wire_d_mm": 1,
                "mean_d_mm": 10,
                "active_coils": 6,
                "free_length_mm": 18,
                "guide_d_mm": 8,
                "pocket_d_mm": 11.2,
                "min_radial_gap_mm": 0.25,
            },
            expect={"guide_gap_mm": (0.5, 1e-8), "pocket_gap_mm": (0.1, 1e-8)},
            note="The guide clears the spring but the pocket fails the radial gap check.",
        ),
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
    compression_mm: NonNegLength = 0,
    guide_d_mm: PosLength | None = None,
    pocket_d_mm: PosLength | None = None,
    min_radial_gap_mm: NonNegLength = 0,
) -> Result:
    """Make a free or compressed spring along +Z. Use calc.spring for rate and load.

    Args:
        wire_d_mm: round wire diameter.
        mean_d_mm: coil centerline diameter.
        free_length_mm: unloaded length above coil bind.
        active_coils: deflecting turns.
        ends: closed ends add two inactive turns.
        kernel: triangle mesh or swept B-rep.
        compression_mm: shortening from the free height, strictly below coil bind.
        guide_d_mm: optional concentric guide rod diameter.
        pocket_d_mm: optional concentric cylindrical pocket diameter.
        min_radial_gap_mm: required nominal clearance to each supplied guide or pocket.

    Notes:
        Geometric envelope at fixed mean diameter. The active gap is axial, at equal angular positions.
        The model excludes radial growth, buckling, contact forces and fatigue.
    """
    if min_radial_gap_mm and guide_d_mm is None and pocket_d_mm is None:
        raise CadError(
            "E_PARAM_MISSING",
            "No guide or pocket to check.",
            "Supply guide_d_mm or pocket_d_mm.",
            param="min_radial_gap_mm",
        )
    free = Spring.make(wire_d_mm, mean_d_mm, free_length_mm, active_coils, ends)
    length = free_length_mm - compression_mm
    if length - free.solid <= 4 * ulp(free_length_mm):
        raise CadError(
            "E_PARAM_RANGE",
            "The requested working height leaves no gap at coil bind.",
            f"Use compression_mm below {free.length - free.solid:g} mm. Use calc.spring to inspect the bind limit.",
            param="compression_mm",
        )
    s = Spring.make(wire_d_mm, mean_d_mm, length, active_coils, ends) if compression_mm else free
    model = s.mesh(ctx) if kernel == "mesh" else s.brep(ctx)
    turns, start, end = s.spans()[0 if ends == "open" else 1]
    gaps = {}
    if guide_d_mm is not None:
        gaps["guide_gap_mm"] = (s.mean - s.wire - guide_d_mm) / 2
    if pocket_d_mm is not None:
        gaps["pocket_gap_mm"] = (pocket_d_mm - (s.mean + s.wire)) / 2
    for key, gap in gaps.items():
        if abs(gap - min_radial_gap_mm) <= 4 * ulp(max(s.mean, min_radial_gap_mm)):
            gaps[key] = min_radial_gap_mm
    checks = [Check("std." + key, gap, min_radial_gap_mm, ">=", "mm", near_policy="fail") for key, gap in gaps.items()]
    return Result(
        data={
            "solid_length_mm": s.solid,
            "pitch_mm": s.pitch,
            "total_coils": s.total,
            "free_length_mm": free.length,
            "travel_mm": free.length - free.solid,
            "working_length_mm": s.length,
            "remaining_travel_mm": s.length - s.solid,
            "outer_d_mm": s.mean + s.wire,
            "inner_d_mm": s.mean - s.wire,
            "active_pitch_mm": (end - start) / turns,
            "active_gap_mm": (end - start) / turns - s.wire,
            **gaps,
        },
        checks=checks,
        models={"out": model},
        method="tess" if kernel == "mesh" else "exact_brep",
        accuracy={"abs_mm": (ctx.settings.tess_tol_mm if kernel == "mesh" else 0.0001) + 0.001},
        summary=f"{s.total:g} turns, {s.pitch:g} mm pitch, {s.length:g} mm {'installed' if compression_mm else 'free'}, {s.solid:g} mm solid",
    )

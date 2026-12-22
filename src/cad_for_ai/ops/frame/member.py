"""Structural stock with checked miter joints."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Point3, ProfileRef


@op(
    "frame.member",
    version="1.0.0",
    produces="brep",
    returns={
        "area_mm2": Metric("mm2", "analytic stock area"),
        "volume_mm3": Metric("mm3", "volume of the finished member"),
        "cuts": Metric("table", "segment spans and the two miter angles", shape="table"),
        "length_mm": Metric("mm", "length along the path", priority=0),
        "mass_g": Metric("g", "member mass", priority=0),
        "cut_angles_deg": Metric("deg", "mitre angle at each end", shape="list"),
    },
    acceptance=[
        Case(
            params={
                "path_mm": [[0, 0, 0], [1000, 0, 0]],
                "profile": "square_tube_20x20x2",
                "material": "material:steel_generic",
            },
            expect={"length_mm": (1000.0, 1e-9), "mass_g": (1130.4, 1e-6)},
            derivation="1000 mm of a 20 x 20 x 2 square tube in steel: (400 - 256) mm2 x 1000 mm x 7.85 g/cm3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "E_PROFILE_INVALID",
        "E_MODEL_LOAD",
        "W_ESTIMATE",
    ],
    keywords=["structural frame", "steel tubing", "square tube", "weldment", "member cut list", "miter"],
    validated_by=["tests/ops/frame/test_member.py::test_member", "tests/ops/frame/test_member.py::test_invalid"],
    requires=("brep",),
)
def member(
    ctx: Ctx,
    path_mm: list[Point3],
    profile: str,
    material: ProfileRef,
    roll_deg: Angle = 0,
) -> Result:
    """A structural member swept along a path, with its mass and end cut angles.

    Args:
        path_mm: polyline of the member's axis.
        profile: section designation, e.g. square_tube_20x20x2 (outer x outer x wall, mm).
        material: material profile (density_g_cm3).
        roll_deg: rotate the initial cross-section about the positive tangent.

    Notes:
        The path follows the section centroid. Cut angles are deviations from a square cut at both ends of each segment.
        Mass uses the exact swept volume. Check interference and fabrication allowances separately.
    """
    from cad_for_ai.lib.std.member import member as build

    return build(ctx, path_mm, profile, material, roll_deg)

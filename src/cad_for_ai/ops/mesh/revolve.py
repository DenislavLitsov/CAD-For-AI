"""mesh.revolve: a sketch or flat profile revolved about its v axis into a labelled mesh (section 8.5)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, SketchIn


@op(
    "mesh.revolve",
    version="1.0.0",
    produces="mesh",
    accepts=("sketch", "flat"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the revolved solid", priority=0),
        "tris": Metric("count", "triangles"),
    },
    cost="fast",
    stability="stable",
    errors=("E_TOO_LARGE",),
    keywords=("lathe", "rotate extrude", "turned part", "axisymmetric", "solid of revolution"),
    validated_by=(
        "tests/ops/mesh/test_revolve.py::test_pappus_ring_is_polygon_exact",
        "tests/ops/mesh/test_revolve.py::test_partial_turn_has_caps",
        "tests/ops/mesh/test_revolve.py::test_profile_on_the_negative_side_and_axis_errors",
        "tests/ops/mesh/test_revolve.py::test_profile_touching_the_axis_closes",
    ),
    examples=[
        Example(
            {"profile": "fixture:mesh_profile:x_mm=10,y_mm=5,u0_mm=10,plane=xz", "segments": 100},
            expect={"volume_mm3": (100 * math.sin(2 * math.pi / 100) * 15 * 50, 1e-6)},
        )
    ],
)
def revolve(ctx: Ctx, profile: SketchIn, angle_deg: Angle = 360, segments: int | None = None) -> Result:
    """Revolve a closed sketch or flat profile about its v axis into a labelled mesh.

    Args:
        profile: a sketch or flat model; its local u is the radius and v the axis (a sketch on plane xz turns about
            the model z axis, as rotate-extrude does); the profile must stay on one side of the axis.
        angle_deg: turn angle in (-360, 360], 360 = a closed ring; negative turns clockwise about v.
        segments: segments of a full turn; default from settings.tess_tol_mm on the largest radius.

    Notes:
        Roles: face[<sketch edge key>] for the surface each profile entity sweeps; start and end caps for a
        partial turn. Polygon-exact volume: n sin(2 pi/n) Int_P r dA (Pappus on the inscribed n-gon).
    """
    from cad_for_ai.lib.meshops import labels as lab

    if segments is not None and segments < 3:
        raise CadError(
            "E_PARAM_RANGE", f"segments must be >= 3, not {segments}", "pass segments >= 3", param="segments"
        )
    if not (math.isfinite(angle_deg) and 0 < abs(angle_deg) <= 360):
        raise CadError(
            "E_PARAM_RANGE",
            f"angle_deg must be in [-360, 360] and not 0, not {angle_deg:g}",
            "pass 360 for a full turn",
            param="angle_deg",
        )
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    prof = lab.profile_of(ctx.load(profile), tol)
    out, n = lab.revolve(
        prof,
        feature=ctx.feature,
        segments=segments,
        tol_mm=tol,
        angle_deg=float(angle_deg),
        max_tris=int(ctx.settings.max_tris),
    )
    r_max = max(float(abs(lp.pts[:, 0]).max()) for lp in prof.loops)
    # the profile's arcs are polygons within tol and the turn adds its chord sagitta: a face centre has both
    return Result(
        data={"volume_mm3": out.volume_mm3(), "tris": out.tris()},
        models={"out": out},
        method="exact_mesh",
        accuracy={"abs_mm": tol + r_max * (1.0 - math.cos(math.pi / n))},
    )

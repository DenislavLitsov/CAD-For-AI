"""mesh.extrude: a sketch or flat profile extruded along its plane normal into a labelled mesh (section 8.5)."""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, PosLength, SketchIn


@fixture("mesh_profile", kernels=("sketch", "flat"))
def _mesh_profile(
    kernel: str,
    x_mm: float = 10,
    y_mm: float = 10,
    u0_mm: float = 0,
    hole_r_mm: float = 0,
    plane: str = "xy",
) -> tuple[Any, dict[str, float]]:
    """A rectangle profile u0..u0 + x by 0..y (lines e0..e3, counter-clockwise) with an optional circular hole e4 of
    radius hole_r_mm at its centre, on sketch plane xy or xz (flat: the CUT layer): area = x y - pi r^2;
    revolved about the v axis by Pappus V = 2 pi (u0 + x/2) x y (no hole)."""
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sketch import SketchModel

    x, y, u0, r = float(x_mm), float(y_mm), float(u0_mm), float(hole_r_mm)
    corners = [(u0, 0.0), (u0 + x, 0.0), (u0 + x, y), (u0, y)]
    ents: list[dict[str, Any]] = [
        {"id": f"e{k}", "type": "line", "p0": list(corners[k]), "p1": list(corners[(k + 1) % 4])} for k in range(4)
    ]
    if r > 0:
        ents.append({"id": "e4", "type": "circle", "c": [u0 + x / 2, y / 2], "r": r})
    exact = {"area_mm2": x * y - math.pi * r * r}
    if r == 0:
        exact["revolved_mm3"] = 2 * math.pi * (u0 + x / 2) * x * y
    if kernel == "flat":
        return FlatModel(layers={"CUT": ents}), exact
    planes = {"xy": ((0, 0, 0), (1, 0, 0), (0, 0, 1)), "xz": ((0, 0, 0), (1, 0, 0), (0, -1, 0))}
    if str(plane) not in planes:
        raise CadError("E_PARAM_RANGE", f"plane {plane!r} is not xy or xz", "use plane=xy or plane=xz", param="plane")
    return SketchModel(plane=planes[str(plane)], entities=ents), exact


@op(
    "mesh.extrude",
    version="1.0.0",
    produces="mesh",
    accepts=("sketch", "flat"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the extruded solid", priority=0),
        "tris": Metric("count", "triangles"),
    },
    cost="fast",
    stability="stable",
    errors=("E_TOO_LARGE",),
    keywords=("prism", "linear extrude", "twist", "taper", "profile", "outline"),
    validated_by=(
        "tests/ops/mesh/test_extrude.py::test_clockwise_profile_extrudes_like_counter_clockwise",
        "tests/ops/mesh/test_extrude.py::test_roles_and_hole_volume",
        "tests/ops/mesh/test_extrude.py::test_scaled_top_is_a_pyramid_frustum",
        "tests/ops/mesh/test_extrude.py::test_sketch_plane_and_flat_profiles",
        "tests/ops/mesh/test_extrude.py::test_twist_keeps_the_section",
    ),
    examples=[
        Example(
            {"profile": "fixture:mesh_profile:x_mm=10,y_mm=10", "height_mm": 10},
            expect={"volume_mm3": (1000.0, 1e-6)},
        )
    ],
)
def extrude(
    ctx: Ctx,
    profile: SketchIn,
    height_mm: PosLength,
    twist_deg: Angle = 0,
    scale_top: tuple[float, float] = (1, 1),
    divisions: int = 0,
) -> Result:
    """Extrude a closed sketch or flat profile along its plane normal into a labelled mesh.

    Args:
        profile: a sketch's closed loops (holes by nesting) or a flat model (layer CUT, else the first closed one).
        height_mm: length along the sketch normal.
        twist_deg: turn of the top section (counter-clockwise about the normal).
        scale_top: x, y scale of the top section ((0, 0): a cone).
        divisions: extra sections; 0 = automatic (twists stay within settings.tess_tol_mm).

    Notes:
        Roles start, end, side[<sketch edge key>] (sketch.rect: side[n] ...). Without a twist the volume is
        polygon-exact.
    """
    from cad_for_ai.lib.meshops import labels as lab

    model = ctx.load(profile)
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    sx, sy = (float(s) for s in scale_top)
    if not (math.isfinite(sx) and math.isfinite(sy)) or sx < 0 or sy < 0:
        raise CadError(
            "E_PARAM_RANGE", "scale_top must be two numbers >= 0", "pass [1, 1] for a prism", param="scale_top"
        )
    if divisions < 0:
        raise CadError("E_PARAM_RANGE", "divisions must be >= 0", "pass 0 for automatic", param="divisions")
    prof = lab.profile_of(model, tol)
    step = float(getattr(ctx.settings, "tess_angle_deg", 2.0)) or 2.0
    plan = lab.twist_plan(prof, float(twist_deg), tol, int(divisions), step)
    limit = int(ctx.settings.max_tris)
    points = sum(len(lp.pts) for lp in prof.loops)
    lab.check_tris(
        lab.extrude_tris(prof.loops, plan["divisions"], plan["max_len_mm"]),
        limit,
        what=f"{plan['divisions']} divisions",
        param="divisions",
        fix="pass fewer divisions (or a coarser settings.tess_tol_mm for a twist)",
        retry={"divisions": max(0, limit // (2 * points) - 2)},
    )
    out = lab.extrude(
        prof,
        height_mm,
        feature=ctx.feature,
        twist_deg=twist_deg,
        scale_top=(sx, sy),
        divisions=plan["divisions"],
        max_len_mm=plan["max_len_mm"],
    )
    return Result(
        data={"volume_mm3": out.volume_mm3(), "tris": out.tris()},
        models={"out": out},
        method="exact_mesh",
        accuracy={"abs_mm": max(tol, plan["deviation_mm"])},
    )

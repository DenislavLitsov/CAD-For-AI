"""mesh.hull: the convex hull of meshes and points (section 8.5)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, Point3


@op(
    "mesh.hull",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={"volume_mm3": Metric("mm3", "volume of the convex hull", priority=0)},
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_PARAM_RANGE"),
    keywords=("convex hull", "envelope", "wrap", "capsule"),
    validated_by=(
        "tests/ops/mesh/test_hull.py::test_two_spheres_make_a_capsule",
        "tests/ops/mesh/test_hull.py::test_points_hull_is_exact",
    ),
    examples=[
        Example(
            {"points_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]},
            expect={"volume_mm3": (1000.0 / 6.0, 1e-6)},
        )
    ],
)
def hull(ctx: Ctx, models: list[MeshIn] | None = None, points_mm: list[Point3] | None = None) -> Result:
    """The convex hull of meshes and points; the result is one face <feature>.surface.

    Args:
        models: meshes to wrap (B-reps are tessellated).
        points_mm: extra points to wrap (at least 4 non-coplanar points without models).

    Notes:
        manifold3d drops face labels in a hull, so the result is named <feature>.surface and W_NAMES_RESET is
        warned when the inputs had names. The hull of tessellated input is exact for that tessellation; against the
        ideal shapes it is short by at most the inputs' sagitta.
    """
    import manifold3d
    import numpy as np

    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.mesh import MeshModel

    meshes = [ctx.load(m, "mesh") for m in (models or [])]
    pts = np.asarray(points_mm or [], dtype=np.float64).reshape(-1, 3)
    if not meshes and len(pts) < 4:
        raise CadError(
            "E_PARAM_MISSING",
            "a hull needs models or at least 4 points_mm",
            "pass models=[...] or points_mm=[[x, y, z], ...]",
            param="models",
        )
    if meshes and not len(pts):
        out = meshes[0].hull(meshes[1:], feature=ctx.feature, ctx=ctx)  # type: ignore[attr-defined]
    else:
        # one hull over every vertex and point: MeshModel.hull drops fewer than 4 extra points (manifold3d's
        # hull_points of 1-3 points is empty; core issue impl-mesh/hull-points)
        cloud = np.vstack([m.arrays()[0] for m in meshes] + [pts])  # type: ignore[attr-defined]
        spread = np.linalg.svd(cloud - cloud.mean(axis=0), compute_uv=False)
        if len(spread) < 3 or not spread[2] > 1e-9 * max(float(spread[0]), 1e-300):
            raise CadError(
                "E_PARAM_RANGE",
                f"the {len(cloud)} points are {'collinear' if len(spread) < 2 or not spread[1] > 0 else 'coplanar'}:"
                " their hull has no volume",
                "add a point off their plane (a hull needs 4 points that do not lie in one plane)",
                param="points_mm",
            )
        # one convex body: a small hull is still the hull (no sliver guard)
        m = guards.checked(
            manifold3d.Manifold.hull_points(np.ascontiguousarray(cloud)), op=f"{ctx.feature}: hull", sliver_mm3=0.0
        )
        out = MeshModel.from_manifold(m, feature=ctx.feature, role="surface")
        if any(len(x.names) for x in meshes):
            ctx.warn(
                "W_NAMES_RESET",
                f"{ctx.feature}: hull drops entity names; the result is {ctx.feature}.surface",
                feature=ctx.feature,
            )
    lo, hi = out.bbox()
    return Result(
        data={"volume_mm3": out.volume_mm3()},
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9, "abs_mm": 1e-9 * max(1.0, math.dist(lo, hi))},
    )

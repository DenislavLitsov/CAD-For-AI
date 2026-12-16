"""mesh.offset: grow or shrink a closed mesh by a distance through a signed distance field (section 8.5)."""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Length, MeshIn, PosLength


@fixture("mesh_l_bar", kernels=("mesh",))
def _mesh_l_bar(kernel: str, leg_mm: float = 20, t_mm: float = 6, h_mm: float = 10) -> tuple[Any, dict[str, float]]:
    """An L-shaped prism with few, large triangles (20 for the defaults): the outline (0,0) (leg,0) (leg,t) (t,t)
    (t,leg) (0,leg) extruded from z = 0 to h; faces l_bar.top, l_bar.bottom and l_bar.side[+x|-x|+y|-y] (by normal).
    V = (2 leg t - t^2) h (2040 for the defaults); the inward offset by d < t/2 is (h - 2d) x the eroded outline
    ((leg - 2d)(t - 2d) x 2 - (t - 2d)^2 + d^2 (1 - pi/4)), whose corner at (t, t) is an arc of radius d."""
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel

    leg, t, h = float(leg_mm), float(t_mm), float(h_mm)
    pts = [(0.0, 0.0), (leg, 0.0), (leg, t), (t, t), (t, leg), (0.0, leg)]
    solid = manifold3d.Manifold.extrude(manifold3d.CrossSection([pts]), h)
    model = MeshModel.from_manifold(solid, feature="l_bar", roles_by_normal=True)
    return model, {"volume_mm3": (2 * leg * t - t * t) * h}


@op(
    "mesh.offset",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the offset solid", priority=0),
        "voxel_mm": Metric("mm", "voxel size used", priority=1),
    },
    cost="slow",
    stability="stable",
    errors=("E_TOO_LARGE", "E_GEOM_EMPTY"),
    keywords=("grow", "shrink", "dilate", "erode", "inset", "outset", "round all edges", "clearance envelope"),
    validated_by=(
        "tests/ops/mesh/test_offset.py::test_cube_offset_matches_steiner_formula",
        "tests/ops/mesh/test_offset.py::test_inward_offset_and_names",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "distance_mm": 1, "voxel_mm": 0.25},
            expect={"volume_mm3": (1698.43657, 17), "voxel_mm": (0.25, 1e-8)},
            note="The ideal rounded cube has volume 1000 + 600 + 30 pi + 4 pi / 3 mm3. Allow about 1 percent.",
        )
    ],
)
def offset(ctx: Ctx, model: MeshIn, distance_mm: Length, voxel_mm: PosLength | None = None) -> Result:
    """Grow (distance > 0) or shrink (distance < 0) a closed mesh; outward edges become rounds.

    Args:
        model: a closed mesh (B-reps are tessellated).
        distance_mm: offset distance, positive outward.
        voxel_mm: grid size; default about 2 million voxels over the grown bounding box.

    Notes:
        Signed distance on a voxel grid, exact within 3 voxels of the offset surface, then marching cubes and
        simplify(voxel/10): the surface lies within voxel/2 of the true offset (sharp inner corners are cut).
        Offset faces keep the name of the face they came from; the rounds an outward offset creates are
        <feature>.round.
    """
    from cad_for_ai.lib.meshops import offset as off

    mesh = ctx.load(model, "mesh")
    lo, hi = mesh.bbox()
    v = float(voxel_mm) if voxel_mm is not None else off.auto_voxel(lo, hi, reach_mm=abs(float(distance_mm)))
    size = math.dist(lo, hi)
    if distance_mm < 0 and -distance_mm * 2 >= size:
        raise CadError(
            "E_GEOM_EMPTY",
            f"an inward offset of {-distance_mm:g} mm removes the whole model (diagonal {size:.4g} mm)",
            "use a smaller inward distance",
            param="distance_mm",
        )
    ctx.progress(0.1, "distance field")
    out = off.offset(mesh, float(distance_mm), v, feature=ctx.feature, ctx=ctx)  # type: ignore[arg-type]
    return Result(
        data={"volume_mm3": out.volume_mm3(), "voxel_mm": v},
        models={"out": out},
        method="voxel",
        accuracy={"abs_mm": v / 2.0, "voxel_mm": v},
    )

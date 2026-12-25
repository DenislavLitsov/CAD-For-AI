"""mesh.split: cut a mesh by a plane (above/below) or by a cutter mesh (inside/outside) (section 8.5)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PlaneSpec

if TYPE_CHECKING:
    import numpy as np


@op(
    "mesh.split",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volumes_mm3": Metric("mm3", "volumes of the two sides: [above, below] or [inside, outside]", shape="list"),
    },
    exclusive=[("plane", "cutter")],
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY",),
    keywords=("cut in half", "slice", "section cut", "bisect", "trim", "separate parts", "split for bed"),
    validated_by=(
        "tests/ops/mesh/test_split.py::test_cube_at_mid_height",
        "tests/ops/mesh/test_split.py::test_cutter_inside_outside",
        "tests/ops/mesh/test_split.py::test_split_errors",
    ),
    examples=[
        Example({"model": "fixture:cube", "plane": "plane:z=5"}, expect={"volumes_mm3[0]": (500.0, 1e-6)}),
    ],
)
def split(ctx: Ctx, model: MeshIn, plane: PlaneSpec | None = None, cutter: MeshIn | None = None) -> Result:
    """Cut a mesh by a plane into above and below, or by a cutter mesh into inside and outside.

    Args:
        model: the mesh to cut (B-reps are tessellated).
        plane: xy, yz, xz, plane:z=5 or plane(<planar face>); above = the side the plane normal points to
            (plane:x and yz: +x; plane:z and xy: +z; plane:y and xz: -y, as the selectors define them).
        cutter: a closed mesh; inside = model n cutter, outside = model - cutter.

    Notes:
        Returns models.above + models.below, or models.inside + models.outside. The new cut faces are named
        <feature>.cut (cutter faces are renamed so; ~1, ~2 when the model has faces of that name), every other name
        is kept. A tag whose faces are on one side only stays there. A side with nothing on it is E_GEOM_EMPTY (an
        axis plane outside the model gets a retry through the model's middle).
    """
    import numpy as np

    from cad_for_ai.kernel.sections import plane_frame
    from cad_for_ai.lib.meshops import labels as lab

    mesh = ctx.load(model, "mesh")
    feature = ctx.feature
    if plane is None and cutter is None:
        raise CadError("E_PARAM_MISSING", "pass plane or cutter", "plane='plane:z=5' cuts at z = 5", param="plane")
    if plane is not None:
        origin, _, normal = plane_frame(mesh, ctx.entities(plane, mesh), ctx=ctx)
        n = np.asarray(normal, dtype=np.float64)
        try:
            above, below = mesh.split_plane(tuple(n), float(n @ np.asarray(origin)), feature=feature)  # type: ignore[attr-defined]
        except CadError as exc:
            if exc.code != "E_GEOM_EMPTY":
                raise
            raise _plane_misses(mesh, n, float(n @ np.asarray(origin)), str(exc.msg)) from exc
        return Result(
            data={"volumes_mm3": [above.volume_mm3(), below.volume_mm3()]},
            models={"above": above, "below": below},
            method="exact_mesh",
            accuracy={"rel": 1e-9},
        )
    tool = lab.one_label(ctx.load(cutter, "mesh"), f"{feature}.cut")  # type: ignore[arg-type]
    sides = {}
    for side, how, why in (
        ("inside", "intersect", "the cutter does not overlap the model"),
        ("outside", "cut", "the cutter swallows the whole model"),
    ):
        try:
            sides[side] = mesh.boolean(tool, how, feature=feature, ctx=ctx)  # type: ignore[attr-defined]
        except CadError as exc:
            if exc.code != "E_GEOM_EMPTY":
                raise
            raise CadError(
                "E_GEOM_EMPTY",
                f"{feature}: nothing lies {side} the cutter ({why})",
                "move or resize the cutter so that its surface passes through the model",
                param="cutter",
            ) from exc
    inside, outside = sides["inside"], sides["outside"]
    return Result(
        data={"volumes_mm3": [inside.volume_mm3(), outside.volume_mm3()]},
        models={"inside": inside, "outside": outside},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )


def _plane_misses(mesh: object, n: np.ndarray, offset: float, msg: str) -> CadError:
    """E_GEOM_EMPTY on plane: where the model lies along the plane normal, and a retry through its middle when the
    plane is an axis plane (plane:x / y / z)."""
    import numpy as np

    verts, _, _ = mesh.arrays()  # type: ignore[attr-defined]
    along = np.asarray(verts, dtype=np.float64) @ n
    lo, hi = float(along.min()), float(along.max())
    axis = int(np.argmax(np.abs(n)))
    if abs(abs(float(n[axis])) - 1.0) <= 1e-12:
        name = "xyz"[axis]
        c0, c1 = float(np.asarray(verts)[:, axis].min()), float(np.asarray(verts)[:, axis].max())
        mid = float(f"{(c0 + c1) / 2.0:.6g}")
        return CadError(
            "E_GEOM_EMPTY",
            f"{msg}: the model spans {name} {c0:.6g} .. {c1:.6g} mm",
            f"use plane:{name}=<v> with {c0:.6g} < v < {c1:.6g}",
            param="plane",
            retry={"plane": f"plane:{name}={mid:g}"},
        )
    return CadError(
        "E_GEOM_EMPTY",
        f"{msg}: the plane is at {offset:.6g} mm along its normal, the model spans {lo:.6g} .. {hi:.6g} mm",
        "pick a plane that passes through the model",
        param="plane",
    )

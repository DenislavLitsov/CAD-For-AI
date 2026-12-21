"""Sample closed meshes as signed fields and round convex and concave edges by ball offsets."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.meshops import offset
from cad_for_ai.lib.sdf.primitives import Shape

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel


def _check_grid(model: MeshModel, voxel: float, reach: float) -> None:
    lo, hi = model.bbox()
    extents = [(b - a + 2 * reach) / voxel for a, b in zip(lo, hi)]
    if not all(math.isfinite(x) and 0 <= x <= offset.MAX_CELLS for x in extents):
        raise CadError(
            "E_TOO_LARGE", "the mesh field exceeds the grid limit", "use a larger voxel_mm", param="voxel_mm"
        )
    offset._check_size(tuple(math.ceil(n) + 8 for n in extents), voxel)


class MeshField(Shape):
    """Trilinear lookup with positive extrapolation outside the padded grid."""

    def __init__(self, model: MeshModel, voxel: float, ctx: Ctx) -> None:
        _check_grid(model, voxel, 0.0)
        self.lo, self.hi = map(np.asarray, model.bbox())
        self.field, _ = offset.field_from_mesh(model, voxel, ctx=ctx)
        self.ctx = ctx

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.lo, self.hi

    def sdf(self, x: Any, y: Any, z: Any) -> np.ndarray:
        from scipy.ndimage import map_coordinates

        coords = np.broadcast_arrays(x, y, z)
        out = np.empty(coords[0].shape, dtype=np.float32)
        field = self.field
        maximum = np.asarray(field.values.shape)[:, None] - 1
        for start in range(0, out.size, 100_000):
            self.ctx.check_cancel()
            block = slice(start, start + 100_000)
            points = np.array([axis.flat[block] for axis in coords])
            frac = (points - field.origin[:, None]) / field.voxel - 0.5
            inside = np.clip(frac, 0, maximum)
            samples = map_coordinates(field.values, inside, order=1, mode="nearest")
            out.flat[block] = samples + np.linalg.norm(frac - inside, axis=0) * field.voxel
        return out


def round_mesh(ctx: Ctx, source: MeshModel, radius: float, voxel: float) -> MeshModel:
    """A ball opening followed by closing, with the two successive dilations combined.

    Reinitialise distances between stages. Shifting the same array of distances
    three times would just cancel the offsets and leave the creases in place.
    """
    lo, hi = source.bbox()
    if 2 * radius >= min(b - a for a, b in zip(lo, hi)):
        raise CadError(
            "E_GEOM_EMPTY",
            "the blend removes the entire core",
            "reduce blend_mm below half the smallest extent",
            param="blend_mm",
        )
    _check_grid(source, voxel, radius)
    current = source
    distances = (-radius, 2 * radius, -radius) if radius else (0.0,)
    labeler = None
    for i, level in enumerate(distances):
        ctx.check_cancel()
        field, nearest = offset.field_from_mesh(current, voxel, levels=(level,), pad_mm=max(0.0, level), ctx=ctx)
        if i == 0:
            labeler = offset.nearest_labeler(source, nearest, feature=ctx.feature, new_role="round")
        current = offset.marching_mesh(
            field,
            level,
            feature=ctx.feature,
            labeler=labeler if i == len(distances) - 1 else None,
            ctx=ctx,
            empty=("reduce blend_mm or refine voxel_mm to preserve the core", "blend_mm" if radius else "voxel_mm"),
        )
        del field, nearest
    if current.bodies() != source.bodies():
        ctx.warn("W_BODIES_CHANGED", "mesh blending changed body count", before=source.bodies(), after=current.bodies())
    if source.props:
        ctx.warn("W_ATTRIBUTES_LOST", "the voxel surface does not carry vertex attributes")
    return current.evolve(materials=source.materials)

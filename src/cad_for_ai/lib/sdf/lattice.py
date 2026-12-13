"""TPMS lattices inside a closed mesh (sdf.lattice).

A triply periodic minimal surface g(x, y, z) = 0 with period a (k = 2 pi / a):
- gyroid: sin kx cos ky + sin ky cos kz + sin kz cos kx;
- schwarz_p: cos kx + cos ky + cos kz;
- diamond: sin kx sin ky sin kz + sin kx cos ky cos kz + cos kx sin ky cos kz + cos kx cos ky sin kz.
A wall of thickness t is the set |g| / |grad g| <= t / 2 (the first-order distance to the surface, exact on it).
The model keeps a skin of skin_mm (inside its surface); the voids are the points deeper than the skin and outside
the wall, field max(s + skin, t/2 - |g| / |grad g|) with s the model's signed distance (exact near -skin_mm,
lib.meshops.offset). They are meshed by marching cubes and cut from the model with an exact boolean, so the outer
faces keep their names and the void surfaces are "<feature>.lattice". solid_ratio is the lattice's volume fraction
of the region inside the skin; for thin walls it approaches (surface area per cell) x t / a^3, 3.09 t / a for the
gyroid, 2.35 t / a for Schwarz P and 3.84 t / a for the diamond.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = ["AREA_PER_CELL", "KINDS", "lattice", "tpms"]

KINDS = ("gyroid", "schwarz_p", "diamond")
AREA_PER_CELL = {"gyroid": 3.0915, "schwarz_p": 2.3451, "diamond": 3.8377}  # surface area / a^2 per unit cell


def tpms(kind: str, x: Any, y: Any, z: Any, cell_mm: float) -> tuple[Any, Any]:
    """(g, |grad g|) of a TPMS at the points (broadcastable arrays)."""
    k = 2.0 * math.pi / float(cell_mm)
    sx, cx = np.sin(k * x), np.cos(k * x)
    sy, cy = np.sin(k * y), np.cos(k * y)
    sz, cz = np.sin(k * z), np.cos(k * z)
    if kind == "gyroid":
        g = sx * cy + sy * cz + sz * cx
        gx = k * (cx * cy - sz * sx)
        gy = k * (cy * cz - sx * sy)
        gz = k * (cz * cx - sy * sz)
    elif kind == "schwarz_p":
        g = cx + cy + cz
        gx, gy, gz = -k * sx, -k * sy, -k * sz
    elif kind == "diamond":
        g = sx * sy * sz + sx * cy * cz + cx * sy * cz + cx * cy * sz
        gx = k * (cx * sy * sz + cx * cy * cz - sx * sy * cz - sx * cy * sz)
        gy = k * (sx * cy * sz - sx * sy * cz + cx * cy * cz - cx * sy * sz)
        gz = k * (sx * sy * cz - sx * cy * sz - cx * sy * sz + cx * cy * cz)
    else:
        raise CadError("E_PARAM_RANGE", f"unknown lattice {kind!r}", "use gyroid, schwarz_p or diamond", param="kind")
    return g, np.sqrt(gx * gx + gy * gy + gz * gz)


def lattice(
    model: Any,
    kind: str,
    cell_mm: float,
    wall_mm: float,
    skin_mm: float,
    voxel_mm: float,
    *,
    feature: str,
    ctx: Any = None,
) -> tuple[Any, float, float]:
    """(lattice model, solid_ratio, volume inside the skin)."""
    from cad_for_ai.lib.meshops.offset import Field, field_from_mesh, marching_mesh

    v = float(voxel_mm)
    skin = float(skin_mm)
    if skin > 0:
        fld, _ = field_from_mesh(model, v, levels=(-skin,), ctx=ctx)
    else:  # no skin: the exact boolean trims the voids to the model, so its distance field is not needed
        lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
        shape = tuple(int(k) for k in np.ceil((hi - lo) / v - 1e-9).astype(np.int64) + 6)
        fld = Field(lo - 3 * v, v, np.full(shape, -1.0), np.ones(shape, dtype=bool))
    n = fld.values.shape
    xs = fld.origin[0] + (np.arange(n[0]) + 0.5) * v
    ys = fld.origin[1] + (np.arange(n[1]) + 0.5) * v
    zs = fld.origin[2] + (np.arange(n[2]) + 0.5) * v
    sheet = np.empty(n, dtype=np.float64)
    for i, x in enumerate(xs):  # one x layer at a time keeps the temporaries small
        g, grad = tpms(kind, x, ys[:, None], zs[None, :], cell_mm)
        sheet[i] = np.abs(g) / np.maximum(grad, 1e-12) - wall_mm / 2.0
        if ctx is not None and i % 32 == 31:
            ctx.progress(0.65 + 0.05 * i / len(xs), "lattice field")
    voids = np.maximum(fld.values + skin, -sheet)
    if not (voids < 0).any():
        raise CadError(
            "E_GEOM_EMPTY",
            "the lattice leaves no void (walls thicker than the cells, or a skin filling the part)",
            "use a larger cell_mm or a thinner wall_mm / skin_mm",
            param="wall_mm",
        )
    from cad_for_ai.kernel import guards

    with guards.collect_warnings():  # the voids are intermediate: their marching-cubes specks are not the user's model
        void_fld = Field(fld.origin, v, voids, voids < 0)
        void_mesh = marching_mesh(
            void_fld, 0.0, feature=feature, what="lattice", empty=("use a thinner wall_mm", "wall_mm")
        )
    out = model.boolean(void_mesh, "cut", feature=feature, ctx=ctx)
    if skin > 0:
        core_fld = Field(fld.origin, v, fld.values, fld.occ)
        empty = ("use a thinner skin_mm: no point lies that deep in the model", "skin_mm")
        core = marching_mesh(core_fld, -skin, feature=feature, simplify=False, empty=empty)
        inner = core.volume_mm3()
    else:
        inner = model.volume_mm3()
    removed = model.volume_mm3() - out.volume_mm3()
    return out, (inner - removed) / inner if inner > 0 else 0.0, inner

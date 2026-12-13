"""Which surface can a tool or a mould half reach along a direction? Area-weighted surface samples and ray casts.

A sample (point, outward normal, area) is reached along direction d (the direction the tool or mould half
travels into the part: a "-z" tool points down) when it faces the incoming side, n . (-d) > sin 1 deg, and the ray
from the point (lifted by EPS along n) towards -d leaves the part without a hit. Samples parallel to d (walls) are
either reached without a test (`parallel="free"`: the flank of a milling tool cuts them wherever it can descend)
or tested like the others (`parallel="test"`: a mould half slides along them, so the space next to them must be
open). Samples facing away are never reached.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = ["PARALLEL_SIN", "Samples", "direction", "reached", "surface_points"]

PARALLEL_SIN = math.sin(math.radians(1.0))  # |n . d| below this is a wall parallel to d
EPS_MM = 1e-4  # samples are lifted this far off the surface before casting


@dataclass(frozen=True)
class Samples:
    """Area-weighted surface samples: positions, outward unit normals, the area each stands for, triangle, label."""

    pts: np.ndarray
    normals: np.ndarray
    area: np.ndarray
    tri: np.ndarray
    labels: np.ndarray

    def __len__(self) -> int:
        return len(self.pts)


_TOKENS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}


def direction(value: str | tuple[float, float, float] | list[float]) -> np.ndarray:
    """A unit direction from a token (+x -x +y -y +z -z) or a vector; ValueError otherwise."""
    if isinstance(value, str):
        key = value.strip().lower()
        if key in _TOKENS:
            return np.asarray(_TOKENS[key], dtype=np.float64)
        parts = [p for p in key.strip("[]() ").replace(",", " ").split() if p]
        if len(parts) != 3:
            raise ValueError(f"not a direction: {value!r}")
        vec = np.asarray([float(p) for p in parts], dtype=np.float64)
    else:
        vec = np.asarray(value, dtype=np.float64).reshape(-1)
    norm = float(np.linalg.norm(vec)) if vec.shape == (3,) else 0.0
    if not norm > 0 or not math.isfinite(norm):
        raise ValueError(f"not a direction: {value!r}")
    return vec / norm


def surface_points(model: MeshModel, spacing_mm: float | None = None, max_samples: int = 120_000) -> Samples:
    """Samples on every triangle about spacing_mm apart (default bbox diagonal / 250); each carries its share of
    the triangle's area, so sums over samples are exact for fully reached or fully hidden faces."""
    from cad_for_ai.lib.heightmap.depth import tri_samples

    verts, tris, labels = model.arrays()
    lo, hi = model.bbox()
    diag = math.dist(lo, hi)
    spacing = spacing_mm if spacing_mm is not None else max(diag / 250.0, 0.05)
    pts, owner = tri_samples(verts, tris, spacing, max_samples=max_samples)
    t = tris.astype(np.int64)
    cr = np.cross(verts[t[:, 1]] - verts[t[:, 0]], verts[t[:, 2]] - verts[t[:, 0]])
    norm = np.linalg.norm(cr, axis=1)
    normals = cr / np.where(norm > 0, norm, 1.0)[:, None]
    counts = np.bincount(owner, minlength=len(t)).astype(np.float64)
    share = (norm / 2.0) / np.where(counts > 0, counts, 1.0)
    return Samples(pts=pts, normals=normals[owner], area=share[owner], tri=owner, labels=np.asarray(labels)[owner])


def reached(
    model: MeshModel,
    samples: Samples,
    d: np.ndarray,
    *,
    parallel: Literal["free", "test"] = "test",
    mask: np.ndarray | None = None,
) -> np.ndarray:
    """bool per sample: reached along direction d (see the module doc); `mask` limits the ray casts to samples
    that still need an answer (others are False)."""
    d = np.asarray(d, dtype=np.float64)
    facing = samples.normals @ (-d)
    front = facing > PARALLEL_SIN
    side = np.abs(facing) <= PARALLEL_SIN
    test = front | side if parallel == "test" else front.copy()
    if mask is not None:
        test &= mask
    out = np.zeros(len(samples), dtype=bool)
    rows = np.flatnonzero(test)
    if len(rows):
        lo, hi = model.bbox()
        reach = 2.0 * math.dist(lo, hi) + 1.0
        origins = samples.pts[rows] + samples.normals[rows] * EPS_MM
        hits = model.ray_hits(origins, np.repeat(-d[None, :], len(rows), axis=0), reach)
        blocked = np.zeros(len(rows), dtype=bool)
        if len(hits.ray):
            far = hits.distance_mm > EPS_MM
            blocked[np.unique(hits.ray[far])] = True
        out[rows] = ~blocked
    if parallel == "free":
        free_side = side if mask is None else side & mask
        out[free_side] = True
    return out

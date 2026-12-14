"""Depth slices across a tool direction (check.cnc, check.molding): exact sections stacked from the tool side.

A setup is handled in a frame where the tool points down (-z, section 2.5 rule 7): `rotation_to_minus_z(d)` is the
rotation R with R d = (0, 0, -1) and `oriented(model, d)` the model in that frame. There, the material that stops a
tool from reaching depth z is everything at or above z, so the stack keeps, from the top down, the running union U(z)
of the exact sections (Manifold.slice); its complement is the depth map of the setup as polygons: where the tool can
go at depth z.

Slices sit at the middle of the bands between the model's distinct vertex heights (the critical heights): every
section of a prismatic model is constant inside a band, so one slice per band is exact and pocket floors and rims are
read at their exact heights. Models with more bands than `max_slices` (curved surfaces) are sliced at `max_slices`
evenly spaced heights, each with the band around it.

On a stack:
- `residue(u, r)`: the material a tool of radius r cannot cut at a slice, closing(U, r) - U (corners sharper than r
  and gaps narrower than 2 r); residue inside a round hole (a hole the closing fills completely, or the facet
  corners a polygonal round hole leaves) is drilled, not milled, and is left out (`HoleInfo.round`).
- `holes(u)`: the enclosed openings of U (pockets and holes, not connected to the outside in that slice).

Only the standard library, numpy and manifold3d at module level (section 2.2); shapely and scipy are imported inside
the functions that use them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import manifold3d
import numpy as np

from cad_for_ai.lib.printcheck.cluster import cs_centroid, section_key, surface_samples
from cad_for_ai.lib.printcheck.fdm import ROUND, join_quality, offset, simplified

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "MAX_SLICES",
    "ROUND_HOLE",
    "DepthStack",
    "HoleInfo",
    "Piece",
    "closing",
    "critical_heights",
    "depth_stack",
    "holes",
    "oriented",
    "point_in",
    "residue",
    "rotation_to_minus_z",
    "round_holes",
    "slice_bands",
    "tri_samples",
]

MAX_SLICES = 160  # slices per setup; models with more bands are sliced evenly
HEIGHT_TOL_MM = 1e-6  # vertex heights closer than this are one critical height
ROUND_HOLE = 0.97  # circularity 4 pi A / P^2 above this: a round (drilled) hole; a 16-gon has 0.974
RESIDUE_RATIO = 0.002  # residue pieces below this x r^2 are polygon noise (a 10 deg facet turn leaves 2.2e-4 r^2)
SPECK_MM2 = 1e-6


def tri_samples(
    verts: np.ndarray, tris: np.ndarray, spacing_mm: float, max_samples: int = 400_000
) -> tuple[np.ndarray, np.ndarray]:
    """Points on every triangle about spacing_mm apart and the triangle each lies on (cluster.surface_samples)."""
    return surface_samples(verts, tris, spacing_mm, max_samples=max_samples)


def rotation_to_minus_z(d: Sequence[float]) -> np.ndarray:
    """The 3 x 3 rotation R with R d = (0, 0, -1) (d need not be unit); deterministic: the shortest rotation, and
    a half turn about x for d = +z."""
    v = np.asarray(d, dtype=np.float64).reshape(3)
    v = v / float(np.linalg.norm(v))
    target = np.array([0.0, 0.0, -1.0])
    c = float(v @ target)
    if c > 1.0 - 1e-12:
        return np.eye(3)
    if c < -1.0 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])
    axis = np.cross(v, target)
    s = float(np.linalg.norm(axis))
    k = axis / s
    kx = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.eye(3) + s * kx + (1.0 - c) * (kx @ kx)


def oriented(model: MeshModel, d: Sequence[float]) -> tuple[MeshModel, np.ndarray]:
    """The model in the frame where direction d points down (-z), and the rotation R used (model -> frame)."""
    r = rotation_to_minus_z(d)
    if np.allclose(r, np.eye(3)):
        return model, r
    m4 = np.eye(4)
    m4[:3, :3] = r
    return model.transform(m4), r


def critical_heights(model: MeshModel, tol_mm: float = HEIGHT_TOL_MM) -> np.ndarray:
    """The distinct vertex heights (z), ascending, merged within tol_mm."""
    verts, _, _ = model.arrays()
    z = np.sort(np.asarray(verts, dtype=np.float64)[:, 2])
    if len(z) == 0:
        return z
    keep = np.concatenate([[True], np.diff(z) > tol_mm])
    return z[keep]


def slice_bands(model: MeshModel, max_slices: int = MAX_SLICES) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(z, lo, hi): slice heights, top first, and the band [lo, hi] between critical heights around each."""
    crit = critical_heights(model)
    if len(crit) < 2:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    lo, hi = crit[:-1], crit[1:]
    if len(lo) <= max_slices:
        z = (lo + hi) / 2.0
    else:
        z = crit[0] + (np.arange(max_slices) + 0.5) * (crit[-1] - crit[0]) / max_slices
        idx = np.clip(np.searchsorted(crit, z, side="right") - 1, 0, len(lo) - 1)
        lo, hi = lo[idx], hi[idx]
    order = np.argsort(-z, kind="stable")
    return z[order], lo[order], hi[order]


@dataclass
class DepthStack:
    """Slices of an oriented model from the top (tool side) down: heights, bands, the exact section at each slice
    and U, the union of every section at or above it (the material the tool meets above that depth)."""

    z: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    sections: list[manifold3d.CrossSection] = field(default_factory=list)
    union: list[manifold3d.CrossSection] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)  # section_key of each union (equal keys: same U)

    def __len__(self) -> int:
        return len(self.z)


def depth_stack(model: MeshModel, max_slices: int = MAX_SLICES) -> DepthStack:
    """The depth stack of a model already oriented with the tool pointing -z."""
    z, lo, hi = slice_bands(model, max_slices)
    stack = DepthStack(z=z, lo=lo, hi=hi)
    acc = manifold3d.CrossSection()
    for zk in z:
        sec = simplified(model.section(float(zk)))
        acc = sec if acc.is_empty() else simplified(acc + sec)
        stack.sections.append(sec)
        stack.union.append(acc)
        stack.keys.append(section_key(acc))
    return stack


def closing(cs: manifold3d.CrossSection, r: float, chord_mm: float | None = None) -> manifold3d.CrossSection:
    """Morphological closing by a disc of radius r (dilate, then erode); round joins with chord sagitta chord_mm
    (default 1e-4 mm, the accuracy band of the corner residue)."""
    if cs.is_empty() or r <= 0:
        return cs
    if chord_mm is None:
        return offset(offset(cs, r), -r)
    n = join_quality(r, chord_mm)
    return cs.offset(float(r), ROUND, 2.0, n).offset(-float(r), ROUND, 2.0, n)


@dataclass(frozen=True)
class HoleInfo:
    """An enclosed opening of a section: its polygon, area, centroid, circularity and inscribed radius."""

    area: float
    centroid: tuple[float, float]
    circularity: float
    inscribed_r: float
    contour: np.ndarray

    @property
    def round(self) -> bool:
        return self.circularity >= ROUND_HOLE


@dataclass(frozen=True)
class Piece:
    """A piece of residue: area (mm2), centroid, and whether it fills a whole round hole."""

    area: float
    centroid: tuple[float, float]
    round_hole: bool = False


def _contour_centroid(p: np.ndarray) -> tuple[float, float]:
    x, y = p[:, 0], p[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cross = x * y1 - x1 * y
    a = float(cross.sum()) / 2.0
    if abs(a) < 1e-300:
        return (float(x.mean()), float(y.mean()))
    return (float(((x + x1) * cross).sum()) / (6.0 * a), float(((y + y1) * cross).sum()) / (6.0 * a))


def _signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2.0


def holes(u: manifold3d.CrossSection, *, inscribed: bool = True) -> list[HoleInfo]:
    """The enclosed openings of a section (clockwise contours: holes in the material), largest first; with
    inscribed=False the inscribed radius is not computed (0) and the centroid is the contour's."""
    import shapely

    out: list[HoleInfo] = []
    for poly in u.to_polygons():
        p = np.asarray(poly, dtype=np.float64)
        if len(p) < 3:
            continue
        a = _signed_area(p)
        if a >= 0:
            continue
        area = -a
        if area <= SPECK_MM2:
            continue
        perim = float(np.linalg.norm(np.diff(np.vstack([p, p[:1]]), axis=0), axis=1).sum())
        circ = 4.0 * math.pi * area / (perim * perim) if perim > 0 else 0.0
        if not inscribed:
            out.append(HoleInfo(area, _contour_centroid(p), circ, 0.0, p))
            continue
        shape = shapely.Polygon(p[::-1])
        if not shape.is_valid:
            shape = shapely.make_valid(shape)
        tol = max(math.sqrt(area) * 1e-4, 1e-6)
        line = shapely.maximum_inscribed_circle(shape, tol)
        r_in = float(line.length)
        c = shapely.centroid(shape)
        out.append(HoleInfo(area, (float(c.x), float(c.y)), circ, r_in, p))
    out.sort(key=lambda h: (-h.area, h.centroid))
    return out


def round_holes(u: manifold3d.CrossSection) -> list[HoleInfo]:
    """The round (drilled) holes of a section, without inscribed radii."""
    return [h for h in holes(u, inscribed=False) if h.round]


def point_in(contour: np.ndarray, p: Sequence[float]) -> bool:
    """Is point p inside the closed polygon `contour` (even-odd rule)?"""
    x, y = float(p[0]), float(p[1])
    xs, ys = contour[:, 0], contour[:, 1]
    x2, y2 = np.roll(xs, -1), np.roll(ys, -1)
    cross = (ys > y) != (y2 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = xs + (y - ys) * (x2 - xs) / (y2 - ys)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def residue(
    u: manifold3d.CrossSection,
    r: float,
    *,
    min_ratio: float = RESIDUE_RATIO,
    drilled: Sequence[HoleInfo] | None = None,
    chord_mm: float | None = None,
) -> list[Piece]:
    """Material a tool of radius r cannot cut in a slice: the pieces of closing(U, r) - U larger than
    min_ratio x r^2. A piece inside a round hole of U (`drilled`, default round_holes(u)): the whole hole, or the
    corners of a polygonal round hole's facets, is marked round_hole (drilled, not milled)."""
    if u.is_empty() or r <= 0:
        return []
    rest = closing(u, r, chord_mm) - u
    if rest.is_empty():
        return []
    floor = max(min_ratio * r * r, SPECK_MM2)
    round_list = round_holes(u) if drilled is None else list(drilled)
    out: list[Piece] = []
    for piece in rest.decompose():
        area = float(piece.area())
        if area <= floor:
            continue
        c = cs_centroid(piece)
        is_hole = any(
            (area >= 0.98 * h.area and math.dist(c, h.centroid) <= 0.05 * math.sqrt(h.area))
            or (area < h.area and point_in(h.contour, c))
            for h in round_list
        )
        out.append(Piece(area, c, is_hole))
    out.sort(key=lambda p: (-p.area, p.centroid))
    return out


def unique_unions(stack: DepthStack) -> list[int]:
    """Indices of the first slice of every distinct U (later slices with the same key repeat it)."""
    seen: set[str] = set()
    out = []
    for i, key in enumerate(stack.keys):
        if key not in seen:
            seen.add(key)
            out.append(i)
    return out

"""Solid-print zones (section 8.6, print.zones): slicer modifier meshes around load paths that must print solid.

A zone is built from points of the region to cover:
- faces (solid_zone intent targets, tags): the vertices of the selected triangles, per connected group of
  triangles (two separate necks selected by one selector make two zones, not one hull spanning both);
- a sparse-core finding of check.fdm (source auto): the flagged neck itself, taken from exact layer sections: in
  every layer between the finding's z range, the section piece holding the neck axis (the line through the finding's
  worst spot along its direction), as a slab one layer high.
Each group becomes its convex hull grown by reach_mm + grow_mm in every direction: reach_mm into the body the region
joins (gcode.coverage measures a solid zone as the model's material within reach_mm of its faces, so the modifier
covers all of that), grow_mm as the slicer's margin. The growth is the hull of the points moved along the 42
directions of an icosphere by (reach + grow) / ICO_INRADIUS, so every point within reach + grow of the region is
inside and none lies more than (reach + grow) / ICO_INRADIUS (about 1.07 x) from it; along the axes it is exact.
The groups of one zone are united.

The zone stays proud of the part's own surface, so the slicer keeps the part's perimeters and prints the inside
solid. direction_deg is the in-plane angle of the load direction (atan2(y, x) mod 180, the solid-infill angle); a
vertical direction has none.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "ICO_DIRS",
    "ICO_INRADIUS",
    "direction_deg",
    "face_group_ids",
    "face_groups",
    "neck_points",
    "parse_direction",
    "principal_axis",
    "round_up",
    "zone_manifold",
]

_TOKENS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
    "x": (1.0, 0.0, 0.0),
    "y": (0.0, 1.0, 0.0),
    "z": (0.0, 0.0, 1.0),
}


def _icosphere() -> np.ndarray:
    """The 42 unit directions of an icosahedron subdivided once (12 vertices + 30 edge midpoints)."""
    t = (1.0 + math.sqrt(5.0)) / 2.0
    v = np.array(
        [
            [-1, t, 0],
            [1, t, 0],
            [-1, -t, 0],
            [1, -t, 0],
            [0, -1, t],
            [0, 1, t],
            [0, -1, -t],
            [0, 1, -t],
            [t, 0, -1],
            [t, 0, 1],
            [-t, 0, -1],
            [-t, 0, 1],
        ],
        dtype=np.float64,
    )
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    edge = float(np.min([np.linalg.norm(v[0] - v[j]) for j in range(1, 12)]))
    mids = []
    for i in range(12):
        for j in range(i + 1, 12):
            if abs(float(np.linalg.norm(v[i] - v[j])) - edge) < 1e-9:
                m = (v[i] + v[j]) / 2.0
                mids.append(m / np.linalg.norm(m))
    return np.vstack([v, np.array(mids)])


ICO_DIRS = _icosphere()


def _inradius(dirs: np.ndarray) -> float:
    """The radius of the largest ball centred at the origin inside the hull of the unit directions."""
    mm = manifold3d.Manifold.hull_points(np.asarray(dirs, dtype=np.float64)).to_mesh()
    v = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
    t = np.asarray(mm.tri_verts, dtype=np.int64)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    n /= np.linalg.norm(n, axis=1)[:, None]
    return float(np.min(np.abs(np.einsum("ij,ij->i", n, v[t[:, 0]]))))


ICO_INRADIUS = _inradius(ICO_DIRS)


def round_up(x: float, digits: int = 2) -> float:
    """x rounded up to `digits` significant digits (a declared accuracy never shrinks: 0.1409 -> 0.15)."""
    v = float(x)
    if not math.isfinite(v) or v <= 0.0:
        return v
    q = 10.0 ** (math.floor(math.log10(v)) - digits + 1)
    return float(f"{math.ceil(v / q - 1e-9) * q:.{digits}g}")


def parse_direction(value: Any) -> np.ndarray | None:
    """A unit vector from a direction token (+x ... -z, x, y, z) or three numbers; None for None or a zero vector."""
    if value is None:
        return None
    if isinstance(value, str):
        key = value.strip().lower()
        if key not in _TOKENS:
            raise CadError(
                "E_PARAM_TYPE",
                f"direction {value!r} is not a direction",
                "use +x -x +y -y +z -z or [x, y, z]",
                param="direction",
            )
        return np.asarray(_TOKENS[key], dtype=np.float64)
    d = np.asarray(value, dtype=np.float64).reshape(-1)
    if d.shape != (3,) or not np.isfinite(d).all():
        raise CadError("E_PARAM_TYPE", f"direction {value!r} is not 3 numbers", "use [x, y, z]", param="direction")
    n = float(np.linalg.norm(d))
    return None if n == 0 else d / n


def principal_axis(points: np.ndarray) -> np.ndarray:
    """The principal direction of a point set (largest singular vector), sign z-major; +z when degenerate."""
    p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if len(p) < 2:
        return np.array([0.0, 0.0, 1.0])
    p = p - p.mean(axis=0)
    _, s, vt = np.linalg.svd(p, full_matrices=False)
    if s[0] <= 1e-12:
        return np.array([0.0, 0.0, 1.0])
    d = vt[0]
    for c in (d[2], d[0], d[1]):
        if abs(c) > 1e-12:
            if c < 0:
                d = -d
            break
    d = np.where(np.abs(d) < 1e-12, 0.0, d)
    return d / np.linalg.norm(d)


def direction_deg(d: np.ndarray | None) -> float | None:
    """The solid-infill angle of a load direction: atan2(y, x) in [0, 180); None for a vertical (or no) direction."""
    if d is None:
        return None
    xy = float(math.hypot(float(d[0]), float(d[1])))
    if xy < 1e-6:
        return None
    a = math.degrees(math.atan2(float(d[1]), float(d[0]))) % 180.0
    a = round(a, 9) + 0.0
    return 0.0 if abs(a - 180.0) < 1e-9 else a


def face_groups(verts: np.ndarray, tris: np.ndarray, mask: np.ndarray) -> list[np.ndarray]:
    """Vertex coordinates of each connected group (shared vertices) of the triangles where mask is true."""
    v = np.asarray(verts, dtype=np.float64)
    return [v[ids] for ids in face_group_ids(tris, mask)]


def face_group_ids(tris: np.ndarray, mask: np.ndarray) -> list[np.ndarray]:
    """Vertex indices of each connected group (shared vertices) of the triangles where mask is true."""
    t = np.asarray(tris, dtype=np.int64)[np.asarray(mask, dtype=bool)]
    if len(t) == 0:
        return []
    parent: dict[int, int] = {}

    def find(a: int) -> int:
        root = a
        while parent.get(root, root) != root:
            root = parent[root]
        while parent.get(a, a) != root:
            parent[a], a = root, parent[a]
        return root

    for a, b, c in t.tolist():
        ra, rb, rc = find(a), find(b), find(c)
        parent[rb] = ra
        parent[find(rc)] = ra
    groups: dict[int, list[int]] = {}
    for vid in np.unique(t).tolist():
        groups.setdefault(find(vid), []).append(vid)
    return [np.asarray(ids) for _, ids in sorted(groups.items(), key=lambda kv: min(kv[1]))]


def neck_points(
    sections: Sequence[tuple[float, float, manifold3d.CrossSection]],
    at: Sequence[float],
    direction: np.ndarray,
) -> np.ndarray:
    """Points of a flagged neck: for each (z bottom, z top, section) layer, the section piece that holds the neck
    axis (through `at` along `direction`) at that layer's middle, or the piece nearest to it, as a slab from z
    bottom to z top. Empty when no layer has material."""
    at_v = np.asarray(at, dtype=np.float64)
    d = np.asarray(direction, dtype=np.float64)
    out: list[np.ndarray] = []
    for z0, z1, cs in sections:
        if cs.is_empty():
            continue
        zm = (z0 + z1) / 2.0
        if abs(float(d[2])) > 1e-6:
            axis = at_v + (zm - at_v[2]) / float(d[2]) * d
        else:
            axis = at_v
        piece = _piece_at(cs, float(axis[0]), float(axis[1]))
        if piece is None:
            continue
        pts = np.vstack([np.asarray(poly, dtype=np.float64) for poly in piece.to_polygons() if len(poly)])
        out.append(np.column_stack([pts, np.full(len(pts), z0)]))
        out.append(np.column_stack([pts, np.full(len(pts), z1)]))
    return np.vstack(out) if out else np.zeros((0, 3))


def _piece_at(cs: manifold3d.CrossSection, x: float, y: float) -> manifold3d.CrossSection | None:
    pieces = [p for p in cs.decompose() if not p.is_empty() and p.area() > 1e-9]
    if not pieces:
        return None
    probe = manifold3d.CrossSection.square((1e-4, 1e-4), center=True).translate((x, y))
    for p in pieces:
        if not (p ^ probe).is_empty():
            return p
    best, dist = None, math.inf
    for p in pieces:
        b = p.bounds()
        cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        dd = math.hypot(cx - x, cy - y)
        if dd < dist:
            best, dist = p, dd
    return best


def zone_manifold(
    groups: Sequence[np.ndarray], direction: np.ndarray, reach_mm: float, grow_mm: float
) -> manifold3d.Manifold:
    """The zone of the module docstring from point groups: per group the hull grown by reach_mm + grow_mm in every
    direction, the groups united (`direction` only names the load; it does not shape the zone). E_GEOM_EMPTY when
    the points span no volume and nothing grows them."""
    del direction
    radius = (float(reach_mm) + float(grow_mm)) / ICO_INRADIUS
    parts = []
    for pts in groups:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
        if len(p) == 0:
            continue
        core = manifold3d.Manifold.hull_points(p) if len(p) >= 4 else manifold3d.Manifold()
        if core.is_empty():
            hull_pts = p
        else:
            hull_pts = np.asarray(core.to_mesh().vert_properties, dtype=np.float64)[:, :3]
        if radius > 0:
            hull_pts = (hull_pts[:, None, :] + radius * ICO_DIRS[None, :, :]).reshape(-1, 3)
        if len(hull_pts) < 4:
            continue
        part = manifold3d.Manifold.hull_points(hull_pts)
        if not part.is_empty() and part.volume() > 1e-9:
            parts.append(part)
    if not parts:
        raise CadError(
            "E_GEOM_EMPTY",
            "the zone's region spans no volume",
            "give the zone some reach_mm or grow_mm, or select faces that enclose a region",
            param="reach_mm",
        )
    return parts[0] if len(parts) == 1 else manifold3d.Manifold.batch_boolean(parts, manifold3d.OpType.Add)

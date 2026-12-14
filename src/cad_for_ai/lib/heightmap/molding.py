"""Injection-moulding analysis (check.molding): undercuts seen from both mould halves, sharp internal corners, thick
zones and the draft below the limit per face. Draft comes from measure.draft, wall thickness from
lib/printcheck/sls.walls (exact rays for the thinnest walls, inscribed spheres for the thick side).

- **Undercuts** (`undercut`): area-weighted surface samples; the half that opens along +pull reaches a sample when
  it faces +pull (or runs parallel to it) and the ray from it along +pull leaves the part; the other half likewise
  along -pull (visibility.reached, parallel="test": a mould half slides along walls parallel to the pull only where
  the space beside them is open). parting="auto": a sample is an undercut when neither half reaches it (the best
  parting surface); a parting height h along pull: samples above h must be reached by the +pull half, below by the
  -pull half, on it by either. A side hole r through a wall t gives its whole wall, 2 pi r t (polygon: 2 n r
  sin(pi/n) t).
- **Sharp internal corners** (`sharp_corners`): concave creases (adjacent facets turning more than CREASE_DEG towards
  the outside) joined into chains through vertices where exactly two creases meet and the chain turns by at most
  SPLIT_DEG (one corner per straight or smoothly curved crease, whatever the face labels), plus concave fillets
  (cylinder fits, convex False, spanning less than 300 deg: holes are not fillets) whose radius is below the limit.
- **Draft below the limit per face** (`draft_below`): the facet area whose |draft| (90 deg - angle to the pull) is
  below the limit, per face label; negative draft belongs to the other mould half and counts by its size.
- **Thick zones**: wall samples thicker than max_thick_ratio x the nominal wall, clustered (2 mm).

Fixtures: `draft_box` (a box whose sides lean in by draft_deg towards +z) and `side_hole_wall` (a wall with a hole
across it, perpendicular to the pull).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import fixture, sagitta_segments
from cad_for_ai.lib.heightmap import visibility as vis
from cad_for_ai.lib.printcheck.cluster import Spot

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "CREASE_DEG",
    "SPLIT_DEG",
    "Undercut",
    "draft_below",
    "parting_classes",
    "sharp_corners",
    "thick_spots",
    "undercut",
]

CREASE_DEG = 30.0  # adjacent facets turning more than this meet at a sharp edge
SPLIT_DEG = 30.0  # a crease chain ends where it turns by more than this (the corner of a pocket's floor)
HOLE_SPAN_DEG = 300.0  # a concave cylinder spanning more than this is a hole, not a fillet
CELL_MM = 1.0
MAX_SAMPLES = 60_000


@dataclass
class Undercut:
    """Undercut surface: area, spots per cell and face (size = area, data label), the area's error bound."""

    area_mm2: float = 0.0
    spots: list[Spot] = field(default_factory=list)
    bound_mm2: float = 0.0  # visibility.boundary_area: exact for whole faces


def parting_classes(heights: np.ndarray, parting: float | None, tol_mm: float) -> tuple[np.ndarray, np.ndarray]:
    """(above, below) masks of samples against a parting height along pull (None: auto, both False)."""
    if parting is None:
        none = np.zeros(len(heights), dtype=bool)
        return none, none.copy()
    return heights > parting + tol_mm, heights < parting - tol_mm


def undercut(model: MeshModel, pull: Sequence[float], parting: float | None = None) -> Undercut:
    """Undercut area and spots (see the module doc); parting None is "auto"."""
    p = np.asarray(pull, dtype=np.float64)
    p = p / float(np.linalg.norm(p))
    samples = vis.surface_points(model, max_samples=MAX_SAMPLES)
    out = Undercut()
    if len(samples) == 0:
        return out
    up = vis.reached(model, samples, -p, parallel="test")
    down = vis.reached(model, samples, p, parallel="test")
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    tol = 1e-6 * max(float(np.linalg.norm(hi - lo)), 1.0)
    above, below = parting_classes(samples.pts @ p, parting, tol)
    on = ~above & ~below
    bad = (above & ~up) | (below & ~down) | (on & ~(up | down))
    out.area_mm2 = float(samples.area[bad].sum())
    out.bound_mm2 = vis.boundary_area(samples, bad)
    rows = np.flatnonzero(bad)
    if len(rows):
        out.spots = vis.cell_spots(samples, rows, CELL_MM)
    return out


# --- sharp internal corners ----------------------------------------------------------------------------------------------


def _welded(model: MeshModel) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    verts, tris, labels = model.arrays()
    v = np.asarray(verts, dtype=np.float64)
    key = np.round(v, 9)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return v[first], inv.reshape(-1)[np.asarray(tris, dtype=np.int64)], np.asarray(labels)


def _concave_creases(model: MeshModel, crease_deg: float) -> list[tuple[int, int, int, int]]:
    """Interior edges (a, b, label 1, label 2) where the facets turn more than crease_deg into the part's outside."""
    v, t, labels = _welded(model)
    if len(t) == 0:
        return []
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    norm = np.linalg.norm(n, axis=1)
    n = n / np.where(norm > 0, norm, 1.0)[:, None]
    edges: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for i, tri in enumerate(t.tolist()):
        for j in range(3):
            a, b, c = tri[j], tri[(j + 1) % 3], tri[(j + 2) % 3]
            edges.setdefault((min(a, b), max(a, b)), []).append((i, c))
    cos_limit = math.cos(math.radians(crease_deg))
    out = []
    for (a, b), owners in edges.items():
        if len(owners) != 2:
            continue
        (t1, _), (t2, c2) = owners
        if float(n[t1] @ n[t2]) >= cos_limit:
            continue
        mid = (v[a] + v[b]) / 2.0
        if float(n[t1] @ (v[c2] - mid)) <= 1e-9 * max(1.0, float(np.linalg.norm(v[c2] - mid))):
            continue  # convex (or flat): the other facet lies below this one's plane
        la, lb = int(labels[t1]), int(labels[t2])
        out.append((a, b, min(la, lb), max(la, lb)))
    return out


def _find(parent: list[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _chains(edges: list[tuple[int, int, int, int]], v: np.ndarray) -> list[list[tuple[int, int, int, int]]]:
    """Crease edges joined through vertices shared by exactly two of them where the crease turns by at most
    SPLIT_DEG; ends, junctions and sharp turns split the chains. Ordered by their smallest edge."""
    by_vertex: dict[int, list[int]] = {}
    for i, (a, b, _, _) in enumerate(edges):
        by_vertex.setdefault(a, []).append(i)
        by_vertex.setdefault(b, []).append(i)
    parent = list(range(len(edges)))
    cos_split = math.cos(math.radians(SPLIT_DEG))
    for vtx in sorted(by_vertex):
        items = by_vertex[vtx]
        if len(items) != 2:
            continue
        i, j = items
        far_i = edges[i][1] if edges[i][0] == vtx else edges[i][0]
        far_j = edges[j][1] if edges[j][0] == vtx else edges[j][0]
        d_in = v[vtx] - v[far_i]
        d_out = v[far_j] - v[vtx]
        norm = float(np.linalg.norm(d_in) * np.linalg.norm(d_out))
        if norm > 0 and float(d_in @ d_out) / norm >= cos_split:
            parent[_find(parent, i)] = _find(parent, j)
    comps: dict[int, list[tuple[int, int, int, int]]] = {}
    for i, e in enumerate(edges):
        comps.setdefault(_find(parent, i), []).append(e)
    chains = [sorted(c) for c in comps.values()]
    chains.sort(key=lambda c: c[0])
    return chains


def _pair(chain: list[tuple[int, int, int, int]]) -> tuple[int, int]:
    """The face-label pair most of a chain's edges join (ties: the smallest pair)."""
    counts: dict[tuple[int, int], int] = {}
    for _, _, la, lb in chain:
        counts[(la, lb)] = counts.get((la, lb), 0) + 1
    return min(counts, key=lambda k: (-counts[k], k))


def _span_deg(pts: np.ndarray, axis: np.ndarray, point: np.ndarray) -> float:
    """Angular span (deg) of points around an axis: 360 minus the largest gap between their angles."""
    a = np.asarray(axis, dtype=np.float64)
    a = a / float(np.linalg.norm(a))
    ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(a, ref)
    e1 = e1 / float(np.linalg.norm(e1))
    e2 = np.cross(a, e1)
    d = pts - np.asarray(point, dtype=np.float64)
    ang = np.sort(np.degrees(np.arctan2(d @ e2, d @ e1)) % 360.0)
    if len(ang) < 2:
        return 0.0
    gaps = np.diff(np.concatenate([ang, [ang[0] + 360.0]]))
    return float(360.0 - gaps.max())


def sharp_corners(model: MeshModel, min_r_mm: float, crease_deg: float = CREASE_DEG) -> list[Spot]:
    """One spot per sharp internal corner: concave crease chains (size 0 = the radius, value 0, data the two labels)
    and concave fillets of radius below min_r_mm (size = value = the radius, data its label)."""
    v, _, _ = _welded(model)
    spots: list[Spot] = []
    for chain in _chains(_concave_creases(model, crease_deg), v):
        idx = np.array([[a, b] for a, b, _, _ in chain], dtype=np.int64)
        lengths = np.linalg.norm(v[idx[:, 0]] - v[idx[:, 1]], axis=1)
        mids = (v[idx[:, 0]] + v[idx[:, 1]]) / 2.0
        centre = (mids * lengths[:, None]).sum(axis=0) / max(float(lengths.sum()), 1e-300)
        best = mids[int(np.argmin(np.linalg.norm(mids - centre, axis=1)))]
        la, lb = _pair(chain)
        spots.append(
            Spot(
                float(best[0]),
                float(best[1]),
                float(best[2]),
                0.0,
                value=0.0,
                data={"labels": (la, lb), "length_mm": float(lengths.sum())},
            )
        )
    verts, tris, _ = model.arrays()
    for label, group in sorted(model.label_groups().items()):
        try:
            props = model.face_props(label)
        except CadError:
            continue
        if props.type != "cyl" or props.convex is not False or props.radius_mm is None:
            continue
        r = float(props.radius_mm)
        if r >= min_r_mm or props.axis is None or props.axis_point_mm is None:
            continue
        pts = np.asarray(verts, dtype=np.float64)[np.asarray(tris)[group].reshape(-1)]
        if _span_deg(pts, np.asarray(props.axis), np.asarray(props.axis_point_mm)) > HOLE_SPAN_DEG:
            continue
        c = props.centroid_mm
        near = pts[int(np.argmin(np.linalg.norm(pts - np.asarray(c), axis=1)))]
        spots.append(Spot(float(near[0]), float(near[1]), float(near[2]), r, value=r, data={"labels": (label,)}))
    return spots


def draft_below(model: MeshModel, pull: Sequence[float], limit_deg: float) -> dict[int, float]:
    """label -> facet area (mm2) whose |draft| = |90 deg - angle(outward normal, pull)| is below limit_deg."""
    verts, tris, labels = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    if len(t) == 0:
        return {}
    p = np.asarray(pull, dtype=np.float64)
    p = p / float(np.linalg.norm(p))
    cr = np.cross(verts[t[:, 1]] - verts[t[:, 0]], verts[t[:, 2]] - verts[t[:, 0]])
    norm = np.linalg.norm(cr, axis=1)
    ok = norm > 0
    sin_draft = np.zeros(len(t))
    sin_draft[ok] = (cr[ok] @ p) / norm[ok]
    draft = np.degrees(np.arcsin(np.clip(sin_draft, -1.0, 1.0)))
    below = ok & (np.abs(draft) < float(limit_deg))
    lab = np.asarray(labels, dtype=np.int64)
    out: dict[int, float] = {}
    for label in np.unique(lab[below]):
        sel = below & (lab == label)
        out[int(label)] = float(norm[sel].sum()) / 2.0
    return out


def thick_spots(samples: Any, limit_mm: float) -> list[Spot]:
    """Wall samples (x, y, z, t) thicker than limit_mm: size = value = t."""
    if samples is None:
        return []
    return [Spot(float(x), float(y), float(z), float(t), value=float(t)) for x, y, z, t in samples if t > limit_mm]


# --- fixtures ----------------------------------------------------------------------------------------------------------------


@fixture("draft_box", kernels=("mesh",))
def _draft_box(
    kernel: str, x_mm: float = 20.0, y_mm: float = 20.0, z_mm: float = 10.0, draft_deg: float = 1.0
) -> tuple[Any, dict[str, float]]:
    """A box x by y at z = 0 whose four sides lean in by draft_deg towards +z (top (x - 2 s) by (y - 2 s), s = z tan
    draft): faces draft_box.bottom, .top and .wall (the sides, each drafted draft_deg against pull +z). Side area =
    sum of the four trapezoids, (x + x - 2 s) z / cos(draft) + (y + y - 2 s) z / cos(draft); draft 0 gives 2 (x + y) z."""
    from cad_for_ai.kernel.mesh import MeshModel

    x, y, z, a = (float(v) for v in (x_mm, y_mm, z_mm, draft_deg))
    if min(x, y, z) <= 0 or not 0.0 <= a < 45.0:
        raise CadError("E_PARAM_RANGE", "draft_box: sizes > 0 and 0 <= draft_deg < 45", "pass a small draft")
    s = z * math.tan(math.radians(a))
    if 2 * s >= min(x, y):
        raise CadError("E_PARAM_RANGE", "draft_box: the draft closes the top", "pass a smaller draft or height")
    pts = [(sx * x / 2, sy * y / 2, 0.0) for sx in (-1, 1) for sy in (-1, 1)]
    pts += [(sx * (x / 2 - s), sy * (y / 2 - s), z) for sx in (-1, 1) for sy in (-1, 1)]
    solid = manifold3d.Manifold.hull_points(pts)
    model = MeshModel.from_manifold(solid, feature="draft_box", role="wall", roles_by_normal=True)
    slant = z / math.cos(math.radians(a))
    side = (2 * x - 2 * s) * slant + (2 * y - 2 * s) * slant
    exact = {
        "volume_mm3": z / 3.0 * (x * y + (x - 2 * s) * (y - 2 * s) + math.sqrt(x * y * (x - 2 * s) * (y - 2 * s))),
        "side_area_mm2": side,
        "draft_deg": a,
    }
    return model, exact


@fixture("side_hole_wall", kernels=("mesh",))
def _side_hole_wall(
    kernel: str,
    x_mm: float = 20.0,
    t_mm: float = 5.0,
    z_mm: float = 20.0,
    r_mm: float = 2.0,
    segments: int | None = None,
) -> tuple[Any, dict[str, float]]:
    """A wall x long (along x), t thick (along y) and z high on z = 0 (wall.*) with a hole of radius r across it
    along y at (0, z / 2) (hole.wall, an n-gon, n = sagitta_segments(r) by default). Pulled along z the hole's wall is
    an undercut: undercut_mm2 = 2 n r sin(pi / n) t (2 pi r t = 62.832 for the circle r 2, t 5)."""
    from cad_for_ai.kernel.mesh import MeshModel

    x, t, z, r = (float(v) for v in (x_mm, t_mm, z_mm, r_mm))
    if min(x, t, z, r) <= 0 or 2 * r >= min(x, z):
        raise CadError("E_PARAM_RANGE", "side_hole_wall: sizes > 0 and the hole inside the wall", "pass a smaller r")
    n = sagitta_segments(r) if segments is None else int(segments)
    if n < 3:
        raise CadError("E_PARAM_RANGE", "segments must be >= 3", "pass segments >= 3", param="segments")
    wall = MeshModel.from_manifold(
        manifold3d.Manifold.cube((x, t, z)).translate((-x / 2, -t / 2, 0.0)), feature="wall", roles_by_normal=True
    )
    cyl = manifold3d.Manifold.cylinder(t + 2.0, r, r, n).translate((0.0, 0.0, -(t + 2.0) / 2))
    cyl = cyl.rotate((90.0, 0.0, 0.0)).translate((0.0, 0.0, z / 2))
    hole = MeshModel.from_manifold(cyl, feature="hole", role="wall")
    model = wall.boolean(hole, "cut", feature="side_hole_wall", expect_bodies=1)
    polygon_area = n / 2.0 * r * r * math.sin(2.0 * math.pi / n)
    exact = {
        "volume_mm3": x * t * z - polygon_area * t,
        "undercut_mm2": 2.0 * n * r * math.sin(math.pi / n) * t,
        "segments": float(n),
    }
    return model, exact

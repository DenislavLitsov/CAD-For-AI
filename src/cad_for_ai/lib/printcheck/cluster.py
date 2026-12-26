"""Shared helpers of the manufacturing checks: problem spots clustered into places, the face name at a spot, and
small CrossSection utilities (pieces, centroids, identity keys, shapely boundaries).

A check records one `Spot` per problem it meets (a layer region, a voxel cluster, a surface sample) and turns them
into findings with `findings_from`: spots closer than the merge radius (2 mm, section 4.6) are one place, the place's
worst spot is its `at`, its size is the summed (or the largest) spot size, and its `ref` is the name of the face
nearest to `at` (`LabelNamer`), so findings name design faces (`bar.bottom`), never triangle indices.

Only the standard library, numpy and manifold3d at module level (section 2.2); scipy and shapely are imported inside
the functions that use them.
"""

from __future__ import annotations

import functools
import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from cad_for_ai.kernel.guards import LENGTH_MM, below

if TYPE_CHECKING:
    import manifold3d

    from cad_for_ai.core.result import Check, Finding
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "MERGE_RADIUS_MM",
    "LabelNamer",
    "Place",
    "Spot",
    "anchor",
    "boundary_lines",
    "cluster_spots",
    "cs_centroid",
    "findings_from",
    "length_check",
    "num",
    "piece_table",
    "section_key",
    "summary_line",
    "surface_samples",
]

MERGE_RADIUS_MM = 2.0  # findings closer than this are one place (section 4.6)
MAX_FINDINGS = 40  # per code: the envelope shows the top 5, `n` counts what the op reports


@dataclass(frozen=True)
class Spot:
    """One problem spot: position (mm), size in the finding code's unit, an optional measured value."""

    x: float
    y: float
    z: float
    size: float
    value: float | None = None
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Place:
    """Spots merged within the radius: the worst spot, the bounding box, the z range and the summed size."""

    worst: Spot
    spots: tuple[Spot, ...]
    extent: tuple[float, float, float, float, float, float]
    size_sum: float
    size_max: float

    @property
    def at(self) -> tuple[float, float, float]:
        return (self.worst.x, self.worst.y, self.worst.z)

    @property
    def count(self) -> int:
        return len(self.spots)

    @property
    def z_range(self) -> tuple[float, float]:
        return (self.extent[2], self.extent[5])


def cluster_spots(spots: Sequence[Spot], radius_mm: float = MERGE_RADIUS_MM) -> list[Place]:
    """Merge spots closer than radius_mm (cKDTree pairs + connected components); places sorted by summed size,
    largest first, ties by position. The worst spot of a place is its largest (ties: lowest x, y, z)."""
    if not spots:
        return []
    pts = np.array([[s.x, s.y, s.z] for s in spots], dtype=np.float64)
    n = len(spots)
    if n == 1 or radius_mm <= 0:
        labels = np.arange(n)
    else:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        from scipy.spatial import cKDTree

        pairs = cKDTree(pts).query_pairs(r=float(radius_mm), output_type="ndarray")
        if len(pairs) == 0:
            labels = np.arange(n)
        else:
            graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
            _, labels = connected_components(graph, directed=False)
    places: list[Place] = []
    for lab in np.unique(labels):
        idx = np.flatnonzero(labels == lab)
        members = [spots[i] for i in idx]
        worst = min(members, key=lambda s: (-s.size, s.x, s.y, s.z))
        sub = pts[idx]
        lo, hi = sub.min(axis=0), sub.max(axis=0)
        places.append(
            Place(
                worst=worst,
                spots=tuple(members),
                extent=(float(lo[0]), float(lo[1]), float(lo[2]), float(hi[0]), float(hi[1]), float(hi[2])),
                size_sum=float(sum(s.size for s in members)),
                size_max=float(max(s.size for s in members)),
            )
        )
    places.sort(key=lambda p: (-p.size_sum, p.at))
    return places


def surface_samples(
    verts: np.ndarray, tris: np.ndarray, spacing_mm: float, max_samples: int = 400_000, *, grid: bool = False
) -> Any:
    """Points on every triangle on a barycentric grid about spacing_mm apart (at least the centroid), and the index
    of the triangle each point lies on; deterministic. The spacing grows when the count would pass max_samples.
    With grid=True also each point's grid cell (i, j) on its triangle (neighbours differ by one in i, j or both
    in opposite directions)."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    if len(t) == 0:
        empty = np.zeros(0, dtype=np.int64)
        return (np.zeros((0, 3)), empty, np.zeros((0, 2), dtype=np.int64)) if grid else (np.zeros((0, 3)), empty)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    spacing = max(float(spacing_mm), 1e-9)
    n_sub = np.maximum(1, np.ceil(longest / spacing)).astype(np.int64)
    total = int((n_sub * (n_sub + 1) // 2).sum())
    if total > max_samples:
        n_sub = np.maximum(1, np.floor(n_sub * math.sqrt(max_samples / total))).astype(np.int64)
    pts: list[np.ndarray] = []
    owner: list[np.ndarray] = []
    cells: list[np.ndarray] = []
    for n in np.unique(n_sub):
        idx = np.flatnonzero(n_sub == n)
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        m = (i + j) <= n - 1
        u = (i[m] + 1.0 / 3.0) / n
        w = (j[m] + 1.0 / 3.0) / n
        bary = np.column_stack([1.0 - u - w, u, w])
        p = bary[None, :, 0, None] * a[idx, None] + bary[None, :, 1, None] * b[idx, None]
        p = p + bary[None, :, 2, None] * c[idx, None]
        pts.append(p.reshape(-1, 3))
        owner.append(np.repeat(idx, len(bary)))
        if grid:
            cells.append(np.tile(np.column_stack([i[m], j[m]]), (len(idx), 1)))
    if grid:
        return np.concatenate(pts), np.concatenate(owner), np.concatenate(cells).astype(np.int64)
    return np.concatenate(pts), np.concatenate(owner)


class LabelNamer:
    """The face name nearest to a point: surface samples of the mesh in a cKDTree, each carrying its triangle's
    label; `names(points)` gives the label's name (None for unnamed triangles). The samples are taken when a first
    point is asked for: a check that finds nothing needs none."""

    def __init__(self, model: MeshModel, spacing_mm: float | None = None) -> None:
        self._model = model
        self._spacing = spacing_mm
        self._names = model.names

    @functools.cached_property
    def _samples(self) -> tuple[Any, np.ndarray]:
        from scipy.spatial import cKDTree

        verts, tris, labels = self._model.arrays()
        spacing = self._spacing if self._spacing is not None else max(math.dist(*self._model.bbox()) / 400.0, 0.05)
        pts, owner = surface_samples(verts, tris, spacing)
        return cKDTree(pts) if len(pts) else None, np.asarray(labels)[owner]

    def labels(self, points: np.ndarray) -> np.ndarray:
        """The label of the nearest surface sample per point (0 when the mesh is empty)."""
        p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        if len(p) == 0:
            return np.zeros(0, dtype=np.uint32)
        tree, labels = self._samples
        if tree is None:
            return np.zeros(len(p), dtype=np.uint32)
        return labels[np.asarray(tree.query(p)[1], dtype=np.int64)]

    def names(self, points: np.ndarray) -> list[str | None]:
        """The face name (NameTable) nearest to each point."""
        return [self._names.name(int(x)) if int(x) else None for x in self.labels(points)]

    def name(self, point: Sequence[float]) -> str | None:
        """The face name nearest to one point."""
        return self.names(np.asarray([point], dtype=np.float64))[0]


def findings_from(
    places: Sequence[Place],
    code: str,
    sev: str,
    *,
    namer: LabelNamer | None,
    unit: str | None = None,
    size: Callable[[Place], float] | None = None,
    value: Callable[[Place], float | None] | None = None,
    limit: float | None = None,
    hint: str | Callable[[Place], str] | None = None,
    fix: Callable[[Place, str | None], Mapping[str, Any] | None] | None = None,
    z_mm: bool = True,
    top: int = MAX_FINDINGS,
    ref: Callable[[Place], str | None] | None = None,
) -> list[Finding]:
    """One Finding per place (the largest `top` places): at the worst spot, the place's extent and z range, the face
    name nearest to `at` as `ref` (or `ref(place)` when given), size (default: summed spot sizes), value and
    limit."""
    from cad_for_ai.core.result import Finding

    chosen = list(places)[: max(0, int(top))]
    if not chosen:
        return []
    refs: list[str | None] = [None] * len(chosen)
    if ref is not None:
        refs = [ref(p) for p in chosen]
    elif namer is not None:
        refs = namer.names(np.array([p.at for p in chosen], dtype=np.float64))
    out: list[Finding] = []
    for place, name in zip(chosen, refs):
        text = hint(place) if callable(hint) else hint
        out.append(
            Finding(
                code=code,
                sev=sev,  # type: ignore[arg-type]
                at=_clean_vec(place.at),
                extent=tuple(_clean(c) for c in place.extent),  # type: ignore[arg-type]
                count=place.count,
                size=_clean(size(place) if size is not None else place.size_sum),
                value=None if value is None else _opt(value(place)),
                limit=None if limit is None else float(limit),
                unit=unit,
                z_mm=(_clean(place.z_range[0]), _clean(place.z_range[1])) if z_mm else None,
                ref=name,
                hint=(text[:100] if text else None),
                fix=None if fix is None else fix(place, name),
            )
        )
    return out


def length_check(
    id: str,
    value: float,
    limit: float,
    cmp: Literal[">=", "<="] = ">=",
    *,
    accuracy: float = LENGTH_MM,
    near_policy: Literal["warn", "fail"] = "warn",
    **more: Any,
) -> Check:
    """The check row of a wall, a gap or a span, by the same rule as its findings (guards.below): a length that misses
    its limit by no more than LENGTH_MM meets it. One that is measured less exactly is near the limit up to `accuracy`,
    on both sides, so that a thicker wall is never judged worse than a thinner one."""
    from cad_for_ai.core.result import Check

    policy: Literal["warn", "fail", "pass"] = near_policy
    if not (below(value, limit) or below(limit, value)):
        policy = "pass" if accuracy <= LENGTH_MM else "warn"
    tol = max(accuracy, LENGTH_MM * (1 + 1e-9))
    return Check(id, value, limit, cmp, "mm", tol=tol, near_policy=policy, **more)


def num(x: float | None, digits: int = 3) -> str:
    """A number for a summary: `digits` significant digits, plain decimals (1120, 0.597, 12.4); "-" for None."""
    if x is None:
        return "-"
    from cad_for_ai.core.units import format_number

    v = float(x)
    if v == 0 or not math.isfinite(v):
        return format_number(v)
    scale = 10.0 ** (digits - 1 - math.floor(math.log10(abs(v))))
    return format_number(round(v * scale) / scale)


def summary_line(
    checks: Sequence[Any],
    findings: Sequence[Any],
    accuracy: Mapping[str, float],
    parts: Sequence[str],
    *,
    incomplete: bool = False,
) -> str:
    """The op's summary (section 9 rule 1): the verdict the runtime will derive (4.6 statuses of the checks with
    this accuracy, the findings' severities), then the key numbers `parts`. The runtime shortens a long one."""
    import dataclasses

    from cad_for_ai.core.result import check_status, derive_verdict

    done = []
    for c in checks:
        copy = dataclasses.replace(c)
        copy.status, copy.margin = check_status(copy, accuracy)  # type: ignore[assignment]
        done.append(copy)
    verdict = derive_verdict(done, findings, "incomplete" if incomplete else None)
    text = "; ".join(p for p in parts if p)
    return f"{verdict.upper() if verdict else ''} {text}".strip()


def _clean(x: float) -> float:
    v = float(x)
    return 0.0 if v == 0 else v


def _opt(x: float | None) -> float | None:
    return None if x is None else _clean(x)


def _clean_vec(p: Sequence[float]) -> tuple[float, float, float]:
    return (_clean(p[0]), _clean(p[1]), _clean(p[2]))


# --- CrossSection helpers ----------------------------------------------------------------------------------------


def cs_centroid(cs: manifold3d.CrossSection) -> tuple[float, float]:
    """Area-weighted centroid of a CrossSection (contours as returned by to_polygons, holes clockwise)."""
    sx = sy = sa = 0.0
    for poly in cs.to_polygons():
        p = np.asarray(poly, dtype=np.float64)
        if len(p) < 3:
            continue
        x, y = p[:, 0], p[:, 1]
        x1, y1 = np.roll(x, -1), np.roll(y, -1)
        cross = x * y1 - x1 * y
        sa += float(cross.sum()) / 2.0
        sx += float(((x + x1) * cross).sum()) / 6.0
        sy += float(((y + y1) * cross).sum()) / 6.0
    if abs(sa) < 1e-15:
        b = cs.bounds()
        return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
    return (sx / sa, sy / sa)


def anchor(cs: manifold3d.CrossSection) -> tuple[float, float]:
    """Where to anchor a finding on a region: its centroid when that lies inside the region, else the region's
    contour vertex of lowest x (then y): on the region's outline, on the same side for every layer of a stack of
    rings (so they cluster into one place), and naming the face the region belongs to, not its hole."""
    import shapely

    c = cs_centroid(cs)
    polys = [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p) >= 3]
    if not polys:
        return c
    region = shapely.Polygon(polys[0])
    for p in polys[1:]:
        region = shapely.symmetric_difference(region, shapely.Polygon(p))
    if region.is_empty or region.covers(shapely.Point(c)):
        return c
    v = np.concatenate(polys)
    best = v[np.lexsort((np.round(v[:, 1], 9), np.round(v[:, 0], 9)))[0]]
    return (float(best[0]), float(best[1]))


def piece_table(cs: manifold3d.CrossSection, min_area_mm2: float = 0.0) -> list[dict[str, Any]]:
    """The connected pieces of a section with area, centroid and bounds, largest first; pieces below min_area_mm2
    are dropped (specks from tangent contacts and numerical noise)."""
    out = []
    for piece in cs.decompose():
        area = float(piece.area())
        if area <= min_area_mm2:
            continue
        cx, cy = cs_centroid(piece)
        out.append({"cs": piece, "area": area, "c": (cx, cy), "b": tuple(float(v) for v in piece.bounds())})
    out.sort(key=lambda d: (-d["area"], d["c"]))
    return out


def section_key(cs: manifold3d.CrossSection, decimals: int = 6) -> str:
    """A digest of a section's vertices rounded to 10^-decimals mm, independent of contour order and start vertex:
    equal keys mean the same section (prismatic layers whose results can be reused); slicing noise of 1e-12 mm and
    the moving crossings of quad diagonals do not change it."""
    polys = [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p)]
    h = hashlib.sha1(usedforsecurity=False)
    h.update(str(sorted(len(p) for p in polys)).encode())
    if polys:
        v = np.round(np.concatenate(polys), decimals) + 0.0
        v = v[np.lexsort((v[:, 1], v[:, 0]))]
        h.update(np.ascontiguousarray(v).tobytes())
    return h.hexdigest()


def boundary_lines(cs: manifold3d.CrossSection) -> Any:
    """The contours of a section as a shapely MultiLineString (closed rings), for exact boundary distances."""
    import shapely

    rings = []
    for poly in cs.to_polygons():
        p = np.asarray(poly, dtype=np.float64)
        if len(p) >= 2:
            rings.append(np.vstack([p, p[:1]]))
    if not rings:
        return shapely.MultiLineString([])
    return shapely.MultiLineString(rings)

"""Ten-node tetrahedra for a prismatic domain or a general CAD boundary.

Prisms use a conforming planar triangulation swept along the extrusion. A
canonical vertex ordering makes the two triangles on each vertical interface
match on both sides. Mid-edge nodes on curved outlines return to the original
section. General boundaries are handled by the optional isolated Netgen worker.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.grid import min_wall_mm

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel

EDGES = np.array([[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]])
MAX_CELLS = 16_000
MAX_NODES = 22_000
_FIX = "use a coarser size_mm, simplify very small features, or analyse one connected part"


@dataclass(frozen=True)
class Tetrahedra:
    xyz: np.ndarray
    cells: np.ndarray
    faces: np.ndarray
    labels: np.ndarray
    area: np.ndarray
    normal: np.ndarray
    size: float
    source: Any
    engine: str
    source_hash: str
    source_kind: str

    def select(self, ctx: Ctx, text: str) -> np.ndarray:
        sel = ctx.entities(text, self.source)
        if sel.model is not self.source and (
            sel.model is None or sel.model.version_hash() != self.source.version_hash()
        ):
            raise CadError("E_PARAM_RANGE", "the selection belongs to a different revision", "use a face on this model")
        if sel.kind == "body" and set(sel.ids) == {0}:
            return np.arange(len(self.faces))
        if sel.kind != "face":
            raise CadError("E_PARAM_TYPE", f"{text!r} is not a face selection", "use one or more face names")
        match = np.flatnonzero(np.isin(self.labels, sel.ids))
        if len(match) == 0 or not set(sel.ids) <= set(self.labels[match]):
            raise CadError(
                "E_REF_NOT_FOUND",
                f"the tetrahedral surface does not resolve every face in {text!r}",
                "check model.faces and decrease size_mm for narrow regions",
            )
        return match


def _large() -> CadError:
    return CadError(
        "E_TOO_LARGE", f"tetrahedral problem exceeds {MAX_CELLS} elements or {MAX_NODES} nodes", _FIX, param="size_mm"
    )


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _section(
    loops: list[np.ndarray], size: float
) -> tuple[np.ndarray, np.ndarray, dict[tuple[int, int], np.ndarray]] | None:
    """Resample the outline, seed the interior and verify the covered area including holes."""
    import shapely
    from scipy.spatial import Delaunay, QhullError

    vertices = []
    curves = {}
    domain = shapely.Polygon()
    for loop in loops:
        original = shapely.Polygon(loop)
        if not original.is_valid or original.area <= 0:
            return None
        shape = original.simplify(0.012 * size, preserve_topology=True)
        corners = np.asarray(shape.exterior.coords)[:-1]
        domain = domain.symmetric_difference(shape)
        # Keep equal intervals on a straight edge even if the kernel moved
        # a coordinate by a few ulps when cutting the middle section.
        points = []
        for a, b in zip(corners, np.roll(corners, -1, axis=0)):
            count = max(1, math.ceil(float(np.linalg.norm(b - a)) / size - 1e-8))
            if count + len(points) > MAX_CELLS:
                raise _large()
            points.extend(np.linspace(a, b, count, endpoint=False))
        offset = len(vertices)
        vertices.extend(points)
        if len(corners) != len(loop):
            mids = (np.asarray(points) + np.roll(points, -1, axis=0)) / 2
            line = original.exterior
            at = shapely.line_locate_point(line, shapely.points(mids))
            projected = shapely.get_coordinates(shapely.line_interpolate_point(line, at))
            for i, corrected in enumerate(projected):
                key = tuple(sorted((offset + i, offset + (i + 1) % len(points))))
                curves[key] = corrected
    if not domain.is_valid or domain.is_empty:
        return None
    x0, y0, x1, y1 = domain.bounds
    nx, ny = (max(1, math.ceil(w / size - 1e-8)) for w in (x1 - x0, y1 - y0))
    if nx * ny > 2 * MAX_CELLS or len(vertices) > MAX_CELLS:
        raise _large()
    x, y = np.meshgrid(np.linspace(x0, x1, nx + 1)[1:-1], np.linspace(y0, y1, ny + 1)[1:-1])
    interior = np.column_stack([x.ravel(), y.ravel()])
    if len(interior):
        keep = shapely.contains_xy(domain.buffer(-0.2 * size), interior[:, 0], interior[:, 1])
        vertices.extend(interior[keep])
    xy = np.asarray(vertices)
    try:
        tri = Delaunay(xy).simplices
    except QhullError:
        return None
    mid = xy[tri].mean(axis=1)
    tri = tri[shapely.contains_xy(domain, mid[:, 0], mid[:, 1])]
    p = xy[tri]
    total = 0.5 * float(np.abs(_cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])).sum())
    if not math.isclose(total, domain.area, rel_tol=1e-8):
        return None
    # A missing boundary edge indicates that an unconstrained diagonal
    # crossed the contour. Reject even if area errors happen to cancel.
    boundary = shapely.boundary(shapely.union_all(shapely.polygons(p)))
    if not domain.boundary.hausdorff_distance(boundary) <= max(1e-8, size * 1e-6):
        return None
    return xy, np.sort(tri, axis=1), curves


def _sweep(mesh: MeshModel, size: float) -> tuple[np.ndarray, np.ndarray] | None:
    lo, hi = np.asarray(mesh.bbox())
    v, t, _ = mesh.arrays()
    pts = v[t]
    n = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-300)
    for axis in np.argsort(lo - hi):
        axis = int(axis)
        length = hi[axis] - lo[axis]
        along = np.abs(n[:, axis])
        caps = along >= 1 - 1e-10
        if not caps.any() or np.any((along > 1e-9) & ~caps):
            continue
        centers = pts[caps, :, axis].mean(axis=1)
        if np.any(np.minimum(abs(centers - lo[axis]), abs(centers - hi[axis])) > 1e-7 * length):
            continue
        frame = np.eye(3)[[(axis + 1) % 3, (axis + 2) % 3, axis]]
        section = mesh.manifold.transform(np.column_stack([frame, np.zeros(3)])).slice(float((lo[axis] + hi[axis]) / 2))
        if not math.isclose(section.area() * length, mesh.volume_mm3(), rel_tol=1e-7):
            continue
        result = _section([np.asarray(p) for p in section.to_polygons()], size)
        if result is None:
            continue
        xy, tri, curves = result
        levels = max(1, math.ceil(length / size - 1e-8))
        if len(tri) * levels * 3 > MAX_CELLS:
            raise _large()
        nv = len(xy)
        nodes = np.vstack([np.column_stack([xy, np.full(nv, z)]) for z in np.linspace(lo[axis], hi[axis], levels + 1)])
        a, b, c = np.concatenate([tri + i * nv for i in range(levels)]).T
        cells = np.vstack(
            [
                np.column_stack([a, b, c, c + nv]),
                np.column_stack([a, b, b + nv, c + nv]),
                np.column_stack([a, a + nv, b + nv, c + nv]),
            ]
        )
        edges, idx = np.unique(np.sort(cells[:, EDGES], axis=2).reshape(-1, 2), axis=0, return_inverse=True)
        mids = nodes[edges].mean(axis=1)
        if curves:
            for i, (u, w) in enumerate(edges % nv):
                hit = curves.get((min(u, w), max(u, w)))
                if hit is not None:
                    mids[i, :2] = hit
        return np.vstack([nodes, mids]) @ frame, np.column_stack([cells, len(nodes) + idx.reshape(-1, 6)])
    return None


def _surface(mesh: MeshModel, xyz: np.ndarray, cells: np.ndarray, size: float) -> tuple[np.ndarray, ...]:
    """Recover the six-node exterior triangles and associate their outward rays with CAD labels."""
    local = np.array([[1, 2, 3, 7, 9, 8], [0, 2, 3, 5, 9, 6], [0, 1, 3, 4, 8, 6], [0, 1, 2, 4, 7, 5]])
    faces = cells[:, local].reshape(-1, 6)
    _, rows, count = np.unique(np.sort(faces[:, :3]), axis=0, return_index=True, return_counts=True)
    if count.max() > 2:
        raise CadError("E_MODEL_INVALID", "non-manifold tetrahedral faces", _FIX)
    outside = rows[count == 1]
    faces = faces[outside]
    opposite = xyz[cells[outside // 4, outside % 4]]
    a, b, c = xyz[faces[:, :3]].transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    normal[np.einsum("ij,ij->i", normal, opposite - a) > 0] *= -1
    lengths = np.linalg.norm(normal, axis=1)
    if not np.all(lengths > 0):
        raise CadError("E_MODEL_INVALID", "zero area on the element boundary", _FIX)
    normal /= lengths[:, None]
    # The tangent plane at the centre of each quadratic triangle.
    centers = (4 * xyz[faces[:, 3:]].sum(axis=1) - xyz[faces[:, :3]].sum(axis=1)) / 9
    reach = max(1e-5, 0.3 * size)
    rays = mesh.ray_hits(centers + normal * reach, -normal, 2 * reach)
    agreement = np.einsum("ij,ij->i", rays.normal, normal[rays.ray])
    valid = np.flatnonzero(agreement > 0.3)
    distance = np.abs(rays.distance_mm[valid] - reach)
    order = valid[np.argsort(distance, kind="stable")]
    ids, first = np.unique(rays.ray[order], return_index=True)
    labels = np.full(len(faces), -1, dtype=np.int64)
    labels[ids] = rays.label[order[first]]
    if np.any(labels < 0):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "some tetrahedral boundary faces cannot be matched to the input",
            "reduce size_mm and verify model normals with check.solid",
            param="size_mm",
        )
    return faces, labels, lengths / 2, normal


def generate(ctx: Ctx, ref: Any, size_mm: float | None, *, divisions: int = 3) -> Tetrahedra:
    source = ctx.load(ref)
    mesh = ctx.load(source, "mesh")
    if mesh.bodies() != 1:
        raise CadError("E_MODEL_INVALID", "a continuous solid is required", "select a single connected solid")
    size = float(size_mm) if size_mm is not None else min_wall_mm(mesh) / divisions
    if not size > 0 or not math.isfinite(size):
        raise CadError("E_PARAM_RANGE", "invalid element size", "provide a positive finite size_mm")
    if size < 1e-8 or mesh.volume_mm3() / size**3 > MAX_CELLS:
        raise _large()
    ctx.progress(0.05, "meshing the boundary")
    result = _sweep(mesh, size)
    engine = "swept_section"
    if result is None:
        from cad_for_ai.lib.fe.unstructured import mesh_solid

        result = mesh_solid(ctx, source, mesh, size)
        engine = "netgen"
    xyz, cells = result
    if len(xyz) > MAX_NODES or len(cells) > MAX_CELLS:
        raise _large()
    if (
        not len(cells)
        or cells.shape[1] != 10
        or not np.isfinite(xyz).all()
        or cells.min() < 0
        or cells.max() >= len(xyz)
    ):
        raise CadError("E_MODEL_INVALID", "invalid quadratic tetrahedral mesh", _FIX)
    ctx.progress(0.15, "matching element boundary labels")
    faces, labels, area, normal = _surface(mesh, xyz, cells, size)
    return Tetrahedra(xyz, cells, faces, labels, area, normal, size, mesh, engine, source.version_hash(), source.kind)

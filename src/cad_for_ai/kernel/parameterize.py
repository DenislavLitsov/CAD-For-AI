"""Planar coordinates for open, connected triangle patches.

Least-squares conformal maps preserve each triangle up to a local similarity.
A final uniform scale minimizes squared relative edge strains. Reject foldovers
and overlapping boundaries so downstream outlines have a definite interior.
"""

from __future__ import annotations

import math
import warnings
from collections import defaultdict

import numpy as np

from cad_for_ai.core.errors import CadError

_FIX = "choose one connected open patch with a simpler boundary or split the selection"


def _edges(triangles: np.ndarray) -> dict:
    sides = defaultdict(list)
    for i, (a, b, c) in enumerate(triangles.tolist()):
        for j, (u, v) in enumerate(((a, b), (b, c), (c, a))):
            sides[min(u, v), max(u, v)].append((i, j, u, v))
    return sides


def _loops(edges: dict) -> list:
    border = {}
    for records in edges.values():
        if len(records) == 1:
            _, _, a, b = records[0]
            if a in border:
                raise CadError("E_GEOM_OP_FAILED", "boundary branches at a vertex", _FIX)
            border[a] = b
        elif len(records) != 2 or records[0][2] != records[1][3]:
            raise CadError("E_GEOM_OP_FAILED", "non-manifold or inconsistent edges", _FIX)
    if not border:
        raise CadError("E_GEOM_OP_FAILED", "closed surfaces need a cut", _FIX)
    loops = []
    while border:
        v = next(iter(border))
        ring = []
        while v in border:
            ring.append(v)
            v = border.pop(v)
        if v != ring[0]:
            raise CadError("E_GEOM_OP_FAILED", "open border chain", _FIX)
        loops.append(ring)
    return loops


def _open_tube(vertices: np.ndarray, faces: np.ndarray, edges: dict, loops: list) -> tuple[np.ndarray, np.ndarray]:
    """Duplicate the vertices along a shortest path from one rim to the other."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra

    links = np.array(list(edges), int)
    lengths = np.linalg.norm(vertices[links[:, 0]] - vertices[links[:, 1]], axis=1)
    graph = csr_matrix((lengths, links.T), shape=(len(vertices), len(vertices)))
    dist, prev, _ = dijkstra(graph, directed=False, indices=loops[0], min_only=True, return_predecessors=True)
    i = min(loops[1], key=lambda v: (dist[v], v))
    if not np.isfinite(dist[i]):
        raise CadError("E_GEOM_OP_FAILED", "the boundary rings are disconnected", _FIX)
    seam = set()
    while prev[i] >= 0:
        j = int(prev[i])
        seam.add((min(i, j), max(i, j)))
        i = j
    # Connect corner copies only across uncut common edges.
    src, dst = [], []
    for key, pair in edges.items():
        if key in seam or len(pair) < 2:
            continue
        (a, p, _, _), (b, q, _, _) = pair
        src.extend([a * 3 + p, a * 3 + (p + 1) % 3])
        dst.extend([b * 3 + (q + 1) % 3, b * 3 + q])
    adjacent = csr_matrix((np.ones(len(src)), (src, dst)), shape=(faces.size, faces.size))
    n, labels = connected_components(adjacent, directed=False)
    points = np.zeros((n, 3))
    points[labels] = vertices[faces.ravel()]
    return points, labels.reshape(-1, 3)


def _coordinates(vertices: np.ndarray, faces: np.ndarray, border: list) -> np.ndarray:
    """Minimize the discrete Cauchy-Riemann residual with two boundary anchors."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import MatrixRankWarning, spsolve

    n = len(vertices)
    p, q, r = vertices[faces].transpose(1, 0, 2)
    a = q - p
    b = r - p
    lengths = np.linalg.norm(a, axis=1)
    cross = np.linalg.norm(np.cross(a, b), axis=1)
    if np.min(cross) <= 1e-14 or np.min(lengths) <= 1e-12:
        raise CadError("E_GEOM_OP_FAILED", "degenerate patch triangles", _FIX)
    x = np.sum(a * b, axis=1) / lengths
    y = cross / lengths
    # In a local frame z0=0, z1=length, z2=x+iy. For complex uv,
    # length*(uv2-uv0) - (x+iy)*(uv1-uv0) should vanish.
    real = np.column_stack([x - lengths, -x, lengths])
    imag = np.column_stack([y, -y, np.zeros(len(y))])
    data = np.vstack([np.hstack([real, -imag]), np.hstack([imag, real])])
    data /= np.tile(np.sqrt(cross), 2)[:, None]
    columns = np.tile(np.hstack([faces, faces + n]), (2, 1))
    rows = np.repeat(np.arange(len(data)), 6)
    mat = coo_matrix((data.ravel(), (rows, columns.ravel())), shape=(len(data), 2 * n)).tocsr()
    # Halfway round the exterior in arc length also works on a slit
    # tube where the two sides of the seam have coincident 3D positions.
    ids = np.asarray(border)
    pts = vertices[ids]
    total = np.cumsum(np.linalg.norm(np.roll(pts, -1, axis=0) - pts, axis=1))
    i, j = int(ids[0]), int(ids[1 + int(np.argmin(abs(total[:-1] - total[-1] / 2)))])
    fixed = np.array([i, j, i + n, j + n])
    free = np.setdiff1d(np.arange(2 * n), fixed)
    uv = np.zeros(2 * n)
    uv[j] = 1
    sub = mat[:, free]
    with warnings.catch_warnings():
        warnings.simplefilter("error", MatrixRankWarning)
        try:
            uv[free] = spsolve((sub.T @ sub).tocsc(), -(sub.T @ (mat @ uv)))
        except (MatrixRankWarning, RuntimeError, ValueError) as err:
            raise CadError("E_GEOM_OP_FAILED", "singular flattening", _FIX) from err
    if not np.isfinite(uv).all():
        raise CadError("E_GEOM_OP_FAILED", "unstable flattening", _FIX)
    return uv.reshape(2, -1).T


def parameterize(
    vertices: np.ndarray, faces: np.ndarray, *, tube: bool = False
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list, float, float]:
    """The result contains 3D seam copies, indexed triangles, UV in mm, loops, area and peak strain."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from shapely.geometry import Polygon

    if not len(faces) or len(faces) > 40000:
        raise CadError("E_TOO_LARGE" if len(faces) else "E_GEOM_EMPTY", "expected 1 to 40,000 triangles", _FIX)
    keys, index = np.unique(faces.ravel(), return_inverse=True)
    vertices = vertices[keys]
    faces = index.reshape(-1, 3)
    edges = _edges(faces)
    loops = _loops(edges)
    pairs = [(pair[0][0], pair[1][0]) for pair in edges.values() if len(pair) == 2]
    adj = np.asarray(pairs, dtype=int).reshape(-1, 2)
    conn = csr_matrix((np.ones(len(adj)), (adj[:, 0], adj[:, 1])), shape=(len(faces), len(faces)))
    if connected_components(conn, directed=False, return_labels=False) != 1:
        raise CadError("E_GEOM_OP_FAILED", "disconnected selected faces", _FIX)
    if tube and len(loops) == 2:
        vertices, faces = _open_tube(vertices, faces, edges, loops)
        edges = _edges(faces)
        loops = _loops(edges)
    if len(vertices) - len(edges) + len(faces) != 2 - len(loops):
        raise CadError("E_GEOM_OP_FAILED", "the selected surface contains a handle", _FIX)

    def perimeter(ring):
        return float(np.linalg.norm(np.diff(vertices[ring + [ring[0]]], axis=0), axis=1).sum())

    loops.sort(key=perimeter, reverse=True)
    uv = _coordinates(vertices, faces, loops[0])
    a, b = np.array(list(edges)).T
    ratios = np.linalg.norm(uv[a] - uv[b], axis=1) / np.linalg.norm(vertices[a] - vertices[b], axis=1)
    if not np.all(np.isfinite(ratios)) or np.min(ratios) <= 0:
        raise CadError("E_GEOM_OP_FAILED", "surface collapsed on projection", _FIX)
    scale = float(ratios.sum() / (ratios @ ratios))
    uv *= scale
    strain = float(np.max(abs(ratios * scale - 1))) * 100
    # Align a long outer edge with the drawing X axis.
    boundary = uv[loops[0]]
    vectors = np.roll(boundary, -1, axis=0) - boundary
    delta = vectors[np.linalg.norm(vectors, axis=1).round(8).argmax()]
    x, y = delta / np.linalg.norm(delta)
    uv = uv @ np.array([[x, -y], [y, x]])
    uv -= uv.min(axis=0)
    p, q, r = uv[faces].transpose(1, 0, 2)
    u, v = q - p, r - p
    signed = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
    if np.min(signed) <= 0:
        raise CadError("E_GEOM_OP_FAILED", "triangle inversion on flattening", _FIX)
    rings = [uv[loop] for loop in loops]
    rings.sort(key=lambda ring: abs(Polygon(ring).area), reverse=True)
    shape = Polygon(rings[0], rings[1:])
    if not shape.is_valid or not math.isclose(shape.area, float(signed.sum()), rel_tol=1e-6):
        raise CadError("E_GEOM_OP_FAILED", "overlapping outline after unfolding", _FIX)
    return vertices, faces, uv, rings, float(shape.area), strain

"""Unit tests of lib/meshops/decimate.py: exact point-triangle distances, the sampled mesh distance, Hausdorff
distances and both decimation paths."""

from __future__ import annotations

import math

import manifold3d
import numpy as np

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.meshops import decimate as dec
from cad_for_ai.testing import approx, fixture_model

_A = np.array([0.0, 0.0, 0.0])
_B = np.array([1.0, 0.0, 0.0])
_C = np.array([0.0, 1.0, 0.0])


def _closest(p: list[float]) -> np.ndarray:
    q = np.array([p], dtype=float)
    return dec.closest_points(q, _A[None], _B[None], _C[None])[0]


def test_closest_point_regions() -> None:
    """Triangle (0,0,0) (1,0,0) (0,1,0): a point above the face projects onto it; beyond a vertex it snaps to the
    vertex; beside an edge to the edge (Ericson's regions): (0.2, 0.2, 3) -> (0.2, 0.2, 0) at 3; (-1, -1, 0) -> A at
    sqrt 2; (0.5, -2, 0) -> (0.5, 0, 0) at 2; (1, 1, 0) -> (0.5, 0.5, 0) at sqrt 0.5."""
    assert _closest([0.2, 0.2, 3.0]) == approx([0.2, 0.2, 0.0])
    assert _closest([-1.0, -1.0, 0.0]) == approx([0.0, 0.0, 0.0])
    assert _closest([0.5, -2.0, 0.0]) == approx([0.5, 0.0, 0.0])
    assert _closest([1.0, 1.0, 0.0]) == approx([0.5, 0.5, 0.0])
    pts = np.array([[0.2, 0.2, 3.0], [-1.0, -1.0, 0.0], [0.5, -2.0, 0.0], [1.0, 1.0, 0.0]])
    d = dec.point_triangle_distance(pts, *(np.repeat(x[None], 4, 0) for x in (_A, _B, _C)))
    assert d == approx([3.0, math.sqrt(2.0), 2.0, math.sqrt(0.5)])


def test_mesh_distance_matches_brute_force() -> None:
    """Distances from 400 points around fixture:sphere (r 10, 5040 triangles) to its triangles: MeshDistance equals
    the minimum over every triangle (brute force) for points near and far from the surface."""
    sphere, _ = fixture_model("sphere")
    v, t, _ = sphere.arrays()
    t = t.astype(np.int64)
    rng = np.random.default_rng(7)
    dirs = rng.normal(size=(400, 3))
    dirs /= np.linalg.norm(dirs, axis=1)[:, None]
    radii = rng.uniform(0.0, 16.0, size=400)
    pts = np.array([0.0, 0.0, 10.0]) + dirs * radii[:, None]
    d, tri, closest = dec.MeshDistance(v, t).query(pts, exact=True)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    brute = np.array([dec.point_triangle_distance(np.repeat(p[None], len(t), 0), a, b, c).min() for p in pts])
    assert d == approx(brute, abs=1e-9)
    assert np.linalg.norm(closest - pts, axis=1) == approx(d, abs=1e-9)
    assert tri.min() >= 0 and tri.max() < len(t)


def test_exact_distance_on_large_triangles() -> None:
    """fixture:mesh_l_bar (20 triangles up to 20 mm long, a reflex edge) refined to 80 triangles (MeshModel.refine(2),
    same shape), so the sampled path runs: with one sample per triangle the sampled answer can miss the nearest
    triangle by millimetres, but exact=True equals the brute-force minimum over every triangle for 3000 points
    inside and around the bar (bounding-sphere candidates). The unrefined bar (<= BRUTE_TRIS triangles) is answered
    by trying every triangle, exact as well."""
    bar, _ = fixture_model("mesh_l_bar")
    rng = np.random.default_rng(11)
    pts = rng.uniform([-3.0, -3.0, -3.0], [23.0, 23.0, 13.0], size=(3000, 3))
    for model in (bar.refine(2), bar):
        v, t, _ = model.arrays()
        t = t.astype(np.int64)
        md = dec.MeshDistance(v, t, per_edge=1.0)
        d, _, closest = md.query(pts, exact=True)
        a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        brute = np.array([dec.point_triangle_distance(np.repeat(p[None], len(t), 0), a, b, c).min() for p in pts])
        assert d == approx(brute, abs=1e-9)
        assert np.linalg.norm(closest - pts, axis=1) == approx(d, abs=1e-9)
        if len(t) > dec.BRUTE_TRIS:
            fast = md.query(pts)[0]
            assert (fast >= brute - 1e-9).all() and (fast - brute).max() > 0.1  # sampled alone is not exact here


def test_hausdorff_of_offset_squares_and_of_itself() -> None:
    """Two unit squares in z = 0 and z = 0.3: every point of one is 0.3 from the other, so H = 0.3 both ways; a mesh
    against itself gives 0 (to rounding)."""
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    t = np.array([[0, 1, 2], [0, 2, 3]])
    h, ab, ba = dec.hausdorff(v, t, v + [0, 0, 0.3], t, samples=2000)
    assert (h, ab, ba) == approx((0.3, 0.3, 0.3), abs=1e-12)
    sphere, _ = fixture_model("sphere")
    vs, ts, _ = sphere.arrays()
    assert dec.hausdorff(vs, ts, vs, ts, samples=5000)[0] <= 1e-9


def test_sample_surface_is_deterministic_and_on_the_surface() -> None:
    """sample_surface returns `count` points, the same on every call, each on the surface (distance 0)."""
    cube, _ = fixture_model("cube")
    v, t, _ = cube.arrays()
    s1 = dec.sample_surface(v, t, 1000)
    s2 = dec.sample_surface(v, t, 1000)
    assert len(s1) == 1000 and np.array_equal(s1, s2)
    d = dec.MeshDistance(v, t.astype(np.int64)).query(s1, exact=True)[0]
    assert d.max() <= 1e-9


def test_simplify_paths() -> None:
    """simplify_to_tol keeps the measured Hausdorff within tol (0.05 on fixture:sphere); simplify_to_count brings a
    20,000-triangle sphere to <= 1000 triangles within 12 bisection steps; a model already below the target is
    returned with 0 steps."""
    sphere, _ = fixture_model("sphere")
    out, h, calls = dec.simplify_to_tol(sphere, 0.05)
    assert h <= 0.05 and out.tris() < sphere.tris() and 1 <= calls <= 9
    big = MeshModel.from_manifold(manifold3d.Manifold.sphere(10, 200), feature="geo")
    small, steps, tol = dec.simplify_to_count(big, 1000)
    assert small.tris() <= 1000 and steps <= 12 and tol > 0
    same, steps, _ = dec.simplify_to_count(sphere, 10000)
    assert same is sphere and steps == 0


def test_collapse_surface_keeps_a_planar_boundary() -> None:
    """A flat 10 x 10 grid surface of 200 triangles (z = 0, open): edge collapse at tol 0.01 removes interior
    vertices, never moves a vertex, keeps the four corners and the area exactly 100."""
    n = 10
    xs, ys = np.meshgrid(np.arange(n + 1, dtype=float), np.arange(n + 1, dtype=float), indexing="ij")
    v = np.column_stack([xs.ravel(), ys.ravel(), np.zeros(xs.size)])
    idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    quads = [(idx[i, j], idx[i + 1, j], idx[i + 1, j + 1], idx[i, j + 1]) for i in range(n) for j in range(n)]
    t = np.array([tri for a, b, c, d in quads for tri in ((a, b, c), (a, c, d))])
    kept, new_t, alive = dec.collapse_surface(v, t, np.ones(len(t), dtype=np.int64), tol_mm=0.01)
    assert len(new_t) < len(t) and len(alive) == len(new_t)
    kv = v[kept]
    corners = {(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)}
    assert corners <= {(float(x), float(y)) for x, y, _ in kv}
    a, b, c = kv[new_t[:, 0]], kv[new_t[:, 1]], kv[new_t[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    assert area.sum() == approx(100.0) and np.cross(b - a, c - a)[:, 2].min() > 0

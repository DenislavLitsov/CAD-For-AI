"""lib/measure/deviation.py: samples, quantiles, exact point-triangle distances, the surface index against brute
force, rigid alignment, and the clearance containment rule."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.measure import deviation as ld
from cad_for_ai.testing import approx


def _cube_arrays(size: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    mesh = m3d.Manifold.cube((size, size, size)).to_mesh64()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)


def test_surface_samples_are_deterministic_and_equal_weight() -> None:
    """n samples of a 10 mm cube: every sample represents A / n = 600 / n mm2, the weights sum to the area, the
    points lie on the surface (|max coordinate - 5| = 5 after centring) and two calls give identical samples."""
    v, t = _cube_arrays()
    a = ld.surface_samples(v, t, None, 997)
    b = ld.surface_samples(v, t, None, 997)
    assert np.array_equal(a.points, b.points) and len(a) == 997
    assert a.weight.sum() == approx(600.0) and np.allclose(a.weight, 600.0 / 997)
    c = np.abs(a.points - 5.0).max(axis=1)
    assert np.allclose(c, 5.0)
    masked = ld.surface_samples(v, t, None, 100, mask=np.arange(len(t)) < 2)
    assert masked.weight.sum() == approx(100.0)  # two triangles = one 10 x 10 face


def test_weighted_quantile() -> None:
    """Values 1..4 with weights 1, 1, 1, 7: the weighted median is 4 (7/10 of the weight); equal weights give 2."""
    vals = np.array([3.0, 1.0, 4.0, 2.0])
    assert ld.weighted_quantile(vals, np.array([1.0, 1.0, 7.0, 1.0]), 0.5) == 4.0
    assert ld.weighted_quantile(vals, np.ones(4), 0.5) == 2.0
    assert math.isnan(ld.weighted_quantile(np.zeros(0), np.zeros(0), 0.5))


def test_point_triangle_regions() -> None:
    """The unit right triangle (0,0,0) (1,0,0) (0,1,0): a point above its interior projects straight down; points
    beyond a vertex, an edge and the hypotenuse snap to the vertex, the edge and the hypotenuse."""
    a, b, c = np.zeros(3), np.array([1.0, 0, 0]), np.array([0.0, 1, 0])
    pts = np.array([[0.2, 0.2, 3.0], [-1.0, -1.0, 0.0], [0.5, -2.0, 1.0], [1.0, 1.0, 0.0]])
    n = len(pts)
    got = ld.point_triangle(pts, np.tile(a, (n, 1)), np.tile(b, (n, 1)), np.tile(c, (n, 1)))
    assert got == approx(np.array([[0.2, 0.2, 0], [0, 0, 0], [0.5, 0, 0], [0.5, 0.5, 0]]))


def test_surface_index_matches_brute_force() -> None:
    """SurfaceIndex distances equal the brute-force minimum over every triangle (exact point-triangle) for random
    points around a sphere mesh, and labels map back to the source triangles."""
    mesh = m3d.Manifold.sphere(10.0, 48).to_mesh64()
    v, t = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)
    labels = np.arange(len(t), dtype=np.uint32) + 1
    rng = np.random.default_rng(7)
    pts = rng.uniform(-15, 15, size=(60, 3))
    d, q, src = ld.SurfaceIndex(v, t, labels).query(pts)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    for i, p in enumerate(pts):
        near = ld.point_triangle(np.tile(p, (len(t), 1)), a, b, c)
        brute = np.linalg.norm(near - p, axis=1)
        assert d[i] == approx(float(brute.min()), abs=1e-9)
        assert np.linalg.norm(q[i] - p) == approx(d[i], abs=1e-9)
    assert set(ld.SurfaceIndex(v, t, labels).labels_of(src)) <= set(labels.tolist())


def test_kabsch_recovers_a_rigid_transform() -> None:
    """Points moved by a rotation of 30 deg about z and a shift (1, -2, 3): Kabsch returns exactly that 4x4."""
    rng = np.random.default_rng(3)
    src = rng.normal(size=(50, 3))
    ang = math.radians(30.0)
    rot = np.array([[math.cos(ang), -math.sin(ang), 0], [math.sin(ang), math.cos(ang), 0], [0, 0, 1]])
    dst = src @ rot.T + np.array([1.0, -2.0, 3.0])
    m = ld.kabsch(src, dst)
    assert m[:3, :3] == approx(rot, abs=1e-12) and m[:3, 3] == approx([1.0, -2.0, 3.0], abs=1e-12)
    assert ld.apply_transform(m, src) == approx(dst, abs=1e-12)


def test_icp_refines_a_small_offset() -> None:
    """Samples of a box surface shifted by (0.2, 0.1, -0.1): ICP against the unshifted surface converges to the
    inverse shift (point-to-point ICP converges linearly, so the test lets it run to a 1e-13 mm step)."""
    mesh = m3d.Manifold.cube((10.0, 20.0, 30.0)).to_mesh64()
    v, t = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)
    smp = ld.surface_samples(v, t, None, 3000)
    moved = smp.points + np.array([0.2, 0.1, -0.1])
    m = ld.icp_align(moved, ld.SurfaceIndex(v, t), iters=1000, tol_mm=1e-13)
    assert m[:3, 3] == approx([-0.2, -0.1, 0.1], abs=1e-9) and m[:3, :3] == approx(np.eye(3), abs=1e-9)


def test_rotation_to() -> None:
    """rotation_to turns +x onto +z, and a vector onto its opposite by a half turn (a proper rotation)."""
    r = ld.rotation_to((1, 0, 0), (0, 0, 1))
    assert r @ np.array([1.0, 0, 0]) == approx([0, 0, 1], abs=1e-12) and np.linalg.det(r) == approx(1.0)
    flip = ld.rotation_to((0, 0, 1), (0, 0, -1))
    assert flip @ np.array([0, 0, 1.0]) == approx([0, 0, -1], abs=1e-12) and np.linalg.det(flip) == approx(1.0)


def test_clearance_point_inside_a_mesh_solid_is_zero() -> None:
    """A point inside a 10 mm cube touches its volume: gap 0, no interference volume; outside, the exact distance."""
    cube = m3d.Manifold.cube((10.0, 10.0, 10.0))
    mesh = cube.to_mesh64()
    v, t = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)
    solid = ld.Operand(
        kind="solid", prims=ld.Prims(tris=v[t], tri_labels=np.zeros(len(t), dtype=np.uint32)), manifolds=[cube]
    )
    inside = ld.Operand(kind="points", prims=ld.Prims(points=np.array([[5.0, 5.0, 5.0]])), ref="probe")
    got = ld.clearance(solid, inside, 5.0)
    assert got.min_gap_mm == 0.0 and got.interference_mm3 == 0.0 and got.ref_b == "probe"
    outside = ld.Operand(kind="points", prims=ld.Prims(points=np.array([[13.0, 5.0, 5.0]])))
    assert ld.clearance(solid, outside, 5.0).min_gap_mm == approx(3.0)

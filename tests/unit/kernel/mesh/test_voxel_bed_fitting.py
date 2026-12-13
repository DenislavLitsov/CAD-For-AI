"""Voxels, bed fit and primitive fits (section 4.10.6).

- A 10 mm cube from -5 to 5 voxelised at 1 mm with pad 2: origin -7, 14 voxels per axis, exactly 1000 occupied
  (voxel centres at half-integers). The centre voxel (0.5, 0.5, 0.5) lies 4.5 mm inside, the first outside voxel
  centre (5.5, ...) 0.5 mm outside.
- A sphere r 10 voxelised at 0.25 mm keeps its volume within 1 % (4/3 pi 10^3 = 4188.790).
- Bed fit of a 300 x 40 footprint on a 250 x 250 bed: the x extent at angle t is 300 cos t + 40 sin t, which drops
  to 250 at t = atan(40 / 300) + acos(250 / sqrt(300^2 + 40^2)) = 41.90 deg, so the smallest 1-deg step that fits is
  42 deg; at 45 deg both extents are 340 / sqrt(2) = 240.416 mm.
- Fits of points sampled on exact primitives (polygon vertices lie on the circle) have zero residual.
"""

from __future__ import annotations

import math

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.bed import bed_fit, rotated_extent
from cad_for_ai.kernel.fitting import fit_circle2d, fit_cylinder, fit_plane, fit_sphere, sign_normalised
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Selection
from cad_for_ai.kernel.voxel import VoxelGrid, rasterize, voxelize


def cube() -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube((10, 10, 10), True), feature="box", roles_by_normal=True)


def test_voxelised_cube_is_exact_and_sdf_signed() -> None:
    g = voxelize(cube(), 1.0)
    assert g.origin_mm == (-7.0, -7.0, -7.0)
    assert g.occ.shape == (14, 14, 14)
    assert int(g.occ.sum()) == 1000
    assert g.volume_mm3() == 1000.0
    sdf = g.sdf_mm()
    assert sdf[7, 7, 7] == pytest.approx(-4.5)  # centre (0.5, 0.5, 0.5)
    assert sdf[12, 7, 7] == pytest.approx(0.5)  # (5.5, 0.5, 0.5)
    assert (sdf[g.occ] < 0).all() and (sdf[~g.occ] > 0).all()
    labels = g.labels
    assert labels is not None
    names = cube().names
    assert names.name(int(labels[7, 7, 11])) == "box.top"  # boundary voxel at z 4.5
    assert names.name(int(labels[11, 7, 7])) == "box.side[+x]"
    assert labels[7, 7, 7] == 0  # interior voxels carry no label
    assert int(g.boundary().sum()) == 1000 - 8**3


def test_voxelised_sphere_keeps_its_volume() -> None:
    ball = MeshModel.from_manifold(m3.Manifold.sphere(10.0, 128), feature="ball")
    g = voxelize(ball, 0.25)
    exact = 4 / 3 * math.pi * 1000
    assert g.volume_mm3() == pytest.approx(exact, rel=0.01)
    assert g.volume_mm3() == pytest.approx(ball.volume_mm3(), rel=0.01)


def test_voxel_regions_and_limits() -> None:
    two = cube().boolean(
        MeshModel.from_manifold(m3.Manifold.cube((4, 4, 4), True).translate((20, 0, 0)), feature="small"),
        "union",
        feature="j",
    )
    only_small = voxelize(two, 1.0, region=Selection(two, "body", (1,), ()))
    assert only_small.volume_mm3() == pytest.approx(64.0)
    top = two.names.ids("box.top")
    region = voxelize(two, 1.0, region=Selection(two, "face", tuple(top), ("box.top",)), pad=1)
    assert region.occ.shape == (12, 12, 3)  # the 10 x 10 top face at z 5: one voxel thick, plus one pad voxel per side
    assert region.origin_mm == (-6.0, -6.0, 4.0)
    with pytest.raises(CadError):
        voxelize(two, 0.0)
    with pytest.raises(CadError):
        voxelize(two, 1.0, region=Selection(two, "edge", (1,), ()))


def test_rasterize_half_open_rule() -> None:
    sq = m3.CrossSection.square((2.0, 2.0))  # 0..2 x 0..2
    inside = rasterize(sq, np.array([-0.5, 0.5, 1.5, 2.5]), np.array([0.5, 1.5, 2.0]))
    assert inside.tolist() == [[False, False, False], [True, True, False], [True, True, False], [False, False, False]]
    empty = VoxelGrid(origin_mm=(0.0, 0.0, 0.0), voxel_mm=1.0, occ=np.zeros((2, 2, 2), dtype=bool))
    assert np.isinf(empty.sdf_mm()).all()


def test_bed_fit_rotates_the_smallest_angle() -> None:
    fp = np.array([[0.0, 0.0], [300.0, 0.0], [300.0, 40.0], [0.0, 40.0]])
    fits, angle = bed_fit(fp, (250.0, 250.0))
    assert fits is False
    t_min = math.degrees(math.atan2(40, 300) + math.acos(250 / math.hypot(300, 40)))
    assert t_min == pytest.approx(41.90, abs=0.01)
    assert angle == math.ceil(t_min) == 42.0
    w, h = rotated_extent(fp, 45.0)
    assert w == pytest.approx(340 / math.sqrt(2)) and h == pytest.approx(240.416, abs=1e-3)
    assert bed_fit(fp, (250.0, 250.0), step_deg=45.0) == (False, 45.0)
    assert bed_fit(fp, (310.0, 50.0)) == (True, 0.0)
    assert bed_fit(fp, (200.0, 200.0)) == (False, None)
    # placed along y on a 300.5 x 40.5 bed: at 89 deg the x extent is 40 cos + 300 sin = 300.65 > 300.5, so only
    # the quarter turn fits
    assert bed_fit(fp[:, ::-1], (300.5, 40.5)) == (False, 90.0)


def test_fit_plane_circle_sphere() -> None:
    rng = np.random.default_rng(3)
    p = np.column_stack([rng.uniform(-5, 5, 40), rng.uniform(-5, 5, 40), np.full(40, 2.0)])
    point, normal, rms = fit_plane(p)
    assert normal == (0.0, 0.0, 1.0) and point[2] == pytest.approx(2.0) and rms == pytest.approx(0.0, abs=1e-12)
    t = 2 * math.pi * np.arange(12) / 12
    (cx, cy), r, rms = fit_circle2d(np.column_stack([3 + 5 * np.cos(t), -1 + 5 * np.sin(t)]))
    assert (cx, cy, r) == pytest.approx((3.0, -1.0, 5.0)) and rms == pytest.approx(0.0, abs=1e-9)
    d = rng.normal(size=(100, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    c, r, rms = fit_sphere(d * 10 + [1, 2, 3])
    assert c == pytest.approx((1.0, 2.0, 3.0)) and r == pytest.approx(10.0) and rms == pytest.approx(0.0, abs=1e-9)
    # an arc of a circle (a quarter) still finds the centre
    (cx, cy), r, _ = fit_circle2d(np.column_stack([np.cos(t[:4] / 4), np.sin(t[:4] / 4)]) * 2)
    assert (cx, cy, r) == pytest.approx((0.0, 0.0, 2.0), abs=1e-9)
    with pytest.raises(ValueError):
        fit_plane(np.zeros((2, 3)))


def test_fit_cylinder_with_and_without_normals() -> None:
    n = 32
    t = 2 * math.pi * np.arange(n) / n
    ring = np.column_stack([15 + 5 * np.cos(t), 5 * np.sin(t)])
    pts = np.vstack([np.column_stack([ring, np.zeros(n)]), np.column_stack([ring, np.full(n, 8.0)])])
    facet = np.column_stack([np.cos(t + math.pi / n), np.sin(t + math.pi / n), np.zeros(n)])
    for normals in (None, facet):
        point, axis, r, rms = fit_cylinder(pts, normals)
        assert axis == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)
        assert r == pytest.approx(5.0, abs=1e-9)
        assert point == pytest.approx((15.0, 0.0, 4.0), abs=1e-9)
        assert rms == pytest.approx(0.0, abs=1e-9)
    rot = np.linalg.qr(np.random.default_rng(5).normal(size=(3, 3)))[0]
    point, axis, r, rms = fit_cylinder(pts @ rot.T, facet @ rot.T)
    assert np.allclose(axis, sign_normalised(rot @ np.array([0.0, 0.0, 1.0])), atol=1e-9)
    assert r == pytest.approx(5.0, abs=1e-9) and rms < 1e-9


def test_fit_cone_finds_apex_axis_and_half_angle() -> None:
    """Points on two rings of a cone with apex (2, -1, 30), axis -z and half angle atan(10 / 20) = 26.565 deg (r 10
    at z = 10, r 6 at z = 18): the fit returns the apex, the axis from the apex into the cone and the half angle,
    with and without facet normals and after a rotation; points on a cylinder raise ValueError (slope 0)."""
    from cad_for_ai.kernel.fitting import fit_cone

    n = 48
    t = 2 * math.pi * np.arange(n) / n
    apex = np.array([2.0, -1.0, 30.0])
    rings = [np.column_stack([2 + r * np.cos(t), -1 + r * np.sin(t), np.full(n, z)]) for r, z in ((10, 10), (6, 18))]
    pts = np.vstack(rings)
    half = math.atan(10 / 20)
    mid = t + math.pi / n
    normals = np.column_stack([np.cos(mid) * math.cos(half), np.sin(mid) * math.cos(half), np.full(n, math.sin(half))])
    for given in (None, normals):
        top, axis, half_deg, rms = fit_cone(pts, given)
        assert top == pytest.approx(tuple(apex), abs=1e-9)
        assert axis == pytest.approx((0.0, 0.0, -1.0), abs=1e-12)
        assert half_deg == pytest.approx(math.degrees(half), abs=1e-9)
        assert rms < 1e-9
    rot = np.linalg.qr(np.random.default_rng(7).normal(size=(3, 3)))[0]
    top, axis, half_deg, rms = fit_cone(pts @ rot.T, normals @ rot.T)
    assert np.allclose(top, rot @ apex, atol=1e-9) and np.allclose(axis, rot @ np.array([0.0, 0.0, -1.0]), atol=1e-9)
    assert half_deg == pytest.approx(math.degrees(half), abs=1e-9) and rms < 1e-9
    cylinder = np.vstack([np.column_stack([5 * np.cos(t), 5 * np.sin(t), np.full(n, z)]) for z in (0.0, 8.0)])
    with pytest.raises(ValueError):
        fit_cone(cylinder)


def test_bed_fit_reads_xy_of_3d_points_and_rejects_bad_footprints() -> None:
    """Model vertices (n, 3) are read by their x and y, so the 300 x 40 footprint with a z column fits at 42 deg like
    the 2D one; other shapes and non-finite values are E_PARAM_TYPE, an empty footprint E_GEOM_EMPTY."""
    fp = np.array([[0.0, 0.0], [300.0, 0.0], [300.0, 40.0], [0.0, 40.0]])
    fp3 = np.column_stack([fp, np.full(4, 10.0)])
    assert bed_fit(fp3, (250.0, 250.0)) == bed_fit(fp, (250.0, 250.0)) == (False, 42.0)
    assert bed_fit(fp3, (310.0, 50.0)) == (True, 0.0)
    assert rotated_extent(fp3, 45.0) == pytest.approx(rotated_extent(fp, 45.0))
    for bad in (fp.reshape(-1), np.zeros((4, 4)), np.array([[0.0, np.nan], [1.0, 1.0]])):
        with pytest.raises(CadError) as err:
            bed_fit(bad, (250.0, 250.0))
        assert err.value.code == "E_PARAM_TYPE"
    with pytest.raises(CadError) as empty:
        bed_fit(np.zeros((0, 2)), (250.0, 250.0))
    assert empty.value.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError) as step:
        bed_fit(fp, (250.0, 250.0), step_deg=0.0)
    assert step.value.code == "E_PARAM_RANGE"

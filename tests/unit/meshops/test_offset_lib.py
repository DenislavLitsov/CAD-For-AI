"""Unit tests of lib/meshops/offset.py: voxel sizes, the signed distance field near the surface, marching cubes."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.meshops import offset as off
from cad_for_ai.testing import approx, fixture_model


def _box_sdf(p: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Exact signed distance to the box lo..hi: |max(q, 0)| + min(max q, 0), q = |p - c| - h."""
    c, h = (lo + hi) / 2.0, (hi - lo) / 2.0
    q = np.abs(p - c) - h
    return np.linalg.norm(np.maximum(q, 0.0), axis=1) + np.minimum(q.max(axis=1), 0.0)


def test_auto_voxel() -> None:
    """A 10 mm cube box at 1000 cells: (1000 / 1000)^(1/3) = 1 mm; growing by reach 5 makes the box 20 mm: 2 mm; never
    below 1e-3 of the diagonal."""
    assert off.auto_voxel((0, 0, 0), (10, 10, 10), cells=1000) == approx(1.0)
    assert off.auto_voxel((0, 0, 0), (10, 10, 10), reach_mm=5, cells=1000) == approx(2.0)
    assert off.auto_voxel((0, 0, 0), (10, 10, 10), cells=1e15) == approx(1e-3 * math.sqrt(300))


def test_field_is_exact_near_the_surface() -> None:
    """fixture:cube (x, y in -5..5, z in 0..10) at voxel 0.5: every voxel centre within the 3-voxel band of the surface
    holds the exact signed box distance (closed form above), negative inside."""
    cube, _ = fixture_model("cube")
    fld, _ = off.field_from_mesh(cube, 0.5)
    band = np.argwhere(np.abs(fld.values) <= 1.5)
    pts = fld.centers(band)
    exact = _box_sdf(pts, np.array([-5.0, -5.0, 0.0]), np.array([5.0, 5.0, 10.0]))
    assert len(band) > 1000
    assert fld.values[tuple(band.T)] == approx(exact, abs=1e-9)
    assert (fld.values < 0).sum() == fld.occ.sum()


def test_field_is_exact_near_an_inner_level_of_large_triangles() -> None:
    """fixture:mesh_l_bar (20 large triangles, outline (0,0) (20,0) (20,6) (6,6) (6,20) (0,20), z 0..10) at voxel 0.25
    with the level -1: every voxel centre of the band within 3 voxels of the level holds minus its exact depth
    min(z, 10 - z, planar distance to the outline) (shapely)."""
    import shapely

    bar, _ = fixture_model("mesh_l_bar")
    fld, _ = off.field_from_mesh(bar, 0.25, levels=(-1.0,))
    band = np.argwhere(np.abs(fld.values + 1.0) <= 0.75)
    pts = fld.centers(band)
    ring = shapely.Polygon([(0, 0), (20, 0), (20, 6), (6, 6), (6, 20), (0, 20)]).exterior
    depth = np.minimum(shapely.distance(ring, shapely.points(pts[:, :2])), np.minimum(pts[:, 2], 10.0 - pts[:, 2]))
    assert len(band) > 10000 and fld.occ[tuple(band.T)].all()
    assert fld.values[tuple(band.T)] == approx(-depth, abs=1e-9)


def test_marching_mesh_of_an_analytic_sphere() -> None:
    """The field |p| - 5 sampled at voxel 0.25 meshes to a sphere of 4/3 pi 125 = 523.599 within area x voxel/2
    (100 pi x 0.125); one body, named <feature>.surface; a field with nothing inside is E_GEOM_EMPTY."""
    v = 0.25
    n = 48
    origin = np.full(3, -n * v / 2)
    c = origin[0] + (np.arange(n) + 0.5) * v
    x, y, z = np.meshgrid(c, c, c, indexing="ij")
    vals = np.sqrt(x * x + y * y + z * z) - 5.0
    mesh = off.marching_mesh(off.Field(origin, v, vals, vals < 0), 0.0, feature="ball")
    exact = 4 / 3 * math.pi * 125
    assert abs(mesh.volume_mm3() - exact) <= 100 * math.pi * v / 2
    assert mesh.bodies() == 1 and mesh.names.names() == ["ball.surface"]
    with pytest.raises(CadError) as info:
        off.marching_mesh(off.Field(origin, v, vals + 100.0, vals > 1e9), 0.0, feature="ball")
    assert info.value.code == "E_GEOM_EMPTY"


def test_offset_names_and_rounds() -> None:
    """An outward offset of fixture:cube by 1 keeps the six face names on the shifted faces and names the rounds
    <feature>.round; the volume is a^3 + 6 a^2 d + 3 pi a d^2 + 4/3 pi d^3 = 1698.437 within area x voxel/2, the area
    being 6 a^2 + 12 quarter cylinders (2 pi d a / 4 each) + 4 pi d^2."""
    cube, _ = fixture_model("cube")
    out = off.offset(cube, 1.0, 0.25, feature="grow")
    exact = 1000 + 600 + 3 * math.pi * 10 + 4 / 3 * math.pi
    area = 600 + 12 * 2 * math.pi * 10 / 4 + 4 * math.pi
    assert abs(out.volume_mm3() - exact) <= area * 0.25 / 2
    assert {"cube.top", "cube.side[+x]", "grow.round"} <= set(out.names.names())

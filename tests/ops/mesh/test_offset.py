"""Acceptance tests of mesh.offset (section 8.5)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_cube_offset_matches_steiner_formula() -> None:
    """Offsetting a cube a = 10 by d = 1 gives a^3 + 6 a^2 d + 3 pi a d^2 + 4/3 pi d^3 = 1698.437 (Steiner); the
    surface lies within voxel/2, so the volume is within area x voxel/2 with area = 6 a^2 + 6 pi a d + 4 pi d^2."""
    a, d, v = 10.0, 1.0, 0.25
    exact = a**3 + 6 * a**2 * d + 3 * math.pi * a * d**2 + 4 / 3 * math.pi * d**3
    assert exact == pytest.approx(1698.437, abs=5e-4)
    res = call("mesh.offset", model="fixture:cube", distance_mm=d, voxel_mm=v)
    area = 6 * a**2 + 6 * math.pi * a * d + 4 * math.pi * d**2
    assert abs(res.data["volume_mm3"] - exact) <= area * res.accuracy["abs_mm"]
    assert res.accuracy["abs_mm"] == v / 2
    assert abs(res.data["volume_mm3"] - exact) / exact < 0.005  # the exact band does far better than the bound


def test_inward_offset_and_names() -> None:
    """An inward offset by 1 of the 10 mm cube is the 8 mm cube (512) within area x voxel/2 = 384 x voxel/2; the
    offset faces keep their source names (cube.top ...); an outward offset adds <feature>.round; an inward offset
    larger than the part is E_GEOM_EMPTY."""
    res = call("mesh.offset", model="fixture:cube", distance_mm=-1, voxel_mm=0.25)
    assert abs(res.data["volume_mm3"] - 512.0) <= 384 * 0.125
    names = res.models["out"].names.names()
    assert "cube.top" in names and "cube.side[+x]" in names
    res = call("mesh.offset", model="fixture:cube", distance_mm=1, voxel_mm=0.5, feature="grow")
    assert "grow.round" in res.models["out"].names.names()
    with pytest.raises(CadError) as info:
        call("mesh.offset", model="fixture:cube", distance_mm=-10, voxel_mm=0.5)
    assert info.value.code == "E_GEOM_EMPTY"


def _l_bar_depth(points: np.ndarray) -> np.ndarray:
    """Exact distance from points inside fixture:mesh_l_bar (outline (0,0) (20,0) (20,6) (6,6) (6,20) (0,20), z 0..10)
    to its surface: min(z, 10 - z, planar distance to the outline) (shapely, independent of the op's distances)."""
    import shapely

    ring = shapely.Polygon([(0, 0), (20, 0), (20, 6), (6, 6), (6, 20), (0, 20)]).exterior
    planar = shapely.distance(ring, shapely.points(points[:, :2]))
    return np.minimum(planar, np.minimum(points[:, 2], 10.0 - points[:, 2]))


def test_inward_offset_of_a_coarse_non_convex_mesh() -> None:
    """fixture:mesh_l_bar has 20 large triangles and a reflex edge. Offset inward by 1 at voxel 0.25, every vertex of
    the result lies 1 +- voxel/2 from the L-bar's surface (exact depth above), and the volume is (10 - 2) x the eroded
    outline 18 x 4 x 2 - 4^2 + 1 - pi/4 = 1025.717 (the reflex corner becomes an arc of radius 1) within the area x
    voxel/2 bound (area 2 x 128.215 + 8 x (70 + pi/2) = 829.0). Distances that miss the nearest large triangle put
    vertices up to 0.7 mm too deep (negative control: the review found 0.27 mm walls)."""
    v = 0.25
    res = call("mesh.offset", model="fixture:mesh_l_bar", distance_mm=-1, voxel_mm=v)
    verts, _, _ = res.models["out"].arrays()
    depth = _l_bar_depth(np.asarray(verts, dtype=float))
    assert np.abs(depth - 1.0).max() <= v / 2
    outline = 18 * 4 * 2 - 4**2 + 1 - math.pi / 4
    assert 8 * outline == pytest.approx(1025.717, abs=5e-4)
    area = 2 * outline + 8 * (70 + math.pi / 2)
    assert abs(res.data["volume_mm3"] - 8 * outline) <= area * v / 2

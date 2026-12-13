"""Acceptance tests of sdf.lattice (section 8.5)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_gyroid_solid_ratio() -> None:
    """A gyroid with cell 10 and wall 1 filling a 50 mm cube (no skin): solid_ratio 0.31 +- 10 %, the thin-wall
    estimate A t / a = 3.09 x 1 / 10 (the gyroid has 3.09 a^2 of surface per cell); the volume is
    solid_ratio x 125000."""
    res = call("sdf.lattice", model="fixture:cube:size_mm=50", cell_mm=10, wall_mm=1, skin_mm=0, voxel_mm=0.5)
    assert res.data["solid_ratio"] == pytest.approx(0.309, rel=0.10)
    assert res.data["volume_mm3"] == pytest.approx(res.data["solid_ratio"] * 125000, rel=1e-6)


def test_skin_and_names() -> None:
    """A 20 mm cube with a 1 mm skin keeps its six faces (exact boolean cut of the voids) and gets the void surfaces
    named <feature>.lattice; the lattice inside the skin has solid_ratio near 3.09 t / a (within 15 % on this small
    region); walls of half the cell are E_PARAM_RANGE (negative control)."""
    res = call(
        "sdf.lattice", model="fixture:cube:size_mm=20", cell_mm=10, wall_mm=1, skin_mm=1, voxel_mm=0.25, feature="lat"
    )
    names = res.models["out"].names.names()
    assert "lat.lattice" in names and "cube.top" in names and "cube.side[+x]" in names
    assert res.data["solid_ratio"] == pytest.approx(0.309, rel=0.15)
    with pytest.raises(CadError) as info:
        call("sdf.lattice", model="fixture:cube", cell_mm=4, wall_mm=2)
    assert info.value.code == "E_PARAM_RANGE"


def test_skin_holds_on_a_coarse_non_convex_mesh() -> None:
    """fixture:mesh_l_bar (20 large triangles, a reflex edge) latticed with a gyroid (cell 5, wall 0.5) and skin 1 at
    voxel 0.2: every vertex of the void surfaces lies at least skin - voxel/2 = 0.9 from the L-bar's surface (exact
    depth inside the prism: min(z, 10 - z, planar distance to the outline), shapely). Negative control: distances
    that miss the nearest large triangle left a skin of 0.39 mm."""
    import shapely

    v = 0.2
    res = call("sdf.lattice", model="fixture:mesh_l_bar", cell_mm=5, wall_mm=0.5, skin_mm=1, voxel_mm=v, feature="lat")
    out = res.models["out"]
    verts, tris, labels = out.arrays()
    pts = np.asarray(verts, dtype=float)[np.unique(tris[np.isin(labels, out.names.ids("lat.lattice"))])]
    ring = shapely.Polygon([(0, 0), (20, 0), (20, 6), (6, 6), (6, 20), (0, 20)]).exterior
    depth = np.minimum(shapely.distance(ring, shapely.points(pts[:, :2])), np.minimum(pts[:, 2], 10.0 - pts[:, 2]))
    assert len(pts) > 100 and depth.min() >= 1.0 - v / 2

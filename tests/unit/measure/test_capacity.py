"""lib/measure/capacity.py: void filling, the voxel scan for the first spill, and exact liquid volumes."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.measure import capacity as lc
from cad_for_ai.testing import approx


def _arrays(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    mesh = m.to_mesh64()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)


def test_fill_voids() -> None:
    """A 20 mm cube with a sealed 10 mm void: dropping the inner (negative) shell fills it: 8000 mm3, not 7000."""
    v, t = _arrays(m3d.Manifold.cube((20, 20, 20)) - m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 5)))
    assert lc.fill_voids(v, t).volume() == approx(8000.0)


def test_escape_events_of_a_box_well() -> None:
    """A 20 x 20 x 10 block with a 10 x 10 well from z = 2 to the top, voxels of 1 mm: liquid held in the slab
    escapes once the layer above the rim (z 10..11) is added; the seed lies in the well (a truly empty cell)."""
    solid = m3d.Manifold.cube((20, 20, 10)) - m3d.Manifold.cube((10, 10, 20)).translate((5, 5, 2))
    occ, origin = lc.occupancy(solid, 1.0)
    ((k, seed),) = lc._escape_events(occ)
    assert origin[2] + k * 1.0 == approx(10.0)
    centre = origin + (np.asarray(seed) + 0.5) * 1.0
    assert 5.0 < centre[0] < 15.0 and 5.0 < centre[1] < 15.0 and 2.0 < centre[2] < 10.0


def test_occupancy_is_conservative() -> None:
    """A 0.3 mm wall (x 10..10.3) scanned with 1 mm voxels: every cell the wall touches is solid (the slab's exact
    footprint grown by half a cell diagonal), so the wall closes a full column of cells at every height it spans:
    no liquid can leak through it in the scan, wherever the grid falls."""
    wall = m3d.Manifold.cube((0.3, 20, 10)).translate((10, 0, 0))
    occ, origin = lc.occupancy(wall, 1.0)
    xs = origin[0] + (np.arange(occ.shape[0]) + 0.5) * 1.0
    zs = origin[2] + (np.arange(occ.shape[2]) + 0.5) * 1.0
    column = np.flatnonzero(np.abs(xs - 10.15) < 1.0)
    inside = (zs > 0.0) & (zs < 10.0)
    assert len(column) >= 1 and occ[column][:, :, inside].any(axis=0)[2:-2].all()


def test_capacity_exact_volume() -> None:
    """The same well holds 10 x 10 x 8 = 800 mm3 exactly; spill at z = 10, floor at z = 2."""
    solid = m3d.Manifold.cube((20, 20, 10)) - m3d.Manifold.cube((10, 10, 20)).translate((5, 5, 2))
    v, _ = _arrays(solid)
    occ, origin = lc.occupancy(solid, 1.0)
    got = lc.capacity(solid, v, 1.0, occ, origin)
    assert got.exact and got.volume_mm3 == approx(800.0, rel=1e-9)
    assert got.spill_z_mm == approx(10.0) and got.floor_z_mm == approx(2.0)
    assert got.free_area_mm2 == approx(100.0)


def test_nothing_held() -> None:
    """A plain block holds nothing: no spill layer, volume 0."""
    solid = m3d.Manifold.cube((10, 10, 10))
    occ, origin = lc.occupancy(solid, 1.0)
    got = lc.capacity(solid, _arrays(solid)[0], 1.0, occ, origin)
    assert got.volume_mm3 == 0.0 and got.spill_z_mm is None

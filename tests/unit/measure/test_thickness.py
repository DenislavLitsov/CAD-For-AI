"""lib/measure/thickness.py: rays through a slab and across a gap, shrinking balls between two planes, clustering
and area-weighted statistics."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.measure import thickness as lt
from cad_for_ai.testing import approx


def test_ray_thickness_slab_and_gap() -> None:
    """A slab 20 x 20 x 3: from the top face along -z the ray leaves at z = 0: 3.000. Two slabs 2 apart: from the
    lower slab's top face outward (+z) the gap ray meets the upper slab after 2.000; a ray that leaves the solid
    without an opposite wall is nan."""
    slab = m3d.Manifold.cube((20, 20, 3))
    pts = np.array([[5.0, 5.0, 3.0], [15.0, 12.0, 3.0]])
    up = np.array([[0.0, 0.0, 1.0]] * 2)
    assert lt.ray_thickness(slab, pts, up) == approx([3.0, 3.0])
    pair = slab + m3d.Manifold.cube((20, 20, 3)).translate((0, 0, 5))
    assert lt.ray_thickness(pair, pts, up, of="gap") == approx([2.0, 2.0])
    top = np.array([[5.0, 5.0, 8.0]])
    assert np.isnan(lt.ray_thickness(pair, top, np.array([[0.0, 0.0, 1.0]]), of="gap")).all()


def _planes(t: float):  # type: ignore[no-untyped-def]
    """query(centres) for the two planes z = 0 and z = t: (distance, closest point, index)."""

    def query(c: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        c = np.asarray(c, dtype=np.float64)
        low = c[:, 2] <= t - c[:, 2]
        d = np.where(low, c[:, 2], t - c[:, 2])
        q = c.copy()
        q[:, 2] = np.where(low, 0.0, t)
        return np.abs(d), q, np.where(low, 0, 1)

    return query


def test_shrinking_balls_between_planes() -> None:
    """Points on the plane z = 1.5 with inward normal -z, between it and z = 0: the largest tangent ball shrinks
    from the start radius to the slab: diameter 1.500, object angle 180 deg (contacts opposite each other)."""
    pts = np.array([[0.0, 0.0, 1.5], [3.0, -2.0, 1.5]])
    down = np.array([[0.0, 0.0, -1.0]] * 2)
    diam, angle = lt.shrinking_balls(_planes(1.5), pts, down, np.array([10.0, np.inf]), cap=50.0, tol_mm=1e-9)
    assert diam == approx([1.5, 1.5], abs=1e-6) and angle == approx([180.0, 180.0], abs=1e-3)


def test_cluster_cells() -> None:
    """Points within the 2 mm cells of each other join; points 10 mm apart stay apart."""
    pts = np.array([[0.0, 0, 0], [1.0, 0, 0], [1.5, 1.5, 0], [10.0, 0, 0], [11.0, 0, 0]])
    g = lt.cluster_cells(pts, 2.0)
    assert g[0] == g[1] == g[2] and g[3] == g[4] and g[0] != g[3]
    assert len(lt.cluster_cells(np.zeros((0, 3)), 2.0)) == 0


def test_summarize_weights_and_spots() -> None:
    """Values 1, 2, 3, 4 with weights 1, 1, 1, 1 and nan dropped: min 1, max 4, median 2 (lower weighted median);
    below limit 2.5 lie the first two (2 mm2), which are 0.5 apart: one spot whose thinnest value is 1."""
    vals = np.array([1.0, 2.0, 3.0, 4.0, np.nan])
    pts = np.array([[0.0, 0, 0], [0.5, 0, 0], [50.0, 0, 0], [80.0, 0, 0], [9.0, 9, 9]])
    st = lt.summarize(vals, np.ones(5), pts, np.array([1, 1, 2, 2, 3]), limit_mm=2.5, top_k=5)
    assert (st.n, st.min_mm, st.max_mm, st.median_mm) == (4, 1.0, 4.0, 2.0)
    assert st.thin_area_mm2 == 2.0 and st.spots_total == 1 and st.spots[0].thickness_mm == 1.0
    assert st.spots[0].label == 1 and st.at_min == (0.0, 0.0, 0.0)

"""Unit tests of lib/printcheck/sparse.py: the wall band and the predicted fill of a region (section 8.11)."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.lib.printcheck import sparse
from cad_for_ai.lib.printcheck.fdm import FdmRules


def test_wall_band() -> None:
    """w = outer + (walls - 1) x inner: 0.42 + 0.45 = 0.87 at 2 walls, 0.42 at 1, 0 without walls."""
    assert sparse.wall_band_mm(FdmRules(walls=2)) == pytest.approx(0.87)
    assert sparse.wall_band_mm(FdmRules(walls=1)) == pytest.approx(0.42)
    assert sparse.wall_band_mm(FdmRules(walls=0)) == 0.0


def test_predicted_fill_of_a_square() -> None:
    """A 10 x 10 region at 2 walls (w 0.87): the eroded core is the square (10 - 2 w)^2 = 68.2276 (an inward offset
    keeps convex corners sharp), then opened by half an inner line (0.225: narrower parts are gap fill), which rounds
    its 4 corners: core = 68.2276 - 4 (1 - pi/4) 0.225^2 = 68.1841; fill = (A - 0.85 core) / A = 0.4204 (+- 1e-3)."""
    region = m3d.CrossSection.square((10, 10), center=True)
    fill, core = sparse.predicted_fill(region, None, FdmRules(walls=2, density_ratio=0.15))
    expect_core = (10 - 2 * 0.87) ** 2 - 4 * (1 - math.pi / 4) * 0.225**2
    assert core == pytest.approx(expect_core, abs=1e-3)
    assert fill == pytest.approx((100 - 0.85 * expect_core) / 100, abs=1e-3)


def test_small_region_is_all_walls() -> None:
    """A 1.5 x 1.5 region is narrower than two wall bands: no core, fill 1."""
    fill, core = sparse.predicted_fill(m3d.CrossSection.square((1.5, 1.5)), None, FdmRules(walls=2))
    assert core == 0.0 and fill == 1.0

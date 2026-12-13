"""lib/measure/stability.py: support polygons, stand test and signed tip angles."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.measure.stability import stability


def _box_points(x: float, y: float, z: float) -> np.ndarray:
    return np.array([[a, b, c] for a in (-x / 2, x / 2) for b in (-y / 2, y / 2) for c in (0.0, z)])


def test_box_on_its_base() -> None:
    """20 x 20 x 30 box, centre of mass at height 15 over the middle of a 20 x 20 foot: stable, tip angle
    atan(10 / 15) = 33.690 deg, support area 400, the tip edge midpoint on the foot's edge."""
    s = stability([0.0, 0.0, 15.0], _box_points(20, 20, 30), [0, 0, 1])
    assert s.stable and s.tip_angle_deg == pytest.approx(math.degrees(math.atan(10 / 15)), rel=1e-12)
    assert s.support_area_mm2 == pytest.approx(400.0) and s.com_height_mm == pytest.approx(15.0)
    assert abs(s.tip_edge_mm[0]) + abs(s.tip_edge_mm[1]) == pytest.approx(10.0) and s.tip_edge_mm[2] == 0.0


def test_com_outside_the_foot() -> None:
    """Centre of mass 4 mm beyond the edge of a 10 x 10 foot at height 8: not stable, angle -atan(4 / 8)."""
    s = stability([9.0, 0.0, 8.0], _box_points(10, 10, 2), [0, 0, 1])
    assert not s.stable and s.tip_angle_deg == pytest.approx(-math.degrees(math.atan(0.5)), rel=1e-12)
    assert s.tip_edge_mm == pytest.approx([5.0, 0.0, 0.0])


def test_other_up_and_degenerate_supports() -> None:
    """Up = +x: the box rests on its x = -10 face; a single contact point under the centre of mass is neutral
    (not stable, angle 0); a line contact with the centre of mass beside it tips (negative angle)."""
    s = stability([0.0, 0.0, 15.0], _box_points(20, 20, 30), [1, 0, 0])
    assert s.stable and s.com_height_mm == pytest.approx(10.0) and s.support_area_mm2 == pytest.approx(600.0)
    point = stability([0.0, 0.0, 5.0], np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 3.0], [-1.0, 1.0, 3.0]]), [0, 0, 1])
    assert not point.stable and point.tip_angle_deg == 0.0 and point.support_area_mm2 == 0.0
    line = np.array([[-5.0, 0.0, 0.0], [5.0, 0.0, 0.0], [0.0, 3.0, 4.0]])
    s = stability([0.0, 2.0, 4.0], line, [0, 0, 1])
    assert not s.stable and s.tip_angle_deg == pytest.approx(-math.degrees(math.atan(2.0 / 4.0)), rel=1e-12)

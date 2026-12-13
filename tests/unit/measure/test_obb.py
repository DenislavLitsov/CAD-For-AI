"""lib/measure/obb.py: 2D hulls, minimum-area rectangles and widths, minimum-volume oriented boxes, axis order and
exact axis-aligned boxes of every model kind."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.measure import obb


def _rot(ax: float, ay: float, az: float) -> np.ndarray:
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    return (
        np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
        @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    )


def test_hull_rect_and_width() -> None:
    """A 6 x 2 rectangle rotated 30 deg (with inner points): hull of 4 corners counter-clockwise, minimum rectangle
    area 12 with extents (6, 2) along its sides, width 2; an equilateral triangle of side 3 has width 3 sqrt(3) / 2;
    Qhull (more than 64 points) and the monotone chain agree."""
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    r = np.array([[c, -s], [s, c]])
    rect = np.array([[0, 0], [6, 0], [6, 2], [0, 2], [3, 1], [1, 1]], dtype=float) @ r.T
    hull = obb.hull2d(rect)
    assert len(hull) == 4 and obb.polygon_area(hull) == pytest.approx(12.0)
    area, _u, ext, _centre = obb.min_area_rect(rect)
    assert area == pytest.approx(12.0) and sorted(ext) == pytest.approx([2.0, 6.0])
    assert obb.width2d(rect)[0] == pytest.approx(2.0)
    tri = np.array([[0.0, 0.0], [3.0, 0.0], [1.5, 3 * math.sqrt(3) / 2]])
    assert obb.width2d(tri)[0] == pytest.approx(3 * math.sqrt(3) / 2)
    ring = np.column_stack([np.cos(np.linspace(0, 6.2, 100)), np.sin(np.linspace(0, 6.2, 100))])
    hull = obb.hull2d(ring[::-1])  # Qhull path: every point of a convex arc is a hull vertex, counter-clockwise
    assert len(hull) == 100 and obb.polygon_area(hull) == pytest.approx(obb.polygon_area(ring), rel=1e-12)


def test_obb_of_rotated_box_points() -> None:
    """The 8 corners of a 10 x 20 x 30 box under a rotation: the oriented box has exactly the box's sizes (one face
    lies on a hull face) and the box's axes; the axis-aligned box of the unrotated corners is the identity frame."""
    corners = np.array([[x, y, z] for x in (0, 10) for y in (0, 20) for z in (0, 30)], dtype=float)
    r = _rot(0.4, -1.1, 2.3)
    pts = corners @ r.T + [7.0, -3.0, 2.0]
    centre, axes, sizes = obb.obb_points(pts)
    assert sorted(sizes) == pytest.approx([10.0, 20.0, 30.0], abs=1e-9)
    for k in range(3):
        assert abs(float(axes[k] @ r[:, int(np.argmin(np.abs(sizes[k] - np.array([10.0, 20.0, 30.0]))))])) == (
            pytest.approx(1.0, abs=1e-9)
        )
    assert centre == pytest.approx(np.array([5.0, 10.0, 15.0]) @ r.T + [7.0, -3.0, 2.0], abs=1e-9)
    _c, axes, sizes = obb.obb_points(corners)
    assert np.allclose(axes, np.eye(3)) and sizes == pytest.approx([10.0, 20.0, 30.0])


def test_order_axes_and_flat_sets() -> None:
    """Axes are matched to x, y, z and sign-normalised; a flat square gets a zero size along its normal."""
    axes, sizes = obb.order_axes(np.array([[0, 0, -1.0], [-1.0, 0, 0], [0, 1.0, 0]]), np.array([3.0, 1.0, 2.0]))
    assert np.allclose(axes, np.eye(3)) and sizes.tolist() == [1.0, 2.0, 3.0]
    sq = np.array([[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0]], dtype=float) @ _rot(0.3, 0.2, 0.1).T
    _c, _axes, sizes = obb.obb_points(sq)
    assert sorted(sizes) == pytest.approx([0.0, 4.0, 4.0], abs=1e-9)


def test_model_aabb_exact_for_sketch_arcs() -> None:
    """A sketch arc from 30 to 150 deg of r 10 about the origin reaches y = 10 at 90 deg (an interior extreme, not an
    end); its x range is +-10 cos 30 from the ends: the box is exact, not sampled."""
    from cad_for_ai.kernel.sketch import SketchModel

    sk = SketchModel(entities=[{"id": "e0", "type": "arc", "c": [0, 0], "r": 10, "a0_deg": 30, "a1_deg": 150}])
    lo, hi, exact = obb.model_aabb(sk)
    assert exact
    assert hi[1] == pytest.approx(10.0, abs=1e-12) and lo[1] == pytest.approx(5.0, abs=1e-12)
    assert hi[0] == pytest.approx(10 * math.cos(math.radians(30)), abs=1e-12)

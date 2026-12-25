"""Unit tests of lib/fe/peak.py: the accuracy of a peak stress, its reason and the element size that a reply advises.
The readings are made up, so no solve is needed."""

from __future__ import annotations

import math
from types import SimpleNamespace

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.fe import tetra
from cad_for_ai.lib.fe.peak import _advice, peak_band


def _plate(x, y, z, *holes):
    """A plate from the origin with holes (x, y, diameter) through its thickness."""
    plate = MeshModel.from_manifold(m3d.Manifold.cube((x, y, z)), feature="plate", roles_by_normal=True)
    for at_x, at_y, diameter in holes:
        pin = m3d.Manifold.cylinder(3 * z, diameter / 2, diameter / 2, 96).translate((at_x, at_y, -z))
        plate = plate.boolean(MeshModel.from_manifold(pin, feature="pin"), "cut", feature="hole")
    return plate


def _judge(model, size, *readings, held=None):
    """peak_band for a mesh of this element size with readings (value, place), each in the element nearest to it."""
    xyz, cells = tetra._sweep(model, size)
    faces, labels, area, normal = tetra._surface(model, xyz, cells, size)
    grid = tetra.Tetrahedra(xyz, cells, faces, labels, area, normal, size, model, "swept_section", "", "mesh")
    vm = np.full((len(cells), 4), 1e-3)
    for value, place in readings:
        element = np.linalg.norm(xyz[cells[:, :4]].mean(axis=1) - place, axis=1).argmin()
        corner = np.linalg.norm(xyz[cells[element, :4]] - place, axis=1).argmin()
        vm[element, corner] = value
    fixed = np.zeros((len(xyz), 3), bool)
    if held is not None:
        fixed[held(xyz)] = True
    return peak_band(grid, vm, fixed.ravel())


def test_the_share_goes_with_wall_and_radius() -> None:
    """0.4 size / wall + 0.2 (size / radius)^0.5, rounded up, from 0.15 to 0.5."""
    plate = _plate(60, 40, 12, (30, 20, 5))
    share, why, _ = _judge(plate, 3, (1, (30, 22.6, 6)))
    assert share == pytest.approx(0.32)  # 0.1 + 0.219
    assert why == (
        "because size_mm 3 is coarse for a wall of 12 mm and for the 2.5 mm radius of the hole or inner fillet at the "
        "peak, which reads the stress too low,"
    )
    assert _judge(plate, 6, (1, (30, 22.6, 6)))[0] == 0.5  # 0.2 + 0.31
    # a wall of many elements is no reason
    share, why, _ = _judge(_plate(100, 80, 30, (50, 40, 5)), 6, (1, (50, 42.6, 15)))
    assert share == pytest.approx(0.39) and "wall" not in why and "for the 2.5 mm radius" in why  # 0.08 + 0.31
    # a wide round is nearly straight for the elements: 0.133 + 0.4 x 4 / 30
    round_ = _plate(100, 100, 12, (0, 0, 60))
    assert _judge(round_, 4, (1, (21.4, 21.4, 6)))[0] == pytest.approx(0.19)
    # on the flat top far from the hole only the wall counts
    assert _judge(plate, 6, (1, (8, 8, 12)))[:2] == (
        pytest.approx(0.2),
        "because size_mm 6 is coarse for a wall of 12 mm, which reads the stress too low,",
    )
    assert _judge(plate, 4, (1, (8, 8, 12))) == (0.15, "for the peak stress", "")
    assert "held face" in _judge(plate, 4, (1, (0, 20, 6)), held=lambda xyz: xyz[:, 0] == 0)[1]


def test_a_lower_reading_can_hide_the_higher_stress() -> None:
    """The hole of 2 mm is read with half of its stress at worst: 0.133 + 0.4 is cut to 0.5. With 0.8 of the peak it may
    carry 1.6 times the peak, with 0.55 of it less than the flat place at 1 / 0.85."""
    plate = _plate(60, 40, 12, (45, 20, 2))
    share, why, _ = _judge(plate, 4, (1, (8, 8, 12)), (0.8, (45, 21.1, 12)))
    assert share == pytest.approx(1 - 1 / 1.6, abs=0.01)
    place = why.split("inner fillet at [")[1].split("]")[0]
    x, y, _ = (float(part) for part in place.split(","))
    assert "for the 1 mm radius" in why and math.hypot(x - 45, y - 20) == pytest.approx(1, abs=0.05)
    assert _judge(plate, 4, (1, (8, 8, 12)), (0.55, (45, 21.1, 12))) == (0.15, "for the peak stress", "")
    # held by a screw in that hole, its stress says nothing about the part
    held = {"held": lambda xyz: np.hypot(xyz[:, 0] - 45, xyz[:, 1] - 20) < 1.05}
    assert _judge(plate, 4, (1, (8, 8, 12)), (0.8, (45, 21.1, 12)), **held) == (0.15, "for the peak stress", "")


def test_a_sharp_corner_with_a_lower_reading_counts_too() -> None:
    """The stress in a sharp inner corner has no finite value: half of it can be missing. With 0.8 of the peak it may be 1.6
    times the peak, more than a wide hole at the peak hides. At the peak itself the corner is the reason."""
    outline = [(0, 0), (90, 0), (90, 20), (60, 20), (60, 40), (0, 40)]
    step = MeshModel.from_manifold(m3d.CrossSection([outline]).extrude(12), feature="step", roles_by_normal=True)
    flat, corner = (20, 8, 12), (60, 20, 6)
    share, why, advice = _judge(step, 3, (1, flat), (0.8, corner))
    assert share == pytest.approx(1 - 1 / 1.6, abs=0.01) and "fillet" in advice
    assert why == "because of the sharp inner corner at [60, 20, 6], where the stress grows as size_mm shrinks,"
    share, why, _ = _judge(step, 3, (0.8, flat), (1, corner))
    assert share == 0.5
    assert why == "because the peak stress sits at a sharp inner corner, where it grows as size_mm shrinks,"
    assert _judge(step, 3, (1, flat), (0.4, corner)) == (0.15, "for the peak stress", "")


def test_the_advised_size_is_enough_and_the_finest_one_fits() -> None:
    """A mesh of the advised size is judged with 15 %. Where the element limit forbids that size, the advice names one
    that is meshed."""
    ring = m3d.Manifold.cylinder(4, 16, 16, 128) - m3d.Manifold.cylinder(12, 12, 12, 128).translate((0, 0, -4))
    ring = ring - m3d.Manifold.cube((40, 40, 12)).translate((-20, 0, -4))
    ring = MeshModel.from_manifold(ring, feature="ring", roles_by_normal=True)
    share, why, advice = _judge(ring, 2, (1, (0, -12.1, 2)))
    size = float(advice.removeprefix("Use size_mm <= ").rstrip("."))
    assert share == pytest.approx(0.27) and "for the 12 mm radius" in why  # 0.2 + 0.4 x 2 / 12
    assert size == pytest.approx(0.15 / (0.4 / 4 + 0.4 / 12), rel=0.01)
    assert _judge(ring, size, (1, (0, -12.1, 2)))[0] == 0.15
    assert _judge(ring, 1.05 * size, (1, (0, -12.1, 2)))[0] == 0.16
    plate = _plate(60, 40, 12, (30, 20, 3.2))
    advice = _judge(plate, 4, (1, (30, 21.7, 6)))[2]
    fits = float(advice.split("Try size_mm ")[1].split(",")[0])
    nodes, cells = tetra._sweep(plate, fits)
    # 0.4 / 12 x 0.656 + 0.2 (0.656 / 1.6)^0.5 = 0.15
    assert "0.656 would leave 15 %" in advice and fits < 3
    assert len(cells) <= tetra.MAX_CELLS and len(nodes) <= tetra.MAX_NODES


@pytest.mark.parametrize(
    ("engine", "cells", "nodes", "enough", "text"),
    [
        ("swept_section", 2000, 4000, 2.5, "Use size_mm <= 2.5."),
        (
            "swept_section",
            2000,
            4000,
            1.23456,
            "Try size_mm 2.49, about the finest within the element limit. 1.23 would leave 15 %.",
        ),
        (
            "swept_section",
            2000,
            12000,
            1.23456,
            "Try size_mm 3.6, about the finest within the element limit. 1.23 would leave 15 %.",
        ),
        (
            "swept_section",
            15000,
            21000,
            1.23456,
            "size_mm 1.23 would leave 15 %, but the element limit allows no finer mesh.",
        ),
        (
            "netgen",
            2000,
            4000,
            1.23456,
            "Try size_mm 2.63, about the finest within the element limit. 1.23 would leave 15 %.",
        ),
        (
            "netgen",
            5500,
            10700,
            1.23456,
            "size_mm 1.23 would leave 15 %, but the element limit allows no finer mesh.",
        ),
    ],
)
def test_the_advice_knows_the_limits(engine, cells, nodes, enough, text) -> None:
    """At 4 mm the mesh has so many cells and nodes. Half the size gives eight times as many, the limits are 16,000
    and 22,000. The general mesher can add a whole layer of elements at a time: of 28 brackets it refused the size with a
    tenth more room for 4, among them one with 10,700 nodes."""
    grid = SimpleNamespace(size=4.0, cells=range(cells), xyz=range(nodes), engine=engine)
    assert _advice(grid, enough) == text

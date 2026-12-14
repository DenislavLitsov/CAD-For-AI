"""lib/gcode/beads.py and lib/gcode/synth.py: bead geometry, rasters, distances and the synthetic G-code writer."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import (
    beads_of,
    half_width_at,
    inset,
    object_mask,
    point_segment_distance,
    raster_capsules,
    raster_section,
    rigid2d,
    sample_points,
    segment_distance,
    to_shapely,
)
from cad_for_ai.lib.gcode.parse import SQUASH, parse_text


def test_raster_capsule_area() -> None:
    """A capsule of a 10 mm segment and radius 0.5 has area 2 r L + pi r^2 = 10 + pi / 4 = 10.7854 mm2; on a
    0.01 mm raster the cell count matches within 0.5 % (cells along the outline)."""
    occ = raster_capsules(
        np.array([[2.0, 2.0]]), np.array([[12.0, 2.0]]), np.array([0.5]), (0.0, 0.0), 0.01, (1500, 400)
    )
    area = occ.sum() * 0.01**2
    assert area == pytest.approx(10.0 + math.pi / 4.0, rel=5e-3)


def test_raster_capsule_diagonal_and_pieces() -> None:
    """A long diagonal segment (cut into pieces internally) rasterises like its capsule: 2 r L + pi r^2."""
    p0, p1 = np.array([[1.0, 1.0]]), np.array([[21.0, 16.0]])
    occ = raster_capsules(p0, p1, np.array([0.3]), (0.0, 0.0), 0.02, (1200, 900))
    length = 25.0
    assert occ.sum() * 0.02**2 == pytest.approx(2 * 0.3 * length + math.pi * 0.09, rel=1e-2)


def test_raster_section_square() -> None:
    """A 4 x 4 mm square section covers 4 / 0.1 squared = 1600 cells of 0.1 mm exactly (edges on cell borders)."""
    cs = m3d.CrossSection.square((4.0, 4.0)).translate((1.0, 1.0))
    assert raster_section(cs, (0.0, 0.0), 0.1, (60, 60)).sum() == 1600


def test_segment_distances() -> None:
    """Parallel segments 1 apart: 1; crossing: 0; end to end along x: the gap; points to a segment."""
    a0, a1 = np.array([[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]), np.array([[10.0, 0.0], [10.0, 10.0], [1.0, 0.0]])
    b0, b1 = np.array([[2.0, 1.0], [0.0, 10.0], [3.0, 0.0]]), np.array([[5.0, 1.0], [10.0, 0.0], [5.0, 0.0]])
    assert segment_distance(a0, a1, b0, b1).tolist() == pytest.approx([1.0, 0.0, 2.0])
    p = np.array([[5.0, 3.0], [-3.0, 4.0]])
    assert point_segment_distance(p, np.zeros((2, 2)), np.array([[10.0, 0.0]] * 2)).tolist() == pytest.approx([3, 5])


def test_half_width_of_a_stadium() -> None:
    """w 0.45, h 0.2: (w - h) / 2 + sqrt((h / 2)^2 - u^2): 0.225 at the middle, 0.125 at the top and bottom, 0
    outside; the integral over the height is the stadium area h (w - h (1 - pi / 4)) / 2."""
    w, h = 0.45, 0.2
    assert half_width_at(w, h, 0.0) == pytest.approx(0.225)
    assert half_width_at(w, h, 0.1) == pytest.approx(0.125)
    assert half_width_at(w, h, 0.11) == 0.0
    u = np.linspace(-0.1, 0.1, 200001)
    assert np.trapezoid(half_width_at(w, h, u), u) == pytest.approx(h * (w - h * SQUASH) / 2.0, rel=1e-6)


def test_sample_points_cover_segments() -> None:
    """A 1 mm segment at step 0.3 gives 4 pieces of 0.25 mm with points at their middles."""
    pts, owner, seg = sample_points(np.array([[0.0, 0.0]]), np.array([[1.0, 0.0]]), 0.3)
    assert pts[:, 0].tolist() == pytest.approx([0.125, 0.375, 0.625, 0.875])
    assert seg.sum() == pytest.approx(1.0) and owner.tolist() == [0, 0, 0, 0]


def test_inset_and_shapely() -> None:
    """A 10 x 10 square inset by 0.25 (mitred) is 9.5 x 9.5; its shapely form has the same area."""
    cs = m3d.CrossSection.square((10.0, 10.0))
    small = inset(cs, 0.25)
    assert small.area() == pytest.approx(9.5**2)
    assert to_shapely(small).area == pytest.approx(9.5**2)


def test_rigid2d_turns_about_a_point() -> None:
    """A 90 deg turn about (1, 1) maps (2, 1) to (1, 2); the shift is added after."""
    m = rigid2d(math.pi / 2, 0.5, 0.0, about=(1.0, 1.0))
    assert (m[:2, :2] @ [2.0, 1.0] + m[:2, 3]).tolist() == pytest.approx([1.5, 2.0])


def test_writer_e_is_the_stadium_volume() -> None:
    """GcodeWriter: a 10 mm bead of w 0.45, h 0.2 extrudes E = 10 h (w - h (1 - pi / 4)) / (pi 1.75^2 / 4); the
    parsed width is 0.45 and the volume 10 x the stadium area, in relative and absolute E alike."""
    area = 0.2 * (0.45 - 0.2 * SQUASH)
    for rel in (True, False):
        g = synth.GcodeWriter(relative_e=rel)
        g.layer(0.2, 0.2)
        g.path([(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)], "outer_wall", 0.45, 0.2)
        tp = synth.toolpath_of(g.text())
        b = beads_of(tp)
        assert b.e.tolist() == pytest.approx([10.0 * area, 5.0 * area], rel=1e-6)
        assert b.w.tolist() == pytest.approx([0.45, 0.45], abs=1e-5)


def test_loops_and_hatch() -> None:
    """rect_loop starts mid-side and is closed (perimeter 4 (hx + hy)); ngon_loop insets the apothem; hatch lines
    span the rectangle at most pitch apart."""
    loop = synth.rect_loop(0.0, 0.0, 4.0, 2.0, "+x")
    assert loop[0].tolist() == [4.0, 0.0] and loop[-1].tolist() == [4.0, 0.0]
    assert np.hypot(*np.diff(loop, axis=0).T).sum() == pytest.approx(2 * (8.0 + 4.0))
    ng = synth.ngon_loop(0.0, 0.0, 10.0, 8, 1.0)
    apothem = np.hypot(*((ng[0] + ng[1]) / 2.0))
    assert apothem == pytest.approx(10.0 * math.cos(math.pi / 8) - 1.0)
    h = synth.hatch_rect(0.0, 0.0, 5.0, 2.0, 0.45, "x")
    ys = sorted(set(np.round(h[:, 1], 9).tolist()))
    assert ys[0] == 0.0 and ys[-1] == pytest.approx(2.0) and max(np.diff(ys)) <= 0.45 + 1e-12


def test_object_mask_without_feature_names() -> None:
    """A toolpath whose extrusions have no feature names counts every extrusion of a layer >= 0 as the object."""
    tp = parse_text("; filament_diameter = 1.75\nM83\nG1 X1 E0.1\n;LAYER_CHANGE\nG1 Z0.2\nG1 X5 E0.1\n").toolpath()
    assert object_mask(tp).tolist() == [False, False, True]
    named = synth.toolpath_of(synth.box_print(4.0, 4.0, 0.2))
    mask = object_mask(named)
    assert not np.any(np.isin(named.cols["feature"][mask], [FEATURES.index("skirt")]))

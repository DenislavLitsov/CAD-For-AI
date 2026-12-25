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
    closest_point,
    half_width_at,
    inset,
    layer_height,
    object_mask,
    point_segment_distance,
    raster_capsules,
    raster_section,
    rigid2d,
    sample_points,
    segment_distance,
    setting,
    shell_layers,
    stands_at,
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


def test_layer_height_comes_from_the_walls() -> None:
    """Beads can be thicker or thinner than their layer: bridges over infill (0.4 mm on a 0.2 mm layer) and ironing
    (0.015 mm). The walls tell the height, else the thinnest known bead, else it is unknown (0)."""
    ids = {name: FEATURES.index(name) for name in FEATURES}
    h = np.array([0.4, 0.4, 0.4, 0.2, 0.015])
    feature = np.array([ids["bridge"]] * 3 + [ids["outer_wall"], ids["ironing"]])
    assert layer_height(h, feature) == 0.2
    assert layer_height(h[:3], feature[:3]) == 0.4
    assert layer_height(np.array([0.4, 0.2]), np.array([ids["bridge"], ids["solid_infill"]])) == 0.2
    # walls over air are laid as thick as bridges, in many short pieces round a pin
    over_air = [ids["overhang_wall"]] * 3 + [ids["inner_wall"]]
    assert layer_height(np.array([0.4, 0.4, 0.4, 0.2]), np.array(over_air)) == 0.2
    assert layer_height(np.zeros(2), feature[:2]) == 0.0


@pytest.mark.parametrize(
    ("settings", "under", "first_top_mm", "h", "base_mm"),
    [
        ({}, None, 0.2, 0.2, 0.0),
        ({}, None, 0.25, 0.2, 0.05),  # the nozzle is offset by 0.05 mm
        ({}, None, 0.05, 0.2, -0.15),  # below the bed: no layer can be missing there, so it is an offset
        ({}, None, 1.0, 0.2, 0.0),  # the first four layers are missing
        ({"z_offset": "0.15"}, None, 0.35, 0.2, 0.15),
        ({"z_offset": "-0.3"}, None, -0.1, 0.2, -0.3),
        ({"z_offset": "0.3"}, None, 0.7, 0.2, 0.3),  # the nozzle is offset, and the first layer is missing
        ({"z_offset": "0"}, None, 0.35, 0.25, 0.0),  # a first layer of 0.1 mm is missing below layers of 0.25 mm
        ({"raft_layers": "3", "z_offset": "0"}, None, 1.0, 0.2, 0.8),
        ({"raft_layers": "0"}, ("support", 110.0), 1.0, 0.2, 0.0),  # supports, no raft
        # a file that does not say so: what lies under the part carries it, whatever it is called
        ({}, ("support", 110.0), 1.0, 0.2, 0.8),
        ({}, ("RAFT", 110.0), 1.0, 0.2, 0.8),
        ({}, ("skirt", 110.0), 1.0, 0.2, 0.0),
        ({}, ("Custom", 5.0), 1.0, 0.2, 0.0),  # a line beside the part that primes the nozzle
    ],
)
def test_where_the_model_stands(
    settings: dict[str, str], under: tuple[str, float] | None, first_top_mm: float, h: float, base_mm: float
) -> None:
    """The model's lowest point lies on the bed, which a z offset of the printer moves, or on a raft, wherever its
    first printed layer starts."""
    g = synth.GcodeWriter(settings=settings)
    if under:
        g.layer(0.8, 0.2)
        g.path(synth.rect_loop(under[1], 110, 4, 4), under[0], 0.4, 0.2)
    g.layer(first_top_mm, h)
    g.path(synth.rect_loop(110, 110, 5, 5), "outer_wall", 0.45, h)
    tp = synth.toolpath_of(g.text())
    assert stands_at(tp, beads_of(tp)) == pytest.approx(base_mm)


@pytest.mark.parametrize(
    ("a", "b", "at"),
    [
        (((0, 0), (10, 0)), ((4, 2), (20, 2)), (7.0, 1.0)),  # parallel: the middle of the common stretch
        (((0, 0), (10, 0)), ((5, -3), (5, 3)), (5.0, 0.0)),  # crossing
        (((0, 0), (4, 0)), ((6, 1), (6, 9)), (5.0, 0.5)),  # end to end
    ],
)
def test_closest_point_of_two_segments(a: tuple, b: tuple, at: tuple[float, float]) -> None:
    assert closest_point(*map(np.array, (*a, *b))) == pytest.approx(at)


def test_settings_in_percent() -> None:
    """A percentage counts as a share, or of the length that the caller names; a number is taken as it is, of a list the
    first entry. The first key that the file gives as a number counts."""
    settings = {"width": "125%", "overlap": "0.1", "nozzle": "0.4,0.6", "density": "15%", "none": "nil"}
    tp = synth.toolpath_of(synth.GcodeWriter(settings=settings).text())
    assert setting(tp, "density") == pytest.approx(0.15) and setting(tp, "nozzle") == 0.4
    assert setting(tp, "width", percent_of=0.4) == pytest.approx(0.5)
    assert setting(tp, "overlap", percent_of=0.45) == 0.1
    assert setting(tp, "none", "missing") is None and setting(tp, "none", "density") == pytest.approx(0.15)


@pytest.mark.parametrize(
    ("h_mm", "layers"), [(0.0799999, 10), (0.08, 10), (0.0999999, 8), (0.1000001, 8), (0.12, 7), (0.28, 5), (0.4, 5)]
)
def test_shell_layers_of_a_thickness(h_mm: float, layers: int) -> None:
    """A top shell of at least 5 layers and 0.8 mm. OrcaSlicer writes a layer of 0.08 mm as 0.0799999: ten of them are as
    thick as asked."""
    tp = synth.toolpath_of(synth.GcodeWriter(settings={"top_shell_layers": 5, "top_shell_thickness": 0.8}).text())
    assert shell_layers(tp, "top", h_mm) == layers and shell_layers(tp, "bottom", h_mm) is None


def test_a_thick_first_layer_counts_for_the_shell() -> None:
    """At least 0.8 mm of solid bottom in layers of 0.12 mm takes 7 of them, and 6 when the first one has 0.25 mm."""
    settings = {"bottom_shell_layers": 5, "bottom_shell_thickness": 0.8}
    tp = synth.toolpath_of(synth.GcodeWriter(settings=settings).text())
    assert [shell_layers(tp, "bottom", 0.12, first) for first in (0.0, 0.1, 0.12, 0.25)] == [7, 7, 7, 6]

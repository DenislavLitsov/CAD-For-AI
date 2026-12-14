"""lib/gcode: statistics helpers, registration steps, fill reasons, coverage directions, seam distances,
stretches and voxels, tested on small hand-made inputs."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cad_for_ai.kernel.fixtures import get_fixture
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.toolpath import FEATURES, ToolpathModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import beads_of, rigid2d
from cad_for_ai.lib.gcode.bridges import unsupported
from cad_for_ai.lib.gcode.compare import _match_layers, retraction_count, seam_points, z_hop_count
from cad_for_ai.lib.gcode.coverage import Zone, cover_zone, load_direction
from cad_for_ai.lib.gcode.fill import _narrow
from cad_for_ai.lib.gcode.parse import parse_text
from cad_for_ai.lib.gcode.register import register
from cad_for_ai.lib.gcode.seams import point_triangle_distance
from cad_for_ai.lib.gcode.voxelize import footprint_ratio, voxelize_beads


def _tp(text: str) -> ToolpathModel:
    return parse_text("; filament_diameter = 1.75\n" + text).toolpath()


def _moved(tp: ToolpathModel, m: np.ndarray) -> ToolpathModel:
    cols = dict(tp.cols)
    for xk, yk in (("x0_mm", "y0_mm"), ("x1_mm", "y1_mm")):
        x, y = np.asarray(cols[xk]), np.asarray(cols[yk])
        cols[xk] = m[0, 0] * x + m[0, 1] * y + m[0, 3]
        cols[yk] = m[1, 0] * x + m[1, 1] * y + m[1, 3]
    return ToolpathModel(cols=cols, header=dict(tp.header), plate_transform=tp.plate_transform)


def test_retraction_blocks_and_z_hops() -> None:
    """A wipe followed by an E-only retract is one retraction; an unretract is none; a lift that comes back down
    before printing is a hop, a layer change (up, then printing) is not."""
    tp = _tp(
        "M83\n;LAYER_CHANGE\nG1 Z0.2\nG1 X10 E1\nG1 X12 E-0.2\nG1 E-0.6\nG1 Z0.6\nG1 X0\nG1 Z0.2\nG1 E0.8\n"
        "G1 X5 E0.5\n;LAYER_CHANGE\nG1 Z0.4\nG1 X0 E0.5\n"
    )
    assert retraction_count(tp) == 1
    assert z_hop_count(tp) == 1


def test_seam_points_are_outer_wall_run_starts() -> None:
    """The first point of every continuous path that prints outer wall, at the bead's mid-height."""
    tp = _tp(
        "M83\n;LAYER_CHANGE\n;HEIGHT:0.2\nG1 Z0.2\n;TYPE:Inner wall\nG1 X1 Y0\nG1 X5 E0.2\n;TYPE:Outer wall\n"
        "G1 X5 Y5 E0.2\nG1 X9 Y9 F9000\nG1 X9 Y1 E0.2\n"
    )
    pts, layers, _ = seam_points(tp)
    assert np.allclose(pts, [[1.0, 0.0, 0.1], [9.0, 9.0, 0.1]])
    assert layers.tolist() == [0, 0]


def test_layers_match_by_height() -> None:
    """Layers pair when their print heights agree within 1e-3 mm."""
    ia, ib = _match_layers(np.array([0.2, 0.4, 0.6]), np.array([0.4, 0.6005, 0.9]))
    assert list(zip(ia, ib)) == [(1, 0), (2, 1)]


def test_fft_alone_is_within_half_a_cell() -> None:
    """Without ICP the first-layer cross-correlation already finds a 1.234 mm x shift within half a raster cell
    (0.05 mm at 0.1 mm cells); the residual is then unknown (None)."""
    tp, _ = get_fixture("gcode_box", shift_x_mm=1.234)
    box, _ = get_fixture("box", x_mm=20, y_mm=20, z_mm=2)
    reg = register(tp, box, icp=False, pitch_mm=0.1)
    assert reg.offset_mm[0] == pytest.approx(1.234, abs=0.05) and reg.residual_mm is None and reg.method == "fft"


@settings(max_examples=8, deadline=None)
@given(
    dx=st.floats(-3.0, 3.0),
    dy=st.floats(-3.0, 3.0),
    turn=st.floats(-10.0, 10.0),
)
def test_registration_recovers_rigid_motions(dx: float, dy: float, turn: float) -> None:
    """Metamorphic: the box print moved by a turn about the planned centre and a shift comes back as that turn and
    the centre's shift (0.01 deg, 0.02 mm), with the walls still w/2 inside the outline (residual < 0.01)."""
    tp, _ = get_fixture("gcode_box")
    box, _ = get_fixture("box", x_mm=20, y_mm=20, z_mm=2)
    m = rigid2d(math.radians(turn), dx, dy, about=(110.0, 110.0))
    reg = register(_moved(tp, m), box)
    assert reg.rotation_deg == pytest.approx(turn, abs=0.01)
    assert reg.offset_mm == pytest.approx([dx, dy], abs=0.02)
    assert reg.residual_mm is not None and reg.residual_mm < 0.01


def test_narrow_sections() -> None:
    """A 0.8 mm rib is narrower than two 0.45 mm lines (opening it by one line loses all of it); a 2 mm rib is
    not (the mitred opening restores a rectangle)."""
    assert _narrow(m3d.CrossSection.square((0.8, 10.0)), 0.45)
    assert not _narrow(m3d.CrossSection.square((2.0, 10.0)), 0.45)


def test_load_directions() -> None:
    """Tokens, vectors and lists become unit vectors; zero or malformed values are None."""
    assert load_direction("+y").tolist() == [0.0, 1.0, 0.0]
    assert load_direction((3.0, 4.0, 0.0)).tolist() == pytest.approx([0.6, 0.8, 0.0])
    assert load_direction([0, 0, 0]) is None and load_direction("sideways") is None and load_direction(None) is None


def test_cover_zone_along_and_vertical_load() -> None:
    """A serpentine of n = 10 lines along x, 3.55 mm long and 3.55 / 9 apart, in a 4 x 4 zone: along x is the
    lines' share of the path, 10 x 3.55 / (10 x 3.55 + 9 x 3.55 / 9) = 10 / 11; along y the connectors' 1 / 11; a
    vertical load gives no along ratio (layer lines cannot follow it), and the zone prints full."""
    g = synth.GcodeWriter()
    g.layer(0.2, 0.2)
    hatch = synth.hatch_rect(-1.775, -1.775, 1.775, 1.775, synth.spacing(0.45, 0.2), "x")
    assert len(hatch) == 20
    g.path(hatch, "solid_infill", 0.45, 0.2)
    beads = beads_of(synth.toolpath_of(g.text()))
    mesh = MeshModel.from_manifold(m3d.Manifold.cube((4.0, 4.0, 0.2)).translate((-2, -2, 0)), feature="zone")
    zone = m3d.Manifold.cube((4.0, 4.0, 0.2)).translate((-2, -2, 0))
    for d, want in (((1, 0, 0), 10 / 11), ((0, 1, 0), 1 / 11)):
        res = cover_zone(Zone("z", volume=zone, load_dir=np.array(d, float)), beads, mesh, 30.0)
        assert res.along_min_ratio == pytest.approx(want, abs=0.01)
    vertical = cover_zone(Zone("z", volume=zone, load_dir=np.array([0.0, 0.0, 1.0])), beads, mesh, 30.0)
    assert vertical.along_min_ratio is None and vertical.fill_min_ratio == pytest.approx(1.0, abs=0.02)


def test_point_triangle_distance_against_sampling() -> None:
    """Exact point-triangle distances agree with dense barycentric sampling (to the sampling's 1e-3 mm) for points
    in every closest-feature region (face, edges, vertices)."""
    rng = np.random.default_rng(5)
    a, b, c = np.array([0.0, 0, 0]), np.array([4.0, 0, 0]), np.array([1.0, 3.0, 0])
    pts = rng.uniform(-3, 7, size=(60, 3))
    exact = point_triangle_distance(pts, np.tile(a, (60, 1)), np.tile(b, (60, 1)), np.tile(c, (60, 1)))
    u, v = np.meshgrid(np.linspace(0, 1, 801), np.linspace(0, 1, 801))
    keep = u + v <= 1
    samples = a + u[keep, None] * (b - a) + v[keep, None] * (c - a)
    from scipy.spatial import cKDTree

    near, _ = cKDTree(samples).query(pts)
    assert np.all(near - exact >= -1e-9) and np.all(near - exact <= 5e-3)


def test_unsupported_stretch_lengths() -> None:
    """Over a 2 mm strip of beads (layer 0), a line from x -3 to 6 on layer 1 is carried within 0.3375 mm of the
    strip's lines (x 0.225 .. 1.775): two free stretches, 3 - 0.1125 = 2.8875 and 6 - 2.1125 = 3.8875 mm."""
    g = synth.GcodeWriter()
    g.layer(0.2, 0.2)
    g.path(synth.hatch_rect(0.225, 0.225, 1.775, 4.775, synth.spacing(0.45, 0.2), "y"), "bottom", 0.45, 0.2)
    g.layer(0.4, 0.2)
    g.path([(-3.0, 2.5), (6.0, 2.5)], "outer_wall", 0.45, 0.2)
    tp = synth.toolpath_of(g.text())
    ext = (tp.cols["kind"] == 1) & (tp.cols["layer"] >= 0)
    found = unsupported(beads_of(tp), beads_of(tp, ext))
    lengths = sorted(s.length_mm for s in found)
    assert lengths == pytest.approx([3.0 - 0.1125, 6.0 - 2.1125], abs=0.1)
    assert not any(s.anchored for s in found)


def test_voxel_footprint_and_bins() -> None:
    """A 10 mm square loop (one layer, 0.02 mm voxels: slices at u = -0.09, -0.07, ..., 0.09 from the bead's
    middle, half width hw(u) of the stadium): each slice holds the band between the squares 10 +- 2 hw (outer
    corners rounded: minus (4 - pi) hw^2) and its footprint the whole outer square, so the footprint ratio is
    sum(outer - inner) / sum(outer) over the slices (raster within 2 %); x-runs are bin 0, y-runs bin 6."""
    from cad_for_ai.lib.gcode.beads import half_width_at

    tp, _ = get_fixture("gcode_square_loop", side_mm=10, layers=1)
    vox = voxelize_beads(beads_of(tp), 0.02)
    hw = half_width_at(0.45, 0.2, np.linspace(-0.09, 0.09, 10))
    outer = (10 + 2 * hw) ** 2 - (4 - math.pi) * hw**2
    inner = (10 - 2 * hw) ** 2
    assert footprint_ratio(vox) == pytest.approx(float((outer - inner).sum() / outer.sum()), rel=0.02)
    assert set(np.unique(vox.dir_bin[vox.occ]).tolist()) == {0, 6}
    assert FEATURES.index("outer_wall") in set(beads_of(tp).feature.tolist())


def test_wall_faces_near_measures_in_the_layer_plane() -> None:
    """Seams map to the faces whose section outline at their height passes within near_mm in the layer plane: on the
    20 x 20 x 2 box a point 0.225 mm inside side +x at mid-height maps to that side only; a corner point 0.1 mm
    under the top maps to both sides at the corner and not to the top (0.1 mm away in 3D, but the top lies in no
    layer plane); the centre is 10 mm from every wall and maps to nothing."""
    from cad_for_ai.lib.gcode.seams import face_name, wall_faces_near

    box, _ = get_fixture("box", x_mm=20, y_mm=20, z_mm=2)
    pts = np.array([[9.775, 0.0, 1.0], [9.775, 9.775, 1.9], [0.0, 0.0, 1.0]])
    near = wall_faces_near(pts, box, 0.25)
    names = [sorted(face_name(box, lab) for lab in labs) for labs in near]
    assert names == [["box.side[+x]"], ["box.side[+x]", "box.side[+y]"], []]

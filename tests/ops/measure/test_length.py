"""measure.length acceptance (ARCHITECTURE.md 8.9): a circle r 10 is 62.832 long, a helix r 5 pitch 2 of 3 turns
94.439 (B-rep), face perimeters (outer and hole boundaries, seams left out) and closed sketch profiles."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.measure import length as _length  # noqa: F401 - registers measure.length
from cad_for_ai.testing import approx, call, fixture_model, polygon


def test_circle_entity_and_edge() -> None:
    """A sketch circle r 10: 2 pi 10 = 62.832 exactly (arcs are not chords); a mesh rim r 5 is the n-gon's
    perimeter 2 n r sin(pi / n) (polygon-exact)."""
    from cad_for_ai.kernel.sketch import SketchModel

    cad_for_ai.save(SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 10}]), "ring")
    res = call("measure.length", entity="ring::e0")
    assert res.data["length_mm"] == approx(20 * math.pi) and round(res.data["length_mm"], 3) == 62.832
    model, exact = fixture_model("cylinder")
    n = int(exact["segments"])
    cad_for_ai.save(model, "cyl")
    rim = call("measure.length", entity="cyl::cylinder.top^cylinder.wall")
    assert rim.data["length_mm"] == approx(polygon(n).perimeter_mm(5.0))


@pytest.mark.brep
def test_circle_edge_brep() -> None:
    """A B-rep cylinder r 10: each circular edge is 62.832 (BRepGProp, exact)."""
    res = call("measure.length", entity="fixture:cylinder:kernel=brep,r_mm=10::edge(type=circle,max=z)")
    assert res.data["length_mm"] == approx(20 * math.pi) and res.method == "exact_brep"


@pytest.mark.brep
def test_helix_brep() -> None:
    """A helix r 5, pitch 2, 3 turns (height 6): each turn is sqrt((2 pi r)^2 + p^2) long, total
    3 sqrt((10 pi)^2 + 4) = 94.439."""
    from build123d import Helix

    cad_for_ai.save(Helix(pitch=2, height=6, radius=5), "coil")
    res = call("measure.length", entity="coil::edges(all)")
    assert res.data["length_mm"] == approx(3 * math.sqrt((10 * math.pi) ** 2 + 4), rel=1e-9)
    assert round(res.data["length_mm"], 3) == 94.439


def test_face_perimeters() -> None:
    """Mesh: the plate with 4 holes d5 (80 x 20 top): outer 2 (80 + 20) = 200, holes 4 n-gon perimeters; the cube's
    top 40; a body has no length (E_PARAM_TYPE)."""
    model, exact = fixture_model("plate_holes")
    n = int(exact["segments"])
    cad_for_ai.save(model, "plate")
    res = call("measure.length", entity="plate::plate.top")
    assert res.data["outer_mm"] == approx(200.0)
    assert res.data["inner_mm"] == approx(4 * polygon(n).perimeter_mm(2.5))
    assert res.data["perimeter_mm"] == approx(res.data["outer_mm"] + res.data["inner_mm"])
    assert call("measure.length", entity="fixture:cube::cube.top").data["length_mm"] == approx(40.0)
    with pytest.raises(CadError) as info:
        call("measure.length", entity="fixture:cube")
    assert info.value.code == "E_PARAM_TYPE"


@pytest.mark.brep
def test_face_perimeters_brep() -> None:
    """Bracket plate.end: outer = 2 (56 + 36) + 4 quarter circles r 2 = 184 + 4 pi, hole 10 pi; the hole wall's
    boundary is its two rims 2 x 10 pi (the seam left out)."""
    res = call("measure.length", entity="fixture:bracket::plate.end")
    assert res.data["outer_mm"] == approx(184 + 4 * math.pi) and res.data["inner_mm"] == approx(10 * math.pi)
    wall = call("measure.length", entity="fixture:bracket::hole.wall[0]")
    assert wall.data["perimeter_mm"] == approx(20 * math.pi) and wall.data["inner_mm"] == 0


def test_sketch_profile_with_hole() -> None:
    """Sketch: a 20 x 10 rectangle of four lines and a circle r 2 inside: length of all entities 60 + 4 pi;
    the profile's outer 60, hole 4 pi."""
    from cad_for_ai.kernel.sketch import SketchModel

    ents = [
        {"id": "e0", "type": "line", "p0": [0, 0], "p1": [20, 0]},
        {"id": "e1", "type": "line", "p0": [20, 0], "p1": [20, 10]},
        {"id": "e2", "type": "line", "p0": [20, 10], "p1": [0, 10]},
        {"id": "e3", "type": "line", "p0": [0, 10], "p1": [0, 0]},
        {"id": "e4", "type": "circle", "c": [10, 5], "r": 2},
    ]
    cad_for_ai.save(SketchModel(entities=ents), "plate2d")
    res = call("measure.length", entity="plate2d")
    assert res.data["length_mm"] == approx(60 + 4 * math.pi)
    assert res.data["outer_mm"] == approx(60.0) and res.data["inner_mm"] == approx(4 * math.pi)
    assert res.method == "analytic"
    line = call("measure.length", entity="plate2d::e0+e1")
    assert line.data["length_mm"] == approx(30.0)


@pytest.mark.brep
def test_tessellated_perimeter_band() -> None:
    """A coarse tessellation (0.05 mm, 30 deg) of a B-rep cylinder r 20 h 10: the wall's two rims are inscribed
    polygons whose sides have sagitta <= s = 0.05 mm; a circle loses about 2 pi s / 3 = 0.105 mm per rim, 0.21 for
    the wall, more than the chord tolerance alone. The declared abs_mm grows with the number of curves measured
    ((2 pi / 3) x 0.05 x 2 = 0.209) and covers the gap to the exact 2 x 2 pi 20 = 251.327."""
    from build123d import Cylinder

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.convert import to_mesh

    mesh = to_mesh(BrepModel.from_shape(Cylinder(20, 10), feature="can"), tol_mm=0.05, angle_deg=30.0)
    cad_for_ai.save(mesh, "can")
    res = call("measure.length", entity="can::faces(type=cyl)")
    exact = 2 * 2 * math.pi * 20
    assert res.method == "tess" and res.accuracy["abs_mm"] == approx(2 * math.pi / 3 * 0.05 * 2)
    assert abs(res.data["perimeter_mm"] - exact) <= res.accuracy["abs_mm"]
    assert exact - res.data["perimeter_mm"] > 0.05  # the chord tolerance alone would not bound it

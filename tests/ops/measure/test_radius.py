"""measure.radius acceptance (ARCHITECTURE.md 8.9): the bracket's d10 hole reads 5.000 (B-rep), mesh fits are
polygon-exact (vertices lie on the true surface), circular edges, spheres, cones and sketch arcs."""

from __future__ import annotations

import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.measure import radius as _radius  # noqa: F401 - registers measure.radius
from cad_for_ai.testing import approx, call, envelope


@pytest.mark.brep
def test_bracket_hole() -> None:
    """fixture:bracket hole.wall[0]: a d10 through hole at (15, 0): radius 5.000, diameter 10, centre on the axis at
    the wall's centroid height (15, 0, 4), axis +z, kind cyl, exact (no fit)."""
    res = call("measure.radius", entity="fixture:bracket::hole.wall[0]")
    assert res.data["radius_mm"] == approx(5.0, abs=1e-9) and res.data["diameter_mm"] == approx(10.0, abs=1e-9)
    assert res.data["center_mm"] == approx([15.0, 0.0, 4.0], abs=1e-9)
    assert res.data["axis"] == approx([0.0, 0.0, 1.0], abs=1e-12) and res.data["kind"] == "cyl"
    assert "fit_rms_mm" not in res.data and res.method == "exact_brep"
    rim = call("measure.radius", entity="fixture:bracket::hole.wall[0]^plate.end")
    assert rim.data["radius_mm"] == approx(5.0) and rim.data["kind"] == "circle"
    assert rim.data["center_mm"] == approx([15.0, 0.0, 8.0], abs=1e-9)
    blend = call("measure.radius", entity="fixture:bracket::face(type=cyl,r<3,x>0,y>0)")
    assert blend.data["radius_mm"] == approx(2.0, abs=1e-9)


def test_mesh_fits_polygon_exact() -> None:
    """Mesh walls are n-gons whose vertices lie on the circle: the cylinder fit gives r 5 for fixture:cylinder and
    d 5 for the plate's holes (fit rms ~ 0); a UV sphere's vertices lie on the sphere: r 10, centre (0, 0, 10)."""
    res = call("measure.radius", entity="fixture:cylinder::cylinder.wall")
    assert res.data["radius_mm"] == approx(5.0) and res.data["fit_rms_mm"] < 1e-9 and res.data["kind"] == "cyl"
    assert res.method == "exact_mesh"
    assert call("measure.radius", entity="fixture:plate_holes::hole.wall[2]").data["diameter_mm"] == approx(5.0)
    ball = call("measure.radius", entity="fixture:sphere::sphere.surface")
    assert ball.data["radius_mm"] == approx(10.0) and ball.data["center_mm"] == approx([0, 0, 10], abs=1e-9)
    assert "axis" not in ball.data and ball.data["kind"] == "sphere"


def test_edges_spheres_and_sketch() -> None:
    """A mesh rim (circle fit through its polyline) r 5; a sketch arc r 3 centred (2, 1) on a plane at z = 7: exact;
    the chamfer cone (a frustum from r0 = 5 at z = 0 to R = 10 at z = 5) at its area centroid's height
    z = h (r0 + 2 R) / (3 (r0 + R)) = 25 / 9: r = r0 + (R - r0) z / h = 5 + 25 / 9 = 7.7778 (the mesh's trapezoid
    facets have the same centroid height and their vertices lie on the cone)."""
    rim = call("measure.radius", entity="fixture:cylinder::cylinder.top^cylinder.wall")
    assert rim.data["radius_mm"] == approx(5.0) and rim.data["kind"] == "circle"
    from cad_for_ai.kernel.sketch import SketchModel

    ents = [{"id": "e0", "type": "arc", "c": [2, 1], "r": 3, "a0_deg": 0, "a1_deg": 120}]
    cad_for_ai.save(SketchModel(entities=ents, plane=((0.0, 0.0, 7.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))), "arcs")
    arc = call("measure.radius", entity="arcs::e0")
    assert arc.data["radius_mm"] == approx(3.0) and arc.data["center_mm"] == approx([2.0, 1.0, 7.0])
    assert arc.data["kind"] == "arc" and arc.method == "analytic"
    cone = call("measure.radius", entity="fixture:chamfer_block::chamfer_block.chamfer")
    assert cone.data["kind"] == "cone" and cone.data["radius_mm"] == approx(5.0 + 25.0 / 9.0)
    assert cone.data["center_mm"][2] == approx(25.0 / 9.0)
    env = envelope("measure.radius", entity="fixture:cylinder::cylinder.wall")
    assert env["summary"].startswith("cyl r 5 mm (d 10 mm)")


def test_no_radius_is_an_error() -> None:
    """A planar face, a straight edge, a point: E_PARAM_TYPE; several faces: E_REF_AMBIGUOUS."""
    for ref, code in (
        ("fixture:cube::cube.top", "E_PARAM_TYPE"),
        ("fixture:cube::cube.side[+x]^cube.top", "E_PARAM_TYPE"),
        ("point(1,2,3)", "E_PARAM_TYPE"),
        ("fixture:plate_holes::faces(type=cyl)", "E_REF_AMBIGUOUS"),
    ):
        with pytest.raises(CadError) as info:
            call("measure.radius", entity=ref)
        assert info.value.code == code and info.value.param == "entity"


def test_ambiguous_selection_lists_candidates() -> None:
    """A selector matching the 4 holes of plate_holes is E_REF_AMBIGUOUS naming param entity, with the candidate
    rows of section 4.8 (ref, type, area, centroid; at most 5) so the next call can pick one."""
    with pytest.raises(CadError) as info:
        call("measure.radius", entity="fixture:plate_holes::faces(type=cyl)")
    err = info.value
    assert err.code == "E_REF_AMBIGUOUS" and err.param == "entity" and len(err.candidates) == 4
    assert {row["ref"] for row in err.candidates} == {f"hole.wall[{k}]" for k in range(4)}
    assert all(row["type"] == "cyl" and "area_mm2" in row and "centroid_mm" in row for row in err.candidates)

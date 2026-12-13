"""measure.area acceptance (ARCHITECTURE.md 8.9): a B-rep sphere r 10 has 1256.637 mm2, faces, bodies and sketch
profiles, polygon-exact meshes and projected (shadow) areas."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.ops.measure import area as _area  # noqa: F401 - registers measure.area
from cad_for_ai.testing import approx, call, fixture_model


@pytest.mark.brep
def test_sphere_brep_area() -> None:
    """Sphere r 10 (B-rep): 4 pi r^2 = 1256.637 (BRepGProp, exact); its shadow along +z is pi r^2 within the
    declared tessellation bound of the shadow's outline."""
    res = call("measure.area", target="fixture:sphere:kernel=brep")
    assert res.data["area_mm2"] == approx(400 * math.pi) and round(res.data["area_mm2"], 3) == 1256.637
    shadow = call("measure.area", target="fixture:sphere:kernel=brep", projected="+z")
    assert shadow.data["projected_area_mm2"] == approx(100 * math.pi, abs=shadow.accuracy["projected_area_mm2"])
    face = call("measure.area", target="fixture:bracket::plate.end", projected=[0, 0, 1])
    assert face.data["projected_area_mm2"] == approx(2400 - 4 * (4 - math.pi) - 25 * math.pi)


def test_cube_faces_and_projection() -> None:
    """10 mm cube: top 100, whole 600; its shadow along +z is 100, along (1, 1, 0) a 10 sqrt 2 x 10 rectangle
    = 141.421 (the union of the projected faces: overlapping faces count once)."""
    assert call("measure.area", target="fixture:cube::cube.top").data["area_mm2"] == approx(100.0)
    res = call("measure.area", target="fixture:cube", projected="+z")
    assert res.data["area_mm2"] == approx(600.0) and res.data["projected_area_mm2"] == approx(100.0)
    diag = call("measure.area", target="fixture:cube", projected=[1, 1, 0])
    assert diag.data["projected_area_mm2"] == approx(100 * math.sqrt(2))
    tilted = call("measure.area", target="fixture:cube::cube.top", projected=[0, 1, 1])
    assert tilted.data["projected_area_mm2"] == approx(100 / math.sqrt(2))


def test_sketch_profile_exact() -> None:
    """Sketch profiles are exact: a circle r 5 is 25 pi (not its polygon); a 20 x 10 rectangle with a circle r 2
    hole 200 - 4 pi; projected along a direction 45 deg off the sketch normal: area x cos 45."""
    from cad_for_ai.kernel.sketch import SketchModel

    cad_for_ai.save(SketchModel(entities=[{"id": "e0", "type": "circle", "c": [3, 4], "r": 5}]), "disk")
    res = call("measure.area", target="disk")
    assert res.data["area_mm2"] == approx(25 * math.pi) and res.method == "analytic"
    ents = [
        {"id": "e0", "type": "polyline", "pts": [[0, 0], [20, 0], [20, 10], [0, 10]], "closed": True},
        {"id": "e1", "type": "circle", "c": [10, 5], "r": 2},
    ]
    cad_for_ai.save(SketchModel(entities=ents), "holed")
    holed = call("measure.area", target="holed", projected=[0, 1, 1])
    assert holed.data["area_mm2"] == approx(200 - 4 * math.pi)
    assert holed.data["projected_area_mm2"] == approx((200 - 4 * math.pi) / math.sqrt(2))


def test_mesh_sphere_polygon_exact() -> None:
    """The UV sphere fixture's area is the discrete revolution formula (its `exact` value), not 4 pi r^2."""
    model, exact = fixture_model("sphere")
    cad_for_ai.save(model, "uv")
    res = call("measure.area", target="uv")
    assert res.data["area_mm2"] == approx(exact["area_mm2"]) and res.method == "exact_mesh"
    assert res.data["area_mm2"] < 400 * math.pi

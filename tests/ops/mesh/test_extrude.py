"""Acceptance tests of mesh.extrude (section 8.5): orientation-proof profiles, roles, polygon-exact volumes, planes."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import approx, call, fixture_model, polygon


def _square(points: list[list[float]]) -> SketchModel:
    return SketchModel(entities=[{"id": "e0", "type": "polyline", "pts": points, "closed": True}])


def test_clockwise_profile_extrudes_like_counter_clockwise() -> None:
    """Regression of appendix A: a clockwise 10 x 10 outline extruded 10 gives V = 10 x 10 x 10 = 1000.000, the same
    as the counter-clockwise outline (sections are built even-odd, never with the positive fill rule)."""
    cw = call("mesh.extrude", profile=_square([[0, 0], [0, 10], [10, 10], [10, 0]]), height_mm=10)
    ccw = call("mesh.extrude", profile=_square([[0, 0], [10, 0], [10, 10], [0, 10]]), height_mm=10)
    assert cw.data["volume_mm3"] == approx(1000.0)
    assert ccw.data["volume_mm3"] == approx(1000.0)


def test_roles_and_hole_volume() -> None:
    """A 10 x 10 rectangle (lines e0..e3) with a circle hole e4 r 2 extruded 5: the hole is the inscribed n-gon with
    n = ceil(360 / (2 acos(1 - tol/r))) = 32 at tol 0.01, so V = (100 - 16 r^2 sin(2 pi/32)) x 5; faces start (z = 0,
    facing -z), end (z = 5), side[e0] .. side[e3] (planes of 10 x 5 = 50 mm2) and side[e4] (the hole wall)."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=10, hole_r_mm=2)
    res = call("mesh.extrude", profile=profile, height_mm=5, feature="ext")
    assert res.data["volume_mm3"] == approx((100 - polygon(32).area_mm2(2)) * 5)
    model = res.models["out"]
    assert model.names.names() == [
        "ext.end",
        "ext.side[e0]",
        "ext.side[e1]",
        "ext.side[e2]",
        "ext.side[e3]",
        "ext.side[e4]",
        "ext.start",
    ]
    start = model.face_props(model.names.ids("ext.start")[0])
    assert start.normal == (0.0, 0.0, -1.0) and start.centroid_mm[2] == 0.0
    for k in range(4):
        side = model.face_props(model.names.ids(f"ext.side[e{k}]")[0])
        assert side.type == "plane" and side.area_mm2 == approx(50.0)
    hole = model.face_props(model.names.ids("ext.side[e4]")[0])
    assert hole.type == "cyl" and hole.convex is False and hole.radius_mm == approx(2.0)


def test_scaled_top_is_a_pyramid_frustum() -> None:
    """scale_top (0.5, 0.5) on a 10 x 10 square extruded 10: a frustum of a pyramid, V = h/3 (A1 + A2 + sqrt(A1 A2))
    = 10/3 (100 + 25 + 50) = 583.333; scale (0, 0) gives a pyramid h A / 3 = 333.333 without an end face; scale
    (0, 1) gives a wedge, A h / 2 = 500, whose top is a line, so it has no end face either."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=10)
    res = call("mesh.extrude", profile=profile, height_mm=10, scale_top=[0.5, 0.5])
    assert res.data["volume_mm3"] == approx(1750.0 / 3.0)
    res = call("mesh.extrude", profile=profile, height_mm=10, scale_top=[0, 0], feature="pyr")
    assert res.data["volume_mm3"] == approx(1000.0 / 3.0)
    assert "pyr.end" not in res.models["out"].names.names()
    res = call("mesh.extrude", profile=profile, height_mm=10, scale_top=[0, 1], feature="w")
    assert res.data["volume_mm3"] == approx(500.0)  # a wedge: the section shrinks linearly in x, V = A h / 2
    out = res.models["out"]
    assert "w.end" not in out.names.names()  # its top is a line: no zero-area end face (the review found one)
    assert all(out.face_props(out.names.ids(n)[0]).area_mm2 > 1.0 for n in out.names.names())


def test_twist_keeps_the_section() -> None:
    """A twist turns the top section by twist_deg about the sketch normal: a 10 x 10 square at the origin twisted 90
    deg has its top corners at (0, 0), (0, 10), (-10, 10), (-10, 0). Every horizontal section of the ideal twisted
    prism is the square, so V = A h = 1000; the triangulated sides stay within accuracy.abs_mm of the ruled surface,
    so |V - 1000| <= perimeter x h x abs_mm = 40 x 10 x abs_mm, with abs_mm <= 0.011 (tess_tol_mm 0.01 plus the
    helix chord)."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=10)
    res = call("mesh.extrude", profile=profile, height_mm=10, twist_deg=90)
    model = res.models["out"]
    verts, _, _ = model.arrays()
    top = {(round(float(x), 6) + 0.0, round(float(y), 6) + 0.0) for x, y, z in verts if abs(z - 10) < 1e-9}
    assert top == {(0.0, 0.0), (0.0, 10.0), (-10.0, 10.0), (-10.0, 0.0)}
    assert res.accuracy["abs_mm"] <= 0.011
    assert abs(res.data["volume_mm3"] - 1000.0) <= 40 * 10 * res.accuracy["abs_mm"]


def test_sketch_plane_and_flat_profiles() -> None:
    """A sketch on plane xz (normal -y) extrudes toward -y: bbox y in [-3, 0]; a flat model's CUT layer extrudes like
    the sketch: 10 x 10 x 3 = 300."""
    xz, _ = fixture_model("mesh_profile", x_mm=10, y_mm=10, plane="xz")
    model = call("mesh.extrude", profile=xz, height_mm=3).models["out"]
    lo, hi = model.bbox()
    assert lo[1] == approx(-3.0) and hi[1] == approx(0.0, abs=1e-12) and hi[2] == approx(10.0)
    flat, exact = fixture_model("mesh_profile", kernel="flat", x_mm=10, y_mm=10)
    assert call("mesh.extrude", profile=flat, height_mm=3).data["volume_mm3"] == approx(exact["area_mm2"] * 3)


def test_open_profile_is_rejected() -> None:
    """An open polyline encloses nothing: E_GEOM_EMPTY naming the open chain."""
    sk = SketchModel(entities=[{"id": "e0", "type": "polyline", "pts": [[0, 0], [10, 0], [10, 10]], "closed": False}])
    with pytest.raises(CadError) as info:
        call("mesh.extrude", profile=sk, height_mm=5)
    assert info.value.code == "E_GEOM_EMPTY" and "e0" in info.value.msg
    assert math.isfinite(1.0)


def test_size_guard() -> None:
    """Negative control: a 10 mm square (4 profile points) with 10^6 divisions would make 2 x (10^6 + 1) x 4 + 8 =
    8e6 triangles, over settings.max_tris (5e6): E_TOO_LARGE on divisions before building, with a retry that fits
    (2 x (d + 1) x 4 + 8 <= 5e6)."""
    with pytest.raises(CadError) as info:
        call("mesh.extrude", profile="fixture:mesh_profile:x_mm=10,y_mm=10", height_mm=10, divisions=1_000_000)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "divisions"
    d = info.value.retry["divisions"]
    assert 0 < d and 2 * (d + 1) * 4 + 8 <= 5_000_000


def test_sides_are_named_by_edge_keys() -> None:
    """Entities carrying a sketch edge key name their sides by it, as part.extrude does (sketch.rect keys its lines
    n e s w): the 10 x 10 rectangle's lines keyed s e n w give side[s] side[e] side[n] side[w], each a 10 x 2 =
    20 mm2 plane, side[n] facing +y; the unkeyed hole keeps its id, side[e4]."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=10, hole_r_mm=2)
    keys = {"e0": "s", "e1": "e", "e2": "n", "e3": "w"}
    keyed = profile.evolve(entities=[dict(e, key=keys[e["id"]]) if e["id"] in keys else e for e in profile.entities])
    model = call("mesh.extrude", profile=keyed, height_mm=2, feature="plate").models["out"]
    sides = {"plate.side[s]", "plate.side[e]", "plate.side[n]", "plate.side[w]", "plate.side[e4]"}
    assert set(model.names.names()) == sides | {"plate.start", "plate.end"}
    north = model.face_props(model.names.ids("plate.side[n]")[0])
    assert north.type == "plane" and north.area_mm2 == approx(20.0) and north.normal == approx((0.0, 1.0, 0.0))

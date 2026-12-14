"""Acceptance tests of mesh.revolve (section 8.5): Pappus on the inscribed polygon, caps, axis rules."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import approx, call, fixture_model


def test_pappus_ring_is_polygon_exact() -> None:
    """The rectangle r 10..20, z 0..5 on plane xz turned 360 deg about z: Int_P r dA = 15 x 50, so V = n sin(2 pi/n)
    x 750 with n = 100 (sagitta rule on r 20 at 0.01 mm), within 0.07 % of Pappus 2 pi 15 x 50 = 4712.389; one face
    per profile entity (face[e0] .. face[e3]); the ring is centred on the z axis."""
    profile, exact = fixture_model("mesh_profile", x_mm=10, y_mm=5, u0_mm=10, plane="xz")
    res = call("mesh.revolve", profile=profile, feature="rev")
    assert res.data["volume_mm3"] == approx(100 * math.sin(2 * math.pi / 100) * 750.0)
    assert res.data["volume_mm3"] == approx(exact["revolved_mm3"], rel=7e-4)
    model = res.models["out"]
    assert model.names.names() == ["rev.face[e0]", "rev.face[e1]", "rev.face[e2]", "rev.face[e3]"]
    lo, hi = model.bbox()
    assert lo == approx((-20.0, -20.0, 0.0), abs=1e-9) and hi == approx((20.0, 20.0, 5.0), abs=1e-9)
    outer = model.face_props(model.names.ids("rev.face[e1]")[0])
    assert outer.type == "cyl" and outer.convex is True and outer.radius_mm == approx(20.0)


def test_partial_turn_has_caps() -> None:
    """A 90 deg turn uses ceil(100 x 90/360) = 25 steps of 3.6 deg: V = 25 sin(3.6 deg) x 750, with start and end caps
    of the profile's area 50 each."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=5, u0_mm=10, plane="xz")
    res = call("mesh.revolve", profile=profile, angle_deg=90, feature="rev")
    assert res.data["volume_mm3"] == approx(25 * math.sin(math.radians(3.6)) * 750.0)
    model = res.models["out"]
    for cap in ("rev.start", "rev.end"):
        props = model.face_props(model.names.ids(cap)[0])
        assert props.type == "plane" and props.area_mm2 == approx(50.0)


def test_profile_on_the_negative_side_and_axis_errors() -> None:
    """A profile at u <= 0 turns like its mirror image (same ring volume); one crossing the axis is E_PARAM_RANGE;
    angle 0 is E_PARAM_RANGE."""
    plane = ((0, 0, 0), (1, 0, 0), (0, -1, 0))
    neg = SketchModel(
        plane=plane,
        entities=[{"id": "e0", "type": "polyline", "pts": [[-20, 0], [-10, 0], [-10, 5], [-20, 5]], "closed": True}],
    )
    res = call("mesh.revolve", profile=neg)
    assert res.data["volume_mm3"] == approx(100 * math.sin(2 * math.pi / 100) * 750.0)
    cross = SketchModel(
        plane=plane,
        entities=[{"id": "e0", "type": "polyline", "pts": [[-5, 0], [5, 0], [5, 5], [-5, 5]], "closed": True}],
    )
    with pytest.raises(CadError) as info:
        call("mesh.revolve", profile=cross)
    assert info.value.code == "E_PARAM_RANGE"
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=5, u0_mm=10, plane="xz")
    with pytest.raises(CadError) as info:
        call("mesh.revolve", profile=profile, angle_deg=0)
    assert info.value.code == "E_PARAM_RANGE"


def test_profile_touching_the_axis_closes() -> None:
    """A rectangle 0..10 x 0..20 on the axis turned 360 deg with 64 segments is the 64-gon cylinder:
    V = 32 x 100 sin(2 pi/64) x 20, a single closed body."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=20, plane="xz")
    res = call("mesh.revolve", profile=profile, segments=64)
    assert res.data["volume_mm3"] == approx(32 * 100 * math.sin(2 * math.pi / 64) * 20)
    assert res.models["out"].bodies() == 1


def test_size_guard() -> None:
    """Negative control: the 10 x 5 rectangle (4 profile points) turned in 10^7 segments would make about 2 x 10^7 x
    4 = 8e7 triangles, over settings.max_tris (5e6): E_TOO_LARGE on segments before building, with a retry that fits
    (2 (n + 1) 4 <= 5e6)."""
    with pytest.raises(CadError) as info:
        call("mesh.revolve", profile="fixture:mesh_profile:x_mm=10,y_mm=5,u0_mm=10,plane=xz", segments=10_000_000)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "segments"
    n = info.value.retry["segments"]
    assert 3 <= n and 2 * (n + 1) * 4 <= 5_000_000


def test_faces_are_named_by_edge_keys() -> None:
    """Keyed entities name the surfaces they sweep, as part.revolve does: the ring profile r 10..20, z 0..5 with
    its lines keyed bottom, out, top, in gives face[bottom] face[in] face[out] face[top]; face[out] is the r = 20
    cylinder."""
    profile, _ = fixture_model("mesh_profile", x_mm=10, y_mm=5, u0_mm=10, plane="xz")
    keys = {"e0": "bottom", "e1": "out", "e2": "top", "e3": "in"}
    keyed = profile.evolve(entities=[dict(e, key=keys[e["id"]]) for e in profile.entities])
    model = call("mesh.revolve", profile=keyed, feature="rev").models["out"]
    assert model.names.names() == ["rev.face[bottom]", "rev.face[in]", "rev.face[out]", "rev.face[top]"]
    outer = model.face_props(model.names.ids("rev.face[out]")[0])
    assert outer.type == "cyl" and outer.radius_mm == approx(20.0)

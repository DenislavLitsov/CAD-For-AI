"""Cross-check catalogue dimensions against solids, section properties and independent formulas."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


@pytest.mark.parametrize(
    ("shaft", "b", "h", "depth"),
    [(6, 2, 2, 1.2), (17, 5, 5, 3), (17.01, 6, 6, 3.5), (22, 6, 6, 3.5), (25, 8, 7, 4), (40, 12, 8, 5)],
)
def test_key(shaft, b, h, depth):
    result = call("std.key", shaft_d_mm=shaft, standard="DIN 6885-A")
    data = result.data
    assert (data["b_mm"], data["h_mm"], data["t1_mm"]) == (b, h, depth)
    length = data["length_mm"]
    model = result.models["out"]
    assert np.subtract(*model.bbox()[::-1]) == pytest.approx([length, b, h])
    area = (length - b) * b + math.pi * (b / 2) ** 2
    assert model.volume_mm3() == pytest.approx(area * h, rel=5e-4)
    assert data["t1_mm"] + data["t2_mm"] >= h
    assert call("std.key", shaft_d_mm=shaft, length_mm=60).data["length_mm"] == 60


@pytest.mark.parametrize(("d", "bevel"), [(2, 0.35), (4, 0.63), (6, 1.2), (10, 2)])
def test_pin(d, bevel):
    p = call("std.pin", d_mm=d, length_mm=20)
    end = d / 2 - bevel * math.tan(math.pi / 12)
    volume = math.pi * (d / 2) ** 2 * (20 - 2 * bevel) + 2 * math.pi * bevel * (end**2 + end * d / 2 + (d / 2) ** 2) / 3
    assert p.data["end_d_mm"] == pytest.approx(2 * end)
    assert p.data["volume_mm3"] == pytest.approx(volume, rel=0.0002)
    assert np.subtract(*p.models["out"].bbox()[::-1]) == pytest.approx([d, d, 20], abs=1e-6)


@pytest.mark.parametrize(("d", "slot", "t"), [(8, 7.6, 0.8), (10, 9.6, 1), (20, 19, 1.2), (30, 28.6, 1.5)])
def test_ring(d, slot, t):
    from shapely import Polygon

    for seated in (True, False):
        r = call("std.retaining_ring", d_mm=d, seated=seated)
        data, model = r.data, r.models["out"]
        assert data["groove_d_mm"] == slot and data["thickness_mm"] == t
        assert data["free_id_mm"] < slot < d
        assert data["modeled_id_mm"] == (slot if seated else data["free_id_mm"])
        assert data["groove_w_mm"] > t
        assert model.genus() == 2 and model.bodies() == 1
        holes = sorted((Polygon(p) for p in model.manifold.slice(t / 2).to_polygons()), key=lambda poly: poly.area)[:-1]
        assert len(holes) == 2
        for hole in holes:
            assert 2 * hole.boundary.distance(hole.centroid) == pytest.approx(data["plier_hole_mm"], abs=1e-5)


@pytest.mark.parametrize(("kind", "pct"), [("static_radial", 20), ("dynamic_radial", 12), ("face", 25)])
def test_squeeze(kind, pct):
    r = call("std.oring_groove", id_mm=20, cs_mm=2, kind=kind)
    assert r.data["squeeze_pct"] == pytest.approx(pct)
    assert r.data["ring_volume_mm3"] == pytest.approx(22 * math.pi**2)
    assert r.data["groove_volume_mm3"] * 0.75 == pytest.approx(r.data["ring_volume_mm3"])
    assert r.verdict == "pass"
    over = call("std.oring_groove", id_mm=20, cs_mm=2, kind=kind, depth_mm=2.2)
    assert over.data["squeeze_pct"] == pytest.approx(-10) and over.verdict == "fail"


@pytest.mark.parametrize(
    ("profile", "area"),
    [
        ("square20", 400),
        ("rect40x20", 800),
        ("round10", 25 * math.pi),
        ("tube30x2", 56 * math.pi),
        ("box30x20x2", 184),
        ("i30x60x3x4", 396),
        ("channel30x50x3", 312),
        ("angle30x20x3", 141),
    ],
)
def test_stock(profile, area):
    r = call("std.extrusion", profile=profile, length_mm=100, material="material:al6061")
    assert r.data["area_mm2"] == pytest.approx(area)
    assert r.data["volume_mm3"] == pytest.approx(100 * area)
    assert r.models["out"].volume_mm3() == pytest.approx(100 * area, rel=2e-4)
    assert r.data["material_profile"] == "material:al6061"
    assert r.data["mass_g"] == pytest.approx(0.27 * area)
    if profile == "square20":
        assert r.data["ixx_mm4"] == pytest.approx(20**4 / 12)
    measured = call("measure.mass", model=r.models["out"], material="material:al6061").data
    assert measured["com_mm"] == pytest.approx([0, 0, 50], abs=1e-5)
    assert measured["mass_g"] == pytest.approx(r.data["mass_g"], rel=2e-4)


@pytest.mark.parametrize(
    ("size", "inches", "tpi"),
    [("#8-32", 0.164, 32), ("10-24", 0.19, 24), ("1/4-20 UNC", 0.25, 20), ("UNC 3/8-16", 0.375, 16)],
)
def test_unc(size, inches, tpi):
    r = call("std.unc", size=size, length_mm=3)
    pitch = 25.4 / tpi
    assert r.data["d_mm"] == pytest.approx(25.4 * inches)
    assert r.data["pitch_mm"] == pytest.approx(pitch)
    assert r.data["d2_mm"] == pytest.approx(25.4 * inches - 3 * math.sqrt(3) * pitch / 8)
    assert r.data["turns"] == pytest.approx(3 / pitch)
    assert r.models["out"].bodies() == 1


@pytest.mark.parametrize(
    ("spec", "d", "p", "ac"),
    [("Tr8x2", 8, 2, 0.25), ("TR 12 × 3", 12, 3, 0.25), ("Tr8x1.5", 8, 1.5, 0.15), ("Tr40x7", 40, 7, 0.5)],
)
def test_trapezoid(spec, d, p, ac):
    r = call("std.trapezoidal", spec=spec, length_mm=p)
    assert r.data["d2_mm"] == d - p / 2 and r.data["d3_mm"] == pytest.approx(d - p - 2 * ac)
    assert r.data["clearance_mm"] == ac
    left = call("std.trapezoidal", spec=spec, length_mm=p, hand="left")
    assert left.data["lead_mm"] == -p
    pts = np.asarray([[0, d / 2 - p / 8, p / 4], [0, -d / 2 + p / 8, p / 4]])
    assert (r.models["out"].winding(pts) != 0).tolist() == [True, False]
    assert (left.models["out"].winding(pts) != 0).tolist() == [False, True]


@pytest.mark.brep
@pytest.mark.parametrize("op", ["std.trapezoidal", "std.unc"])
def test_screw_profiles_in_both_kernels(op):
    m = call(op, length_mm=4).models["out"]
    b = call(op, length_mm=4, kernel="brep").models["out"]
    assert b.b3d().is_valid and len(b.solid_faces()) == 1
    assert b.b3d().volume == pytest.approx(m.volume_mm3(), rel=0.002)


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("std.key", {"shaft_d_mm": 5}),
        ("std.key", {"shaft_d_mm": 25, "length_mm": 4}),
        ("std.pin", {"standard": "unknown"}),
        ("std.pin", {"length_mm": 1}),
        ("std.retaining_ring", {"d_mm": 10.25}),
        ("std.retaining_ring", {"standard": "DIN472"}),
        ("std.oring_groove", {"id_mm": 20, "cs_mm": 2, "target_fill_pct": 120}),
        ("std.unc", {"size": "1/4-28"}),
        ("std.trapezoidal", {"spec": "M6"}),
        ("std.extrusion", {"profile": "tube16x8"}),
        ("std.extrusion", {"profile": "rect-4x20"}),
    ],
)
def test_bad_input(op, params):
    with pytest.raises(CadError) as err:
        call(op, **params)
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_TYPE"} and err.value.fix

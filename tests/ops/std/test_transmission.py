"""Analytic pitch dimensions, measured cone taper, screw rotation and running clearance."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def _radii(mesh, height):
    v = mesh.arrays()[0]
    pts = v[np.isclose(v[:, 2], height, rtol=0, atol=1e-8), :2]
    return np.linalg.norm(pts, axis=1), pts


@pytest.mark.parametrize(("shaft", "counts"), [(90, (20, 40)), (60, (24, 18)), (90, (30, 30))])
def test_bevel(shaft, counts):
    results = []
    for z, mate in [counts, counts[::-1]]:
        result = call(
            "std.gear_bevel", module_mm=2, teeth=z, mate_teeth=mate, shaft_angle_deg=shaft, width_mm=6, bore_mm=5
        )
        model = result.models["out"]
        d = result.data
        assert d["pitch_d_mm"] == 2 * z
        delta = math.radians(d["pitch_angle_deg"])
        assert d["cone_distance_mm"] * math.sin(delta) == pytest.approx(z)
        assert d["axial_width_mm"] == pytest.approx(6 * math.cos(delta))
        large, _ = _radii(model, 0)
        small, _ = _radii(model, d["axial_width_mm"])
        assert 2 * large.max() == pytest.approx(d["tip_d_mm"])
        assert small.max() / large.max() == pytest.approx(d["small_pitch_d_mm"] / d["pitch_d_mm"])
        assert model.genus() == 1 and model.bodies() == 1
        assert call("check.solid", model=model).data["valid"]
        results.append(d)
    first, second = results
    assert first["cone_distance_mm"] == pytest.approx(second["cone_distance_mm"])
    assert first["pitch_angle_deg"] + second["pitch_angle_deg"] == pytest.approx(shaft)


@pytest.mark.parametrize("beta", [-20, 0, 20, 45])
def test_helical(beta):
    result = call("std.gear_helical", module_mm=2, teeth=20, helix_deg=beta, width_mm=10, bore_mm=6)
    d = result.data
    model = result.models["out"]
    alpha = math.radians(beta)
    assert d["pitch_d_mm"] == pytest.approx(40 / math.cos(alpha))
    assert math.tan(math.radians(d["transverse_pressure_deg"])) == pytest.approx(
        math.tan(math.radians(20)) / math.cos(alpha)
    )
    if beta:
        assert d["lead_mm"] * math.tan(alpha) == pytest.approx(math.pi * d["pitch_d_mm"])
        assert d["twist_deg"] == pytest.approx(360 * 10 / d["lead_mm"])
    else:
        assert d["lead_mm"] is None and d["twist_deg"] == 0
    bottom, p0 = _radii(model, 0)
    top, p1 = _radii(model, 10)
    r = math.radians(d["twist_deg"])
    turn = np.array([[math.cos(r), math.sin(r)], [-math.sin(r), math.cos(r)]])
    from scipy.spatial import cKDTree

    measured = cKDTree(p1[top > top.max() - 1e-8]).query(p0[bottom > bottom.max() - 1e-8] @ turn)[0]
    assert measured.max() < 1e-7
    assert model.genus() == 1 and model.volume_mm3() == pytest.approx(d["volume_mm3"])
    assert call("check.solid", model=model).data["valid"]


@pytest.mark.brep
@pytest.mark.parametrize("beta", [-20, 20])
def test_helical_brep(beta):
    params = {"module_mm": 2, "teeth": 20, "helix_deg": beta, "width_mm": 10, "bore_mm": 6}
    mesh = call("std.gear_helical", **params)
    brep = call("std.gear_helical", **params, kernel="brep", feature="helix")
    model = brep.models["out"]
    assert model.b3d().is_valid and len(model.solid_faces()) == 1
    assert {"helix.bore", "helix.top", "helix.bottom"} <= set(model.names.names())
    assert brep.data["volume_mm3"] == pytest.approx(mesh.data["volume_mm3"], rel=0.001)
    assert call("measure.summary", model=model).data["watertight"]


@pytest.mark.parametrize(("code", "pitch", "offset", "depth"), [("GT2", 2, 0.254, 0.75), ("3GT", 3, 0.381, 1.14)])
def test_timing_pulley(code, pitch, offset, depth):
    result = call("std.pulley", profile=code, teeth=20)
    model = result.models["out"]
    d = result.data
    assert math.pi * d["pitch_d_mm"] == pytest.approx(20 * pitch)
    assert d["outside_d_mm"] == pytest.approx(d["pitch_d_mm"] - 2 * offset)
    assert d["root_d_mm"] == pytest.approx(d["outside_d_mm"] - 2 * depth)
    section = max(model.manifold.slice(3).to_polygons(), key=len)
    r = np.linalg.norm(section, axis=1)
    assert r.min() * 2 == pytest.approx(d["root_d_mm"], abs=1e-5)
    assert r.max() * 2 == pytest.approx(d["outside_d_mm"], abs=1e-5)
    assert np.count_nonzero(r < r.min() + 1e-6) == 20
    assert model.genus() == 1 and model.bodies() == 1
    assert call("check.solid", model=model).data["valid"]
    assert call("std.pulley", bore_mm=0, profile=code).models["out"].genus() == 0


@pytest.mark.parametrize(
    ("chain", "pitch", "d1"),
    [("06B", 9.525, 6.35), ("08B-1", 12.7, 8.51), ("10B", 15.875, 10.16), ("12B", 19.05, 12.07), ("16B", 25.4, 15.88)],
)
def test_sprocket(chain, pitch, d1):
    import shapely

    z = 20
    result = call("std.sprocket", chain=chain, teeth=z, bore_mm=8)
    d = result.data
    assert d["pitch_d_mm"] * math.sin(math.pi / z) == pytest.approx(pitch)
    assert d["seat_r_mm"] > d1 / 2
    mesh = result.models["out"]
    face = max(mesh.manifold.slice(2).to_polygons(), key=len)
    rim = shapely.Polygon(face)
    for k in range(z):
        t = k * math.tau / z
        pos = shapely.Point(d["pitch_d_mm"] / 2 * math.cos(t), d["pitch_d_mm"] / 2 * math.sin(t))
        assert pos.distance(rim) > d1 / 2
    assert mesh.genus() == 1 and mesh.bodies() == 1
    assert call("check.solid", model=mesh).data["valid"]


def test_worm():
    d = call("std.worm", module_mm=2, starts=3, d_mm=20, wheel_teeth=48).data
    assert d["ratio"] == 16 and d["wheel_pitch_d_mm"] == 96
    assert d["lead_mm"] == pytest.approx(6 * math.pi)
    assert math.tan(math.radians(d["lead_angle_deg"])) == pytest.approx(0.3)


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("std.worm", {"module_mm": 2, "starts": 0, "d_mm": 20, "wheel_teeth": 20}),
        ("std.sprocket", {"chain": "missing"}),
        ("std.sprocket", {"width_mm": 9}),
        ("std.pulley", {"profile": "missing"}),
        ("std.pulley", {"teeth": 12, "bore_mm": 8}),
        ("std.gear_bevel", {"module_mm": 1, "teeth": 20, "mate_teeth": 20, "width_mm": 20}),
        ("std.gear_helical", {"module_mm": 1, "teeth": 20, "width_mm": 2, "helix_deg": 90}),
    ],
)
def test_invalid(op, params):
    with pytest.raises(CadError) as err:
        call(op, **params)
    assert err.value.code == "E_PARAM_RANGE" and err.value.fix

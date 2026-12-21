"""Geometry checks on the actual involute flank and linear rack."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.std.gears import Gear
from cad_for_ai.testing import call


@pytest.mark.parametrize("bore", [12, 17.49, 17.499])
def test_thin_rim_stays_connected_and_bounded(bore):
    params = {"teeth": 20, "module_mm": 1, "bore_mm": bore, "width_mm": 3, "flank_tol_mm": 0.0001}
    result = call("std.gear", **params, min_rim_mm=0.1)
    mesh = result.models["out"]
    assert mesh.bodies() == 1 and mesh.genus() == 1
    assert result.data["rim_mm"] == pytest.approx((17.5 - bore) / 2)
    assert result.verdict == ("pass" if bore == 12 else "fail")
    # Measure segment-to-segment distance on the resulting planar cross-section.
    from shapely.geometry import LinearRing

    sections = mesh.section(1.5).to_polygons()
    assert len(sections) == 2
    distance = LinearRing(sections[0]).distance(LinearRing(sections[1]))
    assert distance >= result.data["rim_lower_mm"] - 1e-7
    assert distance <= result.data["rim_mm"] + result.accuracy["abs_mm"] + 1e-7


def test_gear_rim_requires_a_bore():
    with pytest.raises(CadError) as err:
        call("std.gear", min_rim_mm=1)
    assert err.value.param == "min_rim_mm"


@pytest.mark.parametrize("target", [1e-6, 0.00005, 0.0001, 0.5])
def test_spur_flank_sampling_bound(target):
    # Recover the sampled flank of tooth zero from the actual mesh. Evaluate
    # the analytic involute independently at each intervening parameter midpoint.
    result = call("std.gear", module_mm=1, teeth=36, width_mm=4, bore_mm=5, flank_tol_mm=target)
    effective = min(target, result.accuracy["abs_mm"])
    assert result.accuracy["flank_tol_mm"] == pytest.approx(effective)
    model = result.models["out"]
    xy = np.unique(model.arrays()[0][:, :2], axis=0)
    radius = np.linalg.norm(xy, axis=1)
    angle = np.arctan2(xy[:, 1], xy[:, 0])
    pressure = math.radians(20)
    base = 18 * math.cos(pressure)
    section = xy[(radius > base + 1e-6) & (radius < 19 - 1e-6) & (angle > 0) & (angle < math.pi / 36)]
    section = section[np.argsort(np.linalg.norm(section, axis=1))]
    assert len(section) > 2
    params = np.sqrt((np.linalg.norm(section, axis=1) / base) ** 2 - 1)
    half = (params[:-1] + params[1:]) / 2
    ideal = math.pi / 72 + math.tan(pressure) - pressure - half + np.arctan(half)
    points = base * np.hypot(1, half)[:, None] * np.column_stack([np.cos(ideal), np.sin(ideal)])
    midpoints = (section[:-1] + section[1:]) / 2
    assert np.linalg.norm(points - midpoints, axis=1).max() <= effective + 1e-8
    if target == 0.0001:
        assert model.tris() < 30000
    if target == 1e-6:
        default = call("std.gear", module_mm=1, teeth=36, width_mm=4, bore_mm=5)
        assert default.models["out"].version_hash() == model.version_hash()


def test_flank_setting_cannot_change_a_rack_or_an_exact_gear():
    for params in ({"kernel": "brep"}, {"kind": "rack"}):
        with pytest.raises(CadError, match="E_PARAM_CONFLICT"):
            call("std.gear", flank_tol_mm=0.005, **params)
    with pytest.raises(CadError, match="E_TOO_LARGE"):
        call("std.gear", flank_tol_mm=1e-320)


def test_spur() -> None:
    result = call("std.gear", module_mm=2)
    expected = {
        "pitch_d_mm": 40,
        "tip_d_mm": 44,
        "root_d_mm": 35,
        "base_d_mm": 37.5877,
        "tooth_thickness_mm": math.pi,
        "pitch_mm": 2 * math.pi,
    }
    assert {key: result.data[key] for key in expected} == pytest.approx(
        expected,
        abs=0.0001,
    )
    model = result.models["out"]
    verts, _, _ = model.arrays()
    r = np.linalg.norm(verts[:, :2], axis=1)
    base = 20 * math.cos(math.radians(20))
    assert min(r) == pytest.approx(17.5, abs=1e-6)
    assert max(r) == pytest.approx(22, abs=1e-6)
    # Intersect the actual model's vertices with the upper flank of tooth zero. Express angular
    # displacement relative to the reference circle as a distance along each vertex's own radius.
    ang = np.arctan2(verts[:, 1], verts[:, 0])
    mask = (r > base) & (r < 21.99) & (ang > 0) & (ang < math.pi / 20)
    assert mask.sum() > 100
    a = np.arccos(base / r[mask])
    ref = math.radians(20)
    theta = math.pi / 40 + math.tan(ref) - ref - (np.tan(a) - a)
    assert np.max(np.abs(theta - ang[mask]) * r[mask]) < 1e-6
    assert result.data["base_pitch_mm"] == pytest.approx(math.tau * math.cos(ref))
    for radius, key in [(22, "tip_width_mm"), (17.5, "root_gap_mm")]:
        rim = ang[np.isclose(r, radius, atol=1e-7, rtol=0)]
        if key == "tip_width_mm":
            width = 2 * max(abs(v) for v in rim if abs(v) < math.pi / 20)
        else:
            width = 2 * max(abs(v - math.pi / 20) for v in rim if 0 < v < math.pi / 10)
        assert result.data[key] == pytest.approx(radius * width, abs=1e-6)


@pytest.mark.parametrize("teeth", [(18, 36), (20, 30), (19, 29)])
def test_mating_pair_rolls_without_overlap(teeth):
    a, b = teeth
    left, right = [
        call("std.gear", module_mm=1, teeth=n, width_mm=2, backlash_mm=0.04).models["out"].manifold for n in teeth
    ]
    center = (a + b) / 2
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        first = left.rotate((0, 0, 360 * fraction / a))
        second = right.rotate((0, 0, 180 - 180 / b - 360 * fraction / b)).translate((center, 0, 0))
        assert (first ^ second).volume() == pytest.approx(0, abs=1e-7)
        # Half of each gear's lost tooth thickness contributes on one flank.
        assert first.min_gap(second, 0.1) == pytest.approx(0.04 * math.cos(math.radians(20)), abs=1e-5)
    wrong = right.rotate((0, 0, 180)).translate((center, 0, 0))
    assert (left ^ wrong).volume() > 1


def test_unshifted_rack_widths_and_mesh_budget():
    rack = call("std.gear", kind="rack", module_mm=2, teeth=6)
    slope = math.tan(math.radians(20))
    assert rack.data["tip_width_mm"] == pytest.approx(math.pi - 4 * slope)
    assert rack.data["root_gap_mm"] == pytest.approx(math.pi - 5 * slope)
    gear = Gear.make(1, 20, 20, 0, 0, 0, False)
    outline = gear.mesh_outline(1.0, 100000)
    assert len(gear.mesh_outline(1.0, len(outline))) == len(outline)
    with pytest.raises(CadError, match="E_TOO_LARGE"):
        gear.mesh_outline(1.0, len(outline) - 1)


@pytest.mark.brep
def test_cubic_flank_and_bore() -> None:
    import build123d as bd
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    g = Gear.make(2, 20, 20, 0, 0, 6, False)
    edge = g.brep_flank(0, -1)
    curve = BRepAdaptor_Curve(edge.wrapped)
    lo, hi = g.range()
    for u in np.linspace(0, 1, 200):
        t = lo + (hi - lo) * u
        p = curve.Value(u * curve.LastParameter())
        assert math.dist((p.X(), p.Y()), g.flank(t, 0, -1)) < 1e-6
    m = call("std.gear", teeth=36, kernel="brep", bore_mm=8, backlash_mm=0.05, profile_shift=0.1).models["out"]
    solid = bd.Solid(m.shape)
    assert solid.is_valid and not solid.is_inside((0, 0, 2)) and solid.is_inside((6, 0, 2))


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_rack(kernel: str) -> None:
    r = call("std.gear", kind="rack", module_mm=2, teeth=10, profile_shift=0.2, backlash_mm=0.05, kernel=kernel)
    m = r.models["out"]
    assert r.data["length_mm"] == pytest.approx(20 * math.pi)
    assert r.data["tooth_thickness_mm"] == pytest.approx(math.pi + 0.8 * math.tan(math.pi / 9) - 0.05)
    assert "pitch_d_mm" not in r.data
    assert np.asarray(m.bbox()) == pytest.approx(np.array([[0, -4.1, 0], [20 * math.pi, 2.4, 5]]), abs=1e-5)


@pytest.mark.parametrize(
    "p",
    [
        {"teeth": 2},
        {"pressure_deg": 90},
        {"profile_shift": -1},
        {"backlash_mm": 2},
        {"bore_mm": 18},
        {"kind": "rack", "bore_mm": 1},
        {"teeth": 1000000},
    ],
)
def test_bad_profile(p) -> None:
    with pytest.raises(CadError) as err:
        call("std.gear", **p)
    assert err.value.code in ("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_TOO_LARGE")

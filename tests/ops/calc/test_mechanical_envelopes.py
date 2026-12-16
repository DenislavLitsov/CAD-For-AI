"""Cross-check operating conditions against dimensions, equilibrium and generated solids."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


@pytest.mark.parametrize("size", ["M3", "M4", "M6", "M8", "M12"])
def test_nut_factor_range_matches_actual_fastener_and_independent_cases(size):
    shape = call("std.screw", size=size, kernel="mesh", length_mm=20).data
    d = shape["d_mm"]
    torque = 1500 * d
    low, high = 0.12, 0.25
    case = {"size": size, "torque_nmm": torque, "load_n": 50}
    report = call("calc.bolt", **case, k_factor_range=[low, high])
    data = report.data
    assert data["stress_area_mm2"] == pytest.approx(shape["stress_area_mm2"], rel=1e-10)
    assert data["preload_range_n"] == pytest.approx([6000, 12500])
    assert data["torque_range_nmm"] == [torque, torque]
    assert data["preload_n"] == pytest.approx(7500)
    for k in (low, 0.15, 0.18, 0.2, 0.22, high):
        check = call("calc.bolt", **case, k_factor=k).data
        assert data["preload_range_n"][0] <= check["preload_n"] <= data["preload_range_n"][1]
        assert check["utilisation_ratio"] <= data["worst_utilisation_ratio"]
        assert check["proof_margin_n"] >= data["min_proof_margin_n"]
    assert data["min_proof_margin_n"] == pytest.approx(data["proof_load_n"] - 12550)
    assert data["worst_utilisation_ratio"] == pytest.approx(12550 / data["proof_load_n"])
    if size == "M6":
        assert report.verdict == "fail"
        assert [c.status for c in report.checks] == ["pass", "fail"]
    if size == "M12":
        assert report.verdict == "pass"


def test_target_preload_leaves_tension_constant_while_torque_varies():
    report = call("calc.bolt", size="M6", preload_n="5kN", k_factor_range=[0.1, 0.35])
    data = report.data
    assert data["torque_range_nmm"] == pytest.approx([3000, 10500])
    assert data["preload_range_n"] == pytest.approx([5000, 5000])
    assert data["min_proof_margin_n"] == pytest.approx(data["proof_margin_n"])
    assert data["worst_utilisation_ratio"] == pytest.approx(data["utilisation_ratio"])
    single = call("calc.bolt", size="M6", preload_n=5000)
    assert "preload_range_n" not in single.data and len(single.checks) == 1


@pytest.mark.parametrize("bounds", [[0.25, 0.1], [0, 1], [-1, 2], [0.25, 0.5], [0.1, 0.19], [0.1, 1e308]])
def test_invalid_nut_factor_bounds_are_rejected(bounds):
    with pytest.raises(CadError, match="E_PARAM_RANGE"):
        call("calc.bolt", size="M6", torque_nmm=1000, k_factor_range=bounds)


@pytest.mark.parametrize("teeth", [(18, 36), (30, 20), (23, 31)])
def test_gear_envelope_drives_the_actual_pair(teeth):
    a, b = teeth
    module = 1.25
    pair = call("calc.gear_pair", teeth_1=a, teeth_2=b, module_mm=module, width_mm=3, torque_nmm=-900).data
    driver, wheel = [
        call("std.gear", module_mm=module, teeth=n, width_mm=3, backlash_mm=0.05, kernel="mesh") for n in teeth
    ]
    for gear in (driver, wheel):
        assert gear.data["base_pitch_mm"] == pytest.approx(pair["base_pitch_mm"])
    center = (driver.data["pitch_d_mm"] + wheel.data["pitch_d_mm"]) / 2
    assert pair["center_distance_mm"] == pytest.approx(center)
    # Construct the common tangent lengths from the generated addendum and base radii.
    spans = [math.sqrt(gear.data["tip_d_mm"] ** 2 - gear.data["base_d_mm"] ** 2) / 2 for gear in (driver, wheel)]
    angle = math.radians(20)
    assert pair["contact_path_mm"] == pytest.approx(sum(spans) - center * math.sin(angle))
    assert pair["contact_path_mm"] == pytest.approx(pair["contact_ratio"] * pair["base_pitch_mm"])
    assert pair["normal_force_n"] * math.cos(angle) * driver.data["pitch_d_mm"] / 2 == pytest.approx(900)
    assert pair["radial_force_n"] == pytest.approx(pair["normal_force_n"] * math.sin(angle))
    assert pair["ratio"] * pair["coupling_ratio"] == pytest.approx(-1)
    # Phase the generated wheel by half a tooth, and drive the actual forward kinematics.
    phase = math.pi - math.pi / b
    c, s = math.cos(phase), math.sin(phase)
    placement = [[c, -s, 0, center], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    rig = call(
        "asm.create",
        parts={"base": "fixture:cube", "pinion": driver.models["out"], "wheel": wheel.models["out"]},
        placements={"wheel": placement},
        joints=[
            {"name": "input", "parent": "base", "child": "pinion", "kind": "revolute", "axis": "+z"},
            {
                "name": "output",
                "parent": "base",
                "child": "wheel",
                "kind": "revolute",
                "axis": "+z",
                "origin_mm": [center, 0, 0],
            },
        ],
        couplings=[{"driver": "input", "driven": "output", "ratio": pair["coupling_ratio"]}],
    ).models["out"]
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        pose = {"input": 360 * fraction / a}
        assert rig.joint_values(pose)["output"] == pytest.approx(-360 * fraction / b)
        reading = call("asm.interference", asm=rig, pose=pose, pairs=[["pinion", "wheel"]]).data
        assert reading["max_overlap_mm3"] == 0
        assert reading["min_gap_mm"] == pytest.approx(0.05 * math.cos(angle), abs=2e-5)


@pytest.mark.parametrize("mu", [0.0, 0.3, 0.75])
def test_removable_and_permanent_snap_share_the_same_geometry(mu):
    params = {
        "length_mm": 18,
        "thickness_mm": 1.5,
        "width_mm": 6,
        "e_mpa": 1800,
        "deflection_mm": 0.8,
        "strain_limit_pct": 2,
        "angle_deg": 15,
        "friction_ratio": mu,
    }
    critical = 90 - math.degrees(math.atan(mu))
    for angle, locked in [(critical - 0.01, False), (critical, True), (90, True)]:
        plain = call("calc.snap_fit", **params, return_angle_deg=angle)
        removal = call("calc.snap_fit", **params, return_angle_deg=angle, require_release=True)
        assert plain.data == removal.data
        assert plain.verdict == "pass" and removal.verdict == ("fail" if locked else "pass")
        assert removal.checks[-1].id == "calc.release_possible"
        assert removal.data["entry_margin_deg"] == pytest.approx(critical - 15)
        assert removal.data["release_margin_deg"] == pytest.approx(critical - angle, abs=1e-10)
        assert removal.data["locking_angle_deg"] == pytest.approx(critical)


@pytest.mark.parametrize("case", ["ss_rect_uniform", "fixed_rect_uniform", "fixed_circ_uniform", "ss_circ_uniform"])
def test_thin_plate_assumptions_follow_the_short_span_or_diameter(case):
    rectangle = "rect" in case
    params = {"case": case, "a_mm": 100 if rectangle else 50, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000}
    if rectangle:
        params["b_mm"] = 150
    baseline = call("calc.plate", **params)
    threshold = 0.01 * (2 / 2) / baseline.data["max_deflection_mm"]
    for ratio in [0.99, 1.01]:
        result = call("calc.plate", **(params | {"pressure_mpa": -threshold * ratio}))
        assert result.data["deflection_ratio"] == pytest.approx(ratio / 2)
        assert result.data["large_deflection"] == (ratio > 1)
        assert not result.data["thick_plate"]
        assert (result.verdict == "incomplete") == (ratio > 1)
    for thickness in [9.99, 10, 10.01]:
        result = call("calc.plate", **(params | {"t_mm": thickness}))
        assert result.data["thickness_ratio"] == pytest.approx(thickness / 100)
        assert result.data["thick_plate"] == (thickness > 10)
        assert (result.verdict == "incomplete") == (thickness > 10)


@pytest.mark.parametrize("ends,extra", [("open", 1), ("closed", 3), ("closed_ground", 2)])
@pytest.mark.parametrize("compression", [0.0, 2.5, 7.0])
def test_installed_spring_height_and_force_against_coil_count(ends, extra, compression):
    params = {
        "wire_d_mm": 1,
        "mean_d_mm": 10,
        "active_coils": 6,
        "free_length_mm": 18,
        "ends": ends,
        "compression_mm": compression,
    }
    spring = call("std.spring", **params)
    calculation = call("calc.spring", g_mpa=80000, **params)
    geometry, values = spring.data, calculation.data
    assert geometry["travel_mm"] == 18 - (6 + extra)
    assert geometry["free_length_mm"] == 18
    assert geometry["remaining_travel_mm"] == values["remaining_travel_mm"] == geometry["travel_mm"] - compression
    assert geometry["working_length_mm"] == values["working_length_mm"] == 18 - compression
    low, high = spring.models["out"].bbox()
    assert low[2] == pytest.approx(0, abs=0.01)
    assert high[2] == pytest.approx(18 - compression, abs=0.01)
    assert values["working_force_n"] == pytest.approx(80000 * compression / (8 * 6 * 1000))
    assert values["working_stress_mpa"] == pytest.approx(
        values["stress_at_solid_mpa"] * compression / geometry["travel_mm"]
    )


@pytest.mark.parametrize("d,height,bind", [(1, 20, 8), (0.1, 1.4, 0.2)])
def test_spring_bind_is_a_calculation_limit_not_an_intersecting_solid(d, height, bind):
    params = {"wire_d_mm": d, "mean_d_mm": 10 * d, "active_coils": 10, "free_length_mm": height, "compression_mm": bind}
    result = call("calc.spring", g_mpa=80000, **params)
    assert result.data["remaining_travel_mm"] == pytest.approx(0, abs=1e-14)
    assert result.data["working_stress_mpa"] == pytest.approx(result.data["stress_at_solid_mpa"])
    with pytest.raises(CadError, match="E_PARAM_RANGE") as error:
        call("std.spring", **params)
    assert error.value.param == "compression_mm"
    for extra in (-1, bind + 0.001):
        with pytest.raises(CadError, match="E_PARAM_RANGE"):
            call("calc.spring", g_mpa=80000, **(params | {"compression_mm": extra}))

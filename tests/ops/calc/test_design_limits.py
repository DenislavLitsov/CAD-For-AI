"""Verify independent tolerances, force balance, pressure scaling and failure decisions."""

import itertools
import math

import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


@pytest.mark.parametrize("size,d", [("M4", 4), ("M6", 6), ("M12", 12)])
def test_torque_and_friction_extrema(size, d):
    case = {
        "size": size,
        "torque_nmm": "6 N*m",
        "load_n": 125,
        "k_factor_range": [0.15, 0.25],
        "torque_range_nmm": ["5.4 N*m", "6.6 N*m"],
    }
    result = call("calc.bolt", **case, min_preload_n=24000 / d)
    tensions = [t / (k * d) for k, t in itertools.product((0.15, 0.2, 0.25), (5400, 6000, 6600))]
    assert result.data["preload_range_n"] == pytest.approx([min(tensions), max(tensions)])
    assert result.data["torque_range_nmm"] == pytest.approx([5400, 6600])
    assert result.data["min_proof_margin_n"] == pytest.approx(result.data["proof_load_n"] - 125 - max(tensions))
    assert result.data["preload_margin_n"] == pytest.approx(min(tensions) - 24000 / d)
    assert result.data["preload_n"] > 24000 / d
    assert result.verdict == "fail" and result.checks[-1].status == "fail"
    if d == 6:
        assert call("calc.bolt", **case, min_preload_n="3.5kN").verdict == "pass"
        assert call("calc.bolt", **case, min_preload_n="3.6kN").verdict == "pass"
        overload = call("calc.bolt", **(case | {"load_n": 4600}))
        assert overload.verdict == "fail"
        assert overload.data["utilisation_ratio"] < 1 < overload.data["worst_utilisation_ratio"]


def test_zero_torque_and_prescribed_preload():
    actual = call("calc.bolt", size="M6", torque_nmm=0, torque_range_nmm=[0, 1200], min_preload_n=1)
    assert actual.data["preload_range_n"] == pytest.approx([0, 1000])
    assert actual.verdict == "fail"
    target = call("calc.bolt", size="M6", preload_n=3000, min_preload_n=3000, k_factor_range=[0.1, 0.3])
    assert target.verdict == "pass" and target.data["preload_margin_n"] == 0


@pytest.mark.parametrize("case", ["ss_rect_uniform", "fixed_rect_uniform", "ss_circ_uniform", "fixed_circ_uniform"])
def test_pressure_limits_from_linearity(case):
    params = {"case": case, "a_mm": 80, "t_mm": 2, "e_mpa": 70000}
    if "rect" in case:
        params["b_mm"] = 120
    base = call("calc.plate", **params, pressure_mpa=0.005).data
    for mode, limiting in (("deflection", 0.5), ("stress", 0.75)):
        limits = {
            "stress_limit_mpa": base["max_stress_mpa"] * (0.75 if mode == "stress" else 1),
            "deflection_limit_mm": base["max_deflection_mm"] * (0.5 if mode == "deflection" else 1),
        }
        unloaded = call("calc.plate", **params, pressure_mpa=0, **limits)
        assert unloaded.verdict == "pass"
        assert unloaded.data["pressure_limit_mpa"] == pytest.approx(0.005 * limiting)
        assert unloaded.data["governing_limit"] == mode
        loaded = call("calc.plate", **params, pressure_mpa=-0.005, **limits)
        assert loaded.data["pressure_margin_mpa"] == pytest.approx(0.005 * (limiting - 1))
        assert loaded.verdict == "fail"
    cap = call("calc.plate", **params, pressure_mpa=0, deflection_limit_mm=20).data
    assert cap["governing_limit"] == "small_deflection"
    at_cap = call("calc.plate", **params, pressure_mpa=cap["pressure_limit_mpa"])
    assert at_cap.data["max_deflection_mm"] == pytest.approx(params["t_mm"] / 2)
    thick = call("calc.plate", **(params | {"t_mm": 20}), pressure_mpa=0, stress_limit_mpa=10)
    assert thick.verdict == "incomplete" and "pressure_limit_mpa" not in thick.data


def test_clamped_disk_at_bending_limit():
    # Edge stress = 3 p R² / (4 t²), independent of Young's modulus.
    for e in (68000, 202000):
        trial = call(
            "calc.plate",
            case="fixed_circ_uniform",
            a_mm=50,
            t_mm=2,
            pressure_mpa="20 kPa",
            e_mpa=e,
            stress_limit_mpa=7.5,
        )
        assert trial.data["pressure_limit_mpa"] == pytest.approx(4 * 2**2 * 7.5 / (3 * 50**2))
        assert trial.verdict == "fail"


_SNAP = {"length_mm": 10, "thickness_mm": 1, "width_mm": 5, "strain_limit_pct": 2, "e_mpa": 2000}


@pytest.mark.parametrize("entry", [0, 20, 45])
def test_snap_force_range_and_lock_transition(entry):
    case = _SNAP | {"deflection_mm": 1.34, "angle_deg": entry, "return_angle_deg": 45, "require_release": True}
    coeffs = (0.15, 0.6)
    trial = call("calc.snap_fit", **case, friction_range=coeffs)
    assert trial.verdict == "pass"
    for name, angle in [("mating_force_range_n", entry), ("separation_force_range_n", 45)]:
        # Equivalent inclined reaction direction, rotated by the friction angle.
        predicted = [10 / 3 * math.tan(math.radians(angle) + math.atan(mu)) for mu in coeffs]
        assert trial.data[name] == pytest.approx(predicted)
    maximum = trial.data["mating_force_range_n"][1]
    for sign, expected in ((-1, "fail"), (1, "pass")):
        result = call("calc.snap_fit", **case, friction_range=coeffs, max_mating_force_n=maximum + sign * 0.01)
        assert result.verdict == expected
    locked = call("calc.snap_fit", **case, friction_range=(0, 1))
    assert locked.verdict == "fail" and locked.data["release_lock_possible"]
    assert locked.data["separation_force_range_n"] is None
    assert not locked.data["release_locked"]
    assert locked.data["entry_lock_possible"] == (entry == 45)


_GEAR = {"module_mm": 2, "teeth_1": 20, "teeth_2": 30, "width_mm": 10}


@pytest.mark.parametrize("torque", [-1500, 0, 1400])
def test_gear_stress_limits_use_input_torque(torque):
    trial = call("calc.gear_pair", **_GEAR, torque_nmm=torque, stress_limits_mpa=["20 MPa", "10 MPa"])
    assert trial.data["limiting_gear"] == 2
    assert trial.data["torque_limits_nmm"] == pytest.approx([2576, 1436])
    assert trial.data["torque_margin_nmm"] == pytest.approx(1436 - abs(torque))
    assert trial.verdict == ("pass" if abs(torque) < 1436 else "fail")
    assert trial.data["gear_stresses_mpa"][1] == pytest.approx(10 * abs(torque) / 1436)
    assert call("calc.gear_pair", **_GEAR, min_contact_ratio=2).verdict == "fail"
    risk = call("calc.gear_pair", **(_GEAR | {"teeth_1": 12}), min_contact_ratio=1)
    assert risk.verdict == "incomplete"


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("calc.bolt", {"size": "M6", "preload_n": 20, "torque_range_nmm": [0, 3]}),
        ("calc.bolt", {"size": "M6", "torque_nmm": 20, "torque_range_nmm": [0, 3]}),
        ("calc.bolt", {"size": "M6", "torque_nmm": 20, "torque_range_nmm": [-1, 30]}),
        ("calc.snap_fit", _SNAP | {"friction_range": [0.31, 0.5]}),
        ("calc.snap_fit", _SNAP | {"friction_range": [-0.1, 0.5]}),
        ("calc.snap_fit", _SNAP | {"max_mating_force_n": -1}),
        ("calc.gear_pair", _GEAR | {"stress_limits_mpa": [2, 1]}),
        ("calc.gear_pair", _GEAR | {"stress_limits_mpa": [2, 0], "torque_nmm": 1}),
        ("calc.gear_pair", _GEAR | {"min_contact_ratio": 0}),
        (
            "calc.plate",
            {
                "case": "ss_circ_uniform",
                "a_mm": 50,
                "t_mm": 2,
                "pressure_mpa": 1,
                "e_mpa": 2000,
                "stress_limit_mpa": -1,
            },
        ),
    ],
)
def test_invalid_limit_is_actionable(op, params):
    with pytest.raises(CadError) as err:
        call(op, **params)
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_CONFLICT"} and err.value.fix


def test_the_reply_keeps_small_results() -> None:
    """What an agent reads, not the result in memory. Clamped disc: limit 4 s t^2 / (3 a^2) = 4 x 7.5 x 4 / 7500 =
    0.016 MPa. Strip of 3 x 0.3 mm: 3 x 0.3^3 / 12 = 0.00675 mm4. Steel (12e-6/K) warmed by 3 K: strain 3.6e-5."""
    disc = {"case": "fixed_circ_uniform", "a_mm": 50, "t_mm": 2, "pressure_mpa": 0.02, "e_mpa": 70000}
    for detail in ("normal", "full"):
        data = envelope("calc.plate", **disc, stress_limit_mpa=7.5, deflection_limit_mm=0.1, detail=detail)["data"]
        assert data["pressure_limit_mpa"] == 0.016 and data["pressure_margin_mpa"] == -0.004
    strip = envelope("calc.section", shape="rect", dims={"b_mm": 3, "h_mm": 0.3})["data"]
    assert strip["ixx_mm4"] == 0.00675
    warm = envelope("calc.thermal_expansion", length_mm=50, delta_c=3, alpha_per_c=12e-6)
    assert warm["data"]["strain_ratio"] == 3.6e-05 and warm["data"]["delta_mm"] == 0.0018
    # the number of one reply goes into the next call: 0.05 N on a strip of 10 mm
    beam = {"case": "cantilever_end", "length_mm": 10, "load_n": 0.05, "e_mpa": 3500}
    read = envelope("calc.beam", **beam, i_mm4=strip["ixx_mm4"], c_mm=0.15)["data"]["max_deflection_mm"]
    assert read == pytest.approx(0.05 * 10**3 / (3 * 3500 * 0.00675), rel=1e-3)


def test_no_cover_is_shown_with_a_wrong_pressure_limit() -> None:
    """Covers of 60 to 400 mm, 1.5 to 5 mm thick: the limit in the reply is the computed one within 0.1 percent."""
    for a, b, t, e, limit in itertools.product((60, 150, 400), (60, 400), (1.5, 3, 5), (3500, 70000), (20, 160)):
        if a > b:
            continue
        cover = {"case": "ss_rect_uniform", "a_mm": a, "b_mm": b, "t_mm": t, "e_mpa": e, "stress_limit_mpa": limit}
        result = cad.call("calc.plate", **cover, pressure_mpa=0.001)
        shown, exact = result.to_dict()["data"], result.unwrap().data
        for key in ("pressure_limit_mpa", "pressure_margin_mpa", "max_stress_mpa"):
            assert shown[key] == pytest.approx(exact[key], rel=1e-3), (cover, key)

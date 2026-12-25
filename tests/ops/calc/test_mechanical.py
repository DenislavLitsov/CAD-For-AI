"""Nominal reference cases, inverse calculations, table precedence and limiting cases."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, table


def test_bolt() -> None:
    result = call("calc.bolt", size="M6x1", torque_nmm="10 N*m")
    assert result.verdict == "pass"
    data = result.data
    assert data["stress_area_mm2"] == pytest.approx(20.12, abs=0.005)
    assert data["preload_n"] == pytest.approx(8333.333, abs=0.001)
    assert data["proof_load_n"] == pytest.approx(11670, abs=2)
    assert data["utilisation_ratio"] == pytest.approx(data["preload_n"] / data["proof_load_n"])
    back = call("calc.bolt", size="M6", preload_n=data["preload_n"], load_n=4000)
    assert back.verdict == "fail"
    assert back.data["torque_nmm"] == pytest.approx(10000)
    assert call("calc.bolt", size="M8", preload_n=1000).data["stress_area_mm2"] == pytest.approx(36.61, abs=0.005)
    assert call("calc.bolt", size="M6", pitch_mm=0.75, preload_n=1000).data["stress_area_mm2"] == pytest.approx(
        22.031, abs=0.001
    )
    for size, grade, expected in [("M16", "8.8", 580), ("M18", "8.8", 600), ("M8", "A2-70", 450), ("M8", "A4-80", 600)]:
        row = call("calc.bolt", size=size, grade=grade, preload_n=1000).data
        assert row["proof_load_n"] / row["stress_area_mm2"] == pytest.approx(expected)


def test_bolt_table_override() -> None:
    with (
        table("iso261", {"custom".upper(): {"d_mm": 10, "pitch_mm": 1}}),
        table("bolt_grades", {"special": {"proof_mpa": 123}}),
    ):
        data = call("calc.bolt", size="custom", grade="special", torque_nmm=1000).data
        assert data["preload_n"] == 500
        assert data["proof_load_n"] == pytest.approx(data["stress_area_mm2"] * 123)
    with table("bolt_grades", {"special": {"proof_mpa": True}}), pytest.raises(CadError, match="E_SCHEMA_INVALID"):
        call("calc.bolt", size="M6", grade="special", torque_nmm=1000)
    error = envelope("calc.bolt", size="M6", grade="not-a-grade", torque_nmm=1000)["error"]
    assert error["param"] == "grade"
    assert "8.8" in error["allowed"]


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"size": "M18", "grade": "9.8", "preload_n": 10}, "E_PARAM_RANGE"),
        ({"size": "M6", "grade": "8.8>16", "preload_n": 10}, "E_PARAM_RANGE"),
        ({"size": "M6", "pitch_mm": 0.222, "preload_n": 10}, "E_PARAM_RANGE"),
        ({"size": "M6x1", "pitch_mm": 1, "preload_n": 10}, "E_PARAM_CONFLICT"),
        ({"size": "M6", "torque_nmm": 100, "preload_n": 10}, "E_PARAM_CONFLICT"),
        ({"size": "M6", "k_factor": 0, "preload_n": 10}, "E_PARAM_RANGE"),
        ({"size": "M6"}, "E_PARAM_MISSING"),
    ],
)
def test_bad_bolt(params: dict, code: str) -> None:
    assert envelope("calc.bolt", **params)["error"]["code"] == code


_PRESS = {
    "shaft_d_mm": 20,
    "hub_od_mm": 40,
    "interference_mm": 0.02,
    "length_mm": 10,
    "e_shaft_mpa": 210000,
    "e_hub_mpa": 210000,
}


def test_press_fit() -> None:
    p = call("calc.press_fit", **_PRESS).data
    assert p["pressure_mpa"] == pytest.approx(78.75)
    assert p["hub_hoop_stress_mpa"] == pytest.approx(131.25)
    assert p["holding_force_n"] == pytest.approx(0.15 * 200 * math.pi * 78.75)
    assert p["holding_torque_nmm"] == pytest.approx(p["holding_force_n"] * 10)
    hollow = call("calc.press_fit", **_PRESS, shaft_id_mm=10).data
    assert hollow["pressure_mpa"] == pytest.approx(63)
    mixed = call(
        "calc.press_fit", **(_PRESS | {"e_hub_mpa": 70000, "poisson_hub_ratio": 0.33, "friction_ratio": 0})
    ).data
    assert mixed["holding_force_n"] == mixed["holding_torque_nmm"] == 0
    assert mixed["pressure_mpa"] == pytest.approx(0.001 / ((5 / 3 + 0.33) / 70000 + 0.7 / 210000))


@pytest.mark.parametrize(
    "params",
    [{"shaft_id_mm": 20}, {"hub_od_mm": 20}, {"friction_ratio": -1}, {"poisson_hub_ratio": 0.5}, {"e_shaft_mpa": 0}],
)
def test_bad_press_fit(params: dict) -> None:
    with pytest.raises(CadError, match="E_PARAM_RANGE"):
        call("calc.press_fit", **(_PRESS | params))


def test_snap_fit() -> None:
    params = {"length_mm": 10, "width_mm": 5, "thickness_mm": 1, "strain_limit_pct": "2%", "e_mpa": 2000}
    result = call("calc.snap_fit", **params, deflection_mm=1.34)
    assert result.verdict == "pass"
    data = result.data
    assert data["allowed_deflection_mm"] == pytest.approx(1.34)
    assert data["strain_pct"] == pytest.approx(2)
    assert data["deflection_force_n"] == pytest.approx(10 / 3)
    assert data["mating_force_n"] == pytest.approx(3.537, abs=0.001)
    assert data["separation_force_n"] is None
    half = call("calc.snap_fit", **params, deflection_mm=0.67, return_angle_deg=30)
    assert half.data["strain_pct"] == pytest.approx(1)
    assert half.data["separation_force_n"] == pytest.approx(data["mating_force_n"] / 2)
    assert call("calc.snap_fit", **params, deflection_mm=1.5).verdict == "fail"
    locked = call("calc.snap_fit", **params, angle_deg=80)
    assert locked.verdict == "fail"
    assert locked.data["mating_force_n"] is None


@pytest.mark.parametrize(("length", "thickness", "limit"), [(4, 1.5, 2), (6, 2, 1.5), (25, 1, 5)])
def test_a_clip_is_not_judged_without_its_travel(length: float, thickness: float, limit: float) -> None:
    """The strain at the allowed travel is the limit itself, so comparing the two passes every arm. Without the
    travel that the catch needs the reply gives the allowed one and says what is missing."""
    params = {"length_mm": length, "thickness_mm": thickness, "width_mm": 5, "strain_limit_pct": limit, "e_mpa": 2000}
    allowed = 0.67 * limit / 100 * length**2 / thickness
    reply = envelope("calc.snap_fit", **params)
    assert reply["verdict"] == "incomplete"
    assert [row[0] for row in reply["checks"]["rows"]] == ["calc.mating_possible"]
    assert reply["summary"].startswith("INCOMPLETE") and "deflection_mm" in reply["summary"]
    assert any("deflection_mm" in note["msg"] for note in reply["warn"])
    assert reply["data"]["allowed_deflection_mm"] == pytest.approx(allowed, abs=6e-4)
    assert reply["data"]["remaining_deflection_mm"] is None
    for share, verdict in ((0.9, "pass"), (1.1, "fail")):
        judged = call("calc.snap_fit", **params, deflection_mm=share * allowed)
        assert judged.verdict == verdict
        assert judged.data["remaining_deflection_mm"] == pytest.approx((1 - share) * allowed)


def test_a_force_budget_without_the_travel_holds_or_stays_open() -> None:
    """The insertion force grows with the travel. A budget above the force at the allowed travel holds for every
    smaller travel. A budget below it may still be enough, so it is no failure."""
    params = {"length_mm": 10, "width_mm": 5, "thickness_mm": 1, "strain_limit_pct": 2, "e_mpa": 2000}
    most = 10 / 3 * math.tan(math.radians(30) + math.atan(0.3))
    enough = call("calc.snap_fit", **params, max_mating_force_n=most + 0.1)
    assert [c.id for c in enough.checks] == ["calc.mating_possible", "calc.mating_margin_n"]
    assert enough.verdict == "incomplete"
    open_ = call("calc.snap_fit", **params, max_mating_force_n=most / 2)
    assert open_.verdict == "incomplete" and open_.data["mating_margin_n"] == pytest.approx(-most / 2)
    assert call("calc.snap_fit", **params, max_mating_force_n=most / 2, deflection_mm=0.6).verdict == "pass"
    assert call("calc.snap_fit", **params, max_mating_force_n=most / 2, deflection_mm=0.7).verdict == "fail"


def test_spring() -> None:
    dims = {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20}
    data = call("calc.spring", **dims, g_mpa=79300).data
    assert data["rate_n_per_mm"] == pytest.approx(0.99125)
    assert data["index_ratio"] == 10
    assert data["wahl_ratio"] == pytest.approx(1.14483333)
    assert data["solid_length_mm"] == 12
    assert data["stress_at_solid_mpa"] == pytest.approx(231.18283)
    for ends, solid in [("open", 11), ("closed", 13), ("closed_ground", 12)]:
        steel = call("calc.spring", **dims, material="material:steel_generic", ends=ends).data
        assert steel["solid_length_mm"] == solid
        assert steel["rate_n_per_mm"] == pytest.approx(81000 / 80000)
    pla = call("calc.spring", **dims, material="material:pla").data
    assert pla["rate_n_per_mm"] == pytest.approx(3500 / (2 * 1.36) / 80000)
    for changes in ({"mean_d_mm": 1}, {"active_coils": 0}, {"free_length_mm": 10}):
        with pytest.raises(CadError, match="E_PARAM_RANGE"):
            call("calc.spring", **(dims | changes), g_mpa=79300)


def test_spur_pair() -> None:
    params = {"module_mm": 2, "teeth_1": 20, "teeth_2": 40, "width_mm": 10}
    d = call("calc.gear_pair", **params).data
    assert d["center_distance_mm"] == 60
    assert d["ratio"] == 2
    assert d["contact_ratio"] == pytest.approx(1.6352, abs=0.0001)
    assert d["pitch_d1_mm"] == 40
    assert d["pitch_d2_mm"] == 80
    assert d["lewis_stress_mpa"] is None
    driven = call("calc.gear_pair", **params, torque_nmm=1000).data
    reversed_pair = call("calc.gear_pair", **(params | {"teeth_1": 40, "teeth_2": 20}), torque_nmm=2000).data
    assert driven["lewis_stress_mpa"] == reversed_pair["lewis_stress_mpa"] == pytest.approx(50 / (2 * 10 * 0.322))
    assert call("calc.gear_pair", **params, pressure_deg=25).data["contact_ratio"] < d["contact_ratio"]
    with pytest.raises(CadError, match="E_PARAM_CONFLICT"):
        call("calc.gear_pair", **params, pressure_deg=25, torque_nmm=1)
    with pytest.raises(CadError, match="E_PARAM_RANGE"):
        call("calc.gear_pair", **(params | {"teeth_1": 0}))

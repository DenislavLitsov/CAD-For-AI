"""Independent design-equation and boundary checks including unit conversions."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


@pytest.mark.parametrize(("kind", "power"), [("ball", 3), ("roller", 10 / 3)])
def test_bearing(kind, power):
    inputs = {"kind": kind, "c_n": "10 kN", "p_n": 2000, "speed_rpm": "1000 rpm"}
    r = call("calc.bearing_life", **inputs, required_life_h=2000)
    assert r.data["l10_rev"] == pytest.approx(1e6 * 5**power)
    assert r.data["l10_h"] == pytest.approx(r.data["l10_rev"] / 60000)
    assert r.data["reliability_pct"] == 90 and r.verdict == "pass"
    faster = call("calc.bearing_life", **{**inputs, "speed_rpm": 2000}, required_life_h=2000)
    assert faster.data["l10_h"] * 2 == pytest.approx(r.data["l10_h"]) and faster.verdict == "fail"


@pytest.mark.parametrize("kind", ["ball", "roller"])
@pytest.mark.parametrize("share", [0.4, 0.5, 0.501, 0.9, 1.0, 2.0])
def test_the_life_formula_ends_at_half_of_the_dynamic_rating(kind, share):
    load = {"c_n": 3320, "p_n": share * 3320, "speed_rpm": 5, "kind": kind}
    lasts = envelope("calc.bearing_life", **load, required_life_h=100)
    assert lasts["data"]["l10_h"] > 100  # what the formula says, also where it does not hold
    if share <= 0.5:
        assert lasts["verdict"] == "pass" and "warn" not in lasts
        assert "verdict" not in envelope("calc.bearing_life", **load)
        return
    assert lasts["verdict"] == "incomplete" and "checks" not in lasts
    assert lasts["summary"].startswith("INCOMPLETE") and "1660 N" in lasts["summary"]
    assert "1660 N" in lasts["warn"][0]["msg"] and "half" in lasts["warn"][0]["msg"]
    assert envelope("calc.bearing_life", **load)["verdict"] == "incomplete"
    # The real life is shorter still, so a life that is too short remains a failure.
    assert envelope("calc.bearing_life", **load, required_life_h=1e6)["verdict"] == "fail"


def test_a_load_above_the_static_rating_is_no_pass():
    """A 608 bearing holds 1380 N at rest, less than half of its dynamic rating of 3320 N."""
    ratings = call("std.bearing", designation="608", kernel="mesh").data
    load = {"c_n": ratings["cr_n"], "p_n": 1500, "speed_rpm": 60, "required_life_h": 100}
    assert call("calc.bearing_life", **load).verdict == "pass"
    dented = envelope("calc.bearing_life", **load, c0_n=ratings["c0r_n"])
    assert dented["verdict"] == "incomplete"
    assert "static" in dented["warn"][0]["msg"] and "1380 N" in dented["warn"][0]["msg"]
    assert call("calc.bearing_life", **{**load, "p_n": 1380}, c0_n=ratings["c0r_n"]).verdict == "pass"
    # A static rating above half of the dynamic one does not widen the range.
    assert call("calc.bearing_life", **{**load, "p_n": 1700}, c0_n=3000).verdict == "incomplete"


@pytest.mark.parametrize("kind", ["goodman", "gerber", "soderberg"])
def test_fatigue(kind):
    params = {
        "sigma_a_mpa": 100,
        "sigma_m_mpa": 100,
        "se_mpa": 200,
        "uts_mpa": 400,
        "yield_mpa": 300,
        "criterion": kind,
    }
    r = call("calc.fatigue", **params)
    n = r.data["safety_factor"]
    assert n / 2 + (n / (3 if kind == "soderberg" else 4)) ** (2 if kind == "gerber" else 1) == pytest.approx(1)
    assert r.data["yield_factor"] == 1.5
    assert r.verdict == "pass"
    assert call("calc.fatigue", **params, required_factor=2).verdict == "fail"
    # Peak yield can govern even when a compressive mean is ignored for fatigue.
    peak = call("calc.fatigue", **{**params, "sigma_m_mpa": -250})
    assert peak.data["mean_used_mpa"] == 0 and peak.data["safety_factor"] == 2
    assert peak.data["yield_factor"] == pytest.approx(300 / 350)
    assert peak.verdict == "fail"


def test_pin():
    single = call("calc.pin", d_mm=5, load_n=-100)
    assert single.data["bearing_stress_mpa"] is None
    assert single.data["shear_stress_mpa"] == pytest.approx(400 / (25 * math.pi))
    double = call("calc.pin", d_mm=5, load_n=100, shear_planes=2, thickness_mm=1, material="material:al6061")
    assert double.data["shear_stress_mpa"] * 2 == pytest.approx(single.data["shear_stress_mpa"])
    assert double.data["bearing_stress_mpa"] == 20
    assert double.data["utilisation_ratio"] == pytest.approx(20 / 276)
    assert double.verdict == "pass"
    assert call("calc.pin", d_mm=5, load_n=10000, material="material:al6061").verdict == "fail"


def test_weld():
    fillet = call("calc.weld", kind="fillet", leg_mm=5, length_mm=100, load_n="10 kN", allowable_mpa=25)
    butt = call("calc.weld", kind="butt", leg_mm=5, length_mm=100, load_n="-10 kN", allowable_mpa=25)
    assert fillet.data["throat_area_mm2"] == pytest.approx(500 / math.sqrt(2))
    assert fillet.data["shear_stress_mpa"] == pytest.approx(20 * math.sqrt(2))
    assert butt.data["shear_stress_mpa"] == 20
    assert fillet.verdict == "fail" and butt.verdict == "pass"
    assert call("calc.weld", kind="butt", leg_mm=2, length_mm=10, load_n=0).data["utilisation_ratio"] is None


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("calc.bearing_life", {"c_n": 100, "p_n": 0, "speed_rpm": 1000}),
        ("calc.bearing_life", {"c_n": 1e300, "p_n": 0.001, "speed_rpm": 1200}),
        ("calc.bearing_life", {"c_n": 100, "p_n": 10, "speed_rpm": 0}),
        ("calc.bearing_life", {"c_n": 100, "p_n": 10, "speed_rpm": 10, "c0_n": 0}),
        ("calc.fatigue", {"sigma_a_mpa": -1, "sigma_m_mpa": 10, "se_mpa": 200, "uts_mpa": 400}),
        (
            "calc.fatigue",
            {"sigma_a_mpa": 1, "sigma_m_mpa": 10, "se_mpa": 200, "uts_mpa": 400, "criterion": "soderberg"},
        ),
        ("calc.fatigue", {"sigma_a_mpa": 0, "sigma_m_mpa": 0, "se_mpa": 200, "uts_mpa": 400}),
        ("calc.pin", {"d_mm": 5, "load_n": 500, "shear_planes": 0}),
        ("calc.pin", {"d_mm": 5, "load_n": 500, "material": "printer:fdm_generic_0.4"}),
        ("calc.weld", {"kind": "butt", "leg_mm": 5, "length_mm": 20, "load_n": 500, "allowable_mpa": -5}),
    ],
)
def test_invalid(op, params):
    with pytest.raises(CadError) as err:
        call(op, **params)
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_MISSING", "E_PROFILE_INVALID"} and err.value.fix

"""Numerical reference cases for section, beam, column, torsion and plate calculators."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


def test_rectangle() -> None:
    result = call("calc.section", shape="rect", dims={"b_mm": "2 cm", "h_mm": 10})
    assert result.data["ixx_mm4"] == pytest.approx(1666.666667)
    assert result.data["iyy_mm4"] == pytest.approx(6666.666667)
    assert result.data["zx_mm3"] == pytest.approx(2000 / 6)
    assert result.data["zy_mm3"] == pytest.approx(4000 / 6)
    assert result.data["centroid_mm"] == [10, 5]
    assert result.data["area_mm2"] == 200
    assert result.data["j_mm4"] == pytest.approx(25000 / 3)


@pytest.mark.parametrize(
    ("shape", "dims", "area", "x", "y"),
    [
        ("circle", {"d_mm": 10}, math.pi * 25, 5, 5),
        ("tube", {"od_mm": 10, "id_mm": 8}, math.pi * 9, 5, 5),
        ("tube", {"od_mm": 10, "t_mm": 1}, math.pi * 9, 5, 5),
        ("rect_tube", {"width_mm": 10, "height_mm": 20, "t_mm": 1}, 56, 5, 10),
        ("i", {"b": 10, "h": 20, "tw": 2, "tf": 3}, 88, 5, 10),
        ("channel", {"b": 10, "h": 20, "tw": 2, "tf": 3}, 88, 328 / 88, 10),
        ("angle", {"b": 10, "h": 8, "t": 2}, 32, 112 / 32, 80 / 32),
    ],
)
def test_profiles(shape: str, dims: dict, area: float, x: float, y: float) -> None:
    props = call("calc.section", shape=shape, dims=dims).data
    assert props["area_mm2"] == pytest.approx(area)
    assert props["centroid_mm"] == pytest.approx([x, y])
    if shape == "rect_tube":
        assert props["ixx_mm4"] == pytest.approx((10 * 20**3 - 8 * 18**3) / 12)
    if shape == "angle":
        assert props["ixx_mm4"] == pytest.approx((10 * 8**3 - 8 * (8**3 - 2**3)) / 3 - area * y * y)
        assert props["zy_mm3"] == pytest.approx(props["iyy_mm4"] / (10 - x))
    if shape == "tube":
        assert props["j_mm4"] == pytest.approx(math.pi * (10**4 - 8**4) / 32)


@pytest.mark.parametrize(
    ("shape", "dims", "code"),
    [
        ("circle", {"d": -5}, "E_PARAM_RANGE"),
        ("tube", {"od": 10, "id": 10}, "E_PARAM_RANGE"),
        ("tube", {"od": 10, "id": 8, "t": 1}, "E_PARAM_CONFLICT"),
        ("rect", {"b": 10, "b_mm": 10, "h_mm": 10}, "E_PARAM_CONFLICT"),
        ("rect_tube", {"b": 10, "h": 6, "t": 4}, "E_PARAM_RANGE"),
        ("channel", {"b": 1, "h": 2, "t": 2}, "E_PARAM_RANGE"),
        ("angle", {"b": 2, "h": 4, "tf": 2}, "E_PARAM_MISSING"),
        ("rect", {"depth": 1}, "E_PARAM_UNKNOWN"),
        ("rect", {"b": 10, "h": "5 N"}, "E_UNIT_DIMENSION"),
    ],
)
def test_bad_section(shape: str, dims: dict, code: str) -> None:
    with pytest.raises(CadError) as err:
        call("calc.section", shape=shape, dims=dims)
    assert err.value.code == code


def test_cantilever() -> None:
    params = {"case": "cantilever_end", "length_mm": "10 cm", "load_n": 10, "e_mpa": "2 GPa"}
    data = call("calc.beam", **params, section={"shape": "rect", "dims": {"b": 10, "h": 10}}).data
    assert data["max_deflection_mm"] == pytest.approx(2)
    assert data["max_stress_mpa"] == pytest.approx(6)
    assert data["max_moment_nmm"] == 1000
    assert data["max_shear_n"] == 10
    thin = call("calc.beam", **params, section={"shape": "rect", "b_mm": 10, "h_mm": 5})
    assert thin.data["max_deflection_mm"] == pytest.approx(16)
    assert thin.data["max_stress_mpa"] == pytest.approx(24)


@pytest.mark.parametrize(
    ("case", "deflection", "moment", "shear", "slope"),
    [
        ("cantilever_end", 320, 1200, 12, 4),
        ("cantilever_udl", 120, 600, 12, 4 / 3),
        ("simple_center", 20, 300, 6, 0.5),
        ("simple_udl", 12.5, 150, 6, 1 / 3),
        ("fixed_center", 5, 150, 6, 0),
        ("fixed_udl", 2.5, 100, 6, 0),
    ],
)
def test_beam_cases(case: str, deflection: float, moment: float, shear: float, slope: float) -> None:
    load = {"w_n_per_mm": "120 N/m"} if case.endswith("udl") else {"load_n": 12}
    data = call("calc.beam", case=case, length_mm=100, i_mm4=1250, c_mm=5, e_mpa=10000, **load).data
    assert data["max_deflection_mm"] == pytest.approx(deflection / 1000)
    assert data["max_shear_n"] == pytest.approx(shear)
    assert data["max_moment_nmm"] == pytest.approx(moment)
    assert data["max_stress_mpa"] == pytest.approx(moment / 250)
    assert data["end_slope_deg"] == pytest.approx(math.degrees(slope * 0.0012))


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"material": "material:pla"}, "E_PARAM_CONFLICT"),
        ({"w_n_per_mm": 1}, "E_PARAM_CONFLICT"),
        ({"section": {"shape": "circle", "d_mm": 1}}, "E_PARAM_CONFLICT"),
        ({"c_mm": None}, "E_PARAM_MISSING"),
        ({"e_mpa": 0}, "E_PARAM_RANGE"),
        ({"i_mm4": 0}, "E_PARAM_RANGE"),
        ({"case": "simple_udl"}, "E_PARAM_CONFLICT"),
    ],
)
def test_bad_beam(params: dict, code: str) -> None:
    values = {"case": "cantilever_end", "length_mm": 100, "i_mm4": 100, "c_mm": 5, "load_n": 20, "e_mpa": 3000}
    assert envelope("calc.beam", **(values | params))["error"]["code"] == code


def test_column() -> None:
    dims = call("calc.section", shape="circle", dims={"d_mm": 20}).data
    params = {"material": "material:steel_generic", "area_mm2": dims["area_mm2"], "i_mm4": dims["ixx_mm4"]}
    long = call("calc.column", length_mm=1000, **params).data
    assert long["slenderness"] == pytest.approx(200)
    assert long["euler_load_n"] == long["critical_load_n"] == pytest.approx(16278.295, abs=0.01)
    assert long["johnson_load_n"] is None
    short = call("calc.column", length_mm=500, k_factor=0.5, **params).data
    assert short["slenderness"] == pytest.approx(50)
    assert (
        short["johnson_load_n"]
        == short["critical_load_n"]
        == pytest.approx(250 * 100 * math.pi * (1 - 250 * 50**2 / (4 * math.pi**2 * 210000)))
    )
    elastic = call("calc.column", length_mm=500, e_mpa=210000, i_mm4=400, area_mm2=20).data
    assert elastic["johnson_load_n"] is None
    assert elastic["critical_load_n"] == elastic["euler_load_n"]


def test_torsion() -> None:
    params = {"length_mm": 100, "torque_nmm": "10 N*m", "g_mpa": 79300}
    data = call("calc.torsion", shape="circle", dims={"d_mm": 10}, **params).data
    assert data["twist_deg"] == pytest.approx(0.736, abs=0.0001)
    assert data["max_shear_mpa"] == pytest.approx(50.93, abs=0.001)
    tube = call("calc.torsion", shape="tube", dims={"od_mm": 10, "id_mm": 5}, **params).data
    assert tube["twist_deg"] == pytest.approx(data["twist_deg"] * 16 / 15)
    for b, h, alpha, beta in [(10, 10, 0.208, 0.1406), (10, 20, 0.246, 0.229), (20, 10, 0.246, 0.229)]:
        rect = call("calc.torsion", shape="rect", dims={"b": b, "h": h}, **params).data
        assert rect["j_mm4"] == pytest.approx(beta * max(b, h) * 10**3, rel=0.003)
        assert rect["max_shear_mpa"] == pytest.approx(10000 / (alpha * max(b, h) * 100), rel=0.003)


def test_plate() -> None:
    params = {"a_mm": 100, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000}
    simple = call("calc.plate", case="ss_rect_uniform", b_mm=100, **params).data
    assert simple["solution"] == "levy"
    assert simple["max_deflection_mm"] == pytest.approx(0.079215877)
    assert simple["max_stress_mpa"] == pytest.approx(7.182956945)
    table = call("calc.plate", case="ss_rect_uniform", b_mm=100, solver="table", **params).data
    assert table["solution"] == "roark"
    assert table["max_deflection_mm"] == pytest.approx(0.0793, abs=0.00005)
    assert table["max_stress_mpa"] == pytest.approx(7.185)
    fixed = call("calc.plate", case="fixed_rect_uniform", b_mm=120, **params).data
    assert fixed["max_deflection_mm"] == pytest.approx(0.0188 * 1e6 / 560000)
    assert fixed["max_stress_mpa"] == pytest.approx(0.3834 * 25)
    circle = call("calc.plate", case="fixed_circ_uniform", **params).data
    assert circle["max_stress_mpa"] == pytest.approx(18.75)
    supported = call("calc.plate", case="ss_circ_uniform", **params).data
    assert supported["max_deflection_mm"] == pytest.approx(circle["max_deflection_mm"] * 5.3 / 1.3)
    no_poisson = call("calc.plate", case="ss_rect_uniform", b_mm=100, poisson_ratio=0, **params).data
    assert no_poisson["max_stress_mpa"] == pytest.approx(simple["max_stress_mpa"] / 1.3, rel=0.001)
    assert no_poisson["max_deflection_mm"] == pytest.approx(simple["max_deflection_mm"] / 0.91)
    with pytest.raises(CadError, match="E_PARAM_CONFLICT"):
        call("calc.plate", case="fixed_circ_uniform", b_mm=10, **params)
    with pytest.raises(CadError, match="E_PARAM_MISSING"):
        call("calc.plate", case="ss_rect_uniform", **params)

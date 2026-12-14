"""Unit conversion, signed temperature differences, bend geometry and bounded expressions."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


def test_bend() -> None:
    params = {"angle_deg": 90, "radius_mm": 1, "thickness_mm": 1}
    for k, allowance in [(0.33, 2.0892), (0.44, 2.2619)]:
        d = call("calc.bend_allowance", **params, k_factor=k).data
        assert d["outside_setback_mm"] == pytest.approx(2)
        assert d["allowance_mm"] == pytest.approx(allowance, abs=0.0001)
        assert d["deduction_mm"] == pytest.approx(4 - allowance, abs=0.0001)
        assert d == call("calc.bend_allowance", **(params | {"angle_deg": "-1.5707963267948966 rad"}), k_factor=k).data
    with pytest.raises(CadError, match="E_PARAM_RANGE"):
        call("calc.bend_allowance", **params, k_factor=1.1)
    with pytest.raises(CadError, match="E_PARAM_RANGE"):
        call("calc.bend_allowance", **(params | {"angle_deg": 180}), k_factor=0.4)


def test_thermal() -> None:
    params = {"length_mm": 100, "delta_c": 50, "alpha_per_c": 23.1e-6}
    data = call("calc.thermal_expansion", **params).data
    assert data["delta_mm"] == pytest.approx(0.1155)
    assert data["strain_ratio"] == pytest.approx(0.001155)
    cold = call("calc.thermal_expansion", length_mm="0.1 m", delta_c="-90 F", material="material:steel_s235")
    assert cold.data["delta_mm"] == pytest.approx(-0.06)
    assert envelope("calc.thermal_expansion", **params, material="material:pla")["error"]["code"] == "E_PARAM_CONFLICT"
    assert (
        envelope("calc.thermal_expansion", length_mm=10, delta_c=40, material="printer:fdm_generic_0.4")["error"][
            "code"
        ]
        == "E_PROFILE_INVALID"
    )


def test_expr() -> None:
    assert call("calc.expr", expr="1in + 3mm").data["value"] == pytest.approx(28.4)
    assert call("calc.expr", expr="1.5kN / 20MPa").data["value"] == 75
    assert call("calc.expr", expr="pi*(d/2)**2", vars={"d": 20}).data["value"] == pytest.approx(100 * math.pi)
    assert call("calc.expr", expr="within(vars.sample[0], 5mm, 0.1mm)", vars={"sample": [5.05]}).data["value"] is True
    assert call("calc.expr", expr="sum([2,4,8]) / 2").data["value"] == 7


@pytest.mark.parametrize(
    "expr",
    ["", "unknown", "2**65", "1/0", "1e309", "(1).__class__", "open('x')", "[i for i in [1]]", "__import__('os')"],
)
def test_invalid_expression(expr: str) -> None:
    with pytest.raises(CadError, match="E_EXPR_INVALID"):
        call("calc.expr", expr=expr)

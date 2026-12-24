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


def test_expr_reply() -> None:
    """What an agent reads: the sum itself with its unit, not four digits of it (237.65, 1234.56 + 254 = 1488.56)."""
    for text, value, unit in (
        ("237.35 + 0.3", 237.65, None),
        ("120.45 + 0.3", 120.75, None),
        ("12345.5*2", 24691, None),
        ("123456.789", 123456.789, None),
        ("99999.5", 99999.5, None),
        ("1234.56mm + 10in", 1488.56, "mm"),
        ("5000N*mm", 5000, "nmm"),
        ("1kN/20mm**2", 2.5, "mpa"),
        ("2000h", 7200000, "s"),
        ("[237.65, 1in]", [237.65, 25.4], None),
        ("0.1 + 0.2 - 0.3", 0, None),
        ("cos(90deg)", 0, None),
        ("1e-15 * 2", 2e-15, None),
    ):
        for detail in ("normal", "full"):
            reply = envelope("calc.expr", expr=text, detail=detail)
            assert reply["data"] == ({"value": value, "unit": unit} if unit else {"value": value}), text
        if not isinstance(value, list):
            assert reply["summary"] == f"value {value:.12g}" + (f" {unit}" if unit else "")
    third = envelope("calc.expr", expr="1000/3")["data"]["value"]
    assert abs(third - 1000 / 3) <= 1e-9 * third


def test_expr_with_converted_and_unclear_values() -> None:
    """500 lbf are 2.22 kN, 5 % are 1.25 times 4 %, 420 g are 84 % of 0.5 kg, and 60 - 20 = 40 K exceed 35 K."""
    given = {
        "load_lbf": 500,
        "strain_pct": 4,
        "mass_g": 420,
        "top_degc": 60,
        "limit_k": 35,
        "foot": 12,
        "gap_microns": 40,
    }
    for text, value in (
        ("load_lbf * 4.448 / 1000 <= 2kN", False),
        ("5pct / strain_pct", 1.25),
        ("100 * mass_g / 0.5kg <= 85pct", True),
        ("top_degc - 20C <= limit_k", False),
        ("20mm + foot", 32),
        ("gap_microns >= 50um", False),
    ):
        assert envelope("calc.expr", expr=text, vars=given)["data"]["value"] == value, text
    for text, advice in (
        ("mass_g <= 1,000g", "write 1000 instead of 1,000"),
        ("load_lbf * 2224 <= 2000N", "to convert, leave the step out"),
    ):
        reply = envelope("calc.expr", expr=text, vars=given)
        assert reply["error"]["code"] == "E_EXPR_INVALID" and advice in reply["error"]["fix"], reply["error"]


def test_expr_names_a_rate() -> None:
    """12 mm over 2 m are 6 mm/m. Beside a plain number the formula would have two readings, but with its unit the value
    has one, and the next formula goes on with it."""
    given = {"drop_mm": 12, "span_m": 2, "flat_um": 30, "size_mm": 10, "all_mm": 24}
    for text, data in (
        ("drop_mm / span_m", {"value": 6, "unit": "mm/m"}),
        ("flat_um / size_mm", {"value": 3, "unit": "um/mm"}),
        ("drop_mm / all_mm", {"value": 0.5}),
        ("drop_mm / span_m / 1000", {"value": 0.006}),
    ):
        reply = envelope("calc.expr", expr=text, vars=given)
        assert reply["data"] == data and reply["summary"] == " ".join(["value", *map(str, data.values())]), text
        assert envelope("calc.expr", expr="r.value <= 5", vars={"r": reply["data"]})["data"]["value"] is (
            data["value"] <= 5
        )
    beside_one = envelope("calc.expr", expr="r.value <= 5mm/1m", vars={"r": {"value": 6, "unit": "mm/m"}})
    assert beside_one["data"]["value"] is False
    assert "a rate or a pure number" in envelope("calc.expr", expr="drop_mm / span_m <= 5", vars=given)["error"]["msg"]


def test_expr_unit_is_left_out_when_it_is_open() -> None:
    """d has no unit, so pi/4 d^2 x 5 mm may be a volume; a value converted by hand is not in the unit of its name."""
    for text, given in (
        ("pi*(d/2)**2 * 5mm", {"d": 20}),
        ("time_s / 3600", {"time_s": 18000}),
        ("mass_g + 100*sag_mm", {"mass_g": 5, "sag_mm": 0.1}),
        ("a / b", {"a": 3, "b": 4}),
        ("wall_mm / gap_mm", {"wall_mm": 3, "gap_mm": 4}),
        ("wall_mm <= 3mm", {"wall_mm": 3}),
    ):
        assert set(envelope("calc.expr", expr=text, vars=given)["data"]) == {"value"}, text
    assert envelope("calc.expr", expr="life.l10_h + 500h", vars={"life": {"l10_h": 2083.33}})["data"] == {
        "value": 2583.33,
        "unit": "h",
    }

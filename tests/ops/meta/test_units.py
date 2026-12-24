"""Acceptance tests of meta.units (section 8.16). Expected values are the exact definitions of the units:
1 in = 25.4 mm, 1 lbf = 4.4482216152605 N, 1 deg = pi / 180 rad, T[K] = T[degC] + 273.15, T[F] = 1.8 T[degC] + 32.
"""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_inch_to_mm() -> None:
    """0.25 in = 0.25 x 25.4 = 6.35 mm, the internal unit of length."""
    data = call("meta.units", value="0.25 in").data
    assert data["canonical_value"] == approx(6.35, rel=1e-12)
    assert (data["canonical_unit"], data["unit"], data["dimension"]) == ("mm", "mm", "length")
    assert data["value"] == approx(6.35, rel=1e-12)


@pytest.mark.parametrize(
    ("value", "to", "expected", "canonical", "canonical_unit"),
    [
        ("0.5 in", "cm", 1.27, 12.7, "mm"),
        ("2 kN", "lbf", 2000.0 / 4.4482216152605, 2000.0, "n"),
        ("30deg", "rad", math.pi / 6.0, 30.0, "deg"),
        ("5 N/m", "n_per_mm", 0.005, 0.005, "n_per_mm"),
        ("0.01 in/px", "um/px", 254.0, 0.254, "mm_per_px"),
        ("1 MPa", "psi", 1e6 / 6894.757293168361, 1.0, "mpa"),
    ],
)
def test_named_target_units(value: str, to: str, expected: float, canonical: float, canonical_unit: str) -> None:
    """A spelling (cm, lbf, rad, psi) or a unit symbol (n_per_mm) as the target: value = SI / target factor."""
    data = call("meta.units", value=value, to=to).data
    assert data["value"] == approx(expected, rel=1e-12)
    assert data["unit"] == to
    assert data["canonical_value"] == approx(canonical, rel=1e-12)
    assert data["canonical_unit"] == canonical_unit


def test_temperature_offsets() -> None:
    """300 K is an absolute temperature: 300 - 273.15 = 26.85 degC, (26.85 x 1.8) + 32 = 80.33 F; 0 C is
    273.15 K. The symbol c is the temperature difference: a difference of 300 K is one of 300 C."""
    data = call("meta.units", value="300 K").data
    assert (data["canonical_unit"], data["dimension"]) == ("degc", "temperature")
    assert data["canonical_value"] == approx(26.85, rel=1e-12)
    assert call("meta.units", value="300 K", to="F").data["value"] == approx(80.33, rel=1e-12)
    assert call("meta.units", value="0 C", to="K").data["value"] == approx(273.15, rel=1e-12)
    difference = call("meta.units", value="300 K", to="c").data
    assert difference["dimension"] == "temperature_difference" and difference["value"] == approx(300.0, rel=1e-12)


def test_spelling_of_two_dimensions() -> None:
    """N*mm is the internal torque unit (nmm) and also a spelling of energy (1 N*mm = 1e-3 J). Without to it reads
    as torque, 5 N*mm = 5 nmm; to picks the dimension: 5 N*mm = 0.005 N*m = 5e-3 / (4.4482216152605 x 0.0254) =
    0.04425373 lbf*in (torque), and 0.005 J (energy)."""
    data = call("meta.units", value="5 N*mm").data
    assert (data["dimension"], data["canonical_unit"]) == ("torque", "nmm")
    assert data["value"] == approx(5.0, rel=1e-12)
    assert call("meta.units", value="5 N*mm", to="nmm").data["value"] == approx(5.0, rel=1e-12)
    assert call("meta.units", value="5 N*mm", to="N*m").data["value"] == approx(0.005, rel=1e-12)
    lbf_in = call("meta.units", value="5 N*mm", to="lbf*in").data
    assert lbf_in["dimension"] == "torque"
    assert lbf_in["value"] == approx(5e-3 / (4.4482216152605 * 0.0254), rel=1e-12)
    energy = call("meta.units", value="5 N*mm", to="J").data
    assert energy["dimension"] == "energy" and energy["value"] == approx(0.005, rel=1e-12)


def test_summary_has_seven_digits() -> None:
    """The summary carries 7 significant digits: 2000 / 4.4482216152605 = 449.6179 lbf."""
    from cad_for_ai.testing import envelope

    env = envelope("meta.units", value="2 kN", to="lbf")
    assert env["summary"] == "2 kN = 449.6179 lbf (force)"


def test_the_reply_keeps_the_digits() -> None:
    """99 in = 99 x 25.4 = 2514.6 mm, and 1 lbf = 4.4482216152605 N: the only purpose of the operation is the number, so
    the reply has 12 digits of it (value_text: 7)."""
    from cad_for_ai.testing import envelope

    env = envelope("meta.units", value="99 in")
    assert env["data"]["value_text"] == "2514.6"
    assert env["data"]["value"] == 2514.6 and env["data"]["canonical_value"] == 2514.6
    assert envelope("meta.units", value="1 lbf")["data"]["value"] == 4.44822161526
    assert call("meta.units", value="99 in").data["value"] == approx(2514.6, rel=1e-12)


def test_listing() -> None:
    """A dimension, a unit without a number, or '?' lists spellings instead of converting: torque has N*mm Nmm N*cm
    Nm lbf*in with internal unit nmm; N*mm belongs to torque and to energy; '?' lists every convertible dimension
    once with its internal unit (length mm, angle deg, force n), and no money units (never converted)."""
    torque = call("meta.units", value="torque").data
    assert torque["units"]["rows"] == [["torque", "nmm", "N*mm Nmm N*cm Ncm N*m Nm lbf*in"]]
    assert (torque["dimension"], torque["canonical_unit"]) == ("torque", "nmm")
    both = call("meta.units", value="N*mm").data["units"]["rows"]
    assert [row[0] for row in both] == ["torque", "energy"]
    every = call("meta.units", value="?").data["units"]["rows"]
    units = {row[0]: row[1] for row in every}
    assert len(units) == len(every)
    assert (units["length"], units["angle"], units["force"]) == ("mm", "deg", "n")
    assert "money" not in units


@pytest.mark.parametrize(
    ("params", "code", "param"),
    [
        ({"value": "12"}, "E_PARAM_TYPE", "value"),
        ({"value": ""}, "E_PARAM_TYPE", "value"),
        ({"value": "3 furlong"}, "E_UNIT_UNKNOWN", "value"),
        ({"value": "furlong"}, "E_UNIT_UNKNOWN", "value"),
        ({"value": "1 in", "to": "kg"}, "E_UNIT_DIMENSION", "to"),
        ({"value": "1 in", "to": "parsec"}, "E_UNIT_UNKNOWN", "to"),
    ],
)
def test_errors(params: dict, code: str, param: str) -> None:
    """A plain number has no unit to read, an empty value nothing; unknown spellings and a target of another
    dimension are errors on the parameter at fault; errors on to list the value's spellings in allowed."""
    with pytest.raises(CadError) as info:
        call("meta.units", **params)
    assert info.value.code == code
    assert info.value.param == param
    if param == "to":
        assert {"mm", "in", "ft"} <= set(info.value.allowed or ())

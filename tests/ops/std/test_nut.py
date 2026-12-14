"""Hexagon nuts, regular and thin."""

import math

import pytest

from cad_for_ai.testing import call


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("standard,h", [("ISO4032", 5.2), ("ISO4035", 3.2)])
def test_hex_nut(kernel: str, standard: str, h: float) -> None:
    result = call("std.nut", standard=standard, kernel=kernel)
    assert result.data["m_mm"] == h and result.data["e_mm"] == 11.05 and result.data["s_mm"] == 10
    volume = h * (math.sqrt(3) / 2 * 100 - math.pi * 3**2)
    assert result.data["mass_g"] == pytest.approx(volume * 0.00785, rel=0.001)
    model = result.models["out"]
    assert model.bbox()[1] == pytest.approx((10 / math.sqrt(3), 5, h), abs=1e-5)

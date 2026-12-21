"""Check the calculator acceptance values against the case inputs."""

import math

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.calc import service  # noqa: F401 - register operations


def test_fillet_weld() -> None:
    (case,) = acceptance("calc.weld")
    p = case.params
    throat = p["leg_mm"] * math.sin(math.pi / 4)
    assert case.expect["throat_mm"][0] == pytest.approx(throat)
    assert case.expect["shear_stress_mpa"][0] == pytest.approx(p["load_n"] / (throat * p["length_mm"]))


def test_goodman() -> None:
    (case,) = acceptance("calc.fatigue")
    p = case.params
    utilisation = p["sigma_a_mpa"] / p["se_mpa"] + p["sigma_m_mpa"] / p["uts_mpa"]
    assert case.expect["safety_factor"][0] * utilisation == pytest.approx(1)


def test_bearing_life() -> None:
    (case,) = acceptance("calc.bearing_life")
    p = case.params
    rev = 1e6 * (p["c_n"] / p["p_n"]) ** 3
    assert case.expect["l10_rev"][0] == pytest.approx(rev)
    assert case.expect["l10_h"][0] * 60 * p["speed_rpm"] == pytest.approx(rev)


def test_single_shear_pin() -> None:
    (case,) = acceptance("calc.pin")
    area = math.pi * (case.params["d_mm"] / 2) ** 2
    assert area * case.expect["shear_stress_mpa"][0] == pytest.approx(case.params["load_n"])

"""Ground spring reconstruction is sensitive to integration over trimmed B-spline faces."""

import math

import pytest

from cad_for_ai.testing import call


@pytest.mark.brep
@pytest.mark.integration
def test_ground_coil_volume_and_mass():
    spring = call("std.spring", wire_d_mm=1, mean_d_mm=10, free_length_mm=25, active_coils=4.5, kernel="brep").models[
        "out"
    ]
    # Swept area times circumference for 6.5 turns, minus two circular segments integrated
    # up to half a turn of the 1.001 mm end pitch. Integral of segment area is 2r^3/3.
    expected = math.pi**2 * 10 * 6.5 / 4 - 2 * math.pi * 10 / 1.001 * (2 * 0.5**3 / 3)
    mass = call("measure.mass", model=spring, density_g_cm3=1).data
    info = call("measure.summary", model=spring).data
    assert mass["volume_mm3"] == pytest.approx(expected, abs=1e-4)
    assert mass["mass_g"] == pytest.approx(expected / 1000, abs=1e-7)
    assert info["volume_mm3"] == pytest.approx(expected, abs=1e-4)

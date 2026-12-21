"""Independent checks for the standard parts acceptance examples."""

import math

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.std import (
    planned,  # noqa: F401 - register interfaces
    transmission,  # noqa: F401
)


def test_gear_geometry() -> None:
    (helical,) = acceptance("std.gear_helical")
    p = helical.params
    normal_d = helical.expect["pitch_d_mm"][0] * math.cos(math.radians(p["helix_deg"]))
    assert normal_d == pytest.approx(p["module_mm"] * p["teeth"])
    (bevel,) = acceptance("std.gear_bevel")
    p = bevel.params
    assert math.tan(math.radians(bevel.expect["pitch_angle_deg"][0])) == pytest.approx(p["teeth"] / p["mate_teeth"])
    assert bevel.expect["pitch_d_mm"][0] == pytest.approx(p["module_mm"] * p["teeth"])
    (worm,) = acceptance("std.worm")
    p = worm.params
    lead = math.pi * p["module_mm"] * p["starts"]
    assert worm.expect["lead_mm"][0] == pytest.approx(lead)
    assert worm.expect["ratio"][0] == p["wheel_teeth"] / p["starts"]
    assert math.tan(math.radians(worm.expect["lead_angle_deg"][0])) == pytest.approx(lead / (math.pi * p["d_mm"]))


def test_pulley_pitch_is_an_arc_and_sprocket_pitch_is_a_chord() -> None:
    (pulley,) = acceptance("std.pulley")
    (sprocket,) = acceptance("std.sprocket")
    assert math.pi * pulley.expect["pitch_d_mm"][0] / pulley.params["teeth"] == pytest.approx(2)
    assert sprocket.expect["pitch_d_mm"][0] * math.sin(math.pi / sprocket.params["teeth"]) == pytest.approx(12.7)


def test_tabulated_dimensions() -> None:
    (key,) = acceptance("std.key")
    assert key.params["shaft_d_mm"] == 20
    assert [key.expect[k][0] for k in ("b_mm", "h_mm", "t1_mm")] == [6, 6, 3.5]
    (ring,) = acceptance("std.retaining_ring")
    assert (ring.params["standard"], ring.params["d_mm"]) == ("DIN471", 10)
    assert (ring.expect["groove_d_mm"][0], ring.expect["thickness_mm"][0]) == (9.6, 1)


def test_groove_and_threads() -> None:
    (groove,) = acceptance("std.oring_groove")
    squeeze = 100 * (1 - groove.params["depth_mm"] / groove.params["cs_mm"])
    assert groove.expect["squeeze_pct"][0] == pytest.approx(squeeze)
    (unc,) = acceptance("std.unc")
    assert unc.params["size"] == "1/4-20"
    assert unc.expect["d_mm"][0] * 4 == pytest.approx(25.4)
    assert unc.expect["pitch_mm"][0] * 20 == pytest.approx(25.4)
    (trapezoidal,) = acceptance("std.trapezoidal")
    diameter, pitch = map(float, trapezoidal.params["spec"].removeprefix("Tr").split("x"))
    assert trapezoidal.expect["d2_mm"][0] == pytest.approx(diameter - pitch / 2)


def test_pin_and_square_section() -> None:
    (pin,) = acceptance("std.pin")
    value, tolerance = pin.expect["volume_mm3"]
    assert value == pytest.approx(math.pi * (pin.params["d_mm"] / 2) ** 2 * pin.params["length_mm"])
    assert tolerance == 0.02
    (section,) = acceptance("std.extrusion")
    side = float(section.params["profile"].removeprefix("square"))
    assert section.expect["area_mm2"][0] == pytest.approx(side**2)
    assert section.expect["ixx_mm4"][0] == pytest.approx(side**4 / 12)

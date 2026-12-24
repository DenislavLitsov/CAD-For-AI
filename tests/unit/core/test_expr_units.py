"""Units in the expression language (section 4.14): a literal is converted into the unit of the name it meets, kinds do
not mix, powers belong to the formula, and numbers in quotes are numbers.

Expected values come from the definitions of the units: 1 h = 60 min = 3600 s, 1 d = 24 h, 1 ml = 1000 mm3, 1 in = 25.4
mm, 1 N*m = 1000 N*mm = 1 J, 1 MPa = 1 N/mm2 = 10 bar, 1 rpm = 6 deg/s, 180 deg = pi rad, T[degC] = T[K] - 273.15 =
(T[F] - 32) x 5/9.
"""

from __future__ import annotations

import itertools
import math
import random
import time
from typing import Any

import pytest

from cad_for_ai.core.endings import ending
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate, evaluate_with_unit, explain
from cad_for_ai.core.quantity import Trust


def _data(**metrics: Any) -> dict[str, Any]:
    """The names a limit sees: the metrics of one result."""
    return {"data": metrics}


def _eval(text: str, env: dict[str, Any] | None = None, **variables: Any) -> Any:
    return evaluate(compile_expr(text), {**(env or {}), **variables})


def _refused(text: str, env: dict[str, Any] | None = None, **variables: Any) -> str:
    with pytest.raises(CadError) as info:
        _eval(text, env, **variables)
    assert info.value.code == "E_EXPR_INVALID"
    return info.value.msg


# every unit a result name can end in: the metric, a literal, and the size of the literal in the metric's unit
LITERALS = [
    ("time_h", "40h", 40),
    ("time_h", "40min", 40 / 60),
    ("time_h", "40d", 960),
    ("time_h", "40s", 40 / 3600),
    ("volume_ml", "40ml", 40),
    ("volume_ml", "40l", 40000),
    ("volume_ml", "40cm3", 40),
    ("volume_ml", "40mm3", 0.04),
    ("margin_um", "40um", 40),
    ("margin_um", "40mm", 40000),
    ("travel_m", "40m", 40),
    ("travel_m", "40mm", 0.04),
    ("travel_m", "40km", 40000),
    ("mass_kg", "40kg", 40),
    ("mass_kg", "40g", 0.04),
    ("speed_rpm", "40rpm", 40),
    ("speed_rpm", "40deg/s", 40 / 6),
    ("size_gb", "40MB", 0.04),
    ("moment_nmm", "40N*mm", 40),
    ("moment_nmm", "40Nmm", 40),
    ("moment_nmm", "40N*m", 40000),
    ("moment_nmm", "40Nm", 40000),
    ("energy_j", "40J", 40),
    ("energy_j", "40N*m", 40),
    ("energy_j", "40N*mm", 0.04),
    ("heat_c", "40K", 40),
    ("heat_c", "40C", 40),
    ("heat_c", "40F", 40 * 5 / 9),
    ("wall_mm", "40mm", 40),
    ("wall_mm", "40um", 0.04),
    ("wall_mm", "40in", 1016),
    ("area_mm2", "40cm2", 4000),
    ("volume_mm3", "40ml", 40000),
    ("mass_g", "40kg", 40000),
    ("load_n", "40kN", 40000),
    ("stress_mpa", "40bar", 4),
    ("stress_mpa", "40N/mm2", 40),
    ("stress_mpa", "40N/mm**2", 40),
    ("time_s", "40min", 2400),
    ("turn_deg", "40rad", 40 * 180 / math.pi),
    ("speed_mm_s", "40m/s", 40000),
    ("rate_n_per_mm", "40N/m", 0.04),
    ("rate_n_per_mm", "40n_per_mm", 40),
    ("squeeze_pct", "40pct", 40),
    ("fill_ratio", "40pct", 0.4),
    ("density_g_cm3", "40kg/m3", 0.04),
    ("top_degc", "40C", 40),
    ("top_degc", "400K", 126.85),
    ("top_degc", "212F", 100),
]


@pytest.mark.parametrize(("name", "literal", "size"), LITERALS)
def test_a_literal_is_compared_in_the_unit_of_the_name(name: str, literal: str, size: float) -> None:
    """A value one percent below and one percent above the limit, on both sides of the comparison."""
    low, high = size - abs(size) / 100, size + abs(size) / 100
    for value, small in ((low, True), (high, False)):
        env = _data(**{name: value})
        assert _eval(f"{name} <= {literal}", env) is small
        assert _eval(f"{literal} >= {name}", env) is small
        assert _eval(f"data.{name} > {literal}", env) is not small
        assert _eval(f"within({name}, {literal}, 0)", env) is False
    shown = explain(compile_expr(f"{name} <= {literal}"), _data(**{name: high}))
    assert shown["lhs"] == high and shown["rhs"] == pytest.approx(size, rel=1e-12) and shown["result"] is False


def test_plain_numbers_count_in_the_unit_of_the_name() -> None:
    env = _data(l10_h=2083.0, capacity_ml=49.0, min_gap_mm=0.344)
    assert _eval("l10_h >= 2000 and l10_h < 2100 and capacity_ml <= 50 and min_gap_mm < 0.35", env) is True
    assert _eval("l10_h + 17", env) == 2100
    # beside a literal a plain number counts in the standard unit of its kind, as before
    assert _eval("1in + 0.6") == pytest.approx(26, rel=1e-12)
    assert _eval("growth < 0.2mm", growth=0.1155) is True


def test_names_of_one_kind_are_compared_in_one_unit() -> None:
    """Five hours are 18000 seconds; a cup of 40 ml holds 40000 mm3."""
    assert _eval("time_h <= vars.limit_s", _data(time_h=5.0), vars={"limit_s": 17000}) is False
    assert _eval("time_h <= vars.limit_s", _data(time_h=5.0), vars={"limit_s": 19000}) is True
    assert _eval("capacity_ml >= vars.need_mm3", _data(capacity_ml=40.0), vars={"need_mm3": 41000}) is False
    assert _eval("max(time_h, vars.limit_s)", _data(time_h=5.0), vars={"limit_s": 19000}) == pytest.approx(19 / 3.6)
    assert _eval("life.l10_h >= 2000h", life={"l10_h": 2083.33}) is True


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("5000N*mm", 5000),
        ("1N*mm", 1),
        ("1Nmm", 1),
        ("0.001N*m", 1),
        ("2 * 5000N*mm", 10000),
        ("50N * 100mm", 5000),
        ("5mm**2", 25),
        ("5mm ** 2", 25),
        ("(5mm)**2", 25),
        ("-5mm**2", -25),
        ("5mm2", 5),
        ("5mm^2", 5),
        ("3mm**3", 27),
        ("3mm**5", 243),
        ("pi * 5mm**2", 25 * math.pi),
        ("1kN/20mm**2", 2.5),
        ("1kN/(20mm)**2", 2.5),
        ("20mm*10mm**3/12", 20000 / 12),
        ("10N/mm**2", 10),
        ("10N/mm ** 2", 10),
        ("10N/mm2", 10),
        ("20cm2 / 4mm", 500),
        ("sqrt(16cm2)", 40),
        ("1.5kN / 20MPa", 75),
        ("2m / 5cm", 40),
        ("1h / 1min", 60),
        ("90min + 1h", 9000),
        ("60C - 20C", 40),
        ("20C + 5K", 25),
        ("300K - 280K", 20),
        ("212F", 100),
        ("-4F", -20),
        ("max(1in, 2cm, 9mm)", 25.4),
        ("sum([1in, 2cm, 3])", 48.4),
        ("abs(-3cm)", 30),
        ("7cm // 2cm", 3),
        ("7cm % 2cm", 10),
    ],
)
def test_values_of_literals(text: str, value: float) -> None:
    """A formula of literals gives its value in the standard unit of its kind (mm, mm2, N, MPa, N*mm, s, degC ...)."""
    assert _eval(text) == pytest.approx(value, rel=1e-12)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("sin(30deg)", 0.5),
        ("sin(0.5rad)", math.sin(0.5)),
        ("cos(60deg)", 0.5),
        ("tan(45deg)", 1),
        ("sin(turn_deg)", 0.5),
        ("sin(turn_deg / 2 + 15deg)", 0.5),
        ("sin(radians(turn_deg))", 0.5),
        ("sin(turn_deg * pi / 180)", 0.5),
        ("sin(pi / 180 * turn_deg)", 0.5),
        ("sin(turn_deg / 57.29578)", 0.5),
        ("sin(2 * turn_deg * pi / 360)", 0.5),
        ("tan(1.5 * turn_deg * pi / 180)", 1),
        ("2 * sin(turn_deg * pi / 360) * cos(turn_deg * 0.5 * pi / 180)", 0.5),  # half angles
        ("sin(radians(30))", 0.5),
        ("sin(pi / 6)", 0.5),
        ("sin(x)", 0.5),
        ("radians(180)", math.pi),
        ("radians(turn_deg)", math.pi / 6),
        ("degrees(0.5)", math.degrees(0.5)),
        ("degrees(0.5rad)", math.degrees(0.5)),
        ("10 * radians(turn_deg)", 10 * math.pi / 6),
        # a belt round a drum: exp(mu * angle)
        ("exp(0.3 * turn_deg)", math.exp(0.05 * math.pi)),
        ("exp(0.3 * turn_deg * pi / 180)", math.exp(0.05 * math.pi)),
        ("exp(0.3 * 180deg)", math.exp(0.3 * math.pi)),
    ],
)
def test_angles_keep_their_unit_in_trigonometry(text: str, value: float) -> None:
    """Plain numbers are radians, as documented; an angle with a unit is that angle."""
    assert _eval(text, turn_deg=30, x=math.pi / 6) == pytest.approx(value, rel=1e-6)


@pytest.mark.parametrize(
    "text",
    [
        "wall_mm <= 3deg",
        "3deg >= wall_mm",
        "wall_mm + 5mm2 <= 9",
        "wall_mm - area_mm2 > 0",
        "wall_mm == 5g",
        "max(wall_mm, 5g) > 1",
        "within(wall_mm, 5, 1deg)",
        "area_mm2 >= pi * 5mm",
        "2 * 5mm <= 3deg",
        "torque_nmm <= 5J",
        "torque_nmm <= energy_j",
        "torque_nmm <= 5N",
        "speed_rpm <= 50Hz",
        "wall_mm <= 10K",
        "sin(5mm) > 0",
        "log(5mm) > 0",
        "0 < wall_mm < 3s",
    ],
)
def test_other_kinds_are_refused(text: str) -> None:
    env = _data(wall_mm=2.0, area_mm2=30.0, torque_nmm=100.0, energy_j=2.0, speed_rpm=3000.0)
    assert "deg" in _refused("wall_mm <= 3deg", env) and "length" in _refused("wall_mm <= 3deg", env)
    _refused(text, env)


def test_the_refusal_names_both_values_with_kind_and_unit() -> None:
    message = _refused("l10_h >= 5mm", _data(l10_h=2083.0))
    assert "l10_h is a time in h" in message and "5mm a length in mm" in message


@pytest.mark.parametrize(
    ("text", "result"),
    [
        # converted by hand: the plain factor is the step between the two units
        ("time_s / 3600 <= 5h", False),
        ("time_s / 3600 <= limit_h", False),
        ("time_h * 3600 >= time_s", True),
        ("limit_h >= time_s / 60 / 60 * 0.9", True),
        ("mass_g / 1000 <= 5kg", False),
        ("volume_mm3 / 1000 <= capacity_ml", True),
        ("wall_mm / 25.4 <= 4in", False),
        ("strain_ratio * 100 <= strain_pct", False),
        ("yield_mpa * use_pct / 100 >= stress_mpa", True),
        ("time_h * 3600 / time_s <= 1.01", True),
        # not converted by hand: the factor is a number, not a unit step
        ("time_h / 2 <= 3h", True),
        ("2 * time_h >= 660min", False),
        ("mass_g * 1.1 <= 7kg", True),
        ("time_h <= time_s / 2", False),
        ("time_h / time_s <= 1.01", True),
        ("yield_mpa * use_pct >= stress_mpa", True),
        ("energy_j <= 0.5 * load_n * travel_mm", False),
        ("energy_j <= load_n * travel_mm / 1000", True),
        # plain factors can hide a unit: names alone are then plain numbers
        ("time_s <= wall_mm / 60", False),
        ("mass_g <= volume_mm3 * 0.00124", False),
        ("mass_g + 100 * wall_mm <= 16161", True),
        ("load_n <= mass_kg * 9.81", False),
    ],
)
def test_conversions_by_hand_weights_and_hidden_units(text: str, result: bool) -> None:
    """18000 s = 5 h, 5.2 h = 18720 s, 6 kg, 101.6 mm = 4 in, 0.02 = 2 percent."""
    env = _data(
        time_s=18720.0,
        time_h=5.2,
        limit_h=5.0,
        mass_g=6000.0,
        mass_kg=6.0,
        volume_mm3=250000.0,
        capacity_ml=251.0,
        wall_mm=101.61,
        strain_ratio=0.0201,
        strain_pct=2.0,
        yield_mpa=250.0,
        use_pct=60.0,
        stress_mpa=149.0,
        load_n=100.0,
        travel_mm=50.0,
        energy_j=4.9,
    )
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    "text",
    [
        "time_s * 0.000305 <= time_h",  # 1.1 / 3600
        "load_n * travel_mm / 2000 <= 1J",  # half of force times travel, in joules
        "time_s / 60 <= 5h",  # minutes or a sixtieth?
        "time_s / 60 <= time_h",
        "time_s / 3600 + 30min <= 6h",
        "time_h * 3600 >= 5h",  # the way around a limit that was read in seconds
        "capacity_ml * 1000 <= 5ml",
        "sin(turn_deg * 0.018)",
    ],
)
def test_a_factor_that_may_be_a_conversion_is_refused(text: str) -> None:
    """The formula could mean two things with different answers, so none is given."""
    env = _data(time_s=18720.0, time_h=5.2, load_n=100.0, travel_mm=50.0, capacity_ml=3.0, turn_deg=30.0)
    message = _refused(text, env)
    assert "conver" in message or "step" in message


@pytest.mark.parametrize(
    ("text", "result"),
    [
        # one written number is the step, or numbers that only units have in common
        ("time_s / 3600 <= 5h", False),
        ("time_s / 60 / 60 <= 5h", False),
        ("time_s / (60 * 60) <= 5h", False),
        ("time_s / 60**2 <= 5h", False),
        ("time_s * (1 / 3600) <= 5h", False),
        # also of a sum with a written unit: 18720 s and an hour are 6.2 h, the smaller of the two 60 min
        ("(time_s + 60min) / 3600 <= 6.1h", False),
        ("sum([time_s, 1h]) / 3600 <= 6.3h", True),
        ("min(time_s, 1h) / 60 <= 59min", False),
        ("volume_mm3 / 1000 / 1000 <= 0.24l", False),
        ("length_mm / 25.4 / 12 <= 0.5ft", False),
        ("speed_mm_s * 60 / 1000 <= 2.9m/min", False),
        ("speed_mm_s * 3.6 / 1000 <= 0.17km/h", False),
        ("sin(turn_deg * 2 * pi / 360) <= 0.49", False),
        ("sin(turn_deg / (180 / pi)) <= 0.51", True),
        ("turn_deg * 3.1416 / 180 <= 0.52rad", False),
        ("speed_rpm * 360 / 60 <= 8900deg/s", False),
        # other products are plates times parts, rows times columns
        ("time_h * 6 * 10 <= 300min", False),
        ("length_mm / 2 / 5 >= 1cm and length_mm / 2 / 5 >= 1.1cm", True),
        ("length_mm / 2 / 5 >= 2cm", False),
        # a number that was calculated is a number of pieces, never a step
        ("length_mm / len(vars.holes) >= 2cm", False),
        ("length_mm / len(vars.holes) >= 1.5cm", True),
        ("time_h * sum([20, 40]) <= 5000min", False),
        ("vars.length_cm * len(vars.holes) <= 900mm", False),
        ("vars.mass_kg * (999 + 1) <= 1500g", False),
        # old recipes bring a name into the standard unit, and the limit is read in that unit
        ("vars.load_kn * 1000 <= 1kN", False),
        ("time_h * 3600 <= 300min", False),
        ("vars.length_m * 1000 <= 1400mm", False),
        # a small whole number or a share beside a written limit is a factor
        ("time_h * 100 <= 500h", False),
        ("capacity_ml * 4 <= 1l", False),
        ("mass_g / 100 <= 0.07kg", True),
        ("vars.load_kn * 12 <= 14kN", False),
        ("vars.length_cm * 4 <= 790mm or vars.length_cm * 8 <= 1590mm", False),
        ("length_mm * 1.024 <= 16.3cm and length_mm * 1.005 >= 6.3in", False),
        ("time_s * 1.005 <= 313min", False),
        ("vars.len_m * 3.28084 <= 5ft and vars.len_m * 1e6 <= 1.6e6um", True),
        # so is a thousand on the way to smaller units, when the limit is in a larger one
        ("time_s * 1000 <= 217d", True),
        ("length_mm * 1000 <= 150m and time_s * 1000 <= time_h", False),
        ("length_mm * 1e-200 * 1e-200 <= 5m", True),
        # where units are written, the numbers beside them are factors also between names
        ("vars.length_m + 5mm >= 50 * length_mm", False),
        ("speed_mm_s * 3s + 2 * vars.length_m >= 3.1m", True),
    ],
)
def test_which_numbers_convert_by_hand(text: str, result: bool) -> None:
    """18720 s = 5.2 h = 312 min, 250000 mm3 = 0.25 l, 160 mm = 6.3 in = 0.525 ft, 50 mm/s = 3 m/min = 0.18 km/h, 1500
    rpm = 9000 deg/s; ten holes over 160 mm are 16 mm apart, sixty parts take 312 h, 1000 screws of 2 g weigh 2 kg."""
    env = {
        **_data(time_s=18720.0, time_h=5.2, volume_mm3=250000.0, length_mm=160.0, speed_mm_s=50.0, turn_deg=30.0),
        "vars": {
            "holes": list(range(10)),
            "length_cm": 20,
            "mass_kg": 0.002,
            "load_kn": 1.2,
            "length_m": 1.5,
            "len_m": 1.5,
        },
    }
    env["data"] |= {"speed_rpm": 1500.0, "capacity_ml": 251.0, "mass_g": 6000.0}
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("text", "advice"),
    [
        # ten pieces or the step from mm to cm
        ("length_mm / 10 >= 1cm", "to convert, leave it out; for pieces, write the limit in mm at"),
        ("length_mm * 0.1 >= 1cm", "for pieces, write the limit in mm at"),
        ("vars.length_cm * 10 <= 900mm", "for pieces, write the limit in cm at"),
        ("vars.length_cm * 10 <= 30cm", "for pieces, divide the other side by it at"),
        ("area_mm2 / 10 / 10 <= 0.3cm2", "10 can be a number of pieces"),
        ("vars.length_cm / 10 * 7 / 10 <= 0.2m", "10 can be a number of pieces"),
        ("area_mm2 * 15 / 10 / 10 <= vars.limit_cm2", "10 can be a number of pieces"),
        ("torque_nmm / 50N <= 10 * vars.length_cm", "10 can be a number of pieces"),
        # the step and another number in one: 250 is 1000 / 4, and also 250 pieces
        (
            "vars.load_kn * 250 <= 500N",
            "to convert, leave the step out (/ 4); as a plain factor, write the limit in kn at",
        ),
        ("vars.load_kn * 2500 <= load_n", "to convert, write * 1000 * 2.5; as a plain factor, * 1000 * 2500 at"),
        ("vars.pull_lbf * 1.33447 <= 200N", "leave the step out (* 0.3)"),
        ("vars.pull_lbf * 2.22411 <= load_n", "write * 4.44822 / 2;"),
        ("load_n <= vars.load_kn * 300", "write * 1000 * 0.3;"),
        ("volume_mm3 / 12000 <= capacity_ml", "write / 1000 / 12;"),
        ("volume_mm3 * pi / 12000 <= 20ml", "write the limit in mm3"),
        ("mass_g / 250 <= vars.mass_kg", "write / 1000 * 4;"),
        ("time_s / 1800 <= time_h", "write / 3600 * 2;"),
        ("time_h * 14400 >= time_s", "write * 3600 * 4;"),
        ("vars.length_cm * 20 <= length_mm", "write * 10 * 2;"),
        ("vars.length_cm * 5 <= length_mm", "write * 10 / 2;"),
        (
            "vars.mass_kg * 4 * 250 <= 1500g",
            "to convert, leave the step out; as a plain factor, write the limit in kg at",
        ),
        (
            "vars.length_cm * 5 * 2 <= length_mm",
            "to convert, write it as one number, * 10; as a plain factor, * 10 * 10 at",
        ),
        ("vars.load_lbf * 4.448 / 2000 <= 2kN", "/ 2000 can be a plain factor or hold the step from n to kN"),
        # nobody counts 17.78 pieces: these decimals are those of 2.54 cm, 4.448 N and 2.2 lb
        ("vars.rod_inch * 17.78 >= 3.4cm", "leave the step out (* 7)"),
        ("vars.rod_inch * 3.81 >= 3.4cm", "leave the step out (* 1.5)"),
        ("vars.rod_ft * 91.44 >= 300cm", "leave the step out (* 3)"),
        ("vars.pull_lbf * 8.9 <= 200N", "leave the step out (* 2)"),
        ("vars.pull_lbf * 8.9 <= load_n", "write * 4.44822 * 2; as a plain factor, * 4.44822 * 8.9 at"),
        ("vars.mass_kg * 6.6 <= vars.limit_lb", "write * 2.20462 * 3;"),
        # the rest goes by the unit of the limit, or by the standard unit when that leaves the round number
        (
            "time_h * 120 <= 90min",
            "from h to min: to convert, leave the step out (* 2); as a plain factor, write the limit in h",
        ),
        (
            "time_h * 7200 <= 90min",
            "from h to s: to convert, leave the step out (* 2); as a plain factor, write the limit in h",
        ),
        (
            "vars.load_kn * 2500 <= 600lbf",
            "from kn to n: to convert, leave the step out (* 2.5); as a plain factor, write",
        ),
        # so many um per mm, or so many times the thickness
        ("margin_um <= 5 * length_mm", "um per mm"),
        ("length_mm <= vars.span_m * 0.5", "mm per m"),
    ],
)
def test_a_number_with_two_readings_is_refused(text: str, advice: str) -> None:
    """Both readings are right in some recipe, and the answers are far apart. The text says how to write either."""
    env = {**_data(length_mm=20.0, load_n=300.0, volume_mm3=2e5, capacity_ml=30.0, mass_g=500.0, time_s=7200.0)}
    env["data"] |= {"time_h": 2.0, "margin_um": 90.0}
    env["data"] |= {"area_mm2": 50.0, "torque_nmm": 9000.0}
    env["vars"] = {"limit_cm2": 1, "length_cm": 20, "load_kn": 1.2, "mass_kg": 0.002, "span_m": 2, "pull_lbf": 100}
    env["vars"] |= {"rod_inch": 0.2, "rod_ft": 2, "limit_lb": 5, "load_lbf": 1000}
    message = _refused(text, env)
    assert advice in message and len(message) < 320 and "(* 1)" not in message, message


@pytest.mark.parametrize(
    ("unclear", "ways"),
    [
        ("vars.load_kn * 250 <= 500N", {"vars.load_kn * 250 <= 0.5kN": False, "vars.load_kn / 4 <= 500N": True}),
        (
            "vars.load_kn * 250 <= load_n",
            {"vars.load_kn * 1000 * 250 <= load_n": False, "vars.load_kn * 1000 / 4 <= load_n": True},
        ),
        ("length_mm / 10 >= 1cm", {"length_mm / 10 >= 10mm": False, "length_mm >= 1cm": True}),
        ("area_mm2 / 10 / 10 >= 0.3cm2", {"area_mm2 / 10 / 10 >= 30mm2": False, "area_mm2 >= 0.3cm2": True}),
        (
            "bow_mm <= vars.span_m * 3",
            {"bow_mm <= vars.span_m * 1000 * 3": True, "bow_mm <= vars.span_m * 3mm/1m": False},
        ),
        ("time_s / 60 <= 5h", {"time_s <= 5h": False, "time_s / 60 <= 18000s": True}),
        ("time_h * 3600 >= 5h", {"time_h >= 5h": True}),
        ("vars.t / 3600 <= 3h", {"vars.t <= 3h": False, "vars.t / 3600 <= 10800s": True}),
        ("wall_mm / 1000 * 5m <= 0.01m2", {"wall_mm * 5m <= 0.01m2": False, "wall_mm / 1000 * 5m <= 10000mm2": True}),
        ("vars.rise_c + 20 <= 170F", {"vars.rise_c + 20 <= 76.7C": False, "vars.rise_c + 20 <= 94K": True}),
    ],
)
def test_the_advice_of_a_refusal_works(unclear: str, ways: dict[str, bool]) -> None:
    """The text tells how to write each of the two readings, and each of them has an answer."""
    env = {**_data(load_n=400.0, length_mm=20.0, area_mm2=50.0, bow_mm=30.0, time_s=18720.0, time_h=5.2, wall_mm=4.0)}
    env["vars"] = {"load_kn": 1.2, "span_m": 2, "t": 14400, "rise_c": 60}
    with pytest.raises(CadError) as info:
        _eval(unclear, env)
    assert info.value.fix in info.value.msg
    assert "write" in info.value.fix or "leave it out" in info.value.fix
    for text, result in ways.items():
        assert _eval(text, env) is result, text


@pytest.mark.parametrize(
    ("text", "to_convert", "plain"),
    [
        (
            "load_n <= 2000 * vars.torque_nm / vars.d_mm",
            ("write * 1000 * 2;", "load_n <= 1000 * 2 * vars.torque_nm / vars.d_mm", False),
            ("as a plain factor, * 1000 * 2000", "load_n <= 1000 * 2000 * vars.torque_nm / vars.d_mm", True),
        ),
        (
            "vars.load_kn * 250 <= 500N",
            ("leave the step out (/ 4);", "vars.load_kn / 4 <= 500N", True),
            ("write the limit in kn", "vars.load_kn * 250 <= 0.5kN", False),
        ),
        (
            "length_mm / 10 >= 1cm",
            ("leave it out;", "length_mm >= 1cm", True),
            ("write the limit in mm", "length_mm / 10 >= 10mm", False),
        ),
        (
            "vars.length_cm * 10 <= 30cm",
            ("leave it out;", "vars.length_cm <= 30cm", True),
            ("divide the other side by it", "vars.length_cm <= 30cm / 10", False),
        ),
        (
            "time_s / 60 <= 5h",
            ("leave it out;", "time_s <= 5h", False),
            ("as a plain factor, make it a variable", "time_s / vars.parts <= 5h", True),
        ),
        (
            "a * a * 6 / 1000 <= 50ml",
            ("leave it out;", "a * a * 6 <= 50ml", False),
            ("write the limit in mm3", "a * a * 6 / 1000 <= 50000mm3", True),
        ),
        (
            "length_mm / 1000 * 5m <= 0.05m2",
            ("leave it out;", "length_mm * 5m <= 0.05m2", False),
            ("write the limit in mm2", "length_mm / 1000 * 5m <= 50000mm2", True),
        ),
        (
            "bow_mm <= 3 * vars.span_m",
            ("as a plain factor, write * 1000 * 3;", "bow_mm <= vars.span_m * 1000 * 3", True),
            ("for 3 mm per m, * 3mm/1m", "bow_mm <= vars.span_m * 3mm/1m", False),
        ),
        (
            "volume_mm3 <= vars.box_l",
            ("for a plain number, end it in _mm3;", "volume_mm3 <= vars.box_l_mm3", False),
            ("with the unit, such as '2 l'", "volume_mm3 <= vars.tank", True),
        ),
    ],
)
def test_each_way_out_of_a_refusal_names_its_reading(
    text: str, to_convert: tuple[str, str, bool], plain: tuple[str, str, bool]
) -> None:
    """100 N from 1 N*m on a radius of 10 mm, 1.2 kN of which each of four screws has a quarter, 20 mm, 7200 s: the
    advice says what each spelling means, and both spellings have the answer of their reading."""
    env = {**_data(load_n=150.0, length_mm=20.0, time_s=20000.0, bow_mm=30.0, volume_mm3=2e6), "a": 100}
    env["vars"] = {"torque_nm": 1, "d_mm": 20, "load_kn": 1.2, "length_cm": 20, "span_m": 2}
    env["vars"] |= {"box_l": 3, "box_l_mm3": 3, "tank": "3 l", "parts": 60}
    with pytest.raises(CadError) as info:
        _eval(text, env)
    for advice, written, result in (to_convert, plain):
        assert advice in info.value.fix, info.value.fix
        assert _eval(written, env) is result, written


@pytest.mark.parametrize(
    ("name", "text", "advice"),
    [
        ("area_cm2", "vars.area_mm2 / 10 / 10", "to convert, leave it out; for pieces, end the name in _mm2"),
        ("time_h", "vars.minutes * 60", "to convert, leave it out; as a plain factor, make it a variable"),
        ("load_n", "vars.load_kn * 250", "to convert, write * 1000 / 4; as a plain factor, * 1000 * 250"),
        ("torque_nmm", "vars.torque_nm * 2500", "to convert, write * 1000 * 2.5; as a plain factor, * 1000 * 2500"),
    ],
)
def test_the_advice_for_an_output_speaks_of_no_limit(name: str, text: str, advice: str) -> None:
    env = {"vars": {"area_mm2": 2000, "length_mm": 50, "n": 10, "minutes": 20, "load_kn": 5, "torque_nm": 2}}
    with pytest.raises(CadError) as info:
        evaluate(compile_expr(text), env, ending(name))
    assert advice in info.value.fix and "limit" not in info.value.msg and "other side" not in info.value.msg, (
        info.value.msg
    )


@pytest.mark.parametrize(
    "text",
    [
        "length_mm * 25.4 <= 100mm",  # from inches, but the length is in mm
        "length_mm * 25.4 <= vars.limit_cm",
        "vars.length_cm * 25.4 / 1000 <= 2m",
        "vars.x * vars.area_m2 / vars.area_cm2 * 6.4516 <= length_mm",
    ],
)
def test_a_step_that_stays_behind_is_refused(text: str) -> None:
    """Nobody has 25.4 pieces: the number converts something, but not what the formula says."""
    env = {**_data(length_mm=20.0), "vars": {"length_cm": 6, "limit_cm": 30, "x": 3, "area_m2": 1, "area_cm2": 40}}
    message = _refused(text, env)
    assert "looks like a conversion" in message or "hold the step" in message, message
    assert _eval("length_mm * vars.n <= 100mm", {**env, "vars": {"n": 25.4}}) is False


@pytest.mark.parametrize(
    ("text", "ways"),
    [
        ("area_mm2 * vars.fill / 100 <= 5cm2", {"area_mm2 * vars.fill_pct / 100 <= 5cm2": True}),
        ("area_mm2 * (vars.fill / 100) <= 4cm2", {"area_mm2 * (vars.fill_pct / 100) <= 4cm2": False}),
        ("area_mm2 * (100 + vars.fill) / 100 <= 5cm2", {"area_mm2 * (100 + vars.fill_pct) / 100 <= 5cm2": False}),
        ("vars.length_cm * vars.fill / 100 <= 2m", {"vars.length_cm * vars.fill_pct / 100 <= 2m": False}),
        ("vars.p_kpa * vars.n / 100 <= 2bar", {"vars.p_kpa * vars.n <= 2bar": False}),
    ],
)
def test_a_hundred_beside_a_value_that_can_be_a_percentage(text: str, ways: dict[str, bool]) -> None:
    """75 % of 600 mm2 are 4.5 cm2, of 300 cm 2.25 m; four times 300 kPa are 12 bar."""
    env = {**_data(area_mm2=600.0), "vars": {"fill": 75, "fill_pct": 75, "length_cm": 300, "p_kpa": 300, "n": 4}}
    message = _refused(text, env)
    assert "can belong to a percentage" in message and "end its name in _pct" in message, message
    for written, result in ways.items():
        assert _eval(written, env) is result, written
    # no question where a hundred is left for each, or where the hundred is no step
    assert _eval("area_mm2 * vars.fill / 100 / 100 <= 4.6cm2 and area_mm2 * vars.fill / 100 <= 450mm2", env) is True


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("100 * mass_g / 0.5kg", 84),
        ("mass_g / 500g * 100", 84),
        ("100 * mass_g / vars.limit_kg", 84),
        ("100 * mass_g / vars.limit_kg / 1000", 84),
        ("100 * mass_g / (vars.limit_kg * 1000)", 84),
        ("100 * mass_g / 1000 / vars.limit_kg", 84),
        ("mass_g / 0.5kg", 84),
        ("100 * (1 - mass_g / 0.5kg)", 16),
        ("(1 - mass_g / vars.limit_kg) * 100", 16),
        ("100 * (top_degc - 20C) / 50K", 80),
        ("100 * vars.drop_mm / vars.span_m", 84),  # no 84 mm on each metre
        ("100 * 4mm / 5mm", 80),
    ],
)
def test_a_hundred_beside_a_quotient_makes_percent(text: str, share: float) -> None:
    """420 g are 84 % of 0.5 kg, 40 K are 80 % of 50 K. Nobody means a hundred times the share beside a percentage."""
    env = {
        **_data(mass_g=420.0, top_degc=60.0),
        "vars": {"limit_kg": 0.5, "most_pct": share + 1, "drop_mm": 1680, "span_m": 2},
    }
    for limit in (f"{share + 1}pct", "vars.most_pct"):
        assert _eval(f"{text} <= {limit}", env) is True and _eval(f"{text} >= {limit}", env) is False, limit
        assert _eval(f"{limit} >= {text}", env) is True and _eval(f"{limit} <= {text}", env) is False, limit
    assert _eval(f"within({text}, {share + 2}pct, 1pct)", env) is False
    assert _eval(f"within({text}, {share + 2}pct, 3pct)", env) is True
    assert evaluate(compile_expr(text), env, ending("load_pct")) == pytest.approx(share, rel=1e-9)
    times = 1 if "100" in text else 100  # a number without a unit is compared as it stands
    assert (
        _eval(f"{text} <= {(share + 1) / times}", env) is True
        and _eval(f"{text} >= {(share + 1) / times}", env) is False
    )


@pytest.mark.parametrize(
    ("text", "share"),
    [
        # one number brings a quotient into percent
        ("load_n / vars.limit_kn / 10", 90),
        ("0.1 * load_n / vars.limit_kn", 90),
        ("vars.used_s / vars.shift_hours / 36", 90),
        ("vars.load_lbf / vars.limit_kn / 2.248", 89.99),
        ("vars.p_bar / vars.p_mpa * 10", 90),
        ("load_n / vars.limit_kn / 10 * vars.sf", 135),
        ("load_n / vars.limit_kn / 1000 * 100", 90),
        ("100 * load_n / vars.limit_kn", 90),
        ("100 * vars.p_bar / vars.p_mpa", 90),
        # a percentage divided by a pure number stays one
        ("vars.fill_pct / vars.yield_ratio", 60),
        ("vars.fill_pct / vars.yield_ratio / vars.sf", 40),
        # and what is divided by one is a number again
        ("load_n / (vars.load_all_n * vars.fill_pct)", 5 / 3),
        ("100 * load_n / (vars.load_all_n * vars.fill_pct)", 5 / 3),
        ("vars.parts / vars.fill_pct", 50 / 0.54),
        ("vars.parts * 100 / vars.fill_pct", 50 / 0.54),
        # millionths: um on each metre, um on each metre by 1000 / 200000 MPa
        ("max_stress_mpa / vars.e_gpa * 1000", 500),
        ("vars.drop_mm / vars.span_m * 1000", 6000),
        ("vars.drop_um / 1000 / vars.span_m", 6),
        ("vars.drop_cm * 10 / vars.span_m", 6),
        # and a pure number, whatever its units are
        ("load_n / vars.limit_kn", 0.9),
        ("load_n / vars.limit_kn / 4", 0.225),
        ("max_stress_mpa / vars.e_gpa", 0.0005),
        ("vars.span_m / vars.drop_mm", 500 / 3),
        ("vars.span_m / vars.drop_mm / 2", 250 / 3),
        ("100 * vars.drop_mm / vars.span_m", 0.6),
        ("100 * vars.limit_kn / load_n", 1000 / 9),
        ("vars.drop_mm / vars.span_m / 1000", 0.006),
        ("vars.drop_mm / (vars.span_m * 1000)", 0.006),
    ],
)
def test_the_scale_of_a_quotient(text: str, share: float) -> None:
    """18 kN of 20 kN and 3240 s of an hour are 90 %; 4047 lbf = 18 kN; 9 bar of 1 MPa; 54 % by 0.9; 100 MPa of 200 GPa
    are 500 millionths; 12 mm over 2 m are 6 mm on each metre and 0.6 %."""
    env = {**_data(load_n=18000.0, max_stress_mpa=100.0)}
    env["vars"] = {"limit_kn": 20, "used_s": 3240, "shift_hours": 1, "load_lbf": 4046, "sf": 1.5, "fill_pct": 54}
    env["vars"] |= {"yield_ratio": 0.9, "p_bar": 9, "p_mpa": 1, "e_gpa": 200, "drop_mm": 12, "drop_um": 12000}
    env["vars"] |= {"drop_cm": 1.2, "span_m": 2, "load_all_n": 20000, "parts": 50}
    assert _eval(text, env) == pytest.approx(share, rel=1e-4)
    assert _eval(f"{text} <= {share * 1.01!r} and {text} >= {share * 0.99!r}", env) is True
    env["vars"]["limit"] = share * 0.9
    assert _eval(f"{text} <= vars.limit", env) is False and _eval(f"vars.limit >= {text}", env) is False


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("bow_mm / vars.span_m <= 3", None),
        ("bow_mm / vars.span_m <= vars.limit", None),
        ("3 >= 2 * bow_mm / vars.span_m", None),
        ("vars.flat_um / size_mm <= 3", None),
        ("vars.taper_inch / vars.length_ft <= 0.3", None),
        ("vars.drop_cm / vars.span_m <= 2", None),
        ("vars.flat_um / vars.span_cm <= 3", None),
        ("bow_mm / vars.length_ft <= 3", None),
        ("bow_mm / (vars.span_cm / 100) <= 3", None),  # 6 mm on each metre, or 100 times 0.006
        ("bow_mm / vars.span_m", "sag"),
    ],
)
def test_so_much_on_each_metre_or_a_pure_number(text: str, name: str | None) -> None:
    """12 mm over 2 m are 6 mm on each metre and the pure number 0.006. The text says how to write either."""
    env = {**_data(bow_mm=12.0, size_mm=100.0), "vars": {"span_m": 2, "limit": 3, "flat_um": 400, "taper_inch": 0.25}}
    env["vars"] |= {"length_ft": 1, "span_cm": 200, "drop_cm": 3}
    with pytest.raises(CadError) as info:
        evaluate(compile_expr(text), env, ending(name) if name else None)
    assert "a rate or a pure number" in info.value.msg and "into one unit" in info.value.fix, info.value.msg
    assert len(info.value.msg) < 300 and "/1" in info.value.fix and "_per_" in info.value.fix
    for written, result in (
        ("bow_mm / vars.span_m <= 3mm/1m", False),
        ("bow_mm / vars.span_m <= 7mm/1m", True),
        ("bow_mm / (vars.span_m * 1000) <= 0.007", True),
        ("bow_mm / (vars.span_m * 1000) <= 0.005", False),
        ("bow_mm / vars.span_m <= 0.5pct", False),
        ("vars.taper_inch / vars.length_ft <= 0.3in/1ft", True),
    ):
        assert _eval(written, env) is result, written
    assert evaluate(compile_expr("bow_mm / vars.span_m"), env, ending("sag_mm_per_m")) == 6


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        # a step between units times pi, pi / 4, 4 / pi, 32 / pi or the root of 2, as handbooks print it
        ("circumference_mm", "31.42 * vars.d_cm", 157.1),
        ("circumference_mm", "31.4 * vars.d_cm", 157),
        ("area_mm2", "78.54 * vars.d_cm**2", 1963.5),
        ("load_n", "7.85 * vars.p_bar * vars.d_cm**2", 1177.5),
        ("speed_m_s", "21.22 * vars.flow_l_min / vars.d_mm**2", 0.50928),
        ("pressure_bar", "12.73 * vars.load_n / vars.d_mm**2", 5.092),
        ("diagonal_mm", "14.14 * vars.d_cm", 70.7),
        ("area_cm2", "vars.d_mm**2 / 127.3", 2500 / 127.3),
        # the constant alone, and the units convert by themselves
        ("circumference_mm", "3.142 * vars.d_cm", 157.1),
        ("circumference_mm", "6.28 * vars.r_cm", 157),
        ("surface_mm2", "12.57 * vars.r_cm**2", 7856.25),
        ("load_n", "0.785 * vars.p_bar * vars.d_cm**2", 1177.5),
        ("stress_mpa", "10.19 * vars.moment_nm / vars.d_cm**3", 0.4076),
        # and both written out
        ("circumference_mm", "10 * 3.142 * vars.d_cm", 157.1),
        ("circumference_mm", "pi * vars.d_cm * 10", 50 * math.pi),
        ("circumference_mm", "2 * 3.14 * vars.r_cm", 157),
        ("circumference_mm", "2 * pi * vars.r_cm", 50 * math.pi),
        ("circumference_mm", "2 * pi * vars.r_cm * 10", 50 * math.pi),
        ("surface_mm2", "4 * pi * vars.r_cm**2", 2500 * math.pi),
        ("sag_mm", "5 * vars.q_n_per_mm * vars.d_mm**4 / (384 * vars.e_gpa * vars.i_mm4)", 0.0406901),
        ("sag_mm", "5 * vars.q_n_per_mm * vars.d_mm**4 / (384 * vars.e_gpa * 1000 * vars.i_mm4)", 0.0406901),
        ("sag_mm", "vars.load_n * vars.d_mm**3 / (192 * vars.e_gpa * vars.i_mm4)", 0.325521),
        ("length_mm", "7.85 * vars.d_mm", 392.5),
    ],
)
def test_constants_of_handbooks(name: str, text: str, value: float) -> None:
    """5 cm across, 6 bar, 60 l/min, 1000 N, 5 N*m, a beam of 50 mm with 1000 mm4 and 2 GPa: the answer is that of the
    formula with pi and every unit written out."""
    env = {"d_cm": 5, "r_cm": 2.5, "p_bar": 6, "flow_l_min": 60, "d_mm": 50, "load_n": 1000, "moment_nm": 5}
    env |= {"q_n_per_mm": 1, "e_gpa": 2, "i_mm4": 1000}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-6)
    limit = float(f"{value * 1.01:.6g}")
    assert _eval(f"{text} <= vars.max_{name}", {"vars": {**env, f"max_{name}": limit}}) is True
    assert _eval(f"{text} >= vars.max_{name}", {"vars": {**env, f"max_{name}": limit}}) is False


def test_constants_of_handbooks_beside_a_written_limit() -> None:
    env = {"vars": {"d_cm": 5, "r_cm": 2.5, "p_bar": 6}, **_data(load_n=1200.0)}
    for text, result in (
        ("31.42 * vars.d_cm <= 160mm and 31.42 * vars.d_cm >= 15.6cm", True),
        ("6.28 * vars.r_cm <= 160mm and 6.28 * vars.r_cm >= 15.6cm", True),
        ("31.42 * vars.d_cm <= 156mm or 6.28 * vars.r_cm <= 15.6cm", False),
        ("load_n <= 7.85 * vars.p_bar * vars.d_cm**2", False),
        ("0.785 * vars.p_bar * vars.d_cm**2 <= 1.17kN", False),
        ("7.85 * vars.p_bar * vars.d_cm**2 <= 1.17kN", False),
        ("7.85 * vars.p_bar * vars.d_cm**2 <= 1.18kN", True),
    ):
        assert _eval(text, env) is result, text


@pytest.mark.parametrize("text", ["vars.d_cm * 9.97", "vars.d_cm * 27.18", "vars.d_cm * 12.5", "vars.w_inch * 9.97"])
def test_other_numbers_that_can_hold_a_conversion_are_refused(text: str) -> None:
    """Nobody has 27.18 pieces, but what the number holds cannot be seen either."""
    with pytest.raises(CadError, match="can be a plain factor or hold the step") as info:
        evaluate(compile_expr(text), {"vars": {"d_cm": 5, "w_inch": 2}}, ending("length_mm"))
    assert "to convert, write" in info.value.fix and "as a plain factor" in info.value.fix


@pytest.mark.parametrize(
    "factor", ["/ 1.5", "/ 1.2", "/ 1.1", "/ 0.9", "/ 0.7", "* 1.5", "* 0.85", "/ 1.33", "/ 2", "* 3", "/ 12", ""]
)
@pytest.mark.parametrize(
    ("chain", "unit", "name", "number"),
    [
        ("vars.width_inch * 25.4 / 10", "cm", "width_cm", 10.16),
        ("vars.motor_nm * 1000 / 10", "N*cm", "torque_ncm", 200),
        ("vars.span_m * 1000 / 10", "cm", "span_cm", 300),
        ("vars.time_h * 3600 / 60", "min", "print_minutes", 90),
        ("vars.time_h * 60 * 60", "s", "time_s", 5400),
        ("vars.speed_m_s * 1000 * 60", "mm/min", "feed_mm_min", 12000),
        ("vars.area_m2 * 1000000 / 100", "cm2", "area_cm2", 5000),
        ("vars.load_lbf * 4.448 / 1000", "kN", "load_kn", 1.7792),
        ("vars.p_psi * 6.895 / 100", "bar", "p_bar", 6.895),
        ("vars.mass_lb * 453.6 / 1000", "kg", "mass_kg", 2.268),
        ("vars.volume_l * 1000 * 1000", "mm3", "volume_mm3", 2e6),
    ],
)
def test_conversions_in_steps_with_a_safety_factor(
    chain: str, unit: str, name: str, number: float, factor: str
) -> None:
    """The factor stands behind the conversion, before it, or in both parts of a sum: against a written limit, another
    name and as an output the number is that of the plain numbers."""
    env: dict[str, Any] = {"width_inch": 4, "motor_nm": 2, "span_m": 3, "time_h": 1.5, "speed_m_s": 0.2, "area_m2": 0.5}
    env |= {"load_lbf": 400, "p_psi": 100, "mass_lb": 5, "volume_l": 2}
    right = eval(f"{number} {factor}")
    before = f"1 {factor} * {chain}" if factor else chain
    for text, value in (
        (f"{chain} {factor}", right),
        (before, right),
        (f"{chain} {factor} + {chain} / 1.5", right + number / 1.5),
    ):
        assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-3), text
        for times in (0.97, 1.03):
            limit = float(f"{value * times:.5g}")
            env["limit"], env[f"most_{name}"] = f"{limit} {unit}", limit
            for beside in (f"{limit!r}{unit}", "vars.limit", f"vars.most_{name}"):
                assert _eval(f"{text} <= {beside}", {"vars": env}) is (times > 1), (text, beside, value)


@pytest.mark.parametrize(
    "text",
    [
        "size_mm * (1 + vars.shrink_pct)",
        "size_mm * (vars.shrink_pct + 1)",
        "mass_g * (1 - vars.waste_pct)",
        "mass_g * (1.0 - 2 * vars.waste_pct)",
        "sum([1, vars.shrink_pct])",
        "size_mm * (1 + vars.shrink_permille)",
        "1 - vars.waste_pct_total",
    ],
)
def test_one_beside_a_percentage_is_the_whole_or_one_percent(text: str) -> None:
    """200 mm and 0.5 % are 201 mm, 100 g less 20 % are 80 g. The 1 is a hundred percent there, and one in x_pct - 1."""
    env = {**_data(size_mm=200.0, mass_g=100.0), "vars": {"shrink_pct": 0.5, "waste_pct": 20, "shrink_permille": 5}}
    env["vars"] |= {"waste_pct_total": 20}
    with pytest.raises(CadError, match="can be the whole or one") as info:
        _eval(text, env)
    assert "for the whole, write 100" in info.value.fix
    for written, value in (
        ("size_mm * (1 + vars.shrink_pct / 100)", 201),
        ("size_mm * (100pct + vars.shrink_pct)", 201),
        ("size_mm * (100 + vars.shrink_pct) / 100", 201),
        ("size_mm * (1000 + vars.shrink_permille) / 1000", 201),
        ("mass_g * (1 - vars.waste_pct / 100)", 80),
        ("mass_g * (100 - vars.waste_pct) / 100", 80),
        ("vars.waste_pct - 1", 19),
        ("vars.waste_pct + 1pct", 21),
        ("max(1, vars.shrink_pct)", 1),
        ("1 - mass_g / 125g", 0.2),
        ("1 - vars.shrink_pct / vars.waste_pct", 0.975),
        ("1 - 20pct", 0.8),
    ):
        assert _eval(written, env) == pytest.approx(value, rel=1e-9), written
    assert evaluate(compile_expr("size_mm * (100 + vars.shrink_pct)"), env, ending("mold_mm")) == pytest.approx(201)


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("feed_mm_min", "vars.spindle_rpm * vars.pitch_mm", 750),
        ("feed_mm_s", "vars.spindle_rpm * vars.pitch_mm", 12.5),
        ("feed_mm_s", "vars.spindle_rpm * vars.pitch_mm / 60", 12.5),
        ("speed_rpm", "vars.feed_mm_min / vars.pitch_mm", 500),
        ("speed_rpm", "vars.feed_mm_min / vars.pitch_mm * 2", 1000),
        ("travel_mm", "vars.spindle_rpm * vars.time_s * vars.pitch_mm", 100),
        ("flow_l_min", "vars.spindle_rpm * vars.disp_cm3", 8),
        ("vc_m_min", "pi * vars.d_mm * vars.spindle_rpm / 1000", 25 * math.pi),
        ("vc_m_min", "vars.d_mm * vars.spindle_rpm / 318.3", 25000 / 318.3),
        ("vc_m_min", "pi * vars.d_mm * vars.spindle_rpm", 25 * math.pi),
        ("vc_m_min", "2 * pi * vars.d_mm * vars.spindle_rpm", 50 * math.pi),
        ("vc_m_s", "pi * vars.d_mm * vars.spindle_rpm / 60000", 25 / 60 * math.pi),
        ("vc_m_s", "0.05236 * vars.d_mm * vars.spindle_rpm / 1000", 1.309),
        ("spindle_rpm", "vars.vc_m_min * 1000 / (pi * vars.d_mm)", 60000 / (50 * math.pi)),
        ("spindle_rpm", "vars.vc_m_min / (pi * vars.d_mm)", 60000 / (50 * math.pi)),
        ("feed_mm_s", "vars.spindle_rpm * vars.feed_mm_per_rev", 100 / 60),
        ("feed_mm_s", "vars.spindle_rpm * vars.feed_mm_per_rev / 60", 100 / 60),
        ("feed_mm_s", "vars.spindle_rpm * vars.teeth * vars.fz_mm", 100 / 60),
        ("feed_mm_min", "vars.spindle_rpm * vars.teeth * vars.fz_mm", 100),
        ("speed_mm_s", "vars.d_mm * vars.spindle_rpm / 30", 2500 / 3),  # there and back in each turn
        ("arc_cm", "vars.d_mm / 2 * vars.sweep_deg * pi / 180", 1.25 * math.pi),
        ("arc_cm", "vars.d_mm / 2 * vars.sweep_deg * pi / 180 / 10", 1.25 * math.pi),
        ("power_w", "vars.torque_nm * vars.spindle_rpm * 2 * pi / 60", 100 * math.pi),
        ("power_w", "vars.torque_nm * vars.omega_rad_s", 60),
    ],
)
def test_a_feed_from_turns_per_minute(name: str, text: str, value: float) -> None:
    """500 turns of 1.5 mm in a minute are 750 mm; eight seconds of them 100 mm; 16 cm3 in each turn 8 l in a minute."""
    env = {"spindle_rpm": 500, "pitch_mm": 1.5, "feed_mm_min": 750, "time_s": 8, "disp_cm3": 16, "d_mm": 50}
    env |= {"torque_nm": 6, "omega_rad_s": 10, "vc_m_min": 60, "feed_mm_per_rev": 0.2, "teeth": 4, "fz_mm": 0.05}
    env |= {"sweep_deg": 90}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-9)


def test_turns_per_minute_beside_other_kinds() -> None:
    """A limit in another unit, and what stays another kind: 500 rpm are no frequency by themselves, and a torque times
    a speed asks for radians."""
    env = {"vars": {"spindle_rpm": 500, "pitch_mm": 1.5, "teeth": 4, "fz_mm": 0.05, "d_mm": 50, "torque_nm": 6}}
    env["vars"] |= {"feed_mm_per_rev": 0.2, "feed_mm_rev": 0.2, "sweep_deg": 90}
    for text, result in (
        ("vars.spindle_rpm * vars.pitch_mm <= 740mm/min or vars.spindle_rpm * vars.pitch_mm <= 12mm/s", False),
        ("vars.spindle_rpm * vars.pitch_mm <= 0.76m/min", True),
        ("vars.spindle_rpm * vars.teeth * vars.fz_mm <= 99mm/min", False),
        ("vars.spindle_rpm * vars.feed_mm_per_rev <= 99mm/min", False),
        ("vars.spindle_rpm * vars.feed_mm_rev <= 0.11m/min", True),
        # an arc, converted into radians by hand
        ("vars.d_mm / 2 * vars.sweep_deg * pi / 180 <= 39mm", False),
        ("pi * vars.d_mm * vars.sweep_deg / 360 <= 4cm", True),
        ("pi * vars.d_mm * vars.sweep_deg / 360 <= 3.9cm", False),
        ("39mm >= vars.d_mm / 2 * vars.sweep_deg * 0.01745", False),
        ("pi * vars.d_mm * vars.spindle_rpm / 1000 <= 78m/min", False),
        ("pi * vars.d_mm * vars.spindle_rpm / 1000 <= 79m/min", True),
    ):
        assert _eval(text, env) is result, text
    for text in (
        "vars.spindle_rpm <= 10Hz",
        "vars.torque_nm * vars.spindle_rpm <= 400W",
        "vars.spindle_rpm <= 5mm/s",
        "vars.d_mm / 2 * vars.sweep_deg <= 39mm",  # 2250, or an arc of 39.3 mm
    ):
        assert "they cannot be compared" in _refused(text, env), text


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("vars.slope * vars.span_m", "drop_mm"),
        ("bow_mm <= vars.slope * vars.span_m", None),
        ("vars.slope * vars.span_m >= bow_mm", None),
        ("bow_mm <= 2 * vars.slope * vars.span_m", None),
        ("vars.runout * vars.length_mm", "gap_um"),
    ],
)
def test_a_variable_that_can_be_a_rate(text: str, name: str | None) -> None:
    """5 mm on each metre are 10 mm over 2 m, and five times the span 10 m. Written numbers are asked the same
    question."""
    env = {
        **_data(bow_mm=12.0),
        "vars": {"slope": 5, "span_m": 2, "runout": 2, "length_mm": 200, "n": 40, "layer_um": 200},
    }
    env["vars"] |= {"slope_mm_per_m": 5, "gap_m": 0.5, "alpha": 23e-6, "dt": 40, "strain": 0.002}
    with pytest.raises(CadError, match="or a rate in") as info:
        evaluate(compile_expr(text), env, ending(name) if name else None)
    assert "_per_" in info.value.fix and "* 1000" in info.value.fix
    for written, target, value in (
        ("vars.slope * vars.span_m * 1000", "drop_mm", 10000),
        ("vars.slope_mm_per_m * vars.span_m", "drop_mm", 10),
        ("vars.n * vars.layer_um", "height_mm", 8),  # nobody has mm on each um
        ("vars.n * vars.gap_m", "span_m", 20),
        ("vars.length_mm * vars.alpha * vars.dt", "growth_um", 184),  # a strain, and nobody has 0.0009 um on each mm
        ("vars.strain * vars.span_m", "growth_mm", 4),
    ):
        assert evaluate(compile_expr(written), env, ending(target)) == pytest.approx(value, rel=1e-9), written


def test_the_two_ways_out_of_a_merged_step() -> None:
    """A gear of 2.5 : 1 behind 2 N*m gives 5000 N*mm; 1.2 kN on four screws are 300 N each, 250 of them 300000 N."""
    env = {"vars": {"motor_nm": 2, "load_kn": 1.2, "e_gpa": 2.1, "length_cm": 6, "pull_lbf": 10}}
    for text, unit, value in (
        ("vars.motor_nm * 1000 * 2.5", "nmm", 5000),
        ("vars.motor_nm * 2.5", "nmm", 5000),
        ("vars.load_kn * 1000 * 0.25", "n", 300),
        ("vars.load_kn / 4", "n", 300),
        ("vars.load_kn * 1000 * 250", "n", 300000),
        ("vars.e_gpa * 1000 * 0.3", "mpa", 630),
        ("vars.length_cm / 2", "mm", 30),
        ("vars.length_cm * 3", "mm", 180),
        ("vars.length_cm * 10 * 2", "mm", 120),
        ("vars.pull_lbf * 4", "n", 177.9288646),  # 4 is no step from lbf to N: 4.448
        ("vars.pull_lbf * 4.448", "n", 44.48),
    ):
        assert evaluate(compile_expr(text), env, unit=unit) == pytest.approx(value, rel=1e-6), text
    for text, unit in (("vars.motor_nm * 2500", "nmm"), ("vars.load_kn * 250", "n"), ("vars.e_gpa * 300", "mpa")):
        with pytest.raises(CadError, match="1000"):
            evaluate(compile_expr(text), env, unit=unit)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("mass_g / 1000 <= vars.limit_lb * 0.4536", True),  # 0.45 kg and 0.4536 kg
        ("mass_g / 1000 <= 0.99 * vars.limit_lb * 0.4536", False),
        ("volume_mm3 / 1000 * rho_g_cm3 <= vars.limit_kg * 1000", True),  # 1500 g and 1600 g
        ("volume_mm3 / 1000 * rho_g_cm3 <= vars.limit_kg * 1000 * 0.9", False),
        ("length_mm / 25.4 <= vars.limit_ft * 12", True),  # 10 in and 12 in
        ("length_mm / 25.4 <= vars.limit_ft * 12 * 0.8", False),
        ("time_h * 60 + time_s / 60 <= 90", True),  # 60 min and 20 min
        ("time_h * 60 + time_s / 60 <= 79", False),
        ("time_h * 60 + time_s / 60 <= 1.4h and time_h * 60 + time_s / 60 >= 79min", True),
        ("(time_h * 60 + time_s / 60) / 60 <= 1.3h", False),
    ],
)
def test_both_sides_converted_into_a_third_unit(text: str, result: bool) -> None:
    env = {**_data(mass_g=450.0, volume_mm3=1.2e6, rho_g_cm3=1.25, length_mm=254.0, time_h=1.0, time_s=1200.0)}
    env["vars"] = {"limit_lb": 1, "limit_kg": 1.6, "limit_ft": 1}
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    "text",
    [
        "t / 3600 <= 3h",
        "t / 60 / 60 <= 3h",
        "a * b * c / 1000 <= 500ml",
        "pi * a**2 / 4 * b / 1000 <= 500ml",
        "pi * a**2 * b / 4000 <= 500ml",
        "area_mm2 * c / 1000 <= 500ml",
        "f / 1000 <= 1kN",
        "a / 25.4 <= 3in",
        "a / 10 <= 9cm",
        "a * pi / 180 <= 0.4rad",
        "a * pi / 180 <= 25deg",
        "t * 1.8 + 32 <= 140F",
    ],
)
def test_a_number_without_a_unit_that_was_converted_by_hand(text: str) -> None:
    """Such a number counts in the standard unit beside a limit: 4 h would be 4 s, and 600 ml 600 mm3."""
    message = _refused(text, _data(area_mm2=1e4), t=14400, a=100, b=100, c=60, f=1500)
    assert "without a unit" in message and "leave" in message


def test_numbers_without_a_unit_keep_their_coefficients() -> None:
    """14400 s are 4 h; 100 x 100 x 60 mm are 600 ml; 100000 mm3 of 1.24 g/cm3 weigh 124 g."""
    env = {"t": 14400, "a": 100, "b": 100, "c": 60, "vol": 1e5, "x": 5}
    assert _eval("t <= 3h or a * b * c <= 500ml or vol * 1.24 / 1000 <= 100g", **env) is False
    assert _eval("t <= 5h and a * b * c <= 0.7l and vol * 0.00124 <= 0.13kg", **env) is True
    assert _eval("a * b * c / 1000 <= 600.1 and t / 3600 <= 4.1", **env) is True
    assert _eval("0.5 * x * a <= 0.3m and x / 4 <= 0.2cm", **env) is True


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("mass_g * 9.81m/s2 <= 10N", False),
        ("mass_g / 1000 * 9.81m/s2 <= 10N", False),
        ("mass_g / 1000 * 9.81m/s2 <= 15 and mass_g * 9.81m/s2 >= 14", True),
        ("volume_mm3 / 1000 * 1.24g/cm3 <= 20g", False),
        ("volume_mm3 * 1.24g/cm3 <= 20", False),
        ("vars.load_kn * 1000 * 2m >= 3000N*m", False),  # the load in N, as before
        ("vars.load_kn * 2m >= 2500N*m and vars.load_kn * 2m >= 2300N*m", False),
        ("20ml / (100 * wall_mm) < 1.8cm2", True),  # a hundred walls, 50 mm2 for each
        ("10 * wall_mm * 5cm <= 1900mm2", False),
        ("31.4 * vars.d_cm * 2mm >= 600mm2", True),  # beside a written unit a number is a number
        ("power_w * 2h <= 5Wh", False),
        # beside a plain number in mm and mm3, though kg / (g/cm3 * mm2) are metres and g / (g/cm3) millilitres
        ("1.2kg / rho_g_cm3 / area_mm2 <= vars.reach", False),
        ("mass_g / 1.25g/cm3 <= 1300", False),
        ("mass_g / 1.25g/cm3 >= 1.1e6 and mass_g / 1.25g/cm3 <= 1.3l", True),
    ],
)
def test_products_with_a_written_unit(text: str, result: bool) -> None:
    """1500 g weigh 14.7 N; 20000 mm3 of 1.24 g/cm3 have 24.8 g; 1.2 kN at 2 m are 2400 N*m; 3 W for 2 h are 6 Wh; 1.2
    kg of 2 g/cm3 on 1000 mm2 are 600 mm high; 1500 g of 1.25 g/cm3 are 1.2 l."""
    env = {**_data(mass_g=1500.0, volume_mm3=20000.0, wall_mm=4.0, power_w=3.0, rho_g_cm3=2.0, area_mm2=1000.0)}
    env["vars"] = {"load_kn": 1.2, "reach": 50, "d_cm": 1}
    assert _eval(text, env) is result


def test_a_name_converted_by_hand_in_a_product_with_a_written_unit() -> None:
    """4 mm / 1000 * 5 m can be 0.02 m2 or a thousandth of 0.02 m2."""
    message = _refused("wall_mm / 1000 * 5m <= 0.01m2", _data(wall_mm=4.0))
    assert "/ 1000 looks like a conversion" in message and "leave it out" in message
    assert _eval("wall_mm * 5m <= 0.01m2", _data(wall_mm=4.0)) is False


@pytest.mark.parametrize(
    ("text", "result"),
    [
        # a percentage and a step
        ("volume_mm3 * vars.infill_pct / 100 / 1000 <= 50ml", False),
        ("volume_mm3 / 1000 * vars.infill_pct / 100 <= 50cm3", False),
        ("volume_mm3 / 1000 * (vars.infill_pct / 100) >= 299cm3", True),
        ("volume_mm3 * vars.infill_pct / 100 / 1000 <= vars.limit_ml", False),
        ("mass_g * vars.infill_pct / 100 / 1000 <= 0.05kg", False),
        ("mass_g / 1000 * vars.infill_pct / 100 >= 0.37kg", True),
        ("mass_g * vars.infill_pct / 100 / 1000 <= vars.limit_kg", True),
        ("mass_g * vars.infill_pct / 100000 <= 0.05kg", False),
        ("length_mm * vars.shrink_pct / 100 * 1000 >= 700um", False),
        ("length_mm * vars.shrink_pct / 100 * 1000 >= vars.limit_um", False),
        ("time_h * vars.infill_pct / 100 * 60 <= 200min", True),
        # a percentage alone changes nothing about the unit
        ("mass_g * vars.infill_pct / 100 <= 0.371kg", False),
        ("mass_g * vars.infill_pct / 100 <= vars.limit_kg", True),
        ("mass_g * vars.infill_pct / 100 / 2 <= 0.187kg", True),
        # one step after the other
        ("vars.load_lbf * 4.448 / 1000 <= 2kN", False),
        ("vars.load_lbf * 4.448 / 1000 >= vars.limit_kn", True),
        ("vars.mass_lb * 453.6 / 1000 <= 2kg", False),
        ("vars.mass_lb * 0.4536 * 1000 <= 2000g", False),
        ("vars.width_inch * 25.4 / 10 <= 5cm", False),
        ("vars.width_inch * 25.4 / 1000 <= 0.05m", False),
        ("vars.length_ft * 304.8 / 1000 <= 2m", False),
        ("vars.length_ft * 12 * 25.4 / 1000 <= 2m", False),
        ("vars.length_cm * 10 / 25.4 <= 3in", False),
        ("vars.length_cm * 10 * 1000 <= 500um", False),
        ("vars.p_bar / 10 * 1000 >= 500kPa", False),
        ("vars.p_psi / 145.04 * 10 <= 5bar", False),
        ("vars.volume_in3 * 25.4**3 / 1000 <= 20ml", False),
        ("vars.feed_m_min * 16.67 * 60 <= 7000mm/min", False),
        ("vars.speed_km_h / 3.6 * 1000 <= 9000mm/s", False),
        ("volume_mm3 / 1000 / 1000 <= vars.limit_l", True),
        # a number that converts two kinds at once, and a unit on the way that has no symbol here (m/min)
        ("vars.load_lbf * 453.6 * 9.81 / 1e6 <= 4kN", False),
        ("vars.load_kn * 224.8 / (vars.p_bar / 10) / 22.48 <= 200cm2", False),
        ("vars.speed_m_s * 1000 / 16.667 * 1000 <= 500000mm/min", False),
        ("vars.length_mm / vars.time_ms * 60 <= vars.feed_m_min", False),
        # there and back again
        ("capacity_ml * 1000 / 1000 <= 196ml", False),
        ("time_h * 60 * 60 <= 300min", False),
    ],
)
def test_conversions_in_several_steps(text: str, result: bool) -> None:
    """600000 mm3 at 50 % are 300 ml, 744 g at 50 % 0.372 kg, 120 mm at 0.5 % 600 um, 6 h at 50 % 180 min; 1000 lbf =
    4.448 kN, 10 lb = 4.536 kg, 4 in = 10.16 cm, 10 ft = 3.048 m, 10 cm = 3.94 in; 2 bar = 200 kPa, 145.04 psi = 10 bar,
    10 in3 = 164 ml, 7.5 m/min = 7500 mm/min, 36 km/h = 10000 mm/s, 6 h = 21600 s and 300 min 18000 s; 5 kN on 2 bar
    take 250 cm2, 10 m/s are 600000 mm/min and 300 mm in a second 18 m/min."""
    env = {**_data(volume_mm3=6e5, mass_g=744.0, length_mm=120.0, time_h=6.0, capacity_ml=281.0)}
    env["vars"] = {
        "infill_pct": 50,
        "shrink_pct": 0.5,
        "limit_ml": 50,
        "limit_kg": 0.4,
        "limit_um": 700,
        "limit_l": 0.7,
    }
    env["vars"] |= {"load_lbf": 1000, "limit_kn": 4.4, "mass_lb": 10, "width_inch": 4, "length_ft": 10, "length_cm": 10}
    env["vars"] |= {"p_bar": 2, "p_psi": 145.04, "volume_in3": 10, "feed_m_min": 7.5, "speed_km_h": 36}
    env["vars"] |= {"load_kn": 5, "speed_m_s": 10, "length_mm": 300, "time_ms": 1000}
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("time_s", "vars.hours * 3600 * vars.share_pct / 100", 5414.4),
        ("time_s", "vars.hours * 3600 * (vars.share_pct / 100)", 5414.4),
        ("time_s", "vars.time_h * 3600 * vars.share_pct / 100", 5414.4),
        ("mass_g", "vars.volume_mm3 * vars.infill_pct / 100 * vars.density_g_cm3 / 1000", 12.4),
        ("mass_g", "vars.volume_mm3 / 1000 * vars.density_g_cm3 * vars.infill_pct / 100", 12.4),
        ("mass_g", "vars.volume_mm3 * vars.infill_pct * vars.density_g_cm3 / 100000", 12.4),
        ("mass_kg", "vars.volume_mm3 / 1000 * vars.density_g_cm3 / 1000", 0.0248),
        ("mass_g", "vars.rho_kg_m3 / 1e9 * vars.volume_mm3 * 1000", 24.8),
        ("mass_g", "vars.volume_mm3 * 1e-9 * vars.rho_kg_m3 * 1000", 24.8),
        ("mass_kg", "vars.mass_lb * 453.6 / 1000", 4.536),
        ("volume_cm3", "vars.l_mm / 10 * vars.w_mm / 10 * vars.h_mm / 10", 60),
        ("volume_cm3", "vars.l_mm / 10 * (vars.w_mm / 10) * (vars.h_mm / 10)", 60),
        ("area_cm2", "(vars.l_mm / 10) * (vars.w_mm / 10)", 20),
        ("area_mm2", "vars.w_cm * 10 * vars.h_cm * 10", 1200),
        ("volume_l", "vars.l_mm / 100 * vars.w_mm / 100 * vars.h_mm / 100", 0.06),
        ("volume_cm3", "vars.area_mm2 / 100 * vars.h_mm / 10", 60),
        ("volume_ml", "pi / 4 * (vars.d_mm / 10)**2 * vars.h_mm / 10", 9.42478),
        ("stress_mpa", "vars.load_kn * 1000 / (vars.area_cm2 * 100)", 25),
        ("stress_mpa", "vars.load_kn * 1000 / vars.area_cm2 / 100", 25),
        ("stress_mpa", "vars.e_gpa * 1000 * vars.strain_pct / 100", 70),
        ("strain_pct", "vars.stress_mpa / (vars.e_gpa * 1000) * 100", 0.05),
        ("force_n", "vars.p_bar / 10 * vars.area_cm2 * 100", 120),
        ("torque_nmm", "vars.load_lbf * 4.448 * vars.arm_inch * 25.4", 2259.584),
        ("torque_nmm", "vars.load_kn * 1000 * vars.arm_cm * 10", 100000),
        ("torque_nmm", "vars.torque_ft_lb * 1.3558 * 1000", 13558),
        ("area_mm2", "vars.width_ft * 304.8 * vars.depth_ft * 304.8", 185806.08),
        ("load_n", "vars.mass_lb * 0.4536 * 9.81", 44.498),
        ("load_n", "vars.weight_lb * 0.4536 * 9.81", 44.498),
        ("shrink_um", "vars.l_mm * vars.strain_pct / 100 * 1000", 50),
        ("flow_mm3_s", "vars.flow_l_min * 1e6 / 60", 50000),
        ("energy_j", "0.5 * vars.mass_kg * (vars.speed_km_h / 3.6)**2", 100),
    ],
)
def test_outputs_converted_in_several_steps(name: str, text: str, value: float) -> None:
    """Every quantity converted by its own number, as in recipes from before: the result is that of the plain
    numbers."""
    env: dict[str, Any] = {"hours": 1.88, "time_h": 1.88, "share_pct": 80, "infill_pct": 50, "volume_mm3": 20000}
    env |= {
        "density_g_cm3": 1.24,
        "rho_kg_m3": 1240,
        "mass_lb": 10,
        "weight_lb": 10,
        "l_mm": 50,
        "w_mm": 40,
        "h_mm": 30,
    }
    env |= {"area_mm2": 2000, "d_mm": 20, "load_kn": 5, "area_cm2": 2, "e_gpa": 70, "strain_pct": 0.1, "stress_mpa": 35}
    env |= {"p_bar": 6, "load_lbf": 10, "arm_inch": 2, "arm_cm": 2, "torque_ft_lb": 10, "width_ft": 1, "depth_ft": 2}
    env |= {"flow_l_min": 3, "mass_kg": 2, "speed_km_h": 36, "w_cm": 3, "h_cm": 4}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-4)


def test_every_kind_converted_in_one_to_three_steps() -> None:
    """A value goes from unit to unit by the usual numbers, exact or rounded to four digits, with and without a
    percentage, as a limit, beside another name and as an output. The truth is in SI units: every answer is right, or
    the formula is refused, and that is rare: a ten between mm and cm beside a written unit is a number of pieces as
    often."""
    inch, lb, lbf, psi = 0.0254, 0.45359237, 4.4482216152605, 6894.757293168361
    kinds: dict[str, dict[str, tuple[str, float]]] = {
        "length": {
            "mm": ("mm", 1e-3),
            "cm": ("cm", 1e-2),
            "m": ("m", 1),
            "um": ("um", 1e-6),
            "in": ("inch", inch),
            "ft": ("ft", 12 * inch),
        },
        "face_area": {"mm2": ("mm2", 1e-6), "cm2": ("cm2", 1e-4), "m2": ("m2", 1)},
        "part_volume": {"mm3": ("mm3", 1e-9), "cm3": ("cm3", 1e-6), "ml": ("ml", 1e-6), "l": ("l", 1e-3)},
        "part_mass": {"g": ("g", 1e-3), "kg": ("kg", 1), "lb": ("lb", lb)},
        "run_time": {"s": ("s", 1), "min": ("", 60), "h": ("h", 3600), "d": ("d", 86400)},
        "load": {"N": ("n", 1), "kN": ("kn", 1e3), "lbf": ("lbf", lbf)},
        "torque": {"N*mm": ("nmm", 1e-3), "N*cm": ("ncm", 1e-2), "N*m": ("nm", 1)},
        "pressure": {
            "MPa": ("mpa", 1e6),
            "bar": ("bar", 1e5),
            "kPa": ("kpa", 1e3),
            "Pa": ("pa", 1),
            "psi": ("psi", psi),
            "GPa": ("gpa", 1e9),
        },
        "turn_angle": {"deg": ("deg", math.pi / 180), "rad": ("rad", 1)},
        "feed": {
            "mm/s": ("mm_s", 1e-3),
            "mm/min": ("mm_min", 1e-3 / 60),
            "m/min": ("m_min", 1 / 60),
            "m/s": ("m_s", 1),
        },
    }

    def number(step: float) -> str:
        """A step as people write it."""
        sign, n = ("*", step) if step >= 1 else ("/", 1 / step)
        return f"{sign} {n:.10g}" if rnd.random() < 0.7 or abs(n - round(n, 2)) < 1e-9 else f"{sign} {n:.4g}"

    rnd, count = random.Random(8), {"right": 0, "refused": 0}
    for _ in range(9000):
        head, sizes = rnd.choice(list(kinds.items()))
        path = [rnd.choice(list(sizes))]
        for _ in range(rnd.randint(1, 3)):
            path.append(rnd.choice([unit for unit in sizes if sizes[unit][1] != sizes[path[-1]][1]] or path))
        (own, size), (there, limit_size) = sizes[path[0]], sizes[path[-1]]
        if not own or size == limit_size:
            continue
        value = float(f"{10 ** rnd.uniform(-0.5, 3):.3g}")
        names = {f"{head}_{own}": value}
        parts = [number(sizes[a][1] / sizes[b][1]) for a, b in itertools.pairwise(path)]
        right = value * size / limit_size
        if rnd.random() < 0.5:
            names["share_pct"] = rnd.choice([15, 35, 45, 75, 85])
            right *= names["share_pct"] / 100
            parts.insert(rnd.randint(0, len(parts)), "* vars.share_pct / 100")
        text = " ".join([f"vars.{head}_{own}", *parts])
        limit = float(f"{right * rnd.choice([0.7, 1.4]):.4g}")
        if not 1e-5 < limit < 1e9:
            continue
        way = rnd.choice(["written", "name", "output"] if there else ["written"])
        if way == "written":
            text += f" <= {limit:.9f}".rstrip("0").rstrip(".") + path[-1]
        elif way == "name":
            names[f"limit_{head}_{there}"] = limit
            text += f" <= vars.limit_{head}_{there}"
        try:
            target = ending(f"out_{head}_{there}") if way == "output" else None
            got = evaluate(compile_expr(text), {"vars": names}, target)
        except CadError:
            count["refused"] += 1
            continue
        if way == "output":
            assert got == pytest.approx(right, rel=5e-3), (text, names, path)
        else:
            assert got is (right <= limit), (text, names, path)
        count["right"] += 1
    assert count["right"] > 6000 and count["refused"] < 400, count


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        # a variable without a unit beside one that is probably in inches, minutes or pounds
        ("length_mm", "vars.width_inches * 25.4 + 2 * vars.wall", 55.8),
        ("length_mm", "2 * vars.wall + vars.width_inches * 25.4", 55.8),
        ("length_mm", "vars.width_inches * 25.4 - vars.wall", 48.3),
        ("length_mm", "max(vars.width_inches * 25.4, vars.wall)", 50.8),
        ("length_mm", "sum([vars.width_inches * 25.4, vars.wall])", 53.3),
        ("length_mm", "(vars.width_inches + vars.wall) * 25.4", 114.3),
        ("length_mm", "vars.width_inches * 25.4 + vars.r_in", 62.8),  # an inner radius in mm
        ("length_mm", "vars.width_inches * 25.4 + 2 * vars.lip_inches * 25.4", 55.88),
        ("time_s", "vars.minutes * 60 + vars.extra", 2430),
        ("time_s", "vars.extra + vars.minutes * 60 + 5", 2435),
        ("time_h", "vars.minutes / 60 + vars.extra", 30 + 2 / 3),
        ("mass_g", "vars.pounds * 453.6 + vars.extra", 483.6),
        ("torque_nmm", "vars.torque_n_m * 1000 + vars.extra", 4030),
        ("load_n", "vars.load_lb * 4.448 + vars.extra", 474.8),
        ("volume_mm3", "vars.liters * 1e6 + vars.extra", 2000030),
        # one conversion written in two ways
        ("pressure_mpa", "vars.main_bar * 0.1 + vars.pilot_bar / 10", 7),
        ("total_time_h", "vars.print_time_s / 3600 + vars.setup_time_s / 60 / 60", 2.5),
        ("total_time_h", "vars.print_time_s / 60 / 60 + vars.setup_time_s / 3600 + 1", 3.5),
        ("total_mass_kg", "vars.part_mass_g / 1000 + vars.spool_mass_g * 0.001", 0.6),
        ("wall_mm", "max(vars.wall_um / 1000, vars.coat_um * 0.001)", 1.2),
        ("load_n", "vars.load_a_kn * 1000 + vars.load_b_kn * 1e3", 1700),
        ("load_n", "vars.load_a_kn * 1000 / 2 + vars.load_b_kn * 1000 / 4", 725),
        # the number of pieces in one of them
        ("load_n", "vars.load_a_kn * 1000 + vars.load_b_kn * 2000", 2200),
        ("load_n", "vars.load_b_kn * 500 + vars.load_a_kn * 1000", 1450),
        ("outer_mm", "vars.width_inch * 25.4 + vars.lip_inch * 50.8", 55.88),
        # 1000 screws and two frames: plain numbers in one unit
        ("total_mass_g", "1000 * vars.screw_mass_g + 2 * vars.frame_mass_g", 2600),
        ("total_mass_kg", "vars.screw_mass_kg * 1000 + vars.frame_mass_kg * 2", 5),
        # each part converted by its own number
        ("time_s", "vars.hours * 3600 + vars.minutes * 60", 6000),
        ("time_s", "vars.minutes * 60 + vars.hours * 3600", 6000),
        ("time_s", "max(vars.minutes * 60, vars.hours * 3600)", 3600),
        ("time_min", "vars.minutes + vars.hours * 60", 100),
        ("load_n", "vars.load_lb * 4.448 + vars.load_a_kn * 1000", 1644.8),
        ("load_n", "vars.load_a_kn * 1000 + vars.load_lb * 4.448", 1644.8),
        ("length_mm", "vars.length_cm * 10 + vars.width_inch * 25.4 + 5", 75.8),
        ("length_mm", "vars.length_m * 100 * 10 + vars.length_cm * 10", 1520),  # they meet in cm, too
        ("volume_mm3", "vars.volume_ml * 1000 + vars.liters * 1e6", 2005000),
    ],
)
def test_sums_keep_the_conversion_of_their_parts(name: str, text: str, value: float) -> None:
    """Recipes without a written unit, in which every part is converted by hand: the sum is that of the plain
    numbers."""
    env = {
        "width_inches": 2,
        "width_inch": 2,
        "lip_inches": 0.1,
        "lip_inch": 0.1,
        "wall": 2.5,
        "minutes": 40,
        "hours": 1,
    }
    env |= {"extra": 30, "pounds": 1, "torque_n_m": 4, "load_lb": 100, "liters": 2, "main_bar": 50, "pilot_bar": 20}
    env |= {"print_time_s": 7200, "setup_time_s": 1800, "part_mass_g": 400, "spool_mass_g": 200, "wall_um": 1200}
    env |= {"coat_um": 50, "load_a_kn": 1.2, "load_b_kn": 0.5, "screw_mass_g": 2, "frame_mass_g": 300, "length_cm": 2}
    env |= {"screw_mass_kg": 0.004, "frame_mass_kg": 0.5, "volume_ml": 5, "r_in": 12, "length_m": 1.5}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("mass_g <= vars.pounds * 453.6 + vars.extra", False),
        ("vars.pounds * 453.6 + vars.extra >= mass_g", False),
        ("mass_g <= max(vars.pounds * 453.6, vars.extra)", False),
        ("torque_nmm <= vars.torque_n_m * 1000 + vars.extra", False),
        ("torque_nmm <= vars.torque_a_nm * 1000 + vars.torque_b_nm * 500", False),
        ("time_s <= vars.minutes * 60 + vars.hours * 3600", False),
        ("vars.part_mass_g / 1000 + vars.spool_mass_g * 0.001 <= 0.5kg", False),
        ("vars.part_mass_g / 1000 + vars.spool_mass_g * 0.001 <= 0.7kg", True),
        ("vars.print_time_s / 3600 + vars.setup_time_s / 60 / 60 <= 2h", False),
        ("vars.print_time_s / 3600 + vars.setup_time_s / 60 / 60 <= vars.limit_time_h", False),
        ("vars.minutes * 60 + vars.extra <= 40min", False),
        ("vars.minutes * 60 + vars.extra <= 41min", True),
        ("vars.torque_a_nm * 1000 + vars.torque_b_nm * 1000 <= 5N*m", True),
        ("(vars.part_mass_g + vars.spool_mass_g) / 1000 <= 0.5kg", False),
        ("1000 * vars.screw_mass_g + 2 * vars.frame_mass_g <= 2.5kg", False),
        ("1000 * vars.screw_mass_g + 2 * vars.frame_mass_g <= 2.7kg", True),
        ("time_s / 60 + vars.minutes <= 110", False),  # 71.7 min and 40 min
    ],
)
def test_limits_beside_sums_of_converted_parts(text: str, result: bool) -> None:
    """453.6 g + 100 g = 553.6 g; 4000 N mm + 100; 3000 N mm + 500; 40 min + 1 h = 6000 s; 0.4 kg + 0.2 kg; 2 h + 0.5 h;
    2430 s are 40.5 min; 1000 screws of 2 g and two frames of 300 g weigh 2.6 kg."""
    env = {**_data(mass_g=800.0, torque_nmm=4200.0, time_s=6100.0)}
    env["vars"] = {"pounds": 1, "extra": 100, "torque_n_m": 4, "torque_a_nm": 3, "torque_b_nm": 1, "hours": 1}
    env["vars"] |= {"minutes": 40, "part_mass_g": 400, "spool_mass_g": 200, "print_time_s": 7200, "setup_time_s": 1800}
    env["vars"] |= {"limit_time_h": 2, "screw_mass_g": 2, "frame_mass_g": 300}
    env["vars"]["extra"] = 30 if "minutes" in text else 100
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    "text",
    [
        "vars.load_a_kn * 1000 + vars.load_b_kn <= 1500N",
        "vars.load_a_kn * 1000 + 2 * vars.load_b_kn <= load_n",
        "load_n >= max(vars.load_a_kn * 1000, vars.load_b_kn)",
        "(vars.load_a_kn * 1000 + vars.load_b_kn) * 1.5 <= load_n",
        "vars.print_time_s / 60 + vars.setup_time_s / 3600 <= 3h",
        "vars.width_inch * 25.4 + vars.lip_inch <= 55mm",
        "vars.width_inch * 25.4 / 1000 + vars.lip_inch * 25.4 <= 0.1ft",  # in metres and in millimetres
        "vars.width_inch * 25.4 / 1000 + vars.lip_inch * 25.4 <= 60mm",
        "vars.width_inch * 25.4 / 1000 + vars.lip_inch * 25.4 <= vars.limit_mm",
        "vars.minutes * 60 + vars.hours <= time_s",
        "vars.t / 3600 + vars.extra <= 5h",  # numbers without a unit count in seconds beside 5h
        "vars.t / 3600 + vars.t / 60 <= 5h",
        "vars.t / 3600 + vars.t / 60 / 60 <= 5h",
    ],
)
def test_a_conversion_of_one_part_of_a_sum_is_refused(text: str) -> None:
    """1.2 kN * 1000 are newtons, but 0.5 kN are not: nobody can tell what the sum is in."""
    env = {**_data(load_n=1500.0, time_s=6100.0)}
    env["vars"] = {"load_a_kn": 1.2, "load_b_kn": 0.5, "print_time_s": 7200, "setup_time_s": 1800, "minutes": 40}
    env["vars"] |= {"hours": 1, "t": 7200, "extra": 1, "width_inch": 2, "lip_inch": 0.1, "limit_mm": 60}
    message = _refused(text, env)
    assert "convert" in message or "conversion" in message, message


def test_a_sum_without_a_common_conversion_stays_a_plain_number() -> None:
    """Beside plain numbers, and in the unit that the parts have, it is what it always was."""
    env = {**_data(load_kn=2000.0), "vars": {"load_a_kn": 1.2, "load_b_kn": 0.5}}
    assert _eval("vars.load_a_kn * 1000 + 2 * vars.load_b_kn", env) == 1201
    assert _eval("vars.load_a_kn * 1000 + 2 * vars.load_b_kn <= 1200", env) is False
    assert _eval("vars.load_a_kn * 1000 + 2 * vars.load_b_kn <= load_kn", env) is True
    assert evaluate_with_unit(compile_expr("vars.load_a_kn * 1000 + 2 * vars.load_b_kn"), env) == (1201, "")


def test_conversions_by_hand_never_give_a_wrong_answer() -> None:
    """Random names, limits and factors, with the conversion as a number of its own, split like 60 * 60, or merged with
    the factor. The truth is in SI units: every formula gives the right answer or is refused."""
    kinds = {
        "len": (
            {"mm": 1e-3, "cm": 1e-2, "um": 1e-6, "ft": 0.3048, "inch": 0.0254},
            {"mm": "mm", "cm": "cm", "um": "um", "ft": "ft", "inch": "in"},
        ),
        "vol": ({"mm3": 1e-9, "ml": 1e-6}, {"mm3": "mm3", "ml": "ml"}),
        "mass": ({"g": 1e-3, "kg": 1.0}, {"g": "g", "kg": "kg"}),
        "time": ({"s": 1.0, "h": 3600.0}, {"s": "s", "h": "h"}),
        "load": ({"n": 1.0, "kn": 1e3, "lbf": 4.4482216152605}, {"n": "N", "kn": "kN", "lbf": "lbf"}),
        "torque": ({"nmm": 1e-3, "nm": 1.0}, {"nmm": "N*mm", "nm": "N*m"}),
    }
    rnd = random.Random(6)
    right = refused = 0
    for _ in range(4000):
        head, (sizes, written) = rnd.choice(list(kinds.items()))
        (mine, own), (other, there) = rnd.sample(list(sizes.items()), 2)
        step, factor = own / there, rnd.choice([1, 1, 2, 3, 4, 0.5, 1.5, 0.25, 2.5, 12])
        value, name = round(10 ** rnd.uniform(-1, 3), 3), f"{head}_{mine}"
        number, sign = (step, "*") if step > 1 else (1 / step, "/")
        # 20 merges 10 and 2, and counts pieces as often. Steps such as 1000 or 2.54 leave a trace in the number.
        merged = rnd.random() < 0.4 and (number > 25 or not math.isclose(number, round(number)))
        if merged:
            text = f"{name} {sign} {number * factor if step > 1 else number / factor:.7g}"
        else:
            text = f"{name} {sign} {number:.7g}" + (f" * {factor}" if factor != 1 else "")
        size = value * own * factor
        limit = size * rnd.choice([0.2, 0.6, 1.7, 5]) / there
        beside = f"{limit:.7g}{written[other]}" if rnd.random() < 0.6 else f"limit_{other}"
        if beside.startswith("limit") and head == "time":
            beside = f"limit_time_{other}"
        env = {name: value, beside: limit}
        try:
            got = _eval(f"{text} <= {beside}", env)
        except CadError:
            refused += 1
            continue
        assert got is (size <= limit * there), f"{text} <= {beside} {env}"
        right += 1
    assert right > 2000 and refused > 500


@pytest.mark.parametrize("n", [2, 4, 5, 9, 10, 11, 20, 24, 25, 50, 60, 100, 999, 1000])
def test_a_number_of_pieces_is_no_conversion(n: int) -> None:
    """n holes in a row have a pitch of length / n, and n parts of half an hour take n / 2 hours: also when n is a step
    between two units or near one (10 mm = 1 cm, 25.4 mm = 1 in, 1 h = 60 min, 1 kg = 1000 g)."""
    env = {**_data(length_mm=10.5 * n, time_h=0.5, mass_g=2.0), "vars": {"n": n}}
    assert _eval("length_mm / vars.n >= 1cm", env) is True
    assert _eval("length_mm / vars.n >= 1.1cm", env) is False
    assert _eval("length_mm / vars.n <= 0.4in", env) is False  # 10.16 mm
    assert _eval("length_mm / vars.n <= 0.42in", env) is True
    assert _eval("vars.n * time_h <= 90min", env) is (n <= 3)
    assert _eval("vars.n * mass_g <= 1.5kg", env) is (n <= 750)
    env["vars"] |= {"least_cm": 1, "most_kg": 1.5}
    assert _eval("length_mm / vars.n >= vars.least_cm and vars.n * mass_g <= vars.most_kg", env) is (n <= 750)
    assert evaluate(compile_expr("length_mm / vars.n"), env, ending("pitch_cm")) == pytest.approx(1.05)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("vars.k * vars.face_cm2 >= 30000mm2", True),
        ("sqrt(vars.k * vars.face_cm2) >= 300mm", True),
        ("sqrt(vars.n * vars.face_cm2) >= 300mm", True),
        ("sqrt(99 * vars.face_cm2) >= 300mm", True),
        ("(99 * vars.box_ml) ** (1/3) >= 5cm", True),
        ("time_s / vars.parts >= 1s and time_s / vars.parts <= 5s", True),
        ("bow_mm <= sqrt(3 * vars.area_m2)", True),
        # people do round 4.448, 645.16 and pi / 180
        ("vars.pull_lbf * 4.45 <= 400N", False),
        ("sqrt(vars.face_in2 * 645) <= 50mm", False),
        ("turn_deg * 0.0175 <= 0.4rad", False),
        ("time_s * 0.000278 <= 1.9h", False),
    ],
)
def test_a_number_near_a_round_step_is_no_conversion(text: str, result: bool) -> None:
    """99.7 or 99 areas of 263 cm2 are 26000 cm2, sides of 1.6 m; nobody writes them for the 100 between cm2 and mm2. 99
    boxes of 2 ml are a cube of 58 mm. 7200 s for 3590 parts are 2 s each. 100 lbf = 445 N, 4 in2 are 50.8 mm square."""
    env = {**_data(time_s=7200.0, bow_mm=2400.0, turn_deg=30.0)}
    env["vars"] = {"k": 99.7, "n": 99, "face_cm2": 263, "box_ml": 2, "parts": 3590, "area_m2": 2}
    env["vars"] |= {"pull_lbf": 100, "face_in2": 4}
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("(vars.p_psi * 2cm + vars.q_psi * vars.len_cm) / 1cm >= 440psi", True),
        ("(vars.p_psi * 2cm + vars.q_psi * vars.len_cm) / 1cm <= 460psi", True),
        ("vars.load_lb / vars.area_in2 <= 21psi and vars.load_lb <= 200N", True),
        ("vars.load_lb / vars.area_in2 <= 19psi", False),
        ("vars.load_lb * vars.len_cm + vars.torque_ft_lb >= 30N*m", True),
        ("(vars.load_lb * vars.len_cm + vars.torque_ft_lb) / 2 >= 30N*m", False),
        ("vars.cut_m_min >= vars.feed_in_min and vars.feed_in_min <= 0.6m/min", True),
        ("(vars.part_lb / 4cm3 + vars.chip_lb / vars.chip_cm3) * 1cm3 >= 2.4lb", True),
        ("(vars.part_lb / 4cm3 + vars.chip_lb / vars.chip_cm3) * 1cm3 <= 2.6lb", True),
        ("3000lb / (vars.part_lb / 4cm3 + vars.chip_lb / vars.chip_cm3) <= vars.limit_l", False),
        ("10lb/in3 >= vars.bar_lb / 3cm3", False),  # 89.6 lb/in3; 16.4 is no step from cm3 to in3
        ("vars.part_kg_min / vars.chip_cm3 + (vars.part_kg_min / vars.chip_cm3 + vars.rho_kg_m3) >= 500g/cm3", True),
        # rho_kg_m3 has two readings, and mass by density is a volume in the first one
        ("vars.block_kg / vars.rho_g_cm3 + vars.part_lb / vars.rho_kg_m3 <= 6l", False),
        ("vars.block_kg / vars.rho_g_cm3 + vars.part_lb / vars.rho_kg_m3 <= 7l", True),
        ("vars.block_kg / vars.rho_g_cm3 + vars.part_lb / vars.rho_kg_m3 <= volume_mm3", False),
        # a number in front changes nothing
        ("vars.parts * vars.stress_n_mm2 <= vars.p_psi", False),
        ("vars.part_lb / vars.chip_cm3 <= vars.parts * vars.rho_kg_m3", False),
        ("vars.parts * vars.rho_kg_m3 * vars.chip_cm3 <= vars.part_lb", True),
        # a path by a feed is a time, and by the smallest gap a ratio
        ("length_mm / vars.feed_mm_min <= 90s", False),
        ("length_mm / vars.feed_mm_min <= 4min", True),
        ("time_s <= length_mm / vars.feed_mm_min", False),
        ("length_mm / vars.x_mm_min >= 70min", True),
        ("vars.len_cm / vars.gap_mm_min >= 20", True),
        ("vars.len_cm / vars.gap_mm_min <= 30", True),
        ("vars.rise_c / vars.limit_k <= 45pct", False),  # 20 of 40 degrees
        ("vars.rise_c / vars.limit_k <= use_pct", False),
    ],
)
def test_sums_and_quotients_of_names_that_may_have_a_unit(text: str, result: bool) -> None:
    """40 lbf on 2 in2 are 20 psi, and 40 lbf 178 N; 40 lbf * 5 cm = 8.9 N*m and 20 lbf*ft = 27.1 N*m; 20 in/min are
    0.51 m/min; 100 psi * 2 cm + 50 psi * 5 cm = 450 psi * cm; 4 lb / 4 cm3 + 3 lb / 2 cm3 = 2.5 lb/cm3, and 3000 lb of
    it fill 1.2 l; 10 kg of 2 g/cm3 are 5 l and 4 lb of 1200 kg/m3 1.51 l; 25 * 22 MPa are 80000 psi; 4 lb / 2 cm3 are
    907 g/cm3, 25 * 1200 kg/m3 only 30, and 2 cm3 of those 60 g; 300 mm at 100 mm/min take 3 min; 5 cm are 25 gaps of 2
    mm."""
    env = {**_data(length_mm=300.0, time_s=200.0, volume_mm3=6e6, use_pct=45.0)}
    env["vars"] = {"p_psi": 100, "q_psi": 50, "len_cm": 5, "part_lb": 4, "chip_lb": 3, "chip_cm3": 2, "limit_l": 1.1}
    env["vars"] |= {
        "block_kg": 10,
        "rho_g_cm3": 2,
        "rho_kg_m3": 1200,
        "feed_mm_min": 100,
        "gap_mm_min": 2,
        "x_mm_min": 4,
        "parts": 25,
        "stress_n_mm2": 22,
        "load_lb": 40,
        "area_in2": 2,
        "torque_ft_lb": 20,
        "bar_lb": 16.4,
        "rise_c": 20,
        "limit_k": 40,
        "part_kg_min": 0.5,
        "cut_m_min": 0.55,
        "feed_in_min": 20,
    }
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    "text",
    [
        " * ".join(["vars.torque_n_m"] * 60) + " >= 1",  # each can be N*m or N/m: 2 ** 60 combinations
        "length_mm" + " * 1000 / 60" * 18 + " >= 5m",  # each number can be a part of the conversion
        "sin(turn_deg" + " * pi / 180 * 180 / pi" * 18 + ") <= 1",
    ],
    ids=["names", "numbers", "angles"],
)
def test_a_long_product_is_fast(text: str) -> None:
    start = time.perf_counter()
    assert _eval(text, {**_data(length_mm=5.0, turn_deg=30.0), "vars": {"torque_n_m": 1.01}}) is True
    assert time.perf_counter() - start < 5  # a few milliseconds, or minutes


def test_random_sums_products_and_roots_in_mixed_units() -> None:
    """Formulas that are right in physics, made of literals and names in many units, with plain factors near the steps
    between units. The truth is in SI units: every answer is right, or the formula is refused, and that is rare."""
    lb, psi, inch = 0.45359237, 6894.757293168361, 0.0254
    names = {
        "L": {"mm": 1e-3, "cm": 1e-2, "ft": 0.3048, "inch": inch},
        "A": {"mm2": 1e-6, "cm2": 1e-4},
        "V": {"mm3": 1e-9, "ml": 1e-6},
        "T": {"ms": 1e-3, "sec": 1.0, "minutes": 60.0, "hours": 3600.0},
        "M": {"kg": 1.0, "lb": lb},
        "F": {"kn": 1e3, "lbf": lb * 9.80665},
        "P": {"mpa": 1e6, "bar": 1e5, "psi": psi},
        "D": {"g_cm3": 1e3, "kg_m3": 1.0},
        "v": {"mm_s": 1e-3, "m_min": 1 / 60, "mm_min": 1e-3 / 60},
    }
    written = {
        "L": {"mm": 1e-3, "m": 1.0, "in": inch},
        "A": {"mm2": 1e-6, "cm2": 1e-4},
        "V": {"cm3": 1e-6, "l": 1e-3},
        "T": {"s": 1.0, "min": 60.0, "h": 3600.0},
        "M": {"g": 1e-3, "lb": lb},
        "F": {"N": 1.0, "kN": 1e3},
        "P": {"MPa": 1e6, "psi": psi},
        "D": {"g/cm3": 1e3, "lb/in3": lb / inch**3},
        "v": {"mm/s": 1e-3, "m/min": 1 / 60},
    }
    ways = {
        "L": ["A/L", "V/A", "v*T"],
        "A": ["L*L", "V/L", "F/P"],
        "V": ["A*L", "M/D"],
        "T": ["L/v"],
        "M": ["D*V"],
        "F": ["P*A"],
        "P": ["F/A"],
        "D": ["M/V"],
        "v": ["L/T"],
    }
    rnd = random.Random(11)
    values: dict[str, float] = {}

    def leaf(kind: str) -> tuple[str, float]:
        n = float(f"{10 ** rnd.uniform(-1, 2.3):.3g}")
        if rnd.random() < 0.4:
            unit = rnd.choice(list(written[kind]))
            return f"{n}{unit}", n * written[kind][unit]
        unit = rnd.choice(list(names[kind]))
        values[name := f"x{len(values)}_{unit}"] = n
        return f"vars.{name}", n * names[kind][unit]

    def tree(kind: str, depth: int) -> tuple[str, float]:
        way = rnd.random()
        if depth <= 0 or way < 0.2:
            return leaf(kind)
        if way < 0.5:
            (a, x), (b, y) = tree(kind, depth - 1), tree(kind, depth - 1)
            return (f"({a} + {b})", x + y) if way < 0.4 else (f"max({a}, {b})", max(x, y))
        if way < 0.65:
            (a, x), n = (
                tree(kind, depth - 1),
                rnd.choice([2, 3, 7, 9, 11, 26, 59, 61, 99, 101, 999, 9.97, 99.7, 0.7, 1.5]),
            )
            if rnd.random() < 0.5:
                values[name := f"n{len(values)}"] = n
                return f"{a} / vars.{name}", x / n
            return f"{a} * {n}", x * n
        if way < 0.75 and kind == "L":
            a, x = tree("A", depth - 1)
            return f"sqrt({a})", math.sqrt(x)
        first, sign, second = rnd.choice(ways[kind])
        (a, x), (b, y) = tree(first, depth - 1), tree(second, depth - 1)
        return f"({a}) {sign} ({b})", x * y if sign == "*" else x / y

    right = refused = 0
    for _ in range(4000):
        values.clear()
        kind = rnd.choice(list(names))
        (a, x), (b, y) = tree(kind, rnd.randint(1, 3)), tree(kind, rnd.randint(0, 2))
        if math.isclose(x, y, rel_tol=0.02):
            continue
        try:
            got = _eval(f"{a} <= {b}", {"vars": dict(values)})
        except CadError:
            refused += 1
            continue
        assert got is (x <= y), (f"{a} <= {b}", dict(values), x, y)
        right += 1
    assert right > 3600 and refused < 200


def test_a_variable_that_equals_a_conversion() -> None:
    """25.4 and 0.01745 convert, whatever they are called. 2.2 is a safety factor, although a kilogram has 2.2 pounds,
    and ten are ten holes: the value alone never changes what the formula means."""
    env = {**_data(length_mm=101.61, time_s=18720.0, turn_deg=30.0, mass_kg=10.0)}
    env["vars"] = {"mm_per_inch": 25.4, "k": math.pi / 180, "n": 10, "s_per_h": 3600, "width_in": 2, "inch": 25.4}
    env["vars"] |= {"limit_lb": 40}
    assert _eval("length_mm / vars.mm_per_inch <= 4in", env) is False
    assert _eval("sin(turn_deg * vars.k)", env) == pytest.approx(0.5)
    assert _eval("vars.width_in * vars.mm_per_inch", env) == pytest.approx(50.8)
    assert _eval("length_mm / vars.n >= 10mm and length_mm / vars.n >= 10 and length_mm / vars.n >= 1cm", env) is True
    assert _eval("time_s / vars.s_per_h <= 5h", env) is False and _eval("time_s / vars.s_per_h >= 5h", env) is True
    env["vars"]["k"] = 25.4
    assert _eval("length_mm / vars.k <= 4in", env) is False
    for factor in (2.1, 2.2, 2.3):
        env["vars"]["sf"] = factor
        assert _eval("vars.sf * mass_kg <= vars.limit_lb", env) is False  # 22 kg are 48.5 lb


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("load_n / 4 <= 50lbf", True),  # four screws; 4.448 N = 1 lbf
        ("load_n * 0.3 <= 60lbf", True),  # friction
        ("load_n * 0.3 >= 50lbf", True),
        ("time_h * 50 <= 5000min", False),  # fifty parts
        ("length_mm * 0.03 <= 2in", True),  # three percent
        ("stress_mpa * 1.5 <= 30000psi", False),
        ("vars.pull_lbf * 40 <= 8000N", True),  # 40 is also 9 * 4.44
        ("vars.pull_lbf * 40 <= limit_n", True),
        ("vars.pull_lbf * 2.5 >= 500N", False),
        ("vars.rod_inch * 7.5 <= 40cm", True),
        ("vars.rod_cm * 0.5 >= 2in", False),
        ("vars.rod_cm * 0.15 <= 0.3in", True),
    ],
)
def test_plain_factors_near_a_conversion(text: str, result: bool) -> None:
    """880 N / 4 = 220 N = 49.5 lbf, 264 N = 59.3 lbf; 50 x 1.8 h = 5400 min; 0.03 x 1000 mm = 30 mm; 210 MPa = 30458
    psi; 40 x 44 lbf = 7829 N, 2.5 x 44 lbf = 489 N; 7.5 x 2 in = 38.1 cm; half of 5 cm is 0.98 in and 15 percent 0.295
    in."""
    env = {**_data(load_n=880.0, time_h=1.8, length_mm=1000.0, stress_mpa=140.0), "limit_n": 8000}
    env["vars"] = {"pull_lbf": 44, "rod_inch": 2, "rod_cm": 5}
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("name", "value", "text", "result"),
    [
        ("length_cm", 6, "vars.length_cm <= 5cm", False),
        ("length_cm", 4, "vars.length_cm <= 5cm and vars.length_cm >= 39mm", True),
        ("load_kn", 1.5, "load_n <= vars.load_kn", True),
        ("load_kn", 1.4, "load_n <= vars.load_kn", False),
        ("load_kn", 1.4, "load_n <= vars.load_kn * 1000", False),
        ("load_kn", 1.4, "vars.load_kn * 1000 <= 1kN", False),
        ("load_kn", 1.4, "vars.load_kn * 1000 + 100 >= load_n and vars.load_kn + 100N >= load_n", True),
        ("load_kn", 1.4, "max(vars.load_kn * 1000, 5) >= load_n", False),
        ("e_GPa", 210, "vars.e_GPa >= 200GPa and vars.e_GPa * 1000 >= 200GPa", True),
        ("e_GPa", 210, "vars.e_GPa * 1000 <= 200GPa", False),
        ("motor_rpm", 600, "vars.motor_rpm * 6 <= 3000rpm", False),  # a gear
        ("motor_rpm", 600, "vars.motor_rpm * 6 <= 4000rpm", True),
        ("torque_nm", 6, "vars.torque_nm <= 5N*m", False),
        ("turn_rad", 0.6, "turn_deg <= vars.turn_rad", True),
        ("limit_bar", 13, "stress_mpa <= vars.limit_bar", False),
        ("temp_K", 293, "vars.temp_K - 273 <= 30C and vars.temp_K - 273.15 >= 19C", True),
        ("width_in", 3, "vars.width_in * 25.4 <= 3in and vars.width_in * 25.4 >= 76mm", True),
        ("tank_l", 2, "capacity_ml <= vars.tank_l", True),
        # other words that end like a unit
        ("bolt_m3", 3.2, "vars.bolt_m3 <= 4mm", True),
        ("r_in", 12, "vars.r_in <= 13mm and vars.r_in + 1 <= 13 and wall_mm < vars.r_in", True),
        ("wall_min", 1.5, "wall_mm >= vars.wall_min and vars.wall_min <= 2mm", True),
        ("load_max_t", 1500, "load_n <= vars.load_max_t and vars.load_max_t <= 2kN", True),
    ],
)
def test_variables_in_any_registered_unit(name: str, value: float, text: str, result: bool) -> None:
    """Results end in one unit per kind (mm, n, mpa), but people keep a load in kN and a length in cm."""
    env = {
        **_data(load_n=1450.0, turn_deg=30.0, stress_mpa=1.4, capacity_ml=1900.0, wall_mm=2.0),
        "vars": {name: value},
    }
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("wall_mm", "mm"),
        ("length_cm", "cm"),
        ("limit_kn", "kn"),
        ("E_GPa", "GPa"),
        ("print_time_h", "h"),
        ("load_max_n", "n"),
        ("temp_max_c", "degc"),
        ("temp_k", "K"),
        ("delta_temp_c", "c"),
        ("box_h_mm", "mm"),
        ("slot_l_mm", "mm"),
        ("r_in_mm", "mm"),
        ("wall_min_um", "um"),
        ("span_m", "m"),
        ("wall_thickness_m", "m"),
        ("diameter_m", "m"),
        ("bend_radius_m", "m"),
        ("volume_l", "l"),
        ("p_bar", "bar"),
        ("mass_lb", "lb"),
        ("torque_ncm", "ncm"),
        ("rate_n_per_mm", "n_per_mm"),
        ("density_g_cm3", "g_cm3"),
        # two units belong together where only one reading is a known unit
        ("stress_n_mm2", "n/mm2"),
        ("stress_n_per_mm2", "n/mm2"),
        ("density_kg_m3", "kg/m3"),
        ("density_g_ml", "g/ml"),
        ("feed_mm_min", "mm/min"),
        ("vc_m_min", "m/min"),
        ("flow_l_min", "l/min"),
        ("inertia_kg_m2", "kg*m2"),
        ("speed_m_s", "m/s"),
        ("feed_mm_per_min", "mm/min"),
        ("beam_g_per_mm", "g/mm"),
        ("cost_money", "money"),
        ("infill_pct", "pct"),
        ("infill_percent", "pct"),
        ("price_money_per_kg", "money_per_kg"),
    ],
)
def test_names_that_surely_have_a_unit(name: str, unit: str) -> None:
    assert [symbol for symbol, trust in ending(name) if trust is Trust.SURE] == [unit]


@pytest.mark.parametrize(
    ("name", "found"),
    [
        # a unit beside a value of that kind, a plain number beside any other
        ("torque_n_mm", {"n/mm": Trust.KIND, "n*mm": Trust.KIND}),
        ("clamp_bar", {"bar": Trust.KIND}),
        ("wall_lb", {"lb": Trust.KIND, "lbf": Trust.KIND}),
        ("force_per_mm", {"per_mm": Trust.KIND}),
        ("time_hours", {"h": Trust.KIND}),
        ("minutes", {"min": Trust.KIND}),
        ("load_kn_max", {"kn": Trust.KIND}),
        ("gap_mm_min", {"mm": Trust.KIND, "mm/min": Trust.KIND, "mm*min": Trust.KIND}),
        ("height_feet", {"ft": Trust.KIND}),
        ("cable_length_meter", {"m": Trust.KIND}),
        ("tank_cc", {"cm3": Trust.KIND}),
        ("run_time_second", {"s": Trust.KIND}),
        ("speed_mm_s_min", {"mm_s": Trust.KIND, "min": Trust.WORD}),
        ("v_ml_min", {"ml": Trust.KIND, "ml/min": Trust.KIND, "ml*min": Trust.KIND}),
        # a letter with a word that asks for a limit
        ("max_h", {"h": Trust.LIKELY}),
        ("limit_c", {"degc": Trust.LIKELY}),
        ("tank_l", {"l": Trust.LIKELY}),
        ("cup_l", {"l": Trust.LIKELY}),
        ("print_h", {"h": Trust.LIKELY}),
        ("setup_h", {"h": Trust.SURE}),
        ("pipe_m", {"m": Trust.LIKELY}),
        ("wall_m", {"m": Trust.WORD}),
        ("time_min", {"min": Trust.LIKELY}),
        ("print_time_min", {"min": Trust.LIKELY}),
        ("length_in", {"in": Trust.LIKELY}),
        ("max_time_min", {"min": Trust.KIND}),
        # a height, a number, a width for M3 screws, a wall of PA, the x of the centre of mass
        ("box_h", {"h": Trust.UNCLEAR}),
        ("hole_n", {"n": Trust.UNCLEAR}),
        ("slot_m3", {"m3": Trust.UNCLEAR}),
        ("wall_pa", {"pa": Trust.UNCLEAR}),
        ("x_cm", {"cm": Trust.UNCLEAR}),
        ("height_foot", {"ft": Trust.UNCLEAR}),  # of the foot of a stand, or in feet
        # a mean, inner and a minimum
        ("d_m", {"m": Trust.WORD}),
        ("r_in", {"in": Trust.WORD}),
        ("wall_min", {"min": Trust.WORD}),
        # the foot of a stand, four feet, a gauge, centre to centre, the second of two
        ("foot", {}),
        ("stand_foot", {}),
        ("n_feet", {}),
        ("feet", {}),
        ("flow_meter", {}),
        ("hole_cc", {}),
        ("cc", {}),
        ("second", {}),
        ("foot_h", {"h": Trust.UNCLEAR}),
        ("foot_d_mm", {"mm": Trust.SURE}),
        # no unit at all
        ("price_per_kg", {}),
        ("rate_money_per_d", {}),
        ("mm_per_inch", {"mm/inch": Trust.SURE}),
        ("sag_mm_per_m", {"mm/m": Trust.SURE}),
        ("cte_um_per_m_k", {"um/m/K": Trust.SURE}),
        ("hours_per_day", {"h/d": Trust.SURE}),
        ("hours_a_day", {"h/d": Trust.SURE}),
        ("s_per_h", {"s/h": Trust.KIND}),
        ("h_per_d", {}),  # a height by a diameter
        ("l_per_h", {"l/h": Trust.KIND}),
        ("load_kn_per_bolt", {"kn": Trust.KIND}),
        ("mm_per_layer", {"mm": Trust.KIND}),
        ("n_per_side", {}),
        ("load_per_bolt_n", {"n": Trust.SURE}),
        ("time_min_per_part", {"min": Trust.KIND}),
        ("slope_mm_m", {"mm/m": Trust.KIND, "m": Trust.WORD}),
        ("strain_um_m", {"um/m": Trust.KIND, "m": Trust.WORD}),
        ("box_l_mm", {"mm": Trust.SURE}),
        ("inch_to_mm", {"mm/inch": Trust.SURE}),
        ("deg_to_rad", {"rad/deg": Trust.SURE}),
        ("to_mm", {}),
        ("up_to_mm", {"mm": Trust.SURE}),
        ("ambient_c", {"degc": Trust.SURE}),
        ("mass_per_part_kg", {"kg": Trust.SURE}),
        ("parts_an_hour", {}),
        # a word behind the unit
        ("load_kn_left", {"kn": Trust.KIND}),
        ("load_kn_2", {"kn": Trust.KIND}),
        ("length_cm_nominal", {"cm": Trust.KIND}),
        ("tie_bar_length", {"bar": Trust.KIND}),
        ("box_h_left", {}),
        ("r_in_left", {}),
        ("mm_count", {}),
        ("days_a_year", {}),
        ("side_a_meters", {"m": Trust.KIND}),
        ("side_a_mm", {"mm": Trust.SURE}),
        ("holes", {}),
        ("mm", {}),
    ],
)
def test_names_that_may_have_a_unit(name: str, found: dict[str, Trust]) -> None:
    assert dict(ending(name)) == found


# a variable named after a unit, and that unit as people write it
OWN_UNITS = """load_kn=kN load_N=N load_lbf=lbf mass_kg=kg part_kg=kg mass_lb=lb mass_t=t len_mm=mm len_cm=cm len_m=m span_m=m
height_m=m gap_um=um width_in=in width_inch=inch len_ft=ft cycle_min=min time_min=min t_h=h time_h=h time_hours=h
print_minutes=min cycle_s=s pulse_ms=ms life_d=d p_bar=bar p_kpa=kPa p_pa=Pa p_mpa=MPa e_gpa=GPa s_psi=psi s_ksi=ksi
s_n_mm2=N/mm2 s_n_per_mm2=N/mm2 q_kn_m=kN/m q_kn_per_m=kN/m q_n_m=N/m k_n_mm=N/mm t_nm=Nm t_n_m=N*m t_nmm=Nmm
t_n_mm=N*mm t_ncm=N*cm t_ncm=Ncm t_n_cm=N*cm k_n_cm=N/cm t_kg_cm=kg*cm v_mm_s=mm/s v_mm_per_s=mm/s feed_mm_min=mm/min
v_m_s=m/s v_m_min=m/min v_m_per_min=m/min v_cm_s=cm/s v_cm_per_s=cm/s v_in_s=in/s v_km_h=km/h rho_g_cm3=g/cm3
rho_kg_m3=kg/m3 q_l_min=l/min q_l_per_min=l/min q_ml_min=ml/min q_mm3_s=mm3/s q_cm3_min=cm3/min p_w=W power_w=W
p_kw=kW e_j=J e_kj=kJ e_wh=Wh n_rpm=rpm w_rad_s=rad/s w_deg_s=deg/s f_hz=Hz f_khz=kHz temp_c=C temp_k=K temp_K=K
temp_f=F temp_F=F limit_k=K bed_c=C a_rad=rad a_deg=deg a_mm2=mm2 a_cm2=cm2 a_m2=m2 a_in2=in2 v_mm3=mm3 v_cm3=cm3
v_m3=m3 v_in3=in3 v_l=l tank_l=l volume_l=l v_ml=ml i_mm4=mm4 i_cm4=cm4 x_pct=pct speed_rps=rps d_mil=mil size_mb=MB
size_gb=GB a_m_s2=m/s2 a_m_s2=m/s**2 acc_mm_s2=mm/s**2 lam_w_mk=W/mK flux_w_m2=W/m2 grammage_g_m2=g/m2 beam_kg_m=kg/m
beam_g_mm=g/mm load_kn_max=kN gap_cm_min=cm feed_in_min=in/min
load_lb=lbf load_lbs=lbf weight_lb=lb weight_lb=lbf mass_lbs=lb part_pounds=lb torque_ft_lb=lbf*ft torque_lb_in=lbf*in
p_lb_in2=psi k_lb_in=lbf/in rho_lb_in3=lb/in3 rho_lb_ft3=lb/ft3 width_inches=in len_centimeters=cm part_kilograms=kg
speed_kmh=km/h speed_kph=km/h speed_mps=m/s feed_mm_minute=mm/min q_l_hour=l/h vol_cc=cm3 temp_kelvin=K p_pascal=Pa"""


@pytest.mark.parametrize("pair", OWN_UNITS.split())
def test_a_name_beside_the_unit_it_is_called_after(pair: str) -> None:
    """0.9 is less than one of that unit and 1.1 is more. width_in and time_min often mean an inner width and a shortest
    time, so they are refused."""
    name, unit = pair.split("=")
    if name in ("width_in", "cycle_min", "time_min"):
        assert "end it in" in _refused(f"{name} <= 1{unit}", _data(), **{name: 0.9})
        return
    env = {"vars": {name: 0.9}}
    assert _eval(f"vars.{name} <= 1{unit}", env) is True
    assert _eval(f"vars.{name} >= 1{unit}", env) is False
    assert _eval(f"vars.{name} <= 1{unit}", {"vars": {name: 1.1}}) is False


@pytest.mark.parametrize(
    ("name", "value", "text", "result"),
    [
        ("vc_m_min", 150, "vars.vc_m_min <= 2400mm/s", False),  # 2500 mm/s
        ("vc_m_min", 150, "vars.vc_m_min * 1000 / 60 <= speed_mm_s", False),
        ("vc_m_min", 150, "vars.vc_m_min * 2s <= 4.9m", False),
        ("torque_n_m", 7, "vars.torque_n_m <= 6900N*mm", False),
        ("torque_n_m", 7, "vars.torque_n_m <= 6.9N/mm", True),  # a line load of 7 N/m
        ("torque_n_m", 7, "torque_nmm >= vars.torque_n_m + 90N*mm", True),
        ("torque_n_m", 7, "torque_nmm <= vars.torque_n_m", False),
        ("torque_n_m", 7, "vars.torque_n_m <= vars.torque_n_m * 90 / 100", False),
        ("torque_n_m", 7, "vars.torque_n_m <= vars.torque_n_m * use_pct", False),
        ("feed_mm_min", 900, "vars.feed_mm_min >= 16mm/s", False),
        ("gap_mm_min", 0.9, "wall_mm >= vars.gap_mm_min and vars.gap_mm_min <= 0.1cm", True),  # the smallest gap
        ("load_kn_max", 6, "vars.load_kn_max <= 5000N", False),
        ("time_h_max", 5, "vars.time_h_max <= 200min", False),
        ("time_hours", 5, "vars.time_hours <= 200min", False),
        ("height_m", 2.6, "vars.height_m <= 2500mm", False),
        ("span_m", 2, "vars.span_m <= 150cm", False),
        ("life_d", 3, "vars.life_d * 24 <= 71h", False),
        ("beam_g_mm", 0.3, "vars.beam_g_mm * wall_mm >= 0.61g", False),
        ("beam_g_mm", 0.3, "vars.beam_g_mm <= wall_mm", True),  # beside a length it is a length
        ("p_bar", 12, "vars.p_bar / 2 <= 0.5MPa", False),
        ("p_bar", 12, "vars.p_bar / 10 <= 1.3MPa", True),
        ("p_bar", 12, "vars.p_bar * sf <= 1.7MPa", False),
        ("clamp_bar", 12, "vars.clamp_bar * sf <= 1.7MPa", False),
        ("clamp_bar", 12, "vars.clamp_bar * sf <= 20 * wall_mm", True),
        ("clamp_bar", 12, "vars.clamp_bar / count_n <= 0.59MPa", False),
        ("time_hours", 1, "vars.time_hours * n <= 90min", False),
        ("LOAD_KN", 6, "vars.LOAD_KN <= 5000N", False),
        ("Load_N", 6, "vars.Load_N * n <= 0.013kN", True),
        ("rib_lb", 2, "(vars.rib_lb + vars.rib_lb) / volume_mm3 <= 0.86g/cm3", False),  # 1814 g in 2100 cm3
        ("rib_lb", 2, "vars.rib_lb / volume_mm3 + vars.rib_lb / volume_mm3 <= 0.86g/cm3", False),
        ("rib_lb", 2, "vars.rib_lb / volume_mm3 + part_kg_max / volume_mm3 <= 0.91g/cm3", True),
        ("rib_lb", 2, "vars.rib_lb / part_kg_max <= 90pct", False),
        ("rib_lb", 2, "vars.rib_lb / part_kg_max <= 0.91 and vars.rib_lb / 1kg >= 0.9", True),
        ("time_hours", 5, "vars.time_hours / time_s <= 0.85", False),  # 18000 s of 21000 s
        ("box_l", 80, "volume_mm3 / vars.box_l >= 26249 and volume_mm3 / vars.box_l <= 26251mm2", True),
        ("max_h", 80, "wall_mm / vars.max_h >= 0.025", True),
        ("gap_microns", 40, "vars.gap_microns >= 0.05mm", False),
        ("cup_milliliters", 6, "vars.cup_milliliters <= 5ml", False),
        ("side_a_meters", 0.6, "vars.side_a_meters <= 500mm", False),
        ("mass_grams", 510, "vars.mass_grams / 1000 <= 0.5kg", False),
        ("load_newtons", 1100, "vars.load_newtons / 1000 <= 1kN", False),
        ("load_kilonewtons", 1.1, "vars.load_kilonewtons <= 1000N", False),
        ("torque_newton_meters", 7, "vars.torque_newton_meters <= 6N*m", False),
        ("e_gigapascals", 2.1, "vars.e_gigapascals <= 2000MPa", False),
        ("p_kilopascals", 210, "vars.p_kilopascals >= 3bar", False),
        ("power_kilowatts", 0.11, "vars.power_kilowatts <= 100W", False),
        ("energy_joules", 5.1, "vars.energy_joules <= 5N*m", False),
        ("delay_milliseconds", 2100, "vars.delay_milliseconds >= 3s", False),
        ("limit_l", 2, "volume_mm3 <= vars.limit_l", False),
        ("limit_h", 6, "time_s <= vars.limit_h and vars.limit_h <= 400min", True),
        ("limit_h", 6, "time_s <= vars.limit_h * 3600", True),
    ],
)
def test_names_that_spell_a_unit(name: str, value: float, text: str, result: bool) -> None:
    env = {**_data(speed_mm_s=2400.0, torque_nmm=7100.0, wall_mm=2.0, volume_mm3=2.1e6, time_s=21000.0, use_pct=90.0)}
    assert _eval(text, {**env, "vars": {name: value}}, sf=1.5, n=2, count_n=2, part_kg_max=1) is result


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        # so many mm on each metre, ml in each litre, percent in each hour: the second unit cancels
        ("drop_mm", "vars.slope_mm_per_m * vars.span_m", 10),
        ("drop_mm", "vars.slope_mm_per_m * vars.span_mm / 1000", 10),
        ("drop_mm", "vars.slope_mm_per_m * vars.span_mm", 10),
        ("slope_mm_per_m", "vars.drop_mm / vars.span_m", 5),
        ("slope", "vars.drop_mm / vars.span_m / 1000", 0.005),
        ("slope", "vars.slope_mm_per_m * 2", 10),
        ("growth_um", "vars.cte_um_per_m_k * vars.span_m * vars.rise_k", 1840),
        ("growth_mm", "vars.cte_um_per_m_k * vars.span_m * vars.rise_k / 1000", 1.84),
        ("growth_um", "vars.span_m * vars.cte_ppm * vars.dt", 1840),
        ("growth_mm", "vars.span_mm * vars.cte_ppm * vars.dt / 1e6", 1.84),
        ("growth_um", "vars.span_m * vars.cte_ppm_per_k * vars.rise_k", 1840),
        ("shrink_um", "vars.length_mm * vars.shrink_permille", 1000),
        ("shrink_mm", "vars.length_mm * vars.shrink_permille / 1000", 1),
        ("mold_mm", "vars.length_mm * (1 + vars.shrink_permille / 1000)", 201),
        ("runout_um", "vars.length_mm * vars.runout_um_per_mm", 400),
        ("dose_ml", "vars.volume_l * vars.dose_ml_per_l", 80),
        ("waste_g", "vars.part_kg * vars.waste_g_per_kg", 60),
        ("run_h", "vars.hours_per_day * vars.days", 40),
        ("left_pct", "100 - vars.loss_pct_per_h * vars.time_h", 90),
        ("left", "100 - vars.loss_pct_per_h * vars.time_h", 90),
        ("mass_g", "vars.loss_pct_per_h * vars.time_h / 100 * vars.batch_g", 30),
        ("left", "100 - vars.loss_pct_per_k * vars.rise_k", 80),
        ("left", "100 - vars.loss_pct_per_k * (vars.top_degc - 20)", 80),
        ("load_n", "vars.load_per_bolt_n * vars.bolts", 24000),
        ("load_kn", "vars.load_per_bolt_n * vars.bolts / 1000", 24),
        ("time_h", "vars.time_min_per_part * vars.bolts", 0.2),
        ("drop_mm", "vars.slope_mm_m * vars.span_m", 10),
        ("drop_mm", "vars.span_m * vars.slope_mm_m", 10),
        ("stress_mpa", "vars.strain_um_m * vars.e_gpa / 1000", 100),
        ("stress_mpa", "vars.e_gpa * vars.microstrain / 1000", 100),
        ("length_mm", "vars.width_inch * vars.inch_to_mm", 50.8),
        ("length_mm", "vars.width_inch * vars.to_mm", 50.8),
        ("cosine", "cos(vars.turn_deg * vars.deg_to_rad)", 0.5),
        ("energy_kwh", "vars.power_w * vars.time_h", 0.2),
        ("energy_kwh", "vars.power_w * vars.time_h / 1000", 0.2),
        ("mass_g", "vars.mass_oz * 4", 453.59237 / 4),
        ("strain", "vars.stress_mpa / vars.e_gpa * 1000", 500),  # millionths
        # a unit for each piece
        ("load_n", "vars.load_kn_per_bolt * vars.bolts", 24000),
        ("load_n", "vars.load_kn_per_bolt * 1000 * vars.bolts", 24000),
        ("mass_kg", "vars.mass_g_per_part * vars.bolts / 1000", 1.2),
        ("height_cm", "vars.layers * vars.mm_per_layer", 0.8),
        ("feed_mm_min", "vars.speed_rpm * vars.feed_mm_per_rev", 100),
        ("n_all", "vars.n_per_side * 2", 8),  # a number, no newtons
        ("load_n", "vars.load_n / vars.n_per_side", 25),
        # and its step as a number of its own
        ("length_mm", "vars.width_inch * vars.mm_per_inch", 50.8),
        ("time_h", "vars.time_s / vars.s_per_h", 2),
    ],
)
def test_names_that_state_a_rate(name: str, text: str, value: float) -> None:
    """5 mm on each metre are 10 mm over 2 m; 23 millionths of 2 m for each of 40 K are 1.84 mm; 0.5 % of 200 mm, 2 um
    on each of 200 mm, 40 ml in each of 2 l, 20 g of each of 3 kg, 5 % in each of 2 h; 100 MPa of 200 GPa are 500
    millionths; four bolts with 6 kN each, 300 g each; forty layers of 0.2 mm."""
    env = {
        "slope_mm_per_m": 5,
        "span_m": 2,
        "span_mm": 2000,
        "drop_mm": 10,
        "cte_um_per_m_k": 23,
        "rise_k": 40,
        "dt": 40,
    }
    env |= {"cte_ppm": 23, "cte_ppm_per_k": 23, "shrink_permille": 5, "length_mm": 200, "runout_um_per_mm": 2}
    env |= {"volume_l": 2, "dose_ml_per_l": 40, "part_kg": 3, "waste_g_per_kg": 20, "hours_per_day": 8, "days": 5}
    env |= {"loss_pct_per_h": 5, "time_h": 2, "batch_g": 300, "stress_mpa": 100, "e_gpa": 200, "load_kn_per_bolt": 6}
    env |= {"bolts": 4, "mass_g_per_part": 300, "layers": 40, "mm_per_layer": 0.2, "speed_rpm": 500, "load_n": 100}
    env |= {
        "feed_mm_per_rev": 0.2,
        "n_per_side": 4,
        "width_inch": 2,
        "mm_per_inch": 25.4,
        "time_s": 7200,
        "s_per_h": 3600,
    }
    env |= {"loss_pct_per_k": 0.5, "top_degc": 60, "load_per_bolt_n": 6000, "time_min_per_part": 3, "slope_mm_m": 5}
    env |= {"strain_um_m": 500, "microstrain": 500, "inch_to_mm": 25.4, "to_mm": 25.4, "turn_deg": 60}
    env |= {"deg_to_rad": 0.017453292519943295, "power_w": 100, "mass_oz": 1}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("bow_mm <= vars.sag_mm_per_m * vars.span_m", False),
        ("bow_mm / vars.span_m <= vars.sag_mm_per_m", False),
        ("bow_mm / vars.span_m <= 3mm/1m", False),
        ("bow_mm / vars.span_m <= 0.4in/1ft", True),  # 33 mm on each metre
        ("vars.sag_mm_per_m <= 2.9 or vars.sag_mm_per_m * 2 <= 5.9", False),
        ("vars.part_kg * vars.waste_g_per_kg <= 100g", True),
        ("vars.part_kg * vars.waste_g_per_kg <= 0.05kg", False),
        ("vars.loss_pct_per_h * time_h <= 9", False),
        ("vars.loss_pct_per_h * time_h <= 9pct", False),
        ("vars.tolerance_ppm <= 50 and vars.tolerance_ppm <= 0.05permille and vars.tolerance_ppm >= 29ppm", True),
        ("vars.load_kn_per_bolt <= 5kN", False),
        ("vars.load_kn_per_bolt * vars.bolts <= load_n", False),
        ("vars.mass_kg_per_part * vars.parts <= 5kg", False),
        ("vars.time_h_per_part * vars.parts <= 8h", False),
        # a word behind the unit does not change it
        ("vars.load_kn_limit <= 5kN or vars.load_kn_left <= 5kN or vars.load_kn_1 <= 5000N", False),
        ("vars.length_cm_total <= 50mm or size_mm >= vars.length_cm_total", False),
        ("vars.torque_nm_peak * 1.5 <= 8N*m", False),
        ("vars.temp_c_inlet <= 330K", False),
        ("vars.box_h_inner * 100 * 20 <= volume_mm3", True),  # a height
        ("volume_mm3 >= 100 * vars.tie_bar_length", True),
    ],
)
def test_limits_with_rates_and_words_behind_the_unit(text: str, result: bool) -> None:
    """12 mm over 2 m are 6 mm on each metre; 5 % in each of 2 h; 6 kN on each of four bolts are 24 kN; twenty parts of
    0.3 kg, five of 2 h each; 60 degC = 333.15 K."""
    env = {**_data(bow_mm=12.0, time_h=2.0, load_n=20000.0, size_mm=59.0, volume_mm3=6e4)}
    env["vars"] = {"sag_mm_per_m": 3, "span_m": 2, "part_kg": 3, "waste_g_per_kg": 20, "loss_pct_per_h": 5, "bolts": 4}
    env["vars"] |= {"tolerance_ppm": 30, "load_kn_per_bolt": 6, "mass_kg_per_part": 0.3, "time_h_per_part": 2}
    env["vars"] |= {"parts": 20 if "mass" in text else 5, "load_kn_limit": 6, "load_kn_left": 6, "load_kn_1": 6}
    env["vars"] |= {
        "length_cm_total": 6,
        "torque_nm_peak": 6,
        "temp_c_inlet": 60,
        "box_h_inner": 30,
        "tie_bar_length": 80,
    }
    assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("text", "value"),
    [
        # no unit is written anywhere: these are plain numbers, as in every recipe before
        ("volume_mm3 <= 100 * 19 * vars.box_l", False),
        ("volume_mm3 == 100 * 20 * vars.box_l", True),
        ("volume_mm3 <= vars.box_w * vars.box_h * vars.box_l * 0.99", False),
        ("volume_mm3 <= 2 * vars.max_side * vars.box_l", False),
        ("volume_mm3 <= 1000 * vars.slot_m3", False),
        ("time_s <= 50 * vars.box_h", False),
        ("time_s >= vars.box_h / 0.2 * 3", True),
        ("time_h <= 0.05 * vars.gap_s", False),
        ("stress_mpa <= 0.5 * vars.yield_pa", True),
        ("vars.limit_kn >= 0.5 * vars.screw_n", False),
        ("mass_kg <= 0.4 * vars.side_g", True),
        ("max(volume_mm3, 100 * vars.box_l) == volume_mm3", True),
        # also beside a written limit
        ("pi * 5**2 * vars.box_l >= 7ml", False),
        ("vars.box_l * vars.box_w * vars.box_h <= 0.15l", False),
        ("time_s + 10 * vars.box_h <= 37min", False),
    ],
)
def test_a_letter_in_a_product_is_no_unit(text: str, value: bool) -> None:
    """A box of 80 x 100 x 20 mm has 160000 mm3 = 0.16 l; 2000 s against 50 s for each mm of height; four screws of 0.5
    kN carry 2 kN; a tube of 80 mm and a radius of 5 mm holds 6.28 ml."""
    env = {**_data(volume_mm3=160000.0, time_s=2100.0, time_h=2.0, stress_mpa=20.0, mass_kg=1.0)}
    env["vars"] = {"box_l": 80, "box_w": 100, "box_h": 20, "slot_m3": 3.2, "gap_s": 5, "yield_pa": 60, "side_g": 8}
    env["vars"] |= {"limit_kn": 1.5, "screw_n": 4, "max_side": 100}
    assert _eval(text, env) is value


def test_outputs_keep_the_number_of_such_a_product() -> None:
    env = {
        "vars": {
            "box_l": 100,
            "box_h": 40,
            "od_mm": 50,
            "id_mm": 40,
            "span_m": 2,
            "vc_m_min": 100,
            "a_g": 300,
            "b_g": 450,
        }
    }
    for text, name, value in (
        ("vars.box_l * 300", "volume_mm3", 30000),
        ("vars.box_h * 12", "time_s", 480),
        ("(vars.od_mm + vars.id_mm) / 4", "r_m", 22.5),  # a mean radius, not metres
        ("vars.od_mm / 20", "gear_m", 2.5),
        ("vars.od_mm", "d_m", 50),
        ("vars.od_mm", "travel_m", 0.05),
        ("vars.span_m", "height_mm", 2000),
        ("5cm", "box_h", 50),
        ("90min", "limit_h", 1.5),
        ("90min", "t_h", 1.5),
        ("250cm", "r_m", 2500),
        ("90min", "time_hours", 1.5),
        ("20mm/s", "vc_m_min", 1.2),
        ("vars.vc_m_min", "speed_m_s", 100 / 60),
        ("vars.vc_m_min / 60", "speed_m_s", 100 / 60),
        ("vars.vc_m_min * 1000 / 60", "speed_mm_s", 1e5 / 60),
        ("vars.a_g + vars.b_g", "mass_g", 750),
        ("(vars.a_g + vars.b_g) / 1000", "mass_kg", 0.75),
    ):
        assert evaluate(compile_expr(text), env, ending(name)) == pytest.approx(value, rel=1e-12), name
    # 750 g or kg: nobody has said what a_g is
    for text, name in (("vars.a_g + vars.b_g", "mass_kg"), ("vars.box_h", "time_s"), ("vars.box_l", "volume_mm3")):
        with pytest.raises(CadError, match="ends in _"):
            evaluate(compile_expr(text), env, ending(name))


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("volume_mm3 <= vars.box_l", "_l"),
        ("time_s <= vars.box_h", "_h"),
        ("vars.box_h <= 90min", "_h"),
        ("stress_mpa <= vars.yield_pa", "_pa"),
        ("mass_g <= vars.mass_t", "_t"),
        ("wall_mm <= vars.x_cm", "_cm"),
        # the word before it asks for a limit, and the factor for a height
        ("time_s <= 50 * vars.max_h", "_h"),
        ("volume_mm3 <= 1900 * vars.max_l", "_l"),
        ("time_s <= n * vars.max_h", "_h"),
        ("time_s / vars.max_h <= 50", "_h"),
        # the limit is written in the unit itself
        ("2 * vars.box_l <= 3l", "_l"),
        # together the two names make the kind of the limit
        ("vars.load_lb / vars.face_in2 <= 20psi", "psi"),
        ("vars.load_lb * vars.arm_in <= 30N*m", "lbf*in"),
        ("vars.time_hours * vars.pump_w <= 2Wh", "Wh"),
        ("2 * vars.d_m <= 15m", "_m"),
        ("2 * vars.width_in <= 3in", "_in"),
    ],
)
def test_an_ending_with_two_readings_is_refused(text: str, word: str) -> None:
    """Alone beside a volume, box_l can be litres and also the lowest volume allowed. The answers are far apart."""
    env = {**_data(volume_mm3=160000.0, time_s=2000.0, stress_mpa=20.0, mass_g=50.0, wall_mm=2.0)}
    env["vars"] = {"box_l": 1, "box_h": 2, "yield_pa": 60, "mass_t": 300, "x_cm": 5, "max_h": 200, "max_l": 80}
    env["vars"] |= {"d_m": 16, "width_in": 2, "load_lb": 40, "face_in2": 2, "arm_in": 5, "time_hours": 2, "pump_w": 3}
    message = _refused(text, env, n=50)
    if word.startswith("_"):
        assert f"ends in {word}" in message and "end it in" in message and len(message) < 320, message
    else:
        assert f"can be in {word} or a plain number" in message and "with their units" in message, message
    # the value with its unit is clear
    for name, value in (
        ("box_l", "1 l"),
        ("box_h", "2 h"),
        ("yield_pa", "60 MPa"),
        ("mass_t", "300 g"),
        ("x_cm", "5 mm"),
    ):
        if name in text:
            assert isinstance(_eval(text, {**env, "vars": {**env["vars"], name: value}}, n=50), bool)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("size_mm[2] >= vars.foot", True),
        ("size_mm[2] - vars.foot", 20),
        ("size_mm[2] <= vars.body + vars.foot and vars.body + vars.foot <= 32mm", True),
        ("size_mm[2] >= vars.rubber_foot + 2mm and vars.foot * 2 <= 25mm", True),
        ("size_mm[0] / vars.feet", 25),
        ("size_mm[0] / vars.n_feet >= 20mm and size_mm[0] / (vars.feet - 1) >= 33mm", True),
        ("volume_mm3 == vars.width * 30 * vars.hole_cc", True),
        ("size_mm[0] >= vars.hole_cc * 2 + 10mm", True),
        ("size_mm[1] - vars.flow_meter", 48),
        ("size_mm[1] >= vars.second and time_h <= vars.second", True),
        ("4 * vars.foot * vars.foot_h * 6mm <= 1cm3", False),  # 1440 mm3
        # behind a word for a length or a volume they are units
        ("size_mm[0] <= vars.height_feet and size_mm[0] >= vars.height_feet / 4", True),
        ("volume_mm3 <= vars.vol_cc", False),
    ],
)
def test_parts_of_a_design_that_are_called_like_units(text: str, value: Any) -> None:
    """A stand of 100 x 60 x 32 mm on four feet of 12 mm, holes 12 mm apart, a gauge of 12 mm; 1 ft = 304.8 mm, 8 cc =
    8000 mm3."""
    env = {**_data(size_mm=[100.0, 60.0, 32.0], volume_mm3=9000.0, time_h=5.0)}
    env["vars"] = {"body": 20, "foot": 12, "rubber_foot": 12, "feet": 4, "n_feet": 4, "width": 25, "hole_cc": 12}
    env["vars"] |= {"flow_meter": 12, "second": 40, "foot_h": 5, "height_feet": 1, "vol_cc": 8}
    assert _eval(text, env) == value
    for name in ("foot", "stand_foot", "feet", "flow_meter", "hole_cc"):
        assert evaluate(compile_expr("size_mm[2] - 20"), env, ending(name)) == 12, name


def test_the_advice_names_only_endings_that_a_name_can_have() -> None:
    """Newtons of a cylinder or its number: bar * cm2 is no end of a name."""
    env = {
        **_data(volume_mm3=2e6, stress_mpa=20.0),
        "vars": {"p_bar": 6, "d_cm": 5, "box_l": 1, "load_kn": 5, "yield_pa": 3},
    }
    with pytest.raises(CadError, match="ends in _n can be in n or a plain number") as info:
        evaluate(compile_expr("vars.p_bar * vars.d_cm**2"), env, ending("cylinder_n"))
    assert info.value.fix == "for n, convert it by hand (* 10); for a plain number, choose another name"
    assert evaluate(compile_expr("vars.p_bar * vars.d_cm**2 * 10"), env, ending("cylinder_n")) == 1500
    for text in ("vars.box_l >= volume_mm3 / 3", "vars.yield_pa >= vars.load_kn / vars.d_cm**2"):
        with pytest.raises(CadError) as info:
            _eval(text, env)
        assert "*" not in info.value.fix and "/" not in info.value.fix, info.value.fix


def test_an_ending_with_two_kinds_beside_two_others() -> None:
    """7 N*m are more than 6900 N*mm, but 7 N/m less than 6900 N/mm."""
    env = {"vars": {"torque_n_m": 7, "limit_n_mm": 6900}}
    assert "n/m or n*m" in _refused("vars.torque_n_m <= vars.limit_n_mm", env)


def test_formulas_without_a_written_unit_are_plain_arithmetic() -> None:
    """Results in the standard units and variables that end in one letter, in random formulas: the answer is that of the
    plain numbers, whatever the letters could mean. Only a letter alone beside its own kind is refused, or two kinds."""
    data = ["volume_mm3", "area_mm2", "mass_g", "time_s", "load_n", "stress_mpa", "wall_mm", "moment_nmm", "turn_deg"]
    names = (
        "box_l box_w box_h hole_d gap_s wall_t lid_c rib_n r_m side_g n k area slot_l screw_d edge_c slot_m3 wall_pa"
    )
    rnd = random.Random(7)
    compared = 0
    for _ in range(6000):
        value = {name: round(10 ** rnd.uniform(0, 2.5), 2) for name in [*data, *names.split()]}

        def term(value: dict[str, float] = value) -> str:
            return rnd.choice([*data, *value, *(str(x) for x in (2, 3, 0.5, 10, 100, 1.5, 0.1, 20, 1000, 60, 45))])

        def side() -> str:
            return "".join(
                itertools.chain([term()], *((rnd.choice([" * ", " / "]), term()) for _ in range(rnd.randint(0, 2))))
            )

        text = f"{side()} {rnd.choice(['+ ' + side(), '- ' + side(), ''])} {rnd.choice(['<=', '>='])} {side()}"
        try:
            got = _eval(text, _data(**{k: value[k] for k in data}), **{k: value[k] for k in names.split()})
        except CadError:
            continue
        compared += 1
        assert got is eval(text, {}, value), (text, value)
    assert compared > 4500


def test_variables_in_combined_units() -> None:
    env = {**_data(stress_mpa=40.0, speed_mm_s=2500.0, capacity_ml=30.0, moment_nmm=4000.0, length_mm=200.0)}
    env["vars"] = {
        "limit_n_mm2": 50,
        "speed_m_s": 2,
        "density_g_ml": 1.2,
        "torque_n_mm": 5000,
        "price_per_kg": 20,
        "beam_g_per_mm": 0.3,
    }
    assert _eval("stress_mpa <= vars.limit_n_mm2 and vars.limit_n_mm2 <= 60MPa", env) is True
    assert _eval("speed_mm_s <= vars.speed_m_s or vars.speed_m_s >= 3m/s", env) is False
    assert _eval("vars.density_g_ml * capacity_ml <= 35g", env) is False
    assert _eval("moment_nmm <= vars.torque_n_mm and vars.torque_n_mm <= 6N*m", env) is True
    assert _eval("vars.price_per_kg * 0.5 <= 12", env) is True
    assert _eval("vars.beam_g_per_mm * length_mm >= 61g", env) is False


def test_variables_of_another_kind_are_refused() -> None:
    """A load in kN is no length. In load_bar, hole_m3 and bend_rad the ending is more often a word than a unit."""
    env = {**_data(wall_mm=2.0), "vars": {"load_kn": 3, "span_cm": 4, "load_bar": 80, "hole_m3": 3.2, "bend_rad": 5}}
    for text, kinds in (
        ("vars.load_kn <= 5mm", ("force in kn", "length")),
        ("vars.load_kn >= 10K", ("force", "temperature")),
        ("vars.load_kn <= wall_mm", ("force", "length")),
        ("vars.span_cm + 5deg", ("length in cm", "angle")),
    ):
        message = _refused(text, env)
        assert all(kind in message for kind in kinds), message
    assert _eval("vars.load_bar <= 100N and vars.hole_m3 <= 4mm and vars.bend_rad >= 2 * wall_mm", env) is True


def test_in_and_min_can_be_words() -> None:
    """r_in is an inner radius in most recipes and wall_min a thinnest wall. width_in and time_min are as likely inches
    and minutes, so beside another unit they are refused, unless the numbers say the same."""
    env = {**_data(time_s=90.0, time_h=2.0, size_mm=60.0, l10_h=2100.0)}
    env["vars"] = {"width_in": 2, "time_min": 80, "max_time_min": 90, "r_in": 25, "wall_min": 2, "life_min": 2000}
    for text in (
        "vars.width_in <= 3in",
        "size_mm >= vars.width_in",
        "size_mm >= 2 * vars.width_in",
        "size_mm - vars.width_in",
    ):
        assert "inner" in _refused(text, env), text
    for text in (
        "vars.time_min <= 90min",
        "time_s >= vars.time_min",
        "time_h <= vars.time_min",
        "time_h <= 2 * vars.time_min",
    ):
        assert "minimum" in _refused(text, env), text
    assert _eval("time_h <= vars.max_time_min", env) is False  # 120 minutes
    assert _eval("vars.width_in * 25.4 <= size_mm and vars.time_min * 60 >= time_s", env) is True
    assert _eval("size_mm >= 2 * vars.r_in and size_mm >= vars.wall_min and l10_h >= vars.life_min", env) is True
    for text, name, step, value in (
        ("time_s", "print_time_min", "/ 60", 1.5),
        ("time_h", "time_min", "* 60", 120),
        ("size_mm", "width_in", "* 0.0393701", 60 / 25.4),
    ):
        with pytest.raises(CadError, match="often means") as info:
            evaluate(compile_expr(text), env, ending(name))
        assert f"convert it by hand ({step})" in info.value.fix and "choose another name" in info.value.fix
        assert evaluate(compile_expr(f"{text} {step}"), env, ending(name)) == pytest.approx(value, rel=1e-5)
    for text, name, value in (
        ("time_s / 60", "print_time_min", 1.5),
        ("size_mm", "r_in", 60),
        ("90s", "time_min", 1.5),
    ):
        assert evaluate(compile_expr(text), env, ending(name)) == value, name


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("vars.thickness_m <= 5mm", False),
        ("size_mm >= vars.diameter_m", False),
        ("vars.width_m * vars.thickness_m <= 3000mm2", False),
        ("vars.radius_m * 1000 <= 24mm", False),
        ("vars.gap_m * 100 <= 4cm", False),
        ("vars.pipe_m <= 200cm", False),
        ("time_h <= vars.print_h and vars.print_h <= 200min", True),
        (
            "size_mm >= vars.print_h and 100 * vars.cup_l <= area_mm2",
            True,
        ),  # the height of a print, the length of a cup
        ("2 * vars.pipe_m <= 500cm", None),
        ("2 * vars.cure_h <= 90min", False),
        ("2 * vars.print_h <= 90min", None),
        ("time_h * 3600 / vars.shift_h / 36 >= 30", True),  # percent of a shift
        ("capacity_ml >= vars.cup_l * 1.1", None),
        ("volume_mm3 <= 100 * 19 * vars.cup_l", None),
    ],
)
def test_words_for_lengths_times_and_volumes(text: str, result: bool | None) -> None:
    """A plate of 0.5 m x 7 mm; 50 mm, 25 mm and 50 mm of diameter, radius and gap; three metres of pipe; three hours of
    print; 0.3 l. Where the letter can also be a size of the thing, a product is refused."""
    env = {**_data(size_mm=40.0, time_h=2.5, capacity_ml=250.0, volume_mm3=6e4, area_mm2=1e4)}
    env["vars"] = {
        "thickness_m": 0.007,
        "width_m": 0.5,
        "diameter_m": 0.05,
        "radius_m": 0.025,
        "gap_m": 0.05,
        "pipe_m": 3,
    }
    env["vars"] |= {"print_h": 3, "cure_h": 1, "cup_l": 0.3, "shift_h": 8}
    if result is None:
        assert "a plain number" in _refused(text, env)
    else:
        assert _eval(text, env) is result


def test_names_of_steps_have_no_unit() -> None:
    steps = {"part_m": {"data": {"faces": 6, "wall_mm": 2}}, "lid_h": {"data": {"faces": 8, "wall_mm": 3}}}
    for env in ({"steps": steps}, {"steps": steps, **steps}, {"baseline": steps, "steps": steps}):
        assert _eval("steps.part_m.data.faces <= steps.lid_h.data.faces", env) is True
        assert _eval("steps.lid_h.data.faces - steps.part_m.data.faces", env) == 2
        assert _eval("steps['part_m'].data.wall_mm <= steps.lid_h.data.wall_mm", env) is True
    assert _eval("part_m.data.faces <= lid_h.data.faces", {"steps": steps, **steps}) is True
    assert _eval("baseline.part_m.data.faces < baseline.lid_h.data.faces", {"baseline": steps}) is True


def test_items_of_lists_keep_their_unit() -> None:
    env = _data(size_mm=[10, 20.5, 30], margin_um=20000.0, times_s=[60, 7200])
    assert _eval("max(size_mm) <= 1.2in and size_mm[1] > 2cm and min(size_mm) == 1cm", env) is True
    assert _eval("sum(size_mm) - 6cm", env) == pytest.approx(0.5)
    assert _eval("[1cm, 1in][1] <= margin_um", env) is False  # 25400 um
    assert _eval("2h in times_s and 3h not in times_s and 5mm not in times_s", env) is True
    assert (
        _eval("90min in t_h", t_h=["90min", "3h"]) is True
        and _eval("1.5h in t_h and 2 not in t_h", t_h=[1.5, 3]) is True
    )
    assert "ends in _h" in _refused("90min in t_h", t_h=[1.5, 3])
    assert _eval("size_mm == [10, 20.5, 30] and len(size_mm) == 3", env) is True
    assert _eval("[vars.s] * 3", {"vars": {"s": 4}}) == [4, 4, 4]
    assert evaluate(compile_expr("times_s"), env, unit="h") == [pytest.approx(1 / 60), 2]


def test_a_value_beside_its_unit_has_it() -> None:
    """The rows of checks and the reply of calc.expr name the unit of their value in a field of its own."""
    rows = [["calc.torque", "pass", 5000.0, 6000.0, 1000.0, "nmm"]]
    checks = {"cols": ["id", "status", "value", "limit", "margin", "unit"], "rows": rows}
    env = {**_data(value=7200, unit="s"), "checks": checks}
    assert _eval("value <= 3h and value > 1h and checks['calc.torque'].margin >= 0.9N*m", env) is True
    assert "force" in _refused("checks['calc.torque'].value <= 5N", env)
    # also in the units that a formula combines: 1.24 g/cm3 = 0.00124 g/mm3
    for value, unit, low, high in (
        (0.00124, "g/mm3", "1.2g/cm3", "1.3g/cm3"),
        (6, "cm", "5cm", "61mm"),
        (2, "in", "50mm", "2.1in"),
        (300, "K", "26C", "301K"),
        (3, "1/mm**3", "2/1mm**3", "4/1mm**3"),
    ):
        env = _data(value=value, unit=unit)
        assert _eval(f"value >= {low} and value <= {high}", env) is True, unit
        assert _eval(f"value <= {low} or value >= {high}", env) is False, unit


@pytest.mark.parametrize(
    ("value", "unit", "text", "result"),
    [
        (293.15, "K", "value", 293.15),
        (293.15, "K", "value + 1", 294.15),
        (293.15, "K", "value * 2", 586.3),
        (293.15, "K", "value - 273.15", 20),
        (293.15, "K", "value >= 292 and value <= 294K and value <= 21C and value >= 19C", True),
        (80.33, "F", "value", 80.33),
        (80.33, "F", "value + 1", 81.33),
        (80.33, "F", "value * 2", 160.66),
        (80.33, "F", "value >= 80 and value <= 81F and value <= 27C and value >= 299K", True),
        (6, "cm", "value * 2", 12),
    ],
)
def test_a_value_beside_its_unit_counts_and_comes_back_in_it(value: float, unit: str, text: str, result: Any) -> None:
    """meta.units turns 20 C into 293.15 K and 300 K into 80.33 F, and a recipe goes on with that number."""
    assert _eval(text, _data(value=value, unit=unit)) == pytest.approx(result, rel=1e-12)
    steps = {"steps": {"u": {"data": {"value": value, "unit": unit}}}}
    assert _eval(text.replace("value", "steps.u.data.value"), steps) == pytest.approx(result, rel=1e-12)


def test_a_temperature_goes_into_the_scale_of_a_name() -> None:
    env = {**_data(value=293.15, unit="K"), "vars": {"temp_c": 60, "temp_f": 140, "bath_k": 330}}
    for text, name, value in (
        ("value", "top_degc", 20),
        ("vars.temp_c + 273.15", "temp_k", 333.15),
        ("vars.temp_c", "temp_k", 333.15),
        ("vars.temp_c * 1.8 + 32", "temp_f", 140),
        ("vars.temp_c * 9 / 5 + 32", "temp_f", 140),
        ("vars.temp_c", "temp_f", 140),
        ("(vars.temp_f - 32) / 1.8", "top_degc", 60),
        ("(vars.temp_f - 32) * 5 / 9", "top_degc", 60),
        ("vars.temp_f", "top_degc", 60),
        ("vars.bath_k - 273.15", "top_degc", 56.85),
        ("60C", "temp_k", 333.15),
    ):
        assert evaluate(compile_expr(text), env, ending(name)) == pytest.approx(value, rel=1e-9), (text, name)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        # a rise of 40 K, against a limit in K, C and F
        ("top_degc - 20C <= 45K", True),
        ("top_degc - 20C >= 45K", False),
        ("top_degc - 20C <= 35K", False),
        ("45K >= top_degc - 20C", True),
        ("top_degc - 20 <= 45K and top_degc - 20 >= 39K", True),
        ("top_degc - 20 >= 45K", False),
        ("top_degc - vars.ambient <= 45K and top_degc - vars.ambient >= 35K", True),
        ("top_degc - vars.ambient_c >= 45K", False),
        ("top_degc - low_degc <= 45K and top_degc - low_degc >= 35K", True),
        ("abs(top_degc - 55C) <= 6K", True),
        ("abs(top_degc - 55C) <= 4K", False),
        ("abs(20 - top_degc) <= 39K", False),
        ("within(top_degc - 20C, 41K, 2K)", True),
        ("within(top_degc - 20C, 43K, 2K)", False),
        ("(top_degc - 20C) * 1.5 <= 65K", True),
        ("(top_degc - 20C) * 1.5 <= 55K", False),
        ("(top_degc - 20C) + 5K <= 44K", False),
        ("top_degc - 20C <= 45C and top_degc - 20C <= 45", True),
        ("60C - 20C >= 50K", False),
        ("60C - 20C >= 35K", True),
        ("350K - top_degc >= 17K", False),  # 16.85
        # 5 K below or above a temperature is a temperature
        ("top_degc - 5K <= 330K", True),  # 328.15 K
        ("top_degc - 5K <= 327K", False),
        ("top_degc + 5 <= 339K", True),  # 338.15 K
        ("top_degc + 5K >= 339K", False),
        ("5K + 60C <= 339K", True),
        ("low_degc + vars.rise_c <= 334K", True),
        ("20C + vars.rise_c <= 333K", False),
        ("vars.rise_c + 5K <= 44K", False),
        ("vars.rise_c + 20 <= top_degc and vars.rise_c + vars.ambient <= top_degc", True),
        # 350 K is a temperature, 20 K a difference
        ("top_degc <= 350K - 20K", False),  # 56.85 degC
        ("top_degc <= 350K - 10K and 350K - 10K <= 67C", True),  # 66.85 degC
        ("top_degc <= 300K + 20K", False),
        ("350K + vars.rise_c <= 100C", False),  # 116.85 degC
        ("350K + vars.rise_c <= 120C and 350K + vars.rise_c >= 389K", True),
        ("350K - vars.rise_c >= top_degc", False),  # 36.85 degC
        ("top_degc - 300K <= 32K", False),  # 33.15
        ("top_degc - 300K <= 34C and top_degc - 300K >= 33 and top_degc - 300K <= vars.rise_c", True),
        ("vars.temp_k - 300K <= 29C", False),  # 30
        ("300K - 20K <= vars.temp_k - 60K", False),  # 280 K and 270 K
        ("50K - 20K <= vars.rise_c and 350K - 300K >= vars.rise_c", True),
        ("top_degc - 20C <= 310K and top_degc - 20C >= 39K", True),  # 20 degC are a temperature, so this is a rise
        ("vars.rise_c + 20 <= 330K", False),  # 60 degC
        ("top_degc <= 212F - 32F", None),  # a difference
        ("(top_degc - 20C) + 5C <= 44K", False),  # 45
        ("15C + (top_degc - low_degc) <= 54C", False),  # 55 degC
        ("top_degc - (15C + vars.rise_c) <= 4K", False),  # 5
        ("top_degc - (15K + vars.rise_c) <= 4C", False),  # 5 degC
        ("top_degc <= vars.temp_f - 9F and top_degc >= vars.temp_f - 11F", True),  # 60.6 and 59.4 degC
        # converted by hand into K, C and F
        ("top_degc + 273.15 >= 350K", False),
        ("top_degc + 273.15 <= 350K and top_degc + 273 >= 332K", True),
        ("350K >= 273.15 + top_degc", True),
        ("top_degc + 273.15 <= 350 and top_degc + 273.15 >= 333", True),
        ("top_degc + 273.15 <= vars.temp_k", False),
        ("vars.temp_k - 273.15 <= 57C and vars.temp_k - 273.15 >= 56", True),  # 56.85 degC
        ("vars.temp_k - 273.15 <= low_degc", False),
        ("vars.temp_k <= top_degc and vars.temp_k <= 57C and vars.temp_k >= 329K", True),
        ("vars.temp_k + 5 <= 334K", False),
        ("top_degc * 1.8 + 32 <= 139F", False),  # 140 F
        ("top_degc * 9 / 5 + 32 <= 141F and 32 + 1.8 * top_degc >= 139", True),
        ("top_degc * 1.8 + 32 <= vars.temp_f", True),
        ("(vars.temp_f - 32) * 5 / 9 <= top_degc", False),  # 65.6 degC
        ("(vars.temp_f - 32) / 1.8 <= 66C and (vars.temp_f - 32) / 1.8 >= 65", True),
        ("vars.temp_f <= 149F", False),
        ("vars.temp_f <= 66C and vars.temp_f >= 338K", True),
        # 333.6 K less 160 K are a temperature, however low: -99.55 degC
        ("333.6K - vars.rise_c - vars.rise_c * 3 <= 17C + (top_degc - low_degc)", True),
        ("333.6K - 4 * vars.rise_c >= 17C + (top_degc - low_degc)", False),
        ("333.6K - 4 * vars.rise_c <= top_degc - 20", True),
        ("17C + (top_degc - low_degc) <= 333.6K - 160K", False),
    ],
)
def test_temperatures_and_their_differences(text: str, result: bool | None) -> None:
    """60 degC = 333.15 K = 140 F at one end and 20 degC at the other; 330 K = 56.85 degC; 150 F = 65.56 degC."""
    env = {**_data(top_degc=60.0, low_degc=20.0)}
    env["vars"] = {"ambient": 20, "ambient_c": 20, "rise_c": 40, "temp_k": 330, "temp_f": 150}
    if result is None:
        assert "different kinds" in _refused(text, env) or "cannot be compared" in _refused(text, env)
    else:
        assert _eval(text, env) is result


@pytest.mark.parametrize(
    "name",
    [
        "limit_k",
        "max_k",
        "min_k",
        "allowed_k",
        "spread_k",
        "margin_k",
        "min_margin_k",
        "temp_limit_k",
        "rise_k",
        "dt_k",
    ],
)
def test_a_value_in_k_beside_two_temperatures_is_a_difference(name: str) -> None:
    """60 - 20 = 40 K against 35 K and 45 K, 320 - 20 = 300 K against 290 K and 310 K: whatever the variable is called,
    however large it is, and also in F: 120 F - 48 F are 40 K."""
    for top, low, high in ((60.0, 35, 45), (320.0, 290, 310)):
        env = _data(top_degc=top, low_degc=20.0)
        for limit, below in ((low, False), (high, True)):
            env["vars"] = {name: limit, "hot_temp_f": top * 1.8 + 32, "cold_temp_f": 68, "limit": limit}
            env["vars"] |= {"tg_c": top, "ambient_c": 20, "hot_temp_k": top + 273.15, "cold_temp_k": 293.15}
            for rise in (
                "top_degc - low_degc",
                "abs(low_degc - top_degc)",
                "vars.tg_c - low_degc",
                "top_degc - vars.ambient_c",
                "top_degc - 20C",
                "vars.hot_temp_k - vars.cold_temp_k",
                "vars.hot_temp_f - vars.cold_temp_f",
                f"{top} - low_degc",
            ):
                for right in (f"vars.{name}", f"{limit}K"):
                    assert _eval(f"{rise} <= {right}", env) is below, (rise, right, limit)
                    assert _eval(f"{right} <= {rise}", env) is not below, (rise, right, limit)
            assert _eval(f"(top_degc - low_degc) / vars.{name} <= 1", env) is below
            assert _eval(f"(top_degc - low_degc) * 2 <= 2 * vars.{name}", env) is below


@pytest.mark.parametrize(
    ("text", "result"),
    [
        # 20 can be the ambient temperature or 20 degrees less, and the size of the limit tells which
        ("top_degc - 20 <= vars.limit_k and 80 - top_degc <= vars.limit_k", True),
        ("top_degc - 20 <= 45K and top_degc - 20 >= 39K", True),
        ("top_degc - 5 <= vars.max_temp_k", True),  # 55 degC and 330 K = 56.85 degC
        ("top_degc - 3 <= vars.max_temp_k", False),
        ("vars.max_temp_k >= top_degc - 3C", False),
        (
            "vars.tg_degc - vars.margin_c >= top_degc and vars.tg_degc - vars.margin_c <= vars.max_temp_k",
            False,
        ),  # 70 degC
        ("vars.tg_c - vars.margin_c >= top_degc and vars.tg_c - vars.margin_c <= 71C", True),
        (
            "vars.max_temp_k - 5 * vars.limit_k <= 106K and vars.max_temp_k - 5 * vars.limit_k >= 104K",
            True,
        ),  # 330 - 225
        # in a sum a value in K below 200 is a difference, whatever its name is
        ("top_degc + vars.limit_k <= 104C", False),  # 105 degC
        ("top_degc + vars.max_k <= 63C", False),  # 65 degC
        ("top_degc <= vars.tg_degc - vars.min_k", False),  # 50 degC
        ("top_degc >= vars.tg_degc - vars.min_k", True),
        ("top_degc + vars.margin_k <= vars.tg_c", True),
        ("top_degc <= vars.ambient_c + vars.limit_k", True),  # 65 degC
        ("top_degc >= vars.ambient_c + vars.limit_k", False),
        ("2 * vars.margin_k + top_degc <= 79C", False),  # 80 degC
        ("vars.ambient_c + 250K <= 269C", None),
        ("vars.ambient_c + 250 <= 269C", False),
        ("20C + 300K >= 321C", False),  # nobody adds two temperatures: 320 degC
        ("(top_degc + vars.low_temp_k) / 2 <= 41C", True),  # but the mean of two names is 40 degC
        ("(top_degc + vars.low_temp_k) / 2 <= 39C", False),
        ("vars.max_temp_k - vars.limit_k <= 12C", True),  # 285 K = 11.85 degC
        ("vars.cold_temp_k + 5K <= -190C", True),  # 77 K + 5 K = -191.15 degC
        ("vars.hot_temp_k - vars.cold_temp_k >= 250K", True),  # 253 K
        # back to kelvin by hand after a number was taken off
        ("top_degc - 5 + 273.15 <= 330K", True),  # 328.15 K
        ("top_degc - 5 + 273.15 <= 54C", False),  # 55 degC
        ("vars.rise_c <= vars.limit_k and vars.rise_c <= vars.limit_c", True),
        ("vars.hot_temp_k - vars.low_temp_k <= vars.limit_c", True),  # 37 K
        ("vars.hot_temp_k - vars.low_temp_k >= vars.limit_c", False),
        ("vars.ambient_c + vars.power_w * 7K/W >= 56C", False),  # 55 degC
        # so is a value in K beside a number without a unit
        ("vars.t - 10K <= 69 and vars.t - 10K >= 69C", False),  # 70
        ("vars.t - 10K <= 71 and vars.t + 5K <= 86C and 5K + vars.t >= 357K", True),
        ("vars.t <= 90K and vars.t >= 350K", True),  # a rise of 80 K, or 80 degC = 353.15 K
        ("top_degc >= vars.tg_c - 10K", False),
    ],
)
def test_names_in_k_and_c_that_can_be_a_difference(text: str, result: bool | None) -> None:
    """60 degC and 20 degC, 330 K = 56.85 degC, 293.15 K = 20 degC, liquid nitrogen at 77 K."""
    env = _data(top_degc=60.0, low_degc=20.0)
    env["vars"] = {"limit_k": 45, "max_k": 5, "min_k": 30, "margin_k": 10, "tg_degc": 80, "tg_c": 80, "ambient_c": 20}
    env["vars"] |= {"max_temp_k": 330, "low_temp_k": 293.15, "cold_temp_k": 77, "hot_temp_k": 330.15, "margin_c": 10}
    env["vars"] |= {"rise_c": 40, "limit_c": 45, "power_w": 5, "t": 80}
    if result is None:
        assert "can be a temperature or a difference" in _refused(text, env)
    else:
        assert _eval(text, env) is result


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("temp_range_k", "vars.hot_temp_c - vars.cold_temp_c", 40),
        ("limit_k", "vars.hot_temp_c - vars.cold_temp_c", 40),
        ("spread_k", "vars.hot_temp_c - vars.cold_temp_c", 40),
        ("margin_k", "vars.hot_temp_c - 20", 40),
        ("limit_k", "vars.hot_temp_c - 20C", 40),
        ("limit_c", "vars.hot_temp_k - vars.cold_temp_k", 40),
        ("limit_c", "vars.hot_temp_f - vars.cold_temp_f", 40),
        ("delta_t_c", "vars.hot_temp_k - 293.15", 40),
        ("limit_k", "vars.rise_c", 40),
        ("top_c", "vars.hot_temp_c + vars.limit_k", 65),
        ("bed_c", "vars.cold_temp_c + vars.margin_k", 30),
        ("limit_degc", "vars.hot_temp_c - vars.margin_k", 50),
        ("temp_k", "vars.hot_temp_c", 333.15),
        ("temp_k", "vars.hot_temp_c - 5K", 328.15),
        ("temp_k", "vars.hot_temp_c - 5 + 273.15", 328.15),
        ("temp_k", "vars.cold_temp_c + vars.rise_c", 333.15),
    ],
)
def test_outputs_of_differences_and_temperatures(name: str, text: str, value: float) -> None:
    """60 degC = 333.15 K = 140 F and 20 degC = 293.15 K = 68 F."""
    env = {
        "hot_temp_c": 60,
        "cold_temp_c": 20,
        "hot_temp_k": 333.15,
        "cold_temp_k": 293.15,
        "limit_k": 5,
        "margin_k": 10,
    }
    env |= {"hot_temp_f": 140, "cold_temp_f": 68, "rise_c": 40}
    assert evaluate(compile_expr(text), {"vars": env}, ending(name)) == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("top_degc - 20 <= 300K", None),  # 40 K more than 20 degC, or 40 degC = 313 K
        ("top_degc - 20 <= vars.limit_k", None),
        ("top_degc + 250K <= 320C", None),  # a rise by 250 K, or the first half of a mean
        ("top_degc - vars.low_temp_k <= 5K", None),  # 77 K: the temperature of liquid nitrogen, or 77 degrees less
        ("top_degc - 5", "temp_k"),  # 55 K or 328.15 K
        ("top_degc - 273.15", "temp_k"),
    ],
)
def test_a_value_in_k_that_can_be_both_is_refused(text: str, name: str | None) -> None:
    """The text says how to write either, and both ways have an answer."""
    env = {**_data(top_degc=60.0), "vars": {"limit_k": 300, "low_temp_k": 77}}
    with pytest.raises(CadError) as info:
        evaluate(compile_expr(text), env, ending(name) if name else None)
    assert "can be a temperature or a difference" in info.value.msg
    assert "in C as a temperature, in K as a difference" in info.value.fix
    for written, result in (
        ("top_degc - 20C <= 300K", True),
        ("top_degc - 20K <= 300K", False),
        ("top_degc + 250 <= 320C", True),
        ("(top_degc + 26.85C) / 2 <= 44C", True),
    ):
        assert _eval(written, env) is result, written


def test_random_temperatures_and_differences() -> None:
    """Sums and differences of names and literals in degC, K and F, differences in K. The truth is in K: every answer is
    right, or the formula is refused."""
    zero, rnd = 273.15, random.Random(5)
    values: dict[str, float] = {}
    scales = {
        "degc": lambda kelvin: kelvin - zero,
        "k": lambda kelvin: kelvin,
        "f": lambda kelvin: (kelvin - zero) * 1.8 + 32,
    }

    def temperature(depth: int) -> tuple[str, float]:
        kelvin = round(rnd.uniform(240, 480), 1)
        way = rnd.random()
        if depth and way < 0.6:
            (a, x), (b, y), sign = temperature(depth - 1), difference(depth - 1), rnd.choice("+-")
            return f"({a} {sign} {b})", x + y if sign == "+" else x - y
        if way < 0.8:
            scale = rnd.choice(list(scales))
            word = rnd.choice(["temp", "max_temp", "bed"]) if scale == "degc" else "temp"
            values[name := f"x{len(values)}_{word}_{scale}"] = scales[scale](kelvin)
            return f"vars.{name}", kelvin
        return rnd.choice([f"{kelvin}K", f"({kelvin - zero:.6g}C)"]), kelvin

    def difference(depth: int) -> tuple[str, float]:
        kelvin = round(rnd.uniform(1, 90), 1)
        way = rnd.random()
        if depth and way < 0.7:
            of = temperature if way < 0.45 else difference
            (a, x), (b, y) = of(depth - 1), of(depth - 1)
            return f"({a} - {b})", x - y
        if way < 0.85:
            word = rnd.choice(
                ["rise_c", "rise_k", "margin_c", "limit_k", "max_k", "spread_k", "temp_limit_k", "min_margin_k"]
            )
            values[name := f"x{len(values)}_{word}"] = kelvin
            return f"vars.{name}", kelvin
        return f"{kelvin}K", kelvin

    right = refused = 0
    for _ in range(4000):
        values.clear()
        kind = rnd.choice([temperature, difference])
        (a, x), (b, y) = kind(rnd.randint(0, 3)), kind(rnd.randint(0, 2))
        if abs(x - y) < 1:
            continue
        try:
            got = _eval(f"{a} <= {b}", {"vars": dict(values)})
        except CadError:
            refused += 1
            continue
        assert got is (x <= y), (f"{a} <= {b}", dict(values), x, y)
        right += 1
    assert right > 3400 and refused < 400


@pytest.mark.parametrize(
    "text",
    [
        "top_degc <= 0.9 * 343K",
        "top_degc <= vars.rise_c",
        "vars.rise_c - top_degc <= 5K",
        # a value in F, and a rise above 20: temperatures or differences
        "top_degc - 10F <= 50C",
        "top_degc - 20C <= 71F",
        "70F + (top_degc - 20C) <= 90C",
        "top_degc - (vars.rise_c + 20) >= 5K",
        "top_degc - ((top_degc - 20C) + 5C) >= 5K",
        "(50F + (vars.temp_f - 90F)) - 20C <= 23K",
    ],
)
def test_temperatures_without_a_clear_meaning_are_refused(text: str) -> None:
    message = _refused(text, {**_data(top_degc=60.0), "vars": {"rise_c": 40, "temp_f": 150}})
    if "can be a temperature or a difference" in message:
        assert "write it in C as a temperature, in K as a difference" in message
    else:
        assert "they cannot be" in message


def test_names_of_the_user_inside_a_result() -> None:
    """The outputs of a sub-recipe, the best values of a search and the joints of a pose have names that somebody chose.
    A result of the toolkit always means the unit of its name."""
    values = {"box_h": 30, "d_m": 30, "lid_w": 30, "hole_n": 30, "wall_mm": 3, "load_kn": 2}
    for key in ("outputs", "best", "pose", "at_pose"):
        env = _data(**{key: values}, travel_m=0.03)
        for text, result in (
            ("box_h <= 40mm", True),
            ("d_m <= 40mm", True),
            ("d_m >= 40mm", False),
            ("box_h + 2mm <= 31", False),
            ("hole_n * 2mm <= 100mm", True),
            ("lid_w * 2 <= 7cm", True),
            ("wall_mm <= 0.2cm", False),
            ("load_kn <= 1900N", False),
        ):
            assert _eval(f"{key}.{text}", env) is result, (key, text)
            assert _eval(f"steps.s.data.{key}.{text}", {"steps": {"s": env}}) is result, (key, text)
        assert _eval(f"{key}.box_h - {key}.d_m", env) == 0
        assert evaluate(compile_expr(f"{key}.d_m"), env, unit="mm") == 30
    assert _eval("travel_m <= 40mm", env) is True


def test_a_quotient_of_one_kind_is_a_number() -> None:
    env = _data(time_h=5.0, time_s=9000.0, wall_mm=3.0, gap_um=1500.0)
    assert _eval("time_h / time_s", env) == 2
    assert _eval("wall_mm / gap_um + 1", env) == 3
    assert _eval("time_h * 3600 / time_s", env) == 2  # converted by hand
    assert _eval("2 ** (time_h / time_s)", env) == 4


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("5pct / strain_pct", 2.5),
        ("strain_pct / 5pct", 0.4),
        ("5pct / strain_pct >= 2 and 2 <= 5pct / strain_pct", True),
        ("5pct / strain_pct <= 1 or 5pct / strain_pct >= 3", False),
        ("5pct / strain_pct * 100", 250),
        ("fill_pct / strain_pct", 37.5),
        ("5pct / strain_pct * wall_mm", 5),
        ("5pct / strain_pct * wall_mm <= 4.9mm", False),
        ("duty_ratio / fill_pct >= 0.41", False),
        ("fill_pct / duty_ratio <= 2.4", False),
        ("strain_pct * fill_pct <= 1.4pct", False),  # 0.02 * 0.75 = 1.5 %
        ("strain_pct <= 2.1pct and strain_pct * 2 >= 3.9pct and strain_pct <= 2.1", True),
    ],
)
def test_a_quotient_of_two_percentages_is_a_number(text: str, result: Any) -> None:
    """5 % are 2.5 times 2 %, 0.3 is 0.4 times 75 %."""
    env = _data(strain_pct=2.0, fill_pct=75.0, wall_mm=2.0, duty_ratio=0.3)
    assert _eval(text, env) == (result if isinstance(result, bool) else pytest.approx(result, rel=1e-12))


def test_names_without_a_unit_stand_for_any_kind() -> None:
    """A height h without a unit is a number of mm beside mm and mm2, so 20 mm x 30 mm x h is a volume."""
    env = {**_data(volume_mm3=5900.0, capacity_ml=5.9), "vars": {"h": 10, "n": 3}}
    assert _eval("volume_mm3 <= 20mm * 30mm * vars.h", env) is True
    assert _eval("volume_mm3 <= 2cm * 3cm * vars.h", env) is True
    assert _eval("vars.n * 5mm <= 15mm", env) is True
    _refused("capacity_ml <= 20mm * 30mm * vars.h", env)  # the plain numbers of ml and mm3 differ
    # converted by hand into ml, the units fit together again: 5.9 ml of 1.2 g/cm3 are 7.08 g
    env["vars"] |= {"density": 1.2}
    for text, result in (
        ("volume_mm3 / 1000 * vars.density <= 7g", False),
        ("7.1g >= vars.density * volume_mm3 / 1000", True),
        ("capacity_ml * vars.density <= 0.007kg", False),
    ):
        assert _eval(text, env) is result, text
    assert "cannot be compared" in _refused("volume_mm3 * vars.density <= 7g", env)
    env |= _data(rho_g_cm3=1.2, mass_g=7.0, area_mm2=600.0, load_n=90.0, stress_mpa=2.0, speed_mm_s=4.0, time_s=3.0)
    env["data"]["power_w"], env["vars"]["ambient_c"] = 6.0, 25
    for text, result in (
        ("load_n <= 5mm * stress_mpa * vars.h", True),  # 90 N and 100 N
        ("time_s * 1mm/s * vars.h <= 25mm2", False),  # 30 mm2
        ("stress_mpa * 3mm * vars.h * vars.h <= 500N*mm", False),  # 600 N mm
        ("vars.h / speed_mm_s <= 2s", False),  # 2.5 s
        ("power_w * vars.h <= 50K", False),  # 6 W * 10 K/W
        ("vars.ambient_c + power_w * vars.h <= 80C", False),  # 85 degC
        ("vars.ambient_c + power_w * vars.h <= 86C", True),
    ):
        assert _eval(text, env) is result, text
    # 1.2 g/cm3 on 6000 mm3 are 7.2 g, and the plain numbers 7200
    for text in ("rho_g_cm3 * 20mm * 30mm * vars.h <= 50g", "area_mm2 * vars.h <= mass_g / 1.2g/cm3"):
        assert "cannot be compared" in _refused(text, env), text


def test_names_that_only_look_like_a_unit() -> None:
    """box_h is a height, box_w a width and hole_n a number of holes in most recipes, not hours, watts and newtons."""
    env = {
        "vars": {"box_h": 30, "box_w": 40, "hole_n": 4, "wall_mm": 2, "limit_h": 6},
        **_data(area_mm2=1199, time_h=5),
    }
    assert _eval("vars.box_h + 2 * vars.wall_mm", env) == 34
    assert _eval("vars.box_h + vars.wall_mm", env) == 32
    assert _eval("vars.box_h + 1cm", env) == 40
    assert _eval("area_mm2 <= vars.box_w * vars.box_h", env) is True
    assert _eval("vars.hole_n * 5mm + vars.wall_mm", env) == 22
    assert _eval("time_h <= vars.limit_h and vars.limit_h <= 400min", env) is True  # here it does mean hours
    # a mean stress, a hoop stress, a horizontal load, a motor torque: numbers in the standard unit
    env = {"vars": {"sigma_m": 40, "sigma_h": 60, "load_h": 90, "motor_m": 4}, **_data(moment_nmm=3, mass_g=20)}
    assert _eval("vars.sigma_m <= 50MPa and vars.sigma_h > 50MPa and vars.load_h <= 0.1kN", env) is True
    assert _eval("moment_nmm <= vars.motor_m and vars.motor_m <= 5N*mm and mass_g <= vars.sigma_m", env) is True
    assert evaluate(compile_expr("vars.motor_m"), env, unit="nmm") == 4
    # d_m is a mean diameter; beside metres it is in metres, and mass_t beside tonnes in tonnes
    env = {"vars": {"d_m": 16, "mass_t": 300, "length_m": 1.5, "tank_l": 3}, **_data(wall_mm=12.0, travel_m=20.0)}
    assert _eval("vars.d_m <= 20mm and vars.d_m >= wall_mm", env) is True
    assert _eval("vars.d_m <= 15m or travel_m <= vars.d_m or vars.mass_t <= 299t", env) is False
    assert _eval("90ml / 6mm2 <= vars.d_m", env) is False  # 15000 mm: ml/mm2 are metres, but nobody wrote m
    assert _eval("vars.length_m <= 160cm and vars.length_m > 1400mm and vars.tank_l > 2500ml", env) is True


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("vars.box_h - vars.hole_d", 24),  # not hours and days
        ("vars.hole_d + 2 * vars.gap_s", 10),
        ("vars.load_h + vars.force_d", 130),
        ("vars.box_h - vars.hole_d - vars.wall_mm", 22),
        ("vars.load_h * vars.arm_w", 1800),  # not watt hours
        ("vars.area * vars.box_l", 15000),  # not litres
        ("vars.n * vars.hole_d", 18),
        ("vars.area_mm2 * vars.r_m", 147),
        ("vars.load_h / (vars.vol_mm3 / vars.hole_d)", 1.8),
    ],
)
def test_two_letters_say_nothing_about_each_other(text: str, value: float) -> None:
    """Heights, diameters and loads of a recipe stay plain numbers in sums and products, beside a limit of any kind."""
    env = {"vars": {"box_h": 30, "hole_d": 6, "gap_s": 2, "load_h": 90, "force_d": 40, "arm_w": 20, "wall_mm": 2}}
    env["vars"] |= {"area": 300, "box_l": 50, "n": 3, "r_m": 3, "area_mm2": 49, "vol_mm3": 300}
    assert _eval(text, env) == value
    limits = {"N": 1, "N*m": 1000, "ml": 1000, "MPa": 1}
    for unit, size in ({"mm": 1} if "wall_mm" in text else {"cm3": 1000} if "mm2" in text else limits).items():
        assert _eval(f"{text} <= {1.01 * value / size}{unit}", env) is True, unit
        assert _eval(f"{text} <= {0.99 * value / size}{unit}", env) is False, unit


def test_a_last_letter_is_a_unit_where_the_name_says_so() -> None:
    env = {"vars": {"load_n": 500, "max_mass_g": 20, "time_h": 3, "power_w": 40, "temp_c": 100, "delta_temp_c": 40}}
    env["vars"] |= {"bed_c": 60, "rise_c": 40}
    for text in ("load_n >= 10K", "load_n <= 5mm", "max_mass_g <= 5mm", "time_h >= 5N", "power_w <= 3J"):
        assert "a " in _refused(f"vars.{text}", env)
    assert _eval("vars.load_n <= 0.6kN and vars.max_mass_g <= 0.03kg and vars.time_h <= 200min", env) is True
    assert _eval("vars.temp_c <= 350K", env) is False  # 76.85 degC
    assert _eval("vars.temp_c <= 215F and vars.delta_temp_c <= 50K", env) is True  # 101.7 degC
    assert _eval("vars.bed_c >= 330K and vars.bed_c <= 65C and vars.rise_c <= 50K", env) is True  # 56.85 degC


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("2kg * 9.81m/s2", 19.62, "n"),
        ("5kJ / 10s", 500, "w"),
        ("3W * 2h", 21600, "j"),
        ("5g / 2cm3", 2.5, "g_cm3"),
        ("mass_g * 9.81m/s2", 14.715, "n"),
        ("mass_g / 1000 * 9.81m/s2", 14.715, "n"),
        ("60C - 20C", 40, "c"),
        ("60C + 273.15", 333.15, "K"),
        ("speed_mm_s * 60 / 1000 + 1m/min", 4, "m/min"),
        ("time_h * 60 + time_s / 60", 80, "min"),
        ("time_h * 60 + 5min", 65, "min"),
        ("vc_m_min", 100, "m/min"),
        ("vc_m_min + 10mm/s", 100.6, "m/min"),
        ("box_h + 5mm", 25, ""),
        ("box_h * 2", 40, ""),
        ("time_s / 3600", 1 / 3, ""),
        ("time_h / time_s", 3, ""),
        ("speed_mm_s * 1min / 6m", 0.5, ""),
        ("90min / 1h", 1.5, ""),
        ("40pct", 0.4, ""),
    ],
)
def test_the_unit_that_is_shown_is_the_unit_of_the_number(text: str, value: float, unit: str) -> None:
    env = {**_data(speed_mm_s=50.0, time_h=1.0, time_s=1200.0, mass_g=1500), "vc_m_min": 100, "box_h": 20}
    assert evaluate_with_unit(compile_expr(text), env) == (pytest.approx(value), unit)


def test_a_result_in_the_unit_asked_for() -> None:
    """A parameter, an output or a list named after its unit gets the number in that unit."""
    expr = compile_expr
    assert evaluate(expr("90min"), {}, unit="h") == 1.5
    assert evaluate(expr("2 * 5000N*mm"), {}, unit="nmm") == 10000
    assert evaluate(expr("[1h, 90min, 2]"), {}, unit="h") == [1, 1.5, 2]
    assert evaluate(expr("40K"), {}, unit="c") == 40
    assert evaluate(expr("300K"), {}, unit="degc") == pytest.approx(26.85)
    assert evaluate(expr("vars.time_s"), {"vars": {"time_s": 5400}}, unit="h") == 1.5
    assert evaluate(expr("vars.time_s / 3600"), {"vars": {"time_s": 5400}}, unit="h") == 1.5
    assert evaluate(expr("vars.h_mm ** 4 / 12"), {"vars": {"h_mm": 10}}, unit="mm4") == pytest.approx(10000 / 12)
    assert evaluate(expr("20 * vars.t_mm ** 3 / 12"), {"vars": {"t_mm": 3}}, unit="mm4") == 45  # width 20 without unit
    assert evaluate(expr("vars.size"), {"vars": {"size": "1 in"}}, unit="mm") == "1 in"  # the parameter converts it
    with pytest.raises(CadError, match="length"):
        evaluate(expr("5mm"), {}, unit="n")
    with pytest.raises(CadError, match="mass"):
        evaluate(expr("5kg * 9.81"), {}, unit="n")


def test_an_angle_in_radians_is_a_pure_number_beside_a_length() -> None:
    """A radius that grows with the angle: 20 mm + 2 mm for each radian."""
    env = {**_data(length_mm=21.0), "turn_deg": 30}
    assert _eval("length_mm <= 20 + 2 * radians(turn_deg)", env) is True  # 21.05 mm
    assert _eval("length_mm <= 20mm + 1.9mm * radians(turn_deg)", env) is False
    assert _eval("r * radians(turn_deg) <= 11mm and box_l * radians(turn_deg) >= 10mm", env, r=20, box_l=20) is True
    assert evaluate(compile_expr("20 + radians(turn_deg)"), env, unit="mm") == pytest.approx(20 + math.pi / 6)
    assert _eval("radians(turn_deg) + 0.1 <= 35deg", env) is False  # 35.7 degrees
    assert "angle" in _refused("length_mm <= 5deg", env) and "angle" in _refused("length_mm + 0.5rad", env)


@pytest.mark.parametrize(
    "text", ["round()", "sum()", "len()", "sqrt()", "abs(1, 2)", "round(1, 2, 3)", "within(1, 2)", "max()"]
)
def test_a_wrong_number_of_arguments_is_named(text: str) -> None:
    message = _refused(text)
    assert text[: text.index("(")] + "() takes" in message and "at col 1" in message
    assert ("takes 1 value, not" in message) == (text in ("len()", "sqrt()", "abs(1, 2)"))


def test_a_logarithm_to_the_base_1_is_refused() -> None:
    assert "log(): " in _refused("log(5, 1)") and _eval("log(8, 2)") == pytest.approx(3)


@pytest.mark.parametrize(
    "text",
    [
        "(0.3um)**60 >= 1",
        "1/(2um)**60 >= 2",
        "((2um)**40)**2 >= 1",
        "(2um)**50 * (2um)**50 >= 1",
        "(wall_mm * 5um)**60 <= 5",
    ],
)
def test_a_power_beyond_all_numbers_is_refused(text: str) -> None:
    """1e-6 ** 60 is 0 for a computer, and nothing can be converted from it."""
    assert "too small or too large" in _refused(text, _data(wall_mm=3.0))


def test_high_powers_of_other_kinds_are_refused() -> None:
    """The unit that is missing between them is beyond all numbers, too."""
    for text in ("(40kJ)**60 == n / 40km/h", "(3kN)**50 <= n * 5s"):
        assert "cannot be compared" in _refused(text, n=2)


def test_a_power_in_a_combined_unit() -> None:
    assert _eval("2kg * 9.81m/s2") == pytest.approx(19.62) == _eval("2kg * 9.81m/s**2")
    assert "unknown unit 's2'" in _refused("5s2")


def test_a_letter_after_a_number_is_a_unit_only_when_nothing_else_has_that_name() -> None:
    assert "2*t" in _refused("2t + 1mm", t=3)
    assert _eval("2t") == 2e6
    for text, name, value in (("10mm/s", "s", 4), ("240N/m", "m", 3), ("5N*m", "m", 3)):
        assert name in _refused(text, **{name: value})
    assert _eval("10mm / s", s=4) == 2.5
    assert _eval("240N / m", m=3) == 80
    assert _eval("10mm/min(2, 3)") == 5
    for text in ("10k", "1M", "3V", "5x"):
        assert "unknown unit" in _refused(text)


def test_a_unit_behind_a_blank_and_the_two_units_that_are_operators() -> None:
    env = _data(mass_g=5.0, wall_mm=30.0, squeeze_pct=25.0)
    assert _eval("mass_g <= 17 g and wall_mm <= 3 cm and 1.2 g/cm3 > 0", env) is True
    assert _eval("3 in [1, 2, 3] and 7 % 4 == 3", env) is True
    for text, advice in (("wall_mm >= 12 in", "12in"), ("1 in + 3mm > 0", "1in"), ("squeeze_pct >= 30.5%", "30.5pct")):
        assert advice in _refused(text, env)


def test_numbers_in_quotes_are_numbers() -> None:
    env = {"vars": {"inner_mm": "50", "wall_mm": "2", "gap_mm": "10mm", "limit_mm": "9mm", "h_mm": "1 in", "n": "3"}}
    assert _eval("vars.inner_mm + 2*vars.wall_mm", env) == 54
    assert _eval("vars.inner_mm + vars.wall_mm", env) == 52
    assert _eval("vars.n * 4", env) == 12
    assert _eval("vars.gap_mm <= vars.limit_mm", env) is False
    assert _eval("vars.limit_mm <= vars.gap_mm", env) is True
    assert _eval("vars.h_mm * 2", env) == pytest.approx(50.8)
    assert _eval("vars.h_mm > 25", env) is True
    assert _eval("vars.n == 3 and vars.n != 4", env) is True
    assert _eval("a <= b", a="10mm", b="9mm") is False
    assert _eval("a <= b", a="9mm", b="10mm") is True
    assert _eval("max(a, b)", a="9mm", b="10mm") == 10
    assert _eval("a < b", a="9", b="10") is True
    assert _eval("d / 2", d="1 in") == pytest.approx(12.7)
    assert _eval("sum(v)", v=["1", "2", "3"]) == 6
    _refused("vars.gap_mm + 1", {"vars": {"gap_mm": "10 deg"}})


@pytest.mark.parametrize(
    "text",
    [
        "name + '_v2'",
        "name * 2",
        "'a' < 'b'",
        "max(name, 'x')",
        "-name",
        "sqrt(name)",
        "abs(name)",
        "name - 1",
        "2 ** name",
    ],
)
def test_other_text_takes_no_part_in_arithmetic(text: str) -> None:
    message = _refused(text, name="part_3")
    assert "text" in message


def test_text_is_still_compared_and_searched_as_text() -> None:
    env = {**_data(kind="mesh", grade="8.8"), "warn": ["W_ESTIMATE"], "verdict": "pass"}
    assert _eval("kind == 'mesh' and kind != 'brep' and 'W_ESTIMATE' in warn and verdict == 'pass'", env) is True
    assert _eval("'es' in kind and len(kind) == 4 and grade == '8.8' and grade in ('8.8', '10.9')", env) is True
    assert _eval("kind == 3 or kind == None", env) is False
    same = compile_expr("a == b")
    assert evaluate(same, {"a": "10mm", "b": "1cm"}) is False
    assert explain(same, {"a": "10mm", "b": "1cm"})["lhs"] == "10mm"
    assert explain(compile_expr("a <= b"), {"a": "11mm", "b": "1cm"}) == {
        "expr": "a <= b",
        "lhs": 11,
        "rhs": 10,
        "result": False,
    }

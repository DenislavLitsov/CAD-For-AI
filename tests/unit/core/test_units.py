"""Units (section 4.2, acceptance 8.1 "Units" and the longest-suffix rule): quantity strings convert through SI with
the conversion echoed in meta.converted, wrong dimensions raise E_UNIT_DIMENSION, money is never converted, and a
plugin unit registered with register_unit is honoured by coercion and by the @op suffix check.

Expected values are exact unit definitions: 1 in = 25.4 mm; 1 kN = 1000 N; 1 g/cm3 = 1000 kg/m3; 1 bar = 1e5 Pa =
0.1 MPa; T[degC] = T[K] - 273.15; T[degC] = (T[F] - 32) x 5/9.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate
from cad_for_ai.core.op import Metric, OpSpecError, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.schema import coerce
from cad_for_ai.core.types import Money, Unit
from cad_for_ai.core.units import (
    convert,
    format_number,
    parse_quantity,
    register_unit,
    step_of,
    suffix_of,
    unit_info,
    units,
    version,
)

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace


@pytest.mark.parametrize(
    ("text", "symbol", "expected"),
    [
        ("0.25 in", "mm", 6.35),  # 0.25 x 25.4
        ("2 kN", "n", 2000.0),
        ("2 bar", "mpa", 0.2),  # 2e5 Pa / 1e6
        ("300 K", "degc", 26.85),  # 300 - 273.15
        ("80 F", "degc", 26.666666666666668),  # (80 - 32) x 5/9
        ("5 cm", "m", 0.05),
        ("1 rpm", "deg_s", 6.0),  # 360 deg / 60 s
        ("50%", "ratio", 0.5),
        ("1 h", "s", 3600.0),
        ("2 N*m", "nmm", 2000.0),
        ("1500 kg/m3", "g_cm3", 1.5),
    ],
)
def test_quantity_strings_convert_through_si(text: str, symbol: str, expected: float) -> None:
    value, note = convert(text, symbol)
    assert value == pytest.approx(expected, rel=1e-12)
    assert note is not None
    assert note.startswith(text + " -> ")


def test_conversion_note_is_the_meta_converted_echo() -> None:
    assert convert("0.25 in", "mm") == (pytest.approx(6.35, rel=1e-12), "0.25 in -> 6.35")
    assert convert("300 K", "degc")[1] == "300 K -> 26.85"
    assert convert("80 F", "degc")[1] == "80 F -> 26.66667"


def test_plain_numbers_and_same_unit_strings_are_not_echoed() -> None:
    assert convert(12, "mm") == (12.0, None)
    assert convert("12", "mm") == (12.0, None)
    assert convert("12 mm", "mm") == (12.0, None)
    assert convert("20 C", "degc") == (20.0, None)
    assert convert("1.24 g/cm3", "g_cm3") == (pytest.approx(1.24, rel=1e-12), None)


@pytest.mark.parametrize(("text", "symbol"), [("30deg", "mm"), ("2 kN", "mpa"), ("5 kg", "mm3")])
def test_wrong_dimension_raises_e_unit_dimension(text: str, symbol: str) -> None:
    with pytest.raises(CadError) as info:
        convert(text, symbol)
    assert info.value.code == "E_UNIT_DIMENSION"
    assert info.value.fix


def test_money_is_never_converted() -> None:
    assert convert("5 USD", "money", currency="USD") == (5.0, None)
    assert convert(7, "money_per_kg", currency="USD") == (7.0, None)
    with pytest.raises(CadError) as info:
        convert("5 EUR", "money", currency="USD")
    assert info.value.code == "E_UNIT_DIMENSION"


def test_unknown_spelling_raises_e_unit_unknown() -> None:
    with pytest.raises(CadError) as info:
        convert("3 furlongs", "mm")
    assert info.value.code == "E_UNIT_UNKNOWN"


def test_parse_quantity() -> None:
    assert parse_quantity("0.25 in") == (0.25, "in")
    assert parse_quantity("30deg") == (30.0, "deg")
    assert parse_quantity("12") == (12.0, None)
    assert parse_quantity("-1.5e-3 m") == (-0.0015, "m")
    with pytest.raises(CadError):
        parse_quantity("in 3")


@pytest.mark.parametrize(
    ("name", "suffix"),
    [
        ("inertia_g_mm2", "g_mm2"),
        ("rate_n_per_mm", "n_per_mm"),
        ("speed_mm_s", "mm_s"),
        ("price_money_per_kg", "money_per_kg"),
        ("thickness_mm", "mm"),
        ("area_mm2", "mm2"),
        ("curvature_per_mm2", "per_mm2"),
        ("top_k", None),
        ("layers", None),
        ("mm", None),
    ],
)
def test_longest_registered_suffix_wins(name: str, suffix: str | None) -> None:
    assert suffix_of(name) == suffix


def test_every_unit_of_the_table_is_registered_with_its_step() -> None:
    expected_steps = {
        "mm": 0.001,
        "um": 0.1,
        "m": 0.001,
        "mm2": 0.001,
        "mm3": 0.01,
        "mm4": 0.01,
        "ml": 0.01,
        "deg": 0.01,
        "g": 0.001,
        "kg": 0.0001,
        "g_mm2": 0.01,
        "g_cm3": 0.0001,
        "n": 0.01,
        "nmm": 0.01,
        "n_per_mm": 0.0001,
        "nmm_per_deg": 0.0001,
        "mpa": 0.01,
        "j": 0.001,
        "w": 0.01,
        "s": 0.1,
        "h": 0.001,
        "hz": 0.01,
        "rpm": 0.01,
        "deg_s": 0.01,
        "mm_s": 0.1,
        "mm_per_px": None,
        "mm3_s": 0.01,
        "degc": 0.1,
        "c": 0.1,
        "per_c": None,
        "w_per_m_k": 0.001,
        "w_per_mm2": None,
        "per_mm": None,
        "per_mm2": None,
        "mb": 0.1,
        "gb": 0.001,
        "money": 0.01,
        "money_per_kg": 0.01,
        "money_per_h": 0.01,
        "money_per_m": 0.01,
        "pct": 0.01,
        "ratio": 0.0001,
    }
    registered = {u.symbol for u in units()}
    assert set(expected_steps) <= registered
    for symbol, step in expected_steps.items():
        assert step_of(symbol) == step, symbol
    assert all(u.module == "cad_for_ai.core.units" for u in units() if u.symbol in expected_steps)


def test_table_spellings_are_accepted() -> None:
    """Every spelling of the 4.2 table converts to its own unit (spot checks of each row)."""
    rows = {
        "mm": ["mm", "cm", "m", "um", "in", "ft", "mil"],
        "mm2": ["mm2", "cm2", "m2", "in2"],
        "mm3": ["mm3", "cm3", "ml", "l", "in3"],
        "mm4": ["mm4", "cm4", "in4"],
        "deg": ["deg", "rad"],
        "kg": ["kg", "g", "lb", "t"],
        "g_mm2": ["g*mm2", "kg*m2"],
        "n": ["N", "kN", "lbf"],
        "nmm": ["N*mm", "N*m", "lbf*in"],
        "n_per_mm": ["N/mm", "N/m"],
        "nmm_per_deg": ["N*mm/deg", "N*m/rad"],
        "mpa": ["MPa", "GPa", "kPa", "Pa", "bar", "psi", "ksi", "N/mm2"],
        "j": ["J", "kJ", "Wh", "N*mm"],
        "w": ["W", "kW"],
        "s": ["s", "min", "h", "ms"],
        "h": ["h", "min", "s", "d"],
        "hz": ["Hz", "kHz"],
        "rpm": ["rpm", "rps"],
        "deg_s": ["deg/s", "rad/s", "rpm"],
        "mm_s": ["mm/s", "m/s", "mm/min"],
        "mm_per_px": ["mm/px", "cm/px", "m/px", "um/px", "in/px"],
        "mm3_s": ["mm3/s", "ml/min"],
        "degc": ["C", "K", "F"],
        "c": ["C", "K"],
        "per_c": ["1/C", "1/K"],
        "w_per_m_k": ["W/(m*K)"],
        "w_per_mm2": ["W/mm2", "W/m2"],
        "per_mm": ["1/mm"],
        "per_mm2": ["1/mm2"],
        "mb": ["MB", "GB", "kB"],
        "gb": ["GB", "MB"],
        "pct": ["%"],
    }
    for symbol, spellings in rows.items():
        for spelling in spellings:
            value, _ = convert(f"1 {spelling}", symbol)
            assert math.isfinite(value), (symbol, spelling)


def test_unit_info_unknown_symbol() -> None:
    with pytest.raises(CadError) as info:
        unit_info("furlong")
    assert info.value.code == "E_UNIT_UNKNOWN"


def test_format_number() -> None:
    assert format_number(6.3500000000000005) == "6.35"
    assert format_number(3e9) == "3000000000"
    assert format_number(1e-9) == "1e-9"
    assert format_number(-0.0) == "0"


def test_register_unit_is_honoured_by_coercion_and_the_suffix_rule(tmp_path) -> None:
    """A plugin unit (torque per length, N*mm/mm; 1 N*m/m = 1 N*mm/mm) works in suffix_of, convert, @op rules, formulas
    and coercion with a meta.converted note."""
    before = version()
    register_unit(
        "nmm_per_mm",
        dimension="torque/length",
        si_factor=1.0,
        strings={"N*mm/mm": 1.0, "N*m/m": 1.0, "kN*m/m": 1000.0},
        step=0.001,
    )
    register_unit(  # the same values again are a no-op
        "nmm_per_mm",
        dimension="torque/length",
        si_factor=1.0,
        strings={"N*mm/mm": 1.0, "N*m/m": 1.0, "kN*m/m": 1000.0},
        step=0.001,
    )
    assert version() == before + 1  # what follows from the table of units is worked out again
    for text, holds in (("m_nmm_per_mm <= 2kN*m/m", False), ("m_nmm_per_mm / 1000 <= 2.6kN*m/m", True)):
        assert evaluate(compile_expr(text), {"data": {"m_nmm_per_mm": 2500.0}}) is holds
    assert suffix_of("moment_nmm_per_mm") == "nmm_per_mm"
    assert convert("2 kN*m/m", "nmm_per_mm") == (2000.0, "2 kN*m/m -> 2000")
    with pytest.raises(ValueError):
        register_unit_from_other_module()

    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path)) as reg:

        @op("calc.fakeplate", version="1.0.0", returns={"moment_nmm_per_mm": Metric("nmm_per_mm", "moment")})
        def fakeplate(load_nmm_per_mm: Annotated[float, Unit("nmm_per_mm")] = 1.0) -> dict:
            """Fake plate moment.

            Args:
                load_nmm_per_mm: line moment.
            """
            return {"moment_nmm_per_mm": load_nmm_per_mm}

        typed, notes = coerce(reg.get("calc.fakeplate"), {"load_nmm_per_mm": "3 kN*m/m"}, {})
        assert typed == {"load_nmm_per_mm": 3000.0}
        assert notes == ["load_nmm_per_mm: 3 kN*m/m -> 3000"]
        with pytest.raises(OpSpecError) as info:

            @op("calc.fakeplate2", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
            def fakeplate2(load_nmm_per_mm: float = 1.0) -> dict:
                """Fake plate moment.

                Args:
                    load_nmm_per_mm: line moment without its Unit.
                """
                return {"x_mm": 1.0}

        assert any("nmm_per_mm" in p for p in info.value.problems)


def register_unit_from_other_module() -> None:
    """A conflicting registration of an existing unit with other values (from this test module) raises."""
    register_unit("mm", dimension="length", si_factor=2.0, strings={"mm": 2.0}, step=0.001)


def test_money_params_take_only_the_workspace_currency(tmp_path: Path, ws: Workspace) -> None:
    """A `_money` parameter (4.2 table): a number, or "<n> <ISO 4217 code>" when the code equals settings.currency;
    "5 EUR" with the default currency USD is E_UNIT_DIMENSION naming the parameter, and after cadforai.json sets
    the currency to EUR the same string is read as 5 (never converted)."""
    import json as _json

    from cad_for_ai import call

    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")):

        @op("calc.fakecost", version="1.0.0", returns={"cost_money": Metric("money", "the cost")})
        def fakecost(price_money: Money = 0.0) -> dict:
            """Echo a price.

            Args:
                price_money: a price in the workspace currency.
            """
            return {"cost_money": price_money}

        assert call("calc.fakecost", price_money="5 USD").data == {"cost_money": 5}
        env = call("calc.fakecost", price_money="5 EUR")
        assert not env.ok and env.error.code == "E_UNIT_DIMENSION" and env.error.param == "price_money"
        (ws.root / "cadforai.json").write_text(
            _json.dumps({"cadforai": 1, "settings": {"currency": "EUR"}}), encoding="utf-8"
        )
        assert call("calc.fakecost", price_money="5 EUR").data == {"cost_money": 5}

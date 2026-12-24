"""Unit registry of section 4.2: symbols, accepted unit strings, conversion, envelope steps, longest-suffix rule.

The built-in table of section 4.2 is registered when this module is imported; plugins add units with
`register_unit` (exported by `cad_for_ai.plugin`), and the schema generator, coercion, the renderer, the expression
language and the contract kit read this one registry.

A unit converts through SI: value_si = value x factor + offset, where (factor, offset) belong to the spelling. Each
unit lists the spellings of the table; a spelling of another unit of the same dimension is accepted too (so
"0.5 cm" works for a `_m` parameter), a spelling of another dimension raises E_UNIT_DIMENSION and an unknown one
E_UNIT_UNKNOWN. A unit's own spellings win over the dimension index ("K" is an offset for `_degc` and a plain
difference for `_c`). Money units are never converted: a number, or "<n> <currency>" when the ISO 4217 code equals
`settings.currency`.
"""

from __future__ import annotations

import difflib
import math
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import extension_owner, record_extension

__all__ = [
    "UnitInfo",
    "close_spellings",
    "convert",
    "dimension_of",
    "format_number",
    "internal_unit",
    "internal_units",
    "parse_quantity",
    "readings",
    "register_unit",
    "registered_unit",
    "spelling_factor",
    "step_of",
    "suffix_of",
    "unit_info",
    "units",
    "version",
]


@dataclass(frozen=True)
class UnitInfo:
    """One registered unit: value_si = value x si_factor + offset; what `Registry.extension("unit", symbol)` returns."""

    symbol: str  # suffix without "_": "mm", "n_per_mm", "money_per_kg"
    dimension: str  # "length", "force/length", ...: strings and parameters must agree on it
    si_factor: float
    strings: Mapping[str, float | tuple[float, float]]  # accepted spelling -> SI factor, or (SI factor, SI offset)
    step: float | None  # envelope rounding step; None -> 6 significant digits
    offset: float = 0.0  # affine units only (degc: 273.15)
    convertible: bool = True  # False: never converted (money units: only "<n> <settings.currency>" is accepted)
    module: str = ""  # the registering module (manifest extension index)


_SYMBOL_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_QUANTITY_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")

_LOCK = threading.RLock()
_UNITS: dict[str, UnitInfo] = {}
_SUFFIXES: list[str] = []  # registered symbols, longest first (suffix_of)
_BY_SPELLING: dict[str, list[tuple[str, tuple[float, float]]]] = {}  # spelling -> [(symbol, (factor, offset))]
_BY_LOWER: dict[str, list[str]] = {}  # lowercased spelling -> spellings
_VERSION = [0]  # grows with every registered unit

# Dimension -> the internal unit of section 2.7 (mm, mm2, mm3, deg, g, N, MPa, s, ...): in an expression (section 4.14)
# the unit of a literal beside numbers without one.
_INTERNAL: dict[str, str] = {}


def _factor_offset(value: float | tuple[float, float]) -> tuple[float, float]:
    if isinstance(value, tuple):
        if len(value) != 2:
            raise ValueError("a spelling maps to an SI factor or to (SI factor, SI offset)")
        return float(value[0]), float(value[1])
    return float(value), 0.0


# Non-ASCII spellings accepted on input, mapped to ASCII ones (registered spellings and all output stay ASCII).
_INPUT_ALIASES: tuple[tuple[str, str], ...] = (
    ("\u00b0C", "degC"),
    ("\u00b0F", "degF"),
    ("\u00b0", "deg"),
    ("\u00b5", "u"),
    ("\u03bc", "u"),
    ("\u00b7", "*"),
    ("\u00b2", "2"),
    ("\u00b3", "3"),
)


def _normalise(spelling: str) -> str:
    """Canonical text of a unit spelling: no blanks, no '^' or '**', and the non-ASCII aliases mapped to ASCII."""
    text = spelling.strip()
    for alias, ascii_text in _INPUT_ALIASES:
        text = text.replace(alias, ascii_text)
    text = text.replace("**", "").replace("^", "")
    return re.sub(r"\s+", "", text)


def register_unit(
    symbol: str,
    *,
    dimension: str,
    si_factor: float,
    strings: Mapping[str, float | tuple[float, float]],
    step: float | None,
    offset: float = 0.0,
    convertible: bool = True,
) -> None:
    """Register unit `symbol` ([a-z][a-z0-9_]*); names ending in "_<symbol>" use it (longest registered suffix wins).

    `strings` maps each accepted spelling ("in", "N/mm", "g/cm3", "K") to its SI factor (or (factor, offset)); a
    conflicting re-registration from another module raises ValueError (the same values again are a no-op).
    Coercion, `suffix_of` and the contract kit honour plugin units at once.
    """
    problems: list[str] = []
    if not isinstance(symbol, str) or not _SYMBOL_RE.match(symbol):
        problems.append("symbol must match [a-z][a-z0-9_]*")
    if not isinstance(dimension, str) or not dimension.strip():
        problems.append("dimension must be a non-empty string")
    if not (isinstance(si_factor, (int, float)) and math.isfinite(si_factor) and si_factor > 0):
        problems.append("si_factor must be a positive finite number")
    if step is not None and not (isinstance(step, (int, float)) and step > 0):
        problems.append("step must be a positive number or None (6 significant digits)")
    table: dict[str, tuple[float, float]] = {}
    for spelling, value in dict(strings).items():
        try:
            factor, off = _factor_offset(value)
        except (TypeError, ValueError):
            problems.append(f"spelling {spelling!r}: expected a factor or (factor, offset)")
            continue
        key = _normalise(spelling)
        if not key or not key.isascii() or not (math.isfinite(factor) and factor > 0 and math.isfinite(off)):
            problems.append(f"spelling {spelling!r}: needs an ASCII text and a positive finite factor")
            continue
        table[key] = (factor, off)
    if problems:
        raise ValueError(f"register_unit({symbol!r}): " + "; ".join(problems))
    module = _registering_module()
    info = UnitInfo(
        symbol=symbol,
        dimension=dimension,
        si_factor=float(si_factor),
        strings=MappingProxyType({k: (v if v[1] else v[0]) for k, v in table.items()}),
        step=float(step) if step is not None else None,
        offset=float(offset),
        convertible=bool(convertible),
        module=module,
    )
    with _LOCK:
        old = _UNITS.get(symbol)
        if old is not None:
            same = (old.dimension, old.si_factor, dict(old.strings), old.step, old.offset, old.convertible) == (
                info.dimension,
                info.si_factor,
                dict(info.strings),
                info.step,
                info.offset,
                info.convertible,
            )
            if same:
                return
            owner = extension_owner("unit", symbol) or old.module
            if owner != module:
                raise ValueError(f"register_unit({symbol!r}): already registered by {owner!r} with other values")
        _UNITS[symbol] = info
        _rebuild_indexes()
    record_extension("unit", symbol, info, module=module)


def _registering_module() -> str:
    import sys

    # frame 0: _registering_module, 1: register_unit, 2: the caller of register_unit
    return str(sys._getframe(2).f_globals.get("__name__", ""))


def _rebuild_indexes() -> None:
    _VERSION[0] += 1
    _SUFFIXES[:] = sorted(_UNITS, key=lambda sym: (-len(sym), sym))
    _BY_SPELLING.clear()
    _BY_LOWER.clear()
    for sym in sorted(_UNITS):
        info = _UNITS[sym]
        for spelling, value in info.strings.items():
            _BY_SPELLING.setdefault(spelling, []).append((sym, _factor_offset(value)))
    for spelling in _BY_SPELLING:
        _BY_LOWER.setdefault(spelling.lower(), []).append(spelling)


def unit_info(symbol: str) -> UnitInfo:
    """The registered unit `symbol`; unknown -> CadError E_UNIT_UNKNOWN with did_you_mean."""
    info = _UNITS.get(symbol)
    if info is None:
        info = _lazy_unit(symbol)
    if info is None:
        raise CadError(
            "E_UNIT_UNKNOWN",
            f"unknown unit symbol {symbol!r}",
            "use a symbol listed by meta.units",
            did_you_mean=difflib.get_close_matches(symbol, list(_UNITS), n=3, cutoff=0.6),
        )
    return info


def registered_unit(symbol: str) -> UnitInfo | None:
    """The unit `symbol` if this process registered it, else None; never looks anything up through the manifest
    (safe at import time, e.g. in @op registration checks)."""
    return _UNITS.get(symbol)


def _lazy_unit(symbol: str) -> UnitInfo | None:
    """A plugin unit whose module this process has not imported: found through the manifest's extension index."""
    try:
        from cad_for_ai.core.registry import active

        found = active().extension("unit", symbol)
    except Exception:  # noqa: BLE001 - an unknown unit is reported as E_UNIT_UNKNOWN by the caller
        return None
    return found if isinstance(found, UnitInfo) else None


def units() -> list[UnitInfo]:
    """Every registered unit, built-in and plugin, sorted by symbol."""
    with _LOCK:
        return [_UNITS[sym] for sym in sorted(_UNITS)]


def version() -> int:
    """A number that changes whenever a unit is registered: what follows from the table can be kept as long as it stays."""
    return _VERSION[0]


def suffix_of(name: str) -> str | None:
    """The longest registered unit suffix `name` ends with ("inertia_g_mm2" -> "g_mm2", "speed_mm_s" -> "mm_s")."""
    for sym in _SUFFIXES:
        if len(name) > len(sym) + 1 and name.endswith(sym) and name[-len(sym) - 1] == "_":
            return sym
    return None


def step_of(symbol: str | None) -> float | None:
    """The envelope rounding step of a unit symbol; None for 6 significant digits or an unknown symbol."""
    info = _UNITS.get(symbol) if symbol else None
    return info.step if info is not None else None


def dimension_of(symbol: str) -> str:
    """The dimension of a registered unit symbol (E_UNIT_UNKNOWN when unknown)."""
    return unit_info(symbol).dimension


def internal_unit(dimension: str) -> str | None:
    """The internal unit symbol of a dimension (section 2.7: mm, mm2, mm3, deg, g, n, mpa, s, ...), or None."""
    return _INTERNAL.get(dimension)


def internal_units() -> list[tuple[str, str]]:
    """(dimension, internal unit symbol) of every dimension that has one, in the order of the table (torque before
    energy, a temperature before a difference)."""
    return list(_INTERNAL.items())


def parse_quantity(text: str) -> tuple[float, str | None]:
    """Split a quantity string: "0.25 in" -> (0.25, "in"), "30deg" -> (30.0, "deg"), "12" -> (12.0, None).

    Raises CadError E_PARAM_TYPE when the text does not start with a finite number.
    """
    match = _QUANTITY_RE.match(text) if isinstance(text, str) else None
    if match is None:
        raise CadError(
            "E_PARAM_TYPE",
            f"{text!r} is not a number or a quantity such as '0.25 in'",
            "pass a number, or a number followed by a unit",
        )
    value = float(match.group(1))
    unit = match.group(2)
    return value, (unit if unit else None)


def readings(spelling: str) -> list[tuple[str, float, float]]:
    """(unit symbol, SI factor, SI offset) of every unit that lists `spelling`, the unit that has exactly this size
    first: N*mm is the torque unit nmm before it is a thousandth of a joule. A unit symbol as names end in it (g_cm3,
    pct) counts too. Empty for an unknown spelling. Capitals may differ in words ("mpa"), not in single letters: k is
    not K, M is not m."""
    key = _normalise(spelling)
    if key not in _BY_SPELLING and len(key) > 1:
        options = _BY_LOWER.get(key.lower(), [])
        key = options[0] if len(options) == 1 else key
    info = _UNITS.get(key)
    if key not in _BY_SPELLING and info is not None and info.convertible:
        return [(key, info.si_factor, info.offset)]
    return _own_size_first(_BY_SPELLING.get(key, []))


def close_spellings(spelling: str) -> list[str]:
    """Known spellings that look like a wrong one: the same letters with other capitals first."""
    key = _normalise(spelling)[:40]
    return _BY_LOWER.get(key.lower(), []) or difflib.get_close_matches(key, list(_BY_SPELLING), n=3, cutoff=0.6)


def _own_size_first(found: list[tuple[str, tuple[float, float]]]) -> list[tuple[str, float, float]]:
    def other_size(item: tuple[str, tuple[float, float]]) -> bool:
        info = _UNITS[item[0]]
        return item[1] != (info.si_factor, info.offset)

    return [(symbol, factor, offset) for symbol, (factor, offset) in sorted(found, key=other_size)]


def spelling_factor(spelling: str, symbol: str | None = None) -> tuple[str, float, float]:
    """Resolve a unit spelling to (unit symbol, SI factor, SI offset): the unit `symbol`'s own spellings first, then
    every registered spelling (exact, then case-insensitive), the unit of exactly this size first. Unknown ->
    E_UNIT_UNKNOWN with did_you_mean."""
    key = _normalise(spelling)
    if symbol is not None:
        info = _UNITS.get(symbol)
        if info is not None:
            if key in info.strings:
                f, o = _factor_offset(info.strings[key])
                return symbol, f, o
            lowered = [s for s in info.strings if s.lower() == key.lower()]
            if len(lowered) == 1:
                f, o = _factor_offset(info.strings[lowered[0]])
                return symbol, f, o
    candidates = _BY_SPELLING.get(key)
    if candidates is None:
        options = _BY_LOWER.get(key.lower(), [])
        if len(options) == 1:
            candidates = _BY_SPELLING[options[0]]
    if not candidates:
        raise CadError(
            "E_UNIT_UNKNOWN",
            f"unknown unit {spelling!r}",
            "use a unit string listed by meta.units",
            did_you_mean=difflib.get_close_matches(key, list(_BY_SPELLING), n=3, cutoff=0.6),
        )
    if symbol is not None and symbol in _UNITS:
        dim = _UNITS[symbol].dimension
        same = [c for c in candidates if _UNITS[c[0]].dimension == dim]
        if same:
            return _own_size_first(same)[0]
    return _own_size_first(candidates)[0]


def format_number(value: float) -> str:
    """A compact decimal for notes and summaries: 7 significant digits, no trailing zeros, no exponent below 1e15."""
    if value == 0:
        return "0"
    if not math.isfinite(value):
        return str(value)
    text = f"{value:.7g}"
    if "e" in text:
        mantissa, exp = text.split("e")
        exp_i = int(exp)
        if -7 <= exp_i < 15:
            text = f"{value:.{max(0, 6 - exp_i)}f}"
            if "." in text:
                text = text.rstrip("0").rstrip(".")
        else:
            text = f"{mantissa}e{exp_i}"
    return "0" if text in ("-0", "") else text


def convert(value: float | str, symbol: str, *, currency: str = "USD") -> tuple[float, str | None]:
    """Read `value` in unit `symbol`: numbers as given; strings with units converted.

    Returns (value, note) where note is "<text> -> <value>" for meta.converted (None for plain numbers). A string of
    another dimension raises E_UNIT_DIMENSION, an unknown spelling E_UNIT_UNKNOWN; money units accept only
    "<n> <currency>" (else E_UNIT_DIMENSION).
    """
    info = unit_info(symbol)
    if isinstance(value, bool):
        raise CadError("E_PARAM_TYPE", f"expected a number in {symbol}, got a boolean", f"pass a number in {symbol}")
    if isinstance(value, (int, float)):
        return float(value), None
    if not isinstance(value, str):
        raise CadError(
            "E_PARAM_TYPE",
            f"expected a number in {symbol}, got {type(value).__name__}",
            f"pass a number in {symbol}, or a string such as '2 {_example_spelling(info)}'",
        )
    number, spelling = parse_quantity(value)
    if spelling is None:
        return number, None
    text = " ".join(value.split())
    if not text.isascii():
        text = f"{format_number(number)} {_normalise(spelling)}"
    if not info.convertible:
        from cad_for_ai.core.cache import value_digest
        from cad_for_ai.core.reads import record

        # Taken or refused by the setting: a stored answer that converted this text depends on it (4.12).
        record("setting:currency", value_digest(currency))
        code = spelling.strip()
        if _CURRENCY_RE.match(code) and code.upper() == currency.upper():
            return number, None
        raise CadError(
            "E_UNIT_DIMENSION",
            f"{text!r}: amounts are in the configured currency {currency} and never converted",
            f"pass a plain number, or '<n> {currency}'",
        )
    sym, factor, offset = spelling_factor(spelling, symbol)
    other = _UNITS[sym]
    if other.dimension != info.dimension:
        raise CadError(
            "E_UNIT_DIMENSION",
            f"{text!r} has dimension {other.dimension}, not {info.dimension} ({symbol})",
            f"pass a {info.dimension} such as '1 {_example_spelling(info)}'",
        )
    si = number * factor + offset
    result = (si - info.offset) / info.si_factor
    if sym == symbol and factor == info.si_factor and offset == info.offset:
        return result, None
    return result, f"{text} -> {format_number(result)}"


def _example_spelling(info: UnitInfo) -> str:
    return next(iter(info.strings), info.symbol)


def _builtin(
    symbol: str,
    dimension: str,
    si_factor: float,
    strings: Mapping[str, float | tuple[float, float]],
    step: float | None,
    *,
    offset: float = 0.0,
    convertible: bool = True,
    internal: bool = False,
) -> None:
    register_unit(
        symbol,
        dimension=dimension,
        si_factor=si_factor,
        strings=strings,
        step=step,
        offset=offset,
        convertible=convertible,
    )
    if internal:
        _INTERNAL[dimension] = symbol


_IN = 0.0254
_DEG = math.pi / 180.0
_LBF = 4.4482216152605
_PSI = 6894.757293168361
_F_FACTOR = 5.0 / 9.0
_F_OFFSET = 273.15 - 32.0 * 5.0 / 9.0

# The table of section 4.2 (SI: m, kg, s, N, Pa, J, W, K, rad). Steps: the "Envelope step" column.
_builtin(
    "mm",
    "length",
    1e-3,
    {
        "mm": 1e-3,
        "cm": 1e-2,
        "m": 1.0,
        "um": 1e-6,
        "in": _IN,
        "inch": _IN,
        "inches": _IN,
        "ft": 0.3048,
        "mil": 2.54e-5,
    },
    0.001,
    internal=True,
)
_builtin("um", "length", 1e-6, {"um": 1e-6, "mm": 1e-3}, 0.1)
_builtin("m", "length", 1.0, {"m": 1.0, "km": 1e3, "mm": 1e-3}, 0.001)
_builtin("mm2", "area", 1e-6, {"mm2": 1e-6, "cm2": 1e-4, "m2": 1.0, "in2": _IN**2}, 0.001, internal=True)
_builtin(
    "mm3",
    "volume",
    1e-9,
    {"mm3": 1e-9, "cm3": 1e-6, "ml": 1e-6, "l": 1e-3, "m3": 1.0, "in3": _IN**3},
    0.01,
    internal=True,
)
_builtin("mm4", "second_moment", 1e-12, {"mm4": 1e-12, "cm4": 1e-8, "m4": 1.0, "in4": _IN**4}, 0.01, internal=True)
_builtin("ml", "volume", 1e-6, {"ml": 1e-6, "l": 1e-3, "cm3": 1e-6}, 0.01)
_builtin(
    "deg",
    "angle",
    _DEG,
    {"deg": _DEG, "degree": _DEG, "degrees": _DEG, "rad": 1.0, "radian": 1.0, "radians": 1.0},
    0.01,
    internal=True,
)
_builtin(
    "g",
    "mass",
    1e-3,
    {"g": 1e-3, "kg": 1.0, "mg": 1e-6, "lb": 0.45359237, "oz": 0.45359237 / 16},
    0.001,
    internal=True,
)
_builtin("kg", "mass", 1.0, {"kg": 1.0, "g": 1e-3, "lb": 0.45359237, "t": 1e3}, 0.0001)
_builtin("g_mm2", "inertia", 1e-9, {"g*mm2": 1e-9, "kg*m2": 1.0}, 0.01, internal=True)
_builtin("g_cm3", "density", 1e3, {"g/cm3": 1e3, "kg/m3": 1.0}, 0.0001, internal=True)
_builtin("n", "force", 1.0, {"N": 1.0, "kN": 1e3, "lbf": _LBF}, 0.01, internal=True)
_builtin(
    "nmm",
    "torque",
    1e-3,
    {"N*mm": 1e-3, "Nmm": 1e-3, "N*cm": 1e-2, "Ncm": 1e-2, "N*m": 1.0, "Nm": 1.0, "lbf*in": _LBF * _IN},
    0.01,
    internal=True,
)
_builtin("n_per_mm", "force/length", 1e3, {"N/mm": 1e3, "N/m": 1.0}, 0.0001, internal=True)
_builtin("nmm_per_deg", "torque/angle", 1e-3 / _DEG, {"N*mm/deg": 1e-3 / _DEG, "N*m/rad": 1.0}, 0.0001, internal=True)
_builtin(
    "mpa",
    "pressure",
    1e6,
    {
        "MPa": 1e6,
        "GPa": 1e9,
        "kPa": 1e3,
        "Pa": 1.0,
        "bar": 1e5,
        "psi": _PSI,
        "ksi": _PSI * 1e3,
        "N/mm2": 1e6,
    },
    0.01,
    internal=True,
)
_builtin("j", "energy", 1.0, {"J": 1.0, "kJ": 1e3, "Wh": 3600.0, "kWh": 3.6e6, "N*mm": 1e-3}, 0.001, internal=True)
_builtin("w", "power", 1.0, {"W": 1.0, "kW": 1e3}, 0.01, internal=True)
_builtin("s", "time", 1.0, {"s": 1.0, "min": 60.0, "h": 3600.0, "ms": 1e-3}, 0.1, internal=True)
_builtin("h", "time", 3600.0, {"h": 3600.0, "min": 60.0, "s": 1.0, "d": 86400.0}, 0.001)
_builtin("hz", "frequency", 1.0, {"Hz": 1.0, "kHz": 1e3}, 0.01, internal=True)
_builtin("rpm", "angular_speed", 2.0 * math.pi / 60.0, {"rpm": 2.0 * math.pi / 60.0, "rps": 2.0 * math.pi}, 0.01)
_builtin(
    "deg_s",
    "angular_speed",
    _DEG,
    {"deg/s": _DEG, "rad/s": 1.0, "rpm": 2.0 * math.pi / 60.0},
    0.01,
    internal=True,
)
_builtin("mm_s", "speed", 1e-3, {"mm/s": 1e-3, "m/s": 1.0, "mm/min": 1e-3 / 60.0}, 0.1, internal=True)
_builtin(
    "mm_per_px",
    "pixel_size",
    1e-3,
    {"mm/px": 1e-3, "cm/px": 1e-2, "m/px": 1.0, "um/px": 1e-6, "in/px": _IN},
    None,
    internal=True,
)
_builtin("mm3_s", "flow", 1e-9, {"mm3/s": 1e-9, "ml/min": 1e-6 / 60.0}, 0.01, internal=True)
_builtin(
    "degc",
    "temperature",
    1.0,
    {
        "C": (1.0, 273.15),
        "degC": (1.0, 273.15),
        "K": (1.0, 0.0),
        "F": (_F_FACTOR, _F_OFFSET),
        "degF": (_F_FACTOR, _F_OFFSET),
    },
    0.1,
    offset=273.15,
    internal=True,
)
_builtin("c", "temperature_difference", 1.0, {"C": 1.0, "K": 1.0, "F": _F_FACTOR}, 0.1, internal=True)
_builtin("per_c", "expansion", 1.0, {"1/C": 1.0, "1/K": 1.0}, None, internal=True)
_builtin("w_per_m_k", "conductivity", 1.0, {"W/(m*K)": 1.0, "W/mK": 1.0}, 0.001, internal=True)
_builtin("w_per_mm2", "heat_flux", 1e6, {"W/mm2": 1e6, "W/m2": 1.0}, None, internal=True)
_builtin("per_mm", "curvature", 1e3, {"1/mm": 1e3, "1/m": 1.0}, None, internal=True)
_builtin("per_mm2", "gaussian_curvature", 1e6, {"1/mm2": 1e6, "1/m2": 1.0}, None, internal=True)
_builtin("mb", "data_size", 1e6, {"MB": 1e6, "GB": 1e9, "kB": 1e3}, 0.1, internal=True)
_builtin("gb", "data_size", 1e9, {"GB": 1e9, "MB": 1e6}, 0.001)
_builtin("money", "money", 1.0, {}, 0.01, convertible=False)
_builtin("money_per_kg", "money/mass", 1.0, {}, 0.01, convertible=False)
_builtin("money_per_h", "money/time", 1.0, {}, 0.01, convertible=False)
_builtin("money_per_m", "money/length", 1.0, {}, 0.01, convertible=False)
_builtin("pct", "ratio", 0.01, {"%": 0.01, "permille": 1e-3, "ppm": 1e-6}, 0.01)
_builtin("ratio", "ratio", 1.0, {}, 0.0001, internal=True)

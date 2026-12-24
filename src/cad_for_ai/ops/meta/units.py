"""meta.units: how a quantity string is read, in the internal unit of its dimension or in a unit you name; a dimension
or a unit without a number lists the accepted spellings."""

from __future__ import annotations

import difflib
import math
from dataclasses import dataclass

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.units import (
    UnitInfo,
    format_number,
    internal_unit,
    parse_quantity,
    registered_unit,
    spelling_factor,
    unit_info,
)
from cad_for_ai.core.units import (
    units as registered_units,
)

_ALL = ("?", "all", "units", "dimensions")


@dataclass(frozen=True)
class _Reading:
    """One way to read a unit text: the unit symbol, its dimension, the SI factor and offset of the text, and a rank
    (lower is preferred): absolute before difference, the unit's own spelling first, then the internal unit."""

    symbol: str
    dimension: str
    factor: float
    offset: float
    rank: tuple[int, int, int, str]


@op(
    "meta.units",
    version="1.0.0",
    returns={
        "value": Metric("factor", "the quantity in the target unit", priority=0, exact=True),
        "value_text": Metric("str", "value with 7 significant digits", priority=0),
        "unit": Metric("str", "the target unit (to, else the internal unit)", priority=0),
        "canonical_value": Metric("factor", "the quantity in the internal unit of its dimension", exact=True),
        "canonical_unit": Metric("str", "the internal unit symbol (mm, deg, g, n, mpa, ...)"),
        "dimension": Metric("str", "length, angle, mass, force, pressure, ..."),
        "units": Metric("table", "dimension, unit and spellings, when value names no quantity", shape="table"),
    },
    cost="instant",
    stability="stable",
    errors=("E_UNIT_UNKNOWN", "E_UNIT_DIMENSION", "E_PARAM_TYPE"),
    keywords=("unit", "convert", "conversion", "inch", "metric", "imperial", "quantity", "spelling"),
    validated_by=(
        "tests/ops/meta/test_units.py::test_inch_to_mm",
        "tests/ops/meta/test_units.py::test_named_target_units",
        "tests/ops/meta/test_units.py::test_temperature_offsets",
        "tests/ops/meta/test_units.py::test_spelling_of_two_dimensions",
        "tests/ops/meta/test_units.py::test_listing",
    ),
    examples=[
        Example(
            {"value": "0.25 in"},
            expect={"canonical_value": (6.35, 1e-9)},
            note="0.25 x 25.4 = 6.35 mm",
        ),
        Example(
            {"value": "torque"},
            expect={"canonical_unit": ("nmm", 0), "dimension": ("torque", 0)},
            note="the spellings of torque: N*mm Nmm N*cm Ncm N*m Nm lbf*in (internal nmm)",
        ),
    ],
)
def units(value: str, to: str | None = None) -> Result:
    """Read a quantity such as '0.25 in' in its internal unit, or in the unit `to`.

    Args:
        value: '0.25 in', '30deg', '2 kN', '300 K'; a dimension ('length'), a unit or '?' lists spellings.
        to: a unit symbol (mm, n_per_mm) or spelling (in, kN, psi); default the internal unit.

    Notes:
        value has 12 digits, value_text 7. A spelling of two dimensions is read in the dimension of to (N*mm: a
        torque, an energy with to=J).
    """
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise CadError(
            "E_PARAM_TYPE",
            "value is empty",
            "pass a quantity such as '0.25 in', or a dimension such as 'length' to list its spellings",
            param="value",
        )
    try:
        number, spelling = parse_quantity(text)
    except CadError:
        return _listing(text)
    if spelling is None:
        raise CadError(
            "E_PARAM_TYPE",
            f"{value!r} has no unit: plain numbers are read in the unit of a parameter's suffix",
            "add a unit, e.g. '0.25 in'",
            param="value",
        )
    spelling = spelling.strip()
    readings = _readings(spelling, param="value")
    if to is None or not str(to).strip():
        reading, wanted = min(readings, key=lambda r: r.rank), None
    else:
        reading, wanted = _pair(value, readings, str(to).strip())
    si = number * reading.factor + reading.offset
    canonical = internal_unit(reading.dimension) or reading.symbol
    canon = unit_info(canonical)
    canonical_value = (si - canon.offset) / canon.si_factor
    if wanted is None:
        target, target_value = canonical, canonical_value
    else:
        target_value = (si - wanted.offset) / wanted.factor
        target = str(to).strip()
        target = target if target.isascii() else wanted.symbol  # output stays ASCII
    shown = format_number(target_value)
    written = spelling if spelling.isascii() else reading.symbol
    text_out = f"{format_number(number)} {written} = {shown} {target} ({reading.dimension})"
    return Result(
        data={
            "value": target_value,
            "value_text": shown,
            "unit": target,
            "canonical_value": canonical_value,
            "canonical_unit": canonical,
            "dimension": reading.dimension,
        },
        summary=text_out,
        method="analytic",
        accuracy={"rel": 1e-12},
    )


def _readings(text: str, *, param: str) -> list[_Reading]:
    """Every reading of a unit text. core.units.spelling_factor is asked once per registered unit and answers with
    that unit's own reading of the text when it has one, so a spelling of two dimensions ("N*mm": torque or energy;
    "C": temperature or temperature difference) yields both. A unit symbol (n_per_mm) reads as that unit. Unknown
    text: E_UNIT_UNKNOWN on `param` with did_you_mean."""
    found: dict[tuple[str, float, float], None] = {}
    error: CadError | None = None
    for info in registered_units():
        try:
            found[spelling_factor(text, info.symbol)] = None
        except CadError as err:
            error = err
    if not found:
        symbol = registered_unit(text)
        if symbol is not None and symbol.convertible:
            found[(symbol.symbol, symbol.si_factor, symbol.offset)] = None
    if not found:
        known = [s for info in registered_units() for s in info.strings]
        raise CadError(
            "E_UNIT_UNKNOWN",
            f"unknown unit {text!r}",
            "use a listed spelling; meta.units value=<dimension> (e.g. length) lists them",
            param=param,
            did_you_mean=(error.did_you_mean if error is not None and error.did_you_mean else None)
            or difflib.get_close_matches(text, known, n=3, cutoff=0.6),
        )
    return [_reading(symbol, factor, offset) for symbol, factor, offset in found]


def _reading(symbol: str, factor: float, offset: float) -> _Reading:
    info = unit_info(symbol)
    own = math.isclose(factor, info.si_factor, rel_tol=1e-12) and math.isclose(offset, info.offset, abs_tol=1e-12)
    rank = (
        1 if info.dimension.endswith("_difference") else 0,
        0 if own else 1,
        0 if internal_unit(info.dimension) == info.symbol else 1,
        info.symbol,
    )
    return _Reading(symbol, info.dimension, float(factor), float(offset), rank)


def _target_readings(target: str) -> list[_Reading]:
    """The readings of `to`: a registered symbol (mm, n_per_mm, c) is that unit; otherwise a spelling."""
    info = registered_unit(target)
    if info is not None and info.convertible:
        return [_reading(info.symbol, info.si_factor, info.offset)]
    return _readings(target, param="to")


def _pair(value: str, readings: list[_Reading], target: str) -> tuple[_Reading, _Reading]:
    """The value's reading in a dimension `to` can take (the value's preference first), and to's reading there;
    an unknown `to` is E_UNIT_UNKNOWN and one of another dimension E_UNIT_DIMENSION, both on to with the spellings
    of the value's dimension as allowed."""
    best = min(readings, key=lambda r: r.rank)
    try:
        targets = _target_readings(target)
    except CadError as err:
        raise CadError(
            err.code,
            err.msg,
            f"use a {best.dimension} spelling from allowed",
            param="to",
            did_you_mean=err.did_you_mean,
            allowed=_spellings(best.dimension),
        ) from err
    pairs = [(v.rank, t.rank, v, t) for v in readings for t in targets if v.dimension == t.dimension]
    if not pairs:
        other = min(targets, key=lambda r: r.rank)
        raise CadError(
            "E_UNIT_DIMENSION",
            f"{value!r} is a {best.dimension}, {target!r} a {other.dimension}",
            f"name a {best.dimension} unit in to",
            param="to",
            allowed=_spellings(best.dimension),
        )
    _, _, reading, wanted = min(pairs, key=lambda p: (p[0], p[1]))
    return reading, wanted


def _units_by_dimension() -> dict[str, list[UnitInfo]]:
    out: dict[str, list[UnitInfo]] = {}
    for info in registered_units():
        if info.convertible:
            out.setdefault(info.dimension, []).append(info)
    return out


def _spellings(dimension: str) -> list[str]:
    """The accepted spellings of a dimension, the internal unit's first."""
    internal = internal_unit(dimension)
    infos = sorted(_units_by_dimension().get(dimension, ()), key=lambda i: (i.symbol != internal, i.symbol))
    return list(dict.fromkeys(s for info in infos for s in info.strings))


def _listing(text: str) -> Result:
    """value names no quantity: '?' lists every dimension; a dimension or a unit lists its spellings."""
    dims = _units_by_dimension()
    key = text.strip()
    if key.lower() in _ALL:
        chosen = sorted(dims)
    elif key.lower() in dims:
        chosen = [key.lower()]
    else:
        try:
            readings = _readings(key, param="value")
        except CadError as err:
            raise CadError(
                "E_UNIT_UNKNOWN",
                f"{text!r} is neither a quantity such as '0.25 in', a dimension nor a unit",
                "pass a quantity, a dimension (length, torque, ...), a unit, or '?' for every dimension",
                param="value",
                did_you_mean=difflib.get_close_matches(key.lower(), sorted(dims), n=3, cutoff=0.6)
                or list(err.did_you_mean),
            ) from err
        chosen = list(dict.fromkeys(r.dimension for r in sorted(readings, key=lambda r: r.rank)))
    rows = [[d, internal_unit(d) or dims[d][0].symbol, " ".join(_spellings(d))] for d in chosen]
    data: dict[str, object] = {"units": {"cols": ["dimension", "unit", "spellings"], "rows": rows}}
    if len(rows) == 1:
        data["dimension"], data["canonical_unit"] = rows[0][0], rows[0][1]
        summary = f"{rows[0][0]} (internal {rows[0][1]}): {rows[0][2]}"
    else:
        summary = f"{len(rows)} dimensions: " + ", ".join(f"{r[0]} {r[1]}" for r in rows)
    return Result(data=data, summary=summary[:160], method="units table")

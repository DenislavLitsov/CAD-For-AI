"""Numbers with a unit in the expression language (section 4.14).

A `Quantity` is a number with what the formula says about its unit. A literal (`5mm`, "10 mm" in quotes) has the unit
written beside it, a name the unit of its ending (`l10_h`, `size_mm[0]`). Any other name is a number of unknown kind:
`d` can be millimetres or a count. Products, quotients, powers and roots combine the units. Sums and comparisons
(`align`) need one kind on both sides and count in the unit of the name; a number without a unit counts in the unit
beside it, next to a literal in the standard unit of that kind (mm, g, s, N, MPa, deg). Another kind is a `KindError`.

People also write formulas as plain numbers, so some have two readings with different answers. Such a formula is refused
(`StepError`) with a text that says how to write either:

- Units are converted by hand: `time_s / 3600 <= 5h`, `sin(turn_deg * pi / 180)`, `load_lbf * 4.448 / 1000`. A quantity
  therefore remembers the written numbers that it was multiplied with. `_ways` finds the units that some of them lead
  to: when the unit of the other side is one, the number is in it already and is not converted again. The hundred beside
  a percentage belongs to that. In a sum every part has to be converted (`_keep_numbers`).
- Refused are a step merged with another number (`load_kn * 250`: a quarter of it in N, or 250 loads?), a step to a
  third unit (`time_s / 60 <= 5h`), one that converts a single part of a sum, and ten or a hundred where it is as likely
  a number of pieces or part of a percentage. Whole values of names and calculated ones (`len(holes)`, 2 + 3) are
  numbers of pieces, whatever they are. Constants of geometry (pi / 4, `_SHAPES`) are none of these: 31.42 is 10 * pi.
- A quotient of one kind is a pure number (`l10_h / 1000h`), unless written numbers bring it into percent. Only lengths
  are asked about, because people measure so many mm on each metre: `bow_mm / span_m <= 3`, `3 * span_m`, `slope *
  span_m`.
- A plain factor can hide a unit: `length_mm / 60 <= time_s`, `mass_g + 100 * sag_mm`. Names alone are plain numbers
  then. Where a unit is written out, the numbers beside it are pure numbers and do not change the kind.
- The ending of a variable can be a word: box_h is a height, hole_n a number of holes, d_m a mean diameter. `Trust`
  tells when it counts as a unit.
"""

from __future__ import annotations

import contextlib
import math
import re
from bisect import bisect_left
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum
from fractions import Fraction
from functools import cache, wraps
from itertools import combinations, permutations
from typing import Any

from cad_for_ai.core import units
from cad_for_ai.core.errors import CadError

__all__ = [
    "WORDS",
    "Ending",
    "KindError",
    "Quantity",
    "StepError",
    "Trust",
    "Unit",
    "UnitError",
    "align",
    "at_home",
    "degrees",
    "describe",
    "distance",
    "in_unit",
    "is_unit",
    "key_of",
    "kind_of_word",
    "literal",
    "named",
    "number_of_text",
    "power",
    "product",
    "pure",
    "radians",
    "rate_of",
    "symbol_of",
]

Powers = tuple[tuple[str, float], ...]  # (("L", 1), ("T", -1)) is a speed
Factors = tuple[tuple[float, float], ...]  # written numbers with their powers: ((3600, -1),) for / 3600

# The dimension names of the unit registry as powers of length, mass, time, angle, temperature and so on. An angle is a
# kind of its own, so that 3000 rpm is not taken for 3000 Hz.
_FORCE = {"M": 1, "L": 1, "T": -2}
_BASES: dict[str, dict[str, float]] = {
    "ratio": {},
    "length": {"L": 1},
    "area": {"L": 2},
    "volume": {"L": 3},
    "second_moment": {"L": 4},
    "curvature": {"L": -1},
    "gaussian_curvature": {"L": -2},
    "angle": {"A": 1},
    "mass": {"M": 1},
    "inertia": {"M": 1, "L": 2},
    "density": {"M": 1, "L": -3},
    "force": _FORCE,
    "torque": {**_FORCE, "L": 2},
    "energy": {**_FORCE, "L": 2},
    "pressure": {**_FORCE, "L": -1},
    "power": {**_FORCE, "L": 2, "T": -3},
    "time": {"T": 1},
    "frequency": {"T": -1},
    "angular_speed": {"A": 1, "T": -1},
    "speed": {"L": 1, "T": -1},
    "flow": {"L": 3, "T": -1},
    "pixel_size": {"L": 1, "px": -1},
    "temperature": {"K": 1},
    "temperature_difference": {"K": 1},
    "expansion": {"K": -1},
    "conductivity": {"M": 1, "L": 1, "T": -3, "K": -1},
    "heat_flux": {"M": 1, "T": -3},
}
_LENGTH: Powers = (("L", 1),)
_ANGLE: Powers = (("A", 1),)
_WARMTH: Powers = (("K", 1),)
_ZERO_C = 273.15
_LEAST_KELVINS = 200  # of a temperature: 20K is a difference
# in/ft and all below it (cm/m, mm/m, um/mm) are measured on each foot or metre, though they are ratios
_FLAT = 1 / 12 + 1e-9
# What the formulas for circles, spheres, shafts, squares and beams hold: pi / 4, 32 / pi, the root of 2, 5 / 384
_PI_BY = (0.25, 0.5, 0.75, 1, 2, 4, 6, 8, 12, 16, 32, 64)
_SHAPES = tuple(
    x**sign for x in (*(math.pi / n for n in _PI_BY), 2**0.5, 3**0.5, 3**0.5 / 2, 192, 384, 76.8) for sign in (1, -1)
)
_ONE_HOUR = 3600.0
_CLOSE = 3e-3  # conversions by hand carry few digits: 0.0175 rad/deg, 0.0394 in/mm, 2.2 lb/kg
_EXACT = 1e-9
# Combinations grow fast: nobody converts with more numbers, and nobody can tell what a product with more readings is
_MOST_LINKS, _MOST_READINGS = 8, 60


class Trust(IntEnum):
    """How surely the ending of a variable means a unit. It matters where the variable meets a value of the kind that
    the unit has. Beside any other kind it is a plain number, and only a SURE unit makes that an error."""

    WORD = 0  # d_m, r_in, wall_min (a mean, inner, a minimum): a plain number
    UNCLEAR = 1  # box_h, hole_n, slot_m3: a plain number in a product; refused where it stands alone
    LIKELY = 2  # max_h, limit_h: a unit where it stands alone; refused in a product, where it can be a height
    KIND = 3  # torque_n_m, load_kn_max, time_hours, clamp_bar, part_lb: a unit
    SURE = 4  # wall_mm, time_h: a unit


WORDS = {"in": "inner", "min": "a minimum"}  # r_in, wall_min: never inches and minutes
Ending = tuple[tuple[str, Trust], ...]  # the units a name can end in (core.endings): (("n/m", KIND), ("n*m", KIND))


class UnitError(ValueError):
    """A formula whose units do not fit."""


class KindError(UnitError):
    """Two values of different kinds (b is None: a value where a plain number is needed)."""

    def __init__(self, a: Quantity, b: Quantity | None = None) -> None:
        super().__init__(f"{describe(a)} and {describe(b)}" if b is not None else describe(a))
        self.a, self.b = a, b


class StepError(UnitError):
    """A formula with two readings that give different answers, and the way to write them."""

    def __init__(self, reason: str, advice: str) -> None:
        super().__init__(f"{reason}: {advice}")
        self.advice = advice


@dataclass(frozen=True)
class Unit:
    """The unit of a number: its kind as powers of base kinds, its SI size, and the SI size of the unit in which the
    number counts beside a number without a unit (the own unit of a name, the standard unit of a literal)."""

    powers: Powers
    size: float
    home: float
    symbols: Powers  # the home unit in registered symbols, or as a name spells it: (("g", 1), ("mm3", -1))
    kind: str = ""  # tells apart what shares its powers: torque and energy, a temperature and a difference
    zero: float | None = None  # SI offset of a temperature scale (degC: 273.15); None: starts at zero
    trust: Trust = Trust.SURE
    text: str = ""  # the unit as it was written ("m/min"), for a result that counts in it


@dataclass(frozen=True)
class Quantity:
    """A number of a formula and what is known about its unit (see the module docstring)."""

    n: Any  # an int, a float, or an array of numbers of one kind
    unit: Unit | None = None  # None: a number of unknown kind
    guesses: tuple[Unit, ...] = ()  # what else the ending of a name can mean
    named: bool = False  # a name gave the unit
    literal: bool = False  # a unit was written out
    open: bool = False  # a number of unknown kind was multiplied in
    partial: bool = False  # the unit lacks what the ending of a name may add: of clamp_bar * wall_mm it is mm
    mixed: bool = False  # a value with a written unit was multiplied in, so units convert by themselves here
    factors: Factors = ()  # the written numbers it was multiplied with
    counts: Factors = ()  # the values of names without a unit it was multiplied with
    part: Factors = ()  # of a sum: written numbers that convert only one part of it (load_a_kn * 1000 + load_b_kn)

    def __bool__(self) -> bool:
        return bool(self.n != 0)

    @property
    def number(self) -> Any:
        """The number as it counts beside a number without a unit; a quotient of one kind (h/s) is a pure number."""
        q = _as_ratio(self)
        if q.unit is not None and not q.unit.powers and not _own_ratio(q.unit, q.literal):
            return _pure_number(q)
        return at_home(q).n

    @property
    def alone(self) -> bool:
        """Whether nothing was multiplied with the value of a name."""
        return not (self.factors or self.counts or self.part or self.open)


_RATIO = Unit((), 1.0, 1.0, ())
_RADIAN = Unit(_ANGLE, 1.0, 1.0, (("rad", 1),), "angle")
_DIFFERENCE = Unit(_WARMTH, 1.0, 1.0, (("c", 1),), "temperature_difference")
_CELSIUS = Unit(_WARMTH, 1.0, 1.0, (("degc", 1),), "temperature", _ZERO_C)
_KELVIN = Unit(_WARMTH, 1.0, 1.0, (("K", 1),), "temperature", 0.0)
_SPAN = Unit(_WARMTH, 1.0, 1.0, (("c", 1),), "span", _ZERO_C)
_EITHER = replace(_SPAN, kind="either")
_OTHER = "another unit"  # stands for a unit without a name, such as that of 5N/2mm


# ---------------------------------------------------------------------------------------------------------------
# units


def _sorted(powers: dict[str, float]) -> Powers:
    return tuple(sorted((k, int(p) if float(p).is_integer() else p) for k, p in powers.items() if p))


def _add_powers(a: Powers, b: Powers, sign: float = 1) -> Powers:
    out = dict(a)
    for base, p in b:
        out[base] = round(out.get(base, 0) + sign * p, 9)
    return _sorted(out)


@cache
def _powers_of(dimension: str) -> Powers:
    """The powers of a dimension name such as "speed" or "force/length"; a name of a plugin is a kind of its own."""
    out: Powers = ()
    sign = 1
    for part in re.split(r"([*/])", dimension):
        if part in ("*", "/"):
            sign = 1 if part == "*" else -1
        else:
            name = part.strip()
            out = _add_powers(out, _sorted(_BASES.get(name, {name: 1})), sign)
    return out


def _standard(powers: Powers) -> str | None:
    """The symbol of the standard unit with these powers (torque before energy), or None."""
    return next((symbol for dim, symbol in units.internal_units() if powers and _powers_of(dim) == powers), None)


def _standard_size(powers: Powers) -> float:
    """The SI size of the unit in which a number without a unit counts for this kind: mm, g, s, N, MPa."""
    inverse = tuple((base, -p) for base, p in powers)
    for some, sign in ((powers, 1), (inverse, -1)):
        if (symbol := _standard(some)) is not None:
            return units.unit_info(symbol).si_factor ** sign
    p = {"L": 0.0, "M": 0.0, "T": 0.0, **dict(powers)}
    try:
        if p["M"] and p["T"] == -2 * p["M"]:  # with a force in N, not in g*mm/s2
            return 1e-3 ** (p["L"] - p["M"])
        if p["M"] and p["T"] == -3 * p["M"]:  # and with a power in W: K/W
            return 1e-3 ** (p["L"] - 2 * p["M"])
        return math.prod({"L": 1e-3, "M": 1e-3, "A": math.pi / 180}.get(base, 1.0) ** e for base, e in powers)
    except OverflowError:  # (40kJ)**60
        return math.inf


def _named_unit(symbol: str) -> Unit:
    """The unit of a name that ends in `_<symbol>`, a registered symbol or another spelling (length_cm)."""
    other = _written(symbol) if units.registered_unit(symbol) is None else None
    if other is not None:
        kind = other.kind if other.zero is None else "temperature"
        return replace(other, home=other.size, symbols=_symbols(symbol), kind=kind)
    info = units.unit_info(symbol)
    powers = _powers_of(info.dimension)
    size = info.si_factor / _ONE_HOUR if symbol == "money_per_h" else info.si_factor  # registered per hour, not per s
    zero = info.offset if powers == _WARMTH and info.offset else None
    return Unit(powers, size, size, ((symbol, 1),), info.dimension, zero)


def _symbols(text: str) -> Powers:
    """The symbols of a spelling: one for all of it, but pct/h beside h leaves a percentage."""
    top, *below = text.split("/")
    # below the line a temperature is a difference
    return ((text, 1),) if top != "pct" else _sorted({top: 1, **{"c" if word == "K" else word: -1 for word in below}})


def _written(text: str) -> Unit | None:
    """The unit of a literal: a registered spelling ("N*mm", "g/cm3") or a product of them ("g/mm3", "mm/s**2")."""
    found = units.readings(text)
    if found:
        symbol, size, _ = found[0]
        dimension = units.dimension_of(symbol)
        powers = _powers_of(dimension)
        scale = next((r for r in found if units.dimension_of(r[0]) == "temperature"), None)
        if scale is not None:  # "60C" is a temperature or a difference: whatever it meets decides
            return replace(_CELSIUS, size=scale[1], zero=scale[2], kind="")
        home = units.internal_unit(dimension) or symbol
        # N*m is a torque unless it meets an energy
        kind = "" if dimension == "torque" else dimension
        return Unit(powers, size, units.unit_info(home).si_factor, ((home, 1),), kind)
    out = _RATIO
    sign = 1
    parts = re.split(r"([*/])", text.replace("**", "^"))
    for part in parts:
        if part in ("*", "/", "1"):  # 1/mm^3
            sign = -1 if part == "/" else 1
            continue
        unit = _word(part)
        if unit is None:
            return None
        out = _times(out, unit, sign)
    if len(parts) == 1:
        return None
    symbol = _standard(out.powers)
    if symbol is None:
        return out
    return replace(out, home=units.unit_info(symbol).si_factor, symbols=((symbol, 1),))


def _word(text: str) -> Unit | None:
    """One word of a product: a registered spelling, also with a power ("s**2", "s^2", "s2")."""
    if units.readings(text):
        return _written(text)
    found = re.fullmatch(r"([A-Za-z]+)\^?(\d)", text)
    unit = _written(found.group(1)) if found and units.readings(found.group(1)) else None
    return None if unit is None or found is None else _raised(unit, int(found.group(2)))


def _sizes(*sizes: float) -> tuple[float, ...]:
    """The sizes of a unit, as long as a computer can calculate with them: (2um)**60 has the size 0."""
    if all(1e-290 < size < 1e290 for size in sizes):
        return sizes
    raise UnitError("a power of a unit is too small or too large to calculate with")


def _times(a: Unit, b: Unit, sign: float = 1) -> Unit:
    a, b = _step_unit(a), _step_unit(b)
    return Unit(
        _add_powers(a.powers, b.powers, sign),
        *_sizes(a.size * b.size**sign, a.home * b.home**sign),
        _add_powers(a.symbols, b.symbols, sign),
        trust=min(a.trust, b.trust),
    )


def _raised(unit: Unit, p: float) -> Unit:
    unit = _step_unit(unit)
    scaled = [_sorted({k: round(v * p, 9) for k, v in powers}) for powers in (unit.powers, unit.symbols)]
    try:
        size, home = _sizes(unit.size**p, unit.home**p)
    except OverflowError:
        size, home = _sizes(math.inf)
    return Unit(scaled[0], size, home, scaled[1], trust=unit.trust)


def _step_unit(unit: Unit) -> Unit:
    """In a product a temperature is a difference: 23e-6/K * 50K."""
    return unit if unit.zero is None else replace(_DIFFERENCE, size=unit.size)


def _convert(n: Any, size: float, other: float) -> Any:
    """A number of units of SI size `size` in units of size `other`, without the last-digit noise of the factors."""
    big, small = (size, other) if size >= other else (other, size)
    step = big / small
    tidy = float(f"{step:.12g}")
    step = tidy if abs(tidy - step) <= 1e-15 * step else step
    if step == 1:
        return n
    return n * step if size >= other else n / step


def _same_size(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=_EXACT)


def _one_unit(a: Unit, b: Unit) -> bool:
    return a.powers == b.powers and _same_size(a.size, b.size) and a.zero == b.zero


def _one_kind(a: Unit, b: Unit) -> bool:
    """Whether two units measure one kind. Temperatures and differences are told apart by `_in_one_scale`."""
    return a.powers == b.powers and (a.powers == _WARMTH or not (a.kind and b.kind) or a.kind == b.kind)


def at_home(q: Quantity) -> Quantity:
    """The quantity in the unit in which it counts beside a number without a unit."""
    u = q.unit
    if u is None or (u.zero is not None and q.named):  # 293.15 K of a name stay 293.15
        return q
    if u.zero is not None:
        return replace(q, n=_on_scale(q, _CELSIUS), unit=replace(u, size=1.0, zero=_ZERO_C))
    standard = None
    if len(u.symbols) > 1 and (q.literal or not q.named):
        same = _registered(u)  # 3W * 2h is an energy in J, not a torque
        standard = _standard(u.powers) if same is None else units.internal_unit(units.dimension_of(same)) or same
    if standard is not None:  # 2kg * 9.81m/s2 is in N, not in g*mm/s2
        u = replace(u, home=units.unit_info(standard).si_factor, symbols=((standard, 1),))
        way = _way_to(_ways(q, u), replace(u, size=u.home)) if q.named and q.factors else None
        if way is not None and way.used:  # mass_g / 1000 * 9.81m/s2, too
            return replace(q, unit=replace(u, size=u.home), factors=way.left)
    if u.size == u.home:
        return q if standard is None else replace(q, unit=u)
    return replace(q, n=_convert(q.n, u.size, u.home), unit=replace(u, size=u.home))


def _registered(unit: Unit) -> str | None:
    """The symbol of a registered unit of the size in which a number counts, the standard one first."""
    same = [
        info.symbol
        for info in units.units()
        if info.convertible and _same_size(info.si_factor, unit.home) and _powers_of(info.dimension) == unit.powers
    ]
    standard = _standard(unit.powers)
    return standard if standard in same else next(iter(same), None)


def _until_units_change(function: Callable[..., Any]) -> Callable[..., Any]:
    """Keeps what follows from the table of units until a plugin registers another one."""
    known = cache(lambda _version, *args: function(*args))

    @wraps(function)
    def call(*args: Any) -> Any:
        return known(units.version(), *args)

    return call


@_until_units_change
def _spellings(powers: Powers) -> dict[str, float]:
    """The registered spellings of units with these powers and their SI sizes."""
    return {
        spelling: value[0] if isinstance(value, tuple) else value
        for info in units.units()
        if _powers_of(info.dimension) == powers
        for spelling, value in info.strings.items()
    }


def _own(unit: Unit) -> Unit:
    """The unit in which a number stands, as its own home: of a literal the one that was written, not the standard
    one."""
    if unit.home == unit.size:
        return unit
    text = unit.text or next((s for s, one in _spellings(unit.powers).items() if _same_size(one, unit.size)), _OTHER)
    return replace(unit, home=unit.size, symbols=((text, 1),))


def _unit_of(like: Unit, size: float) -> Unit:
    """The unit of the kind of `like` that has this SI size."""
    unit = replace(like, size=size, home=size, text="")
    spelling = next((s for s, one in _usual_units(like.powers).items() if _same_size(one, size)), _OTHER)
    return replace(unit, symbols=((spelling if spelling != _OTHER else _registered(unit) or _OTHER, 1),))


# ---------------------------------------------------------------------------------------------------------------
# making quantities


def literal(n: float, text: str) -> Quantity | None:
    """The number `n` with the unit written beside it, or None when `text` is no unit."""
    unit = _written(text)
    return None if unit is None else Quantity(n, replace(unit, text=text.replace(" ", "")), literal=True)


def named(n: Any, found: Ending) -> Quantity:
    """The value of a name with these endings (see `ending`)."""
    readings = [replace(_named_unit(symbol), trust=trust) for symbol, trust in found]
    # limit_k can be a temperature or a difference, like 45K
    readings = [replace(u, kind="") if u.zero is not None and u.trust < Trust.SURE else u for u in readings]
    sure = next((unit for unit in readings if unit.trust is Trust.SURE), None)
    return Quantity(n, sure, tuple(unit for unit in readings if unit is not sure), named=bool(readings))


def is_unit(text: str) -> bool:
    """Whether `named` knows a unit: a registered symbol, another spelling or a product of them ("g/mm3")."""
    return units.registered_unit(text) is not None or _written(text) is not None


def kind_of_word(text: str) -> Powers | None:
    """The kind of one word of a unit as powers of base kinds: (("L", 3),) for mm3, () for pct; None when it is none."""
    unit = _word(text)
    return None if unit is None else unit.powers


def number_of_text(text: str) -> int | float | Quantity:
    """The number of a text such as "50" or "10 mm"; ValueError for any other text."""
    try:
        value, unit = units.parse_quantity(text)
    except CadError:
        value, unit = math.nan, None
    if not math.isfinite(value):
        raise ValueError(f"{text[:40]!r} is text, not a number")
    if unit is None:
        return int(value) if re.fullmatch(r"\s*[+-]?\d{1,15}\s*", text) else value
    found = literal(value, unit)
    if found is None:
        raise ValueError(f"{text[:40]!r} is text, not a number with a known unit")
    return found


# ---------------------------------------------------------------------------------------------------------------
# conversions by hand


def _total(factors: Factors) -> float:
    return math.prod(n**p for n, p in factors)


def _is_whole(x: float, digits: float = _EXACT) -> bool:
    return math.isclose(x, round(x), rel_tol=digits)


def _is_simple(x: float, digits: float = _EXACT) -> bool:
    """Whether a factor looks like a number of pieces, a share or percent (4, 1/12, 0.03), not like 1/7200 or 0.0787.
    Nor like 31.42, which is 10 * pi."""
    short = x < 4 or _digits(x) < 3
    return 0.01 <= x <= 100 and (_is_whole(max(x, 1 / x), digits) or (short and _is_whole(100 * x, digits)))


def _is_step(number: float, power: float, step: float) -> bool:
    """Whether a number to a power is the step between two units. People round 4.44822 to 4.448 and 0.0174533 to 0.0175,
    but not 100, 3600 or 3.6: 99.7 is another number, and the root of 99 is not the 10 between cm and mm."""
    exact = step ** (1 / power)
    if _same_size(number, exact):
        return True
    if _is_round(exact) or not math.isclose(number, exact, rel_tol=_CLOSE):
        return False
    return _same_size(number, float(f"{exact:.{_digits(number)}g}"))


def _digits(number: float) -> int:
    """How many significant digits a number is written with: 3 for 25.4 and 0.0394, 2 for 250."""
    return len(f"{number:.15g}".split("e")[0].replace(".", "").strip("0"))


def _has_shape(number: float, step: float = 1.0) -> bool:
    """Whether a written number is a constant of geometry times a step between units: 0.785 is pi / 4 and 31.42 is 10 *
    pi."""
    digits = _digits(number)
    return digits > 2 and any(_same_size(number, float(f"{step * shape:.{digits}g}")) for shape in _SHAPES)


def _is_metric(step: float) -> bool:
    """Whether a step between units is made of tens and sixties, such as 1000 / 60. Those of inches and pounds are odd,
    and any odd number is near one of them times a constant of geometry."""
    ratio = Fraction(max(step, 1 / step)).limit_denominator(3600)
    rest = ratio.numerator * ratio.denominator
    for prime in (2, 3, 5):
        while rest % prime == 0:
            rest //= prime
    return rest == 1


def _is_round(step: float) -> bool:
    return _is_whole(step) or _same_size(step, float(f"{step:.2g}"))


def _is_odd(number: float) -> bool:
    """Whether nobody has so many pieces or shares: 25.4, 4.448 and 0.4536, but not 250, 1/7 or 2.5."""
    return not _is_round(max(number, 1 / number))


def _step_for(number: float, power: float, *tables: Sequence[float]) -> float | None:
    """The exact step in one of the sorted tables that a written number to a power stands for."""
    value = number**power
    for steps in tables:
        at = bisect_left(steps, value)
        for step in steps[max(at - 1, 0) : at + 1]:
            if _is_step(number, power, step):
                return step
    return None


@_until_units_change
def _steps(powers: Powers, symbols: Powers, usual: bool = True) -> tuple[float, ...]:
    """The numbers by which people convert a unit or a part of it: 10, 25.4 and 1000 for mm, also 100 and 1000 for the
    parts of mm * mm * mm, and 4.448 for lbf * in. They are the steps between the `usual` or only the registered units
    of each kind."""
    parts: list[tuple[Powers, float, float]] = [(powers, 1.0, 1.0)]  # a kind, the size of the part, its power
    for symbol, p in symbols:
        with contextlib.suppress(CadError):  # a unit without a name has no steps
            unit = _named_unit(symbol)
            parts.append((unit.powers, unit.size, abs(p)))
            parts += [(((base, 1),), 1.0, abs(p * e)) for base, e in unit.powers]
    parts += [(((base, 1),), 1.0, abs(p)) for base, p in powers]
    steps = set()
    for kind, own, most in parts:
        # a cube root keeps nine digits of 1/3; and nobody converts mm**64 by hand
        most = min(float(Fraction(most).limit_denominator(12)), 8.0)
        for a, b in permutations({own, *(_usual_units if usual else _spellings)(kind).values()}, 2):
            steps |= {(a / b) ** p for p in (*range(1, int(most) + 1), most)}
    return tuple(sorted(steps))


@_until_units_change
def _usual_units(kind: Powers) -> dict[str, float]:
    """The units of a kind that people convert between, by their spelling, with their SI sizes. The registry leaves some
    of them out: a turn of 360 degrees, m/min and km/h."""
    found = dict(_spellings(kind))
    if kind == _ANGLE:
        found["turn"] = 2 * math.pi
    per_time = dict(kind).get("T", 0)
    if abs(per_time) == 1 and len(kind) > 1:
        top = _usual_units(tuple((base, p) for base, p in kind if base != "T"))
        for time, seconds in _spellings((("T", 1),)).items():
            sign = "/" if per_time < 0 else "*"
            found |= {f"{unit}{sign}{time}": size * seconds**per_time for unit, size in top.items()}
    return found


@dataclass(frozen=True)
class _Way:
    """A unit in which a value can count because written numbers of the formula have converted it."""

    size: float  # the SI size of the unit
    used: Factors = ()  # the numbers that convert
    left: Factors = ()  # the others, which are plain factors then


def _ways(q: Quantity, *others: Unit) -> list[_Way]:
    """Every unit in which the number of `q` can count: its own one, and each that the formula can have converted it
    into, with as many of its numbers as fit. `others` are the units that it meets, which need not be registered."""
    assert q.unit is not None
    own, powers = q.unit.size, q.unit.powers
    goals = [own]
    for size in (
        *(s for u in others for s in (u.size, u.home)),
        _standard_size(powers),
        *_usual_units(powers).values(),
    ):
        if not any(_same_size(size, goal) for goal in goals):
            goals.append(size)
    # the value of a name converts, too (0.01745), but a whole or a round one is a number of pieces, a share or a safety
    # factor
    numbers = [f for f in q.factors if f[1]]
    values = [(n, p) for n, p in q.counts if p and _digits(n) > 2 and not _is_whole(max(n, 1 / n))]
    # with pi all numbers belong to an angle (2 * pi / 360), and 9 / 5 belongs to degrees Fahrenheit
    turn = any(base == "A" for base, _ in powers) and any(math.isclose(n, math.pi, rel_tol=1e-3) for n, _ in numbers)
    links: list[tuple[int, float]] = []
    if turn or powers == _WARMTH:
        links = [(i, n**p) for i, (n, p) in enumerate(numbers)]
    elif numbers or values:
        # and the steps to units that are not registered, such as that of a limit in km/h
        met = [a / b for a in {own, *(s for u in others for s in (u.size, u.home))} for b in goals if a != b]
        tables = (_steps(powers, q.unit.symbols), sorted((*met, *(1 / step for step in met))))
        found_steps = ((i, _step_for(n, p, *tables)) for i, (n, p) in enumerate((*numbers, *values)))
        links = [(i, step) for i, step in found_steps if step is not None]
    if len(links) > _MOST_LINKS:
        links = []
    found = {own: _Way(own, (), q.factors)}
    for count in range(1, min(len(links), 6) + 1):
        for some in combinations(links, count):
            size = own / math.prod(step for _, step in some)
            goal = next((g for g in goals if math.isclose(g, size, rel_tol=_CLOSE if turn else _EXACT)), None)
            if goal is not None:
                places = {i for i, _ in some}
                used = tuple(f for i, f in enumerate((*numbers, *values)) if i in places)
                found[goal] = _Way(goal, used, tuple(f for i, f in enumerate(numbers) if i not in places))
    for goal in goals[1:] if turn else ():  # turn_deg * pi / 360: half of the angle
        rest = _total(tuple(numbers)) * goal / own
        if goal not in found and 0.1 <= rest <= 10 and _is_simple(rest, _CLOSE):
            found[goal] = _Way(goal, tuple(numbers), ((rest, 1),))
    for goal, way in () if turn else _odd_ways(numbers, own, goals):
        if goal not in found or len(way.used) > len(found[goal].used):
            found[goal] = way
    for size in {size for u in others for size in (u.size, u.home)} - set(found):  # 31.42 * d_cm is in mm
        for i, (n, p) in enumerate(() if q.mixed else numbers):
            step = (own / size) ** p
            if abs(p) == 1 and _is_merged(n, step) and _is_metric(step) and _has_shape(n, step) and not _has_shape(n):
                found[size] = _Way(size, ((n, p),), (*numbers[:i], (n / step, p), *numbers[i + 1 :]))
    return list(found.values())


def _odd_ways(numbers: list[tuple[float, float]], own: float, goals: list[float]) -> Iterator[tuple[float, _Way]]:
    """The units that a formula reaches by numbers of three and more digits that are no steps of their own, such as
    0.4536 * 9.81 from lb to N or 224.8 / 22.48 from kN to 10 lbf: together with round ones they make the step, and
    nobody hits it by chance."""
    odd, others = [f for f in numbers if _digits(f[0]) > 2], [f for f in numbers if _digits(f[0]) < 3]
    if not odd or len(numbers) < 2 or len(others) > _MOST_LINKS:
        return
    for count in range(min(len(others), 3) + 1):
        for left in combinations(range(len(others)), count):
            used = (*odd, *(f for i, f in enumerate(others) if i not in left))
            for goal in goals:
                if len(used) > 1 and math.isclose(_total(used), own / goal, rel_tol=_CLOSE / 3):
                    yield goal, _Way(goal, used, tuple(others[i] for i in left))


def _explains(*ways: _Way) -> int:
    """How well units explain the numbers of a formula: by those that convert. width_inch * 25.4 / 10 / 1.5 is in cm
    with a safety factor, and not in mm with 15 pieces."""
    return sum(len(way.used) for way in ways)


def _reject_odd(q: Quantity, every: bool = False) -> None:
    """StepError when a step such as 25.4 or 4.448 stays behind as a plain factor. It converts something, but not `q`
    into the unit of the other side. `every`: any odd number can be such a step, because a value without a unit takes
    part."""
    assert q.unit is not None
    steps = _steps(q.unit.powers, q.unit.symbols, False)
    odd = next((f for f in q.factors if _is_odd(f[0]) and (every or _step_for(*f, steps) is not None)), None)
    if odd is not None:
        raise StepError(
            f"{_as_written((odd,))} looks like a conversion that does not end in the unit of the other side",
            "leave all conversions out; as a plain factor, make it a variable",
        )


def _way_to(ways: list[_Way], unit: Unit) -> _Way | None:
    return next((way for way in ways if _same_size(way.size, unit.size)), None)


def _pieces_or_step(pieces: float, q: Quantity, other: Quantity, unit: Unit) -> StepError:
    assert q.unit is not None and other.unit is not None
    way = "divide the other side by it" if _same_size(q.unit.size, other.unit.size) else _in_unit_of(q.unit, other)
    return StepError(
        f"{pieces:.6g} can be a number of pieces or the step from {_text(q.unit)} to {_text(_own(unit))}",
        f"to convert, leave it out; for pieces, {way}",
    )


def _in_unit_of(unit: Unit, other: Quantity) -> str:
    """How to write that nothing is left to convert, so that a number is a plain factor."""
    return f"end the name in _{_text(unit)}" if _is_asked(other.n) else f"write the limit in {_text(unit)}"


def _reject_tens(q: Quantity, way: _Way, other: Quantity, limit: bool) -> None:
    """StepError when nothing but tens converts lengths: ten holes in a row or ten rows of ten are just as common. Not
    so a ten for each length of a product, or a single ten beside another name, when no `limit` is written with its
    unit."""
    assert q.unit is not None
    if not way.used or not all(_is_ten(n) for n, _ in way.used):
        return
    tens = sum(abs(p) for _, p in way.used)
    lengths = sum(p for symbol, p in q.unit.symbols if kind_of_word(symbol) == _LENGTH)
    single = tens == 1 and not (limit and q.unit.powers == _LENGTH)
    if not single and not (tens == lengths and (tens == 3 or not limit)):
        raise _pieces_or_step(10, q, other, _unit_of(q.unit, way.size))


def _reject_share(q: Quantity, way: _Way) -> None:
    """StepError when / 100 can belong to a percentage that does not say so: area_mm2 * fill / 100 <= 5cm2, with a fill
    of 75."""
    assert q.unit is not None
    hundred = [f for f in way.used if _same_size(f[0] ** f[1], 0.01)]
    another = any(_same_size(n**p, 0.01) for n, p in way.left)
    if hundred and not another and any(p > 0 and n <= 200 for n, p in q.counts):
        raise StepError(
            f"{_as_written((hundred[0],))} can belong to a percentage or be the step from {_text(q.unit)} to "
            f"{_text(_unit_of(q.unit, way.size))}",
            "to convert, leave it out; for a percentage, end its name in _pct",
        )


def _is_ten(step: float) -> bool:
    return _same_size(max(step, 1 / step), 10)


def _reject_third(q: Quantity, ways: list[_Way], other: Quantity) -> None:
    """StepError when the formula converts `q` into a unit that the `other` side does not have. That unit lies on the
    way to the other one (time_s / 60 <= 5h), or is the standard one beside a name (minutes * 60 + hours). time_s * 1000
    beside 2h is the time of a thousand layers, not milliseconds."""
    assert q.unit is not None and other.unit is not None
    own, there = q.unit.size, other.unit
    for way in sorted(ways, key=lambda way: -len(way.used)):
        if not way.used or any(_same_size(way.size, size) for size in (own, there.size, there.home)):
            continue
        standard = other.named and _same_size(way.size, _standard_size(q.unit.powers))
        if not standard and (way.size > own) != (there.size > own):
            continue
        if not other.named and len(way.used) == 1 and _is_ten(way.used[0][0]):
            continue  # length_mm / 10 >= 1in: ten holes, not centimetres
        side = "the name asks for" if _is_asked(other.n) else "the other side is in"
        raise StepError(
            f"{_as_written(way.used)} converts {_text(q.unit)} to {_text(_unit_of(q.unit, way.size))}, but {side} "
            f"{_text(_own(there))}",
            "to convert, leave it out; as a plain factor, make it a variable",
        )


def _reject_part(q: Quantity, other: Unit) -> None:
    """StepError when a conversion of one part of a sum decides about its unit: load_a_kn * 1000 + load_b_kn <=
    1500N."""
    assert q.unit is not None
    own = q.unit.size
    for way in _ways(replace(q, factors=q.part, counts=()), other) if q.part else []:
        meets = any(_same_size(way.size, size) for size in (other.size, other.home, _standard_size(q.unit.powers)))
        if way.used and not _same_size(way.size, own) and (meets or (way.size > own) == (other.size > own)):
            raise StepError(
                f"{_as_written(way.used)} converts one part of a sum from {_text(q.unit)} to "
                f"{_text(_unit_of(q.unit, way.size))} and the other part stays as it is",
                "convert every part, or none of them",
            )


def _is_merged(factor: float, step: float) -> bool:
    """Whether a factor can be a step between units with another number in it. It can when it is closer to the step than
    to 1, as 2500 is 2.5 * 1000, or an odd number that leaves a round one, as 2.06843 is 0.3 * 6.894757 (kPa/psi)."""
    if not 0 < factor < math.inf:
        return False
    if abs(math.log(factor / step)) < abs(math.log(factor)) - _EXACT:
        return True
    odd = not _is_whole(max(step, 1 / step)) and not _is_simple(factor)
    return odd and _is_simple(factor / step, 1e-5)


def _rest(factor: float, step: float) -> float:
    """What a factor holds beside the step between two units. People round odd steps: 8.9 is 2 * 4.448 (N/lbf) and 6.6
    is 3 * 2.2 (lb/kg)."""
    rest = factor / step
    times = max(rest, 1 / rest)
    if times > 10.5 or _is_whole(max(step, 1 / step)) or not _is_whole(times, 3e-3):
        return round(rest, 2) if _is_whole(100 * rest, 1e-5) else rest  # 0.3, not 0.300001
    return round(times) if rest > 1 else 1 / round(times)


def _leaves_round(factor: float, step: float) -> bool:
    return _is_simple(_rest(factor, step), 1e-5)


def _is_count(factor: float, step: float) -> bool:
    """Whether a factor that can hold the step is as likely a number of pieces or a share. 20 and 0.15 are, but 17.78
    has the decimals of the step: it is 7 * 2.54."""
    if not _is_simple(factor):
        return False
    return step < 1 or _is_whole(step) or _is_whole(max(factor, 1 / factor)) or not _leaves_round(factor, step)


def _reject_unclear(a: Quantity, b: Quantity) -> None:
    """StepError when the numbers beside the name `a` can hold a conversion merged with another number, or not. `b` is
    another name or a value with a written unit. A conversion that stands clear (`_ways`) has been dealt with before."""
    if b.named and b.factors and not a.factors:
        a, b = b, a
    assert a.unit is not None and b.unit is not None
    own, there, home = a.unit.size, b.unit.size, b.unit.home
    if _same_size(own, there):
        return
    # 2 * pi * radius_cm: pi is no step between units, so only the 2 is asked; but 1.27 is 4 / pi and half of 2.54
    steps = (own / there, own / home, there / own, home / own)
    mine, beside = (
        tuple(f for f in q.factors if not (_has_shape(f[0]) and not any(_leaves_round(f[0], step) for step in steps)))
        for q in (a, replace(b, factors=b.factors if b.named else ()))
    )
    factor = _total(mine) / _total(beside)
    root = min((abs(p) for _, p in (*mine, *beside)), default=1)
    if root != 1:  # sqrt(99 * face_cm2): 99 areas, and not nearly the 10 from cm to mm
        factor, own, there, home = (x ** (1 / root) for x in (factor, own, there, home))
    if a.literal or b.literal:
        # Where units are written, a small whole number counts pieces. Only a name in another than the standard unit had
        # to be converted by hand beside a limit, and there its half or double is as likely: radius_cm * 20 is 2 * 10.
        rest = factor * home / own
        half = 0.2 <= rest <= 5 and (_is_whole(2 * rest) or _is_whole(1 / rest))
        pieces = b.named or (_is_count(factor, own / home) and not half)
        units_of_limit = ((b.unit, _is_count(factor, own / there)), (replace(b.unit, size=home), pieces))
        found = [unit for unit, clear in units_of_limit if _is_merged(factor, own / unit.size) and not clear]
        if found:
            unit = next((unit for unit in found if _leaves_round(factor, own / unit.size)), found[0])
            left = _rest(factor, own / unit.size)
            left_over = "" if _same_size(left, 1) else f" ({_shown(left)})"
            raise StepError(
                f"{_as_written(mine)} can be a plain factor or hold the step from {_text(a.unit)} to "
                f"{_text(_own(unit))}",
                f"to convert, leave the step out{left_over}; as a plain factor, {_in_unit_of(a.unit, b)}",
            )
        return
    # Recipes without a written unit were plain numbers, so whoever wrote them had to convert by hand. Only a factor
    # that leaves no round number beside the step is none: 4 screws beside 4.448 N/lbf (but 25 stands for 25.4).
    step = own / there
    rest = factor / step
    whole = _is_whole(max(factor, 1 / factor)) and not _is_simple(rest)  # 40 loads, though 40 is about 9 * 4.448
    count = _is_simple(factor) and (whole or not _leaves_round(factor, step))
    if _is_merged(factor, step) and not (count and abs(rest - 1) > 0.03):
        left = _rest(factor, step)
        apart = f"it as one number, {_shown(step)}" if _same_size(left, 1) else f"{_shown(step)} {_shown(left)}"
        raise StepError(
            f"{_as_written(mine)} can be a plain factor or hold the step from {_text(a.unit)} to {_text(b.unit)}",
            f"to convert, write {apart}; as a plain factor, {_shown(step)} {_shown(factor)}",
        )
    if a.unit.powers == _LENGTH and any(_same_size(max(step, 1 / step), metric) for metric in (1e3, 1e6)):
        _reject_rate(*((a, b) if own > there else (b, a)))


def _reject_rate(long: Quantity, short: Quantity) -> None:
    """StepError for `bow_mm <= 3 * span_m` and slope * span_m: 3 mm on each metre are as likely as three times the
    span."""
    assert long.unit is not None and short.unit is not None
    factor = _total(long.factors)
    # a smaller one is a strain: alpha * dt
    if any(p == 1 for _, p in long.counts) and factor * _total(long.counts) >= 0.01:
        big, small = _text(long.unit), _text(short.unit)
        raise StepError(
            f"a variable without a unit can be a plain factor or a rate in {small}/{big}",
            f"for the rate, end its name in _{small}_per_{big}; as a plain factor, write "
            f"{_shown(long.unit.size / short.unit.size)}",
        )
    if long.factors and all(p == 1 for _, p in long.factors) and factor >= 0.01:
        n, big, small = f"{factor:.6g}", _text(long.unit), _text(short.unit)
        raise StepError(
            f"{n} can be a plain factor or {n} {small} per {big}",
            f"as a plain factor, write {_shown(long.unit.size / short.unit.size)} * {n}; for {n} {small} per {big}, "
            f"* {n}{small}/1{big}",
        )


def _shown(factor: float) -> str:
    """A factor as it can stand behind a value: "* 2500", "/ 1800"."""
    inverse = 1 / factor
    if factor < 1 and (_is_whole(inverse) or inverse > 100):
        return f"/ {inverse:.6g}"
    return f"* {factor:.6g}"


def _as_written(factors: Factors) -> str:
    """The factors of a formula as they stand in it: "* 3.14159 / 180"."""
    return " ".join(f"{'*' if p > 0 else '/'} {n ** abs(p):.6g}" for n, p in factors)


def _reject_converted(number: Quantity, limit: Unit) -> None:
    """StepError when a number without a unit has been converted by hand into the unit of the limit beside it. It counts
    in the standard unit there, so `a * b * c / 1000 <= 500ml` would compare 600 (ml) with 500000 mm3."""
    step = limit.home / limit.size
    # / 4000 is / 4 / 1000, but 0.00124 is a density
    divided = [1 / n for n, p in number.factors if p == -1 and _is_whole(n)]
    merged = any(_is_merged(f, step) and not _is_simple(f) and _is_simple(f / step) for f in divided)
    home = replace(limit, size=limit.home)
    ways = [way for way in _ways(replace(number, unit=home), limit) if way.used]
    if not ways:  # t / 3600 + extra
        ways = [way for way in _ways(replace(number, unit=home, factors=number.part, counts=()), limit) if way.used]
        ways = [way for way in ways if not all(_is_ten(n) for n, _ in way.used)]
    converted = not _same_size(step, 1) and (merged or _way_to(ways, limit) is not None)
    if converted or (limit.powers == _ANGLE and any(not _same_size(way.size, limit.home) for way in ways)):
        numbers = _as_written(number.factors or number.part)
        raise StepError(
            f"a number without a unit counts in {_text(limit)} here, and {numbers} looks like a conversion",
            f"to convert, leave it out; as a plain factor, write the limit in {_text(limit)}",
        )


def _is_scaled(q: Quantity, ways: list[_Way]) -> bool:
    """Whether written numbers bring a quotient of one kind into percent (load_n / limit_kn / 10), into millionths
    (stress_mpa / e_gpa * 1000) or into mm on each metre (drop_um / 1000 / span_m). A hundred alone makes percent of a
    pure number."""
    for way in ways:
        used = [n**p for n, p in way.used]
        if not used or all(_same_size(x, 100) for x in used):
            continue
        millionths = _same_size(way.size, 1e-6) and any(_same_size(max(x, 1 / x), 1000) for x in used)
        if millionths or _same_size(way.size, 0.01) or (_is_slope(q) and _same_size(way.size, 1e-3)):
            return True
    return False


def _is_slope(q: Quantity) -> bool:
    """Whether a quotient is one length by another."""
    assert q.unit is not None
    kinds = {p: kind_of_word(symbol) for symbol, p in q.unit.symbols}
    return len(q.unit.symbols) == 2 and kinds == {1: _LENGTH, -1: _LENGTH}


def _reject_slope(q: Quantity, ways: list[_Way]) -> None:
    """StepError for bow_mm / span_m beside a plain number: 6 mm on each metre are as likely as the pure number 0.006.
    So is bow_mm / (span_cm / 100), while 100 * bow_mm / span_m is a percentage."""
    assert q.unit is not None
    if not _is_slope(q):
        return
    hundred = any(_same_size(n**p, 100) for n, p in q.factors)
    if any(size <= _FLAT for size in ([way.size for way in ways if way.used] if hundred else [q.unit.size])):
        top, bottom = (symbol for symbol, _ in sorted(q.unit.symbols, key=lambda item: -item[1]))
        bottom = "m" if hundred else bottom
        raise StepError(
            f"{top}/{bottom} can be a rate or a pure number",
            f"for the rate, write the limit like 3{top}/1{bottom} or end its name in _{top}_per_{bottom}; for a pure number, "
            "bring both into one unit",
        )


def _pure_number(q: Quantity, size: float = 1.0, share: bool = False) -> Any:
    """The number of `q` in units of SI size `size` (1: a pure number, radians); a conversion by hand is not repeated.
    `share`: what stands beside it says that it is no rate."""
    assert q.unit is not None
    if q.named:
        q = at_home(q) if q.unit.powers else q
        assert q.unit is not None
        wanted = replace(q.unit, size=size, home=size, symbols=(("rad", 1),) if q.unit.powers == _ANGLE else ())
        ways = _ways(q, wanted)
        if _way_to(ways, wanted) is not None:
            return q.n
        if not (q.unit.powers or q.literal or share):
            if _is_scaled(q, ways):
                return q.n
            _reject_slope(q, ways)
            hundred = next((f for f in q.factors if _same_size(f[0] ** f[1], 100)), None)
            if hundred is not None:  # 100 * mass_kg / limit_g is a percentage
                rest = replace(q, factors=tuple(f for f in q.factors if f is not hundred))
                return _pure_number(rest, share=True)
        _reject_unclear(q, Quantity(0, wanted, named=True))
        _reject_odd(q, every=q.open and not q.literal)
    return _convert(q.n, q.unit.size, size)


# ---------------------------------------------------------------------------------------------------------------
# sums and comparisons


def align(a: Any, b: Any, op: str = "") -> tuple[Any, Any, Quantity]:
    """The two numbers of a sum ("+", "-") or a comparison ("") in one unit, and the quantity (without its number) that
    describes them. KindError when the kinds differ, StepError when the formula has two readings."""
    if not isinstance(b, Quantity) and isinstance(a, Quantity):
        a = _as_ratio(a)
        if op == "+":
            _reject_whole(b, a)
    elif not isinstance(a, Quantity) and isinstance(b, Quantity):
        b = _as_ratio(b)
        if op:
            _reject_whole(a, b)
    # box_h + 5 is still a height or a time
    if not isinstance(b, Quantity) and isinstance(a, Quantity) and a.unit is None:
        return a.n, b, replace(a, n=None, guesses=tuple(_after_sum(u, b, op, True) for u in a.guesses))
    if not isinstance(a, Quantity) and isinstance(b, Quantity) and b.unit is None:
        return a, b.n, replace(b, n=None, guesses=tuple(_after_sum(u, a, op, False) for u in b.guesses))
    a, b, meanings = _read_endings(*(x if isinstance(x, Quantity) else Quantity(x) for x in (a, b)), op)
    if a.unit is None and not a.guesses:
        b = _as_ratio(b)
    elif b.unit is None and not b.guesses:
        a = _as_ratio(a)
    kind = _common(a, b)
    # two heights stay one, but nothing is left of box_h + box_w
    guesses = [u for u in a.guesses if any(_are_alike(u, v) for v in b.guesses) and not (op and u.powers == _WARMTH)]
    kind = replace(kind, guesses=(*guesses, *_warm_guesses(a, b, op)))
    if a.unit is None and b.unit is None:
        if a.guesses and b.guesses:
            return a.n, b.n, _keep_numbers(kind, a, b, next(iter(kind.guesses), None))
        if not a.guesses and not b.guesses:
            return a.n, b.n, _keep_numbers(replace(kind, open=True), a, b, None)
        guesses = [_after_sum(u, b.n, op, True) for u in a.guesses] + [_after_sum(u, a.n, op, False) for u in b.guesses]
        known = a if a.guesses else b  # minutes * 60 + extra: the extra counts in seconds, too
        kind = replace(kind, factors=known.factors, counts=known.counts, part=known.part)
        return a.n, b.n, replace(kind, guesses=tuple(guesses), open=True)
    if a.unit is None or b.unit is None:
        return _beside(a, b, kind, op)
    if _one_kind(a.unit, b.unit):
        na, nb, unit = _in_one_unit(a, b, op)
        if not _same_size(unit.size, a.unit.size):
            # part_lb / 4cm3 counts in 1/mm3 now, so what lb adds to it is lb/mm3
            kind = replace(
                kind, guesses=tuple(_times(_times(u, a.unit, -1), unit) for u in kind.guesses if unit.zero is None)
            )
        elif _same_size(a.unit.size, b.unit.size):  # else the numbers of the formula have done their work
            kind = _keep_numbers(kind, a, b, a.unit)
        if meanings:
            return na, nb, replace(kind, unit=None, guesses=meanings)
        return na, nb, replace(kind, unit=unit)
    if a.unit == _RADIAN:  # radians(...) is a pure number beside a length
        return align(Quantity(a.n), b, op)
    if b.unit == _RADIAN:
        return align(a, Quantity(b.n), op)
    x, y = _without_angle(a, b.unit), _without_angle(b, a.unit)
    if x is not None or y is not None:
        try:
            return align(x or a, y or b, op)
        except StepError:  # stroke_mm * speed_rpm / 30 is in mm/s, though 30 can also be a number of pieces
            if a.literal or b.literal:
                raise
    if _bare(a, b):
        if a.open is not b.open:  # load_n + extra * area_mm2: whatever the extra is, the sum is in N
            a, b = (replace(q, n=q.number, unit=None, guesses=()) if q.open else q for q in (a, b))
            return _beside(a, b, _common(a, b), op)
        return a.number, b.number, _keep_numbers(Quantity(None, open=True), a, b, None)
    raise KindError(a, b)


def _reject_whole(n: Any, share: Quantity) -> None:
    """StepError for 1 + shrink_pct: the whole is 100 there, and 1 is one percent more."""
    unit = share.unit
    if not _is_scalar(n) or n != 1 or unit is None or unit.powers or _same_size(unit.home, 1):
        return
    if _own_ratio(unit, share.literal):
        whole, text = f"{1 / unit.home:.6g}", _text(unit)
        raise StepError(
            f"1 beside a value in {text} can be the whole or one {text}",
            f"for the whole, write {whole} instead of 1 or divide the value by {whole}; for one {text}, write 1{text}",
        )


_TURNS = {"rpm": "min", "rps": "s"}


def _without_angle(q: Quantity, other: Unit) -> Quantity | None:
    """`q` without its angle, when that makes it the kind of the `other` side. spindle_rpm * pitch_mm is a feed, because
    what is so long for each turn counts turns, and radius_mm * sweep_deg * pi / 180 an arc, because its numbers make
    radians. None for a frequency, and for a torque times a speed or a radius times degrees, which ask for a conversion
    that nobody wrote."""
    for unit in (q.unit, *(u for u in q.guesses if u.trust is Trust.KIND)):
        if unit is None or not any(base == "A" for base, _ in unit.powers):
            continue
        symbols = ((unit.text, 1),) if unit.text in _TURNS else unit.symbols
        turns = {symbol: p for symbol, p in symbols if symbol in _TURNS}
        angles = {symbol: p for symbol, p in symbols if kind_of_word(symbol) == _ANGLE}
        rest = tuple(item for item in symbols if item[0] not in turns and item[0] not in angles)
        if _add_powers(unit.powers, (("A", sum(turns.values()) or sum(angles.values())),), -1) != other.powers:
            continue
        if turns and "M" not in dict(other.powers) and not len(symbols) == len(other.symbols) == 1:
            size = (2 * math.pi) ** sum(turns.values())
            named = _add_powers(rest, _sorted({_TURNS[symbol]: -p for symbol, p in turns.items()}))
            return replace(
                q, unit=Unit(other.powers, unit.size / size, unit.home / size, named, trust=unit.trust), guesses=()
            )
        if angles and q.named:
            size = unit.size / math.prod(_named_unit(symbol).size ** p for symbol, p in angles.items())
            plain = Unit(other.powers, size, size, rest, trust=unit.trust)
            ways = _ways(replace(q, unit=unit, guesses=()), replace(plain, powers=unit.powers))
            way = _way_to(ways, plain)
            if way is not None and way.used:
                return replace(q, unit=plain, guesses=(), factors=way.left, counts=())
    return None


def _common(a: Quantity, b: Quantity) -> Quantity:
    """What a sum keeps of its two sides, whatever their units are."""
    return Quantity(
        None,
        named=a.named or b.named,
        literal=a.literal or b.literal,
        open=a.open or b.open,
        partial=a.partial or b.partial,
        mixed=a.mixed or b.mixed,
    )


def _are_alike(a: Unit, b: Unit) -> bool:
    """Whether two endings can mean one unit in a sum: box_h and rib_h do, but r_in is no length in inches beside
    width_inches."""
    return _one_unit(a, b) and (a.trust is Trust.WORD) == (b.trust is Trust.WORD)


def _warm_guesses(a: Quantity, b: Quantity, op: str) -> list[Unit]:
    """What tg_c - margin_c and tg_c - bed_c can be, although no name is sure: a temperature and a difference."""
    pairs = [(u, v) for u in a.guesses for v in b.guesses if u.powers == v.powers == _WARMTH]
    found = []
    for u, v in pairs if op else []:
        with contextlib.suppress(UnitError):
            na, nb, unit = _in_one_scale(replace(a, unit=u), replace(b, unit=v), op)
            if (na, nb) == (a.n, b.n):
                found.append(replace(unit, trust=min(u.trust, v.trust)))
    return found


def _keep_numbers(kind: Quantity, a: Quantity, b: Quantity, unit: Unit | None) -> Quantity:
    """The sum of two values in one unit with the numbers that both parts were multiplied with. (a_s + 2 * b_s) / 3600
    holds one conversion and no factor 2, a_s / 3600 + b_s / 60 / 60 is in hours, and a_kn * 1000 + b_kn * 2000 in N.
    What converts only one part is kept apart (`part`)."""
    both, mine, other = [], list(a.factors), []
    for number, p in b.factors:
        same = next((f for f in mine if _same_size(f[0] ** f[1], number**p)), None)
        if same is None:
            other.append((number, p))
        else:
            mine.remove(same)
            both.append(same)
    counts, rest = [], list(b.counts)
    for value in a.counts:
        if value in rest:
            rest.remove(value)
            counts.append(value)
    kind = replace(kind, counts=tuple(counts), part=(*a.part, *b.part))
    if unit is None and (mine or other):
        if _same_size(_total(a.factors), _total(b.factors)):
            return replace(kind, factors=((_total(a.factors), 1),))
        return replace(kind, factors=tuple(both), part=(*kind.part, *mine, *other))
    if unit is None or not (mine or other):
        return replace(kind, factors=tuple(both))
    x, y = (max(_ways(Quantity(None, unit, factors=q.factors)), key=_explains) for q in (a, b))
    if _same_size(x.size, y.size):
        converted = not _same_size(x.size, unit.size)
        return replace(kind, factors=((unit.size / x.size, 1),) if converted else tuple(both))
    part = list(kind.part)
    for way, second in ((x, b), (y, a)):
        step = unit.size / way.size
        times = max(step, 1 / step)
        if _is_merged(_total(second.factors), step) and _leaves_round(_total(second.factors), step):
            return replace(kind, factors=((step, 1),))
        if times > 100 or not _is_whole(times):  # sixty parts and one more, but nobody counts 3600 or 25.4 of them
            part += way.used
    return replace(kind, factors=tuple(both), part=tuple(part))


def _read_endings(a: Quantity, b: Quantity, op: str = "") -> tuple[Quantity, Quantity, tuple[Unit, ...]]:
    """The two sides with the units that the endings of their names mean beside each other, and the units of their sum
    when they mean several (a_n_m + b_n_cm)."""

    def readings(q: Quantity) -> tuple[Unit, ...]:
        found = q.guesses if q.unit is None or (q.partial and q.guesses) else (q.unit, *q.guesses)
        return tuple(sorted(found, key=lambda unit: -unit.trust))

    sure, possible, fit = [], [], False
    alike = a.unit is b.unit is None or (a.unit is not None and b.unit is not None and _one_unit(a.unit, b.unit))
    for u in readings(a):
        for v in readings(b):
            if not _one_kind(u, v):
                continue
            if u.trust is v.trust is Trust.SURE:
                return a, b, ()
            if Trust.SURE not in (u.trust, v.trust) and _one_unit(u, v) and alike:
                fit |= min(u.trust, v.trust) is Trust.KIND  # two heights: whatever they are in, the numbers fit
                continue
            x, y = replace(a, unit=u, guesses=(), partial=False), replace(b, unit=v, guesses=(), partial=False)
            if Trust.SURE in (u.trust, v.trust):
                if sure and min(u.trust, v.trust) < Trust.KIND:
                    continue
                if _is_meant(x, y, op, True) if v.trust is Trust.SURE else _is_meant(y, x, op, False):
                    sure.append(
                        (replace(x, unit=replace(u, trust=Trust.SURE)), replace(y, unit=replace(v, trust=Trust.SURE)))
                    )
            elif u.trust is v.trust is Trust.KIND:
                possible.append((x, y))
    found = sure or ([] if fit else possible)
    sums = [_in_one_unit(x, y) for x, y in found] if len(found) > 1 else []
    if len({some[:2] for some in sums}) > 1:  # torque_n_m, limit_n_mm: N*m or N/m
        meanings = " or ".join(_text(x.unit) for x, _ in found if x.unit is not None)
        raise StepError(f"the ending of the first name can mean {meanings}", "write both values in one unit")
    meant = tuple(replace(unit, trust=Trust.KIND) for *_, unit in sums)
    return (*found[0], meant) if found else (a, b, ())


def _is_meant(name: Quantity, other: Quantity, op: str, first: bool) -> bool:
    """Whether the ending of `name`, given as its unit, is a unit beside `other`, a value of that kind; False: `name` is
    a plain number. StepError when it can be both and the answers differ. `first`: the name stands before the sign."""
    unit, there = name.unit, other.unit
    assert unit is not None and there is not None
    if unit.trust is Trust.KIND or not unit.symbols:  # rise_c / limit_k is a number in any case
        return True
    if _same_either_way(name, other, op, first):
        return unit.powers == _WARMTH  # top_degc - ambient_c is known to be a difference
    word = unit.symbols[0][0]
    itself = there.text and not other.named and unit.symbols == ((word, 1),) and _one_unit(unit, there)  # tank_l, 3l
    if name.alone and word not in WORDS and (unit.trust is Trust.LIKELY or itself):
        return True
    plain = unit.trust is Trust.UNCLEAR and not name.alone and unit.powers != _WARMTH  # 2 * tg_c is no height
    if not itself and (unit.trust is Trust.WORD or plain):
        return False
    if len(unit.symbols) > 1:
        raise StepError(
            f"a product of these names can be in {_text(unit)} or a plain number",
            f"write the values with their units, such as '2 {word}'",
        )
    meaning = f"often means {WORDS[word]}" if word in WORDS else f"can be in {_text(unit)} or a plain number"
    plainly = (
        f"end it in _{_text(there)}" if _text(there).replace("_", "").isalnum() else "choose a name without a unit"
    )
    advice = f"for a plain number, {plainly}; else write its value with the unit, such as '2 {_text(unit)}'"
    if _is_asked(name.n):  # an output
        by_hand = "" if unit.zero is not None else f" ({_shown(there.size / unit.size)})"
        advice = f"for {_text(unit)}, convert it by hand{by_hand}; for a plain number, choose another name"
    raise StepError(f"a name that ends in _{word} {meaning}", advice)


def _same_either_way(name: Quantity, other: Quantity, op: str, first: bool) -> bool:
    """Whether the two numbers are the same for a value in the unit of its ending and for a plain number."""
    warm = name.unit is not None and name.unit.powers == _WARMTH
    if not warm:  # the size of a value in K tells what it is
        name, other = replace(name, n=1.0), replace(other, n=1.0)
    try:
        meant = _in_one_unit(name, other, op) if first else _in_one_unit(other, name, op)[:2][::-1]
    except StepError:
        if warm:
            raise
        return False
    except KindError:
        return False
    pairs = ((name.n, meant[0]), (_beside_number(other).n, meant[1]))
    return all(n == m or (_is_asked(n) and _is_asked(m)) for n, m in pairs)


def _is_asked(n: Any) -> bool:
    """Whether nobody knows the number yet: that of the output or parameter that a formula is for."""
    return isinstance(n, float) and math.isnan(n)


def _beside_number(q: Quantity) -> Quantity:
    """A value with a unit as it counts beside a number without one: 5cm are 50, 350K are 76.85 and 20K a difference."""
    if q.unit is not None and q.unit.zero == 0 and not q.unit.kind and not q.named and abs(q.n) < _LEAST_KELVINS:
        return replace(q, unit=_DIFFERENCE)
    return at_home(q)


def _in_one_unit(a: Quantity, b: Quantity, op: str = "") -> tuple[Any, Any, Unit]:
    assert a.unit is not None
    return _in_one_scale(a, b, op) if a.unit.powers == _WARMTH else _in_one_size(a, b)


def _in_one_size(a: Quantity, b: Quantity) -> tuple[Any, Any, Unit]:
    """Two quantities of one kind as numbers in one unit: as they stand where a conversion by hand has brought them
    together, else in the unit of the name (of the first of two names; of two literals: the standard unit)."""
    if a.unit is not None and not a.unit.powers:
        a, b = _in_percent(a, b), _in_percent(b, a)
    if not a.named and not b.named:
        a, b = at_home(a), at_home(b)
        assert a.unit is not None and b.unit is not None
        return a.n, _convert(b.n, b.unit.size, a.unit.size), a.unit
    if not a.named:
        nb, na, unit = _in_one_size(b, a)
        return na, nb, unit
    return _names_in_one_size(at_home(a), at_home(b)) if b.named else _limit_in_one_size(a, b)


def _in_percent(q: Quantity, other: Quantity) -> Quantity:
    """100 * mass_g / 0.5kg beside a percentage is one, too."""
    assert q.unit is not None and other.unit is not None
    hundred = next((f for f in q.factors if _same_size(f[0] ** f[1], 100)), None)
    if hundred is None or not _same_size(other.unit.size, 0.01) or "pct" in dict(q.unit.symbols):
        return q
    factors = list(q.factors)
    factors.remove(hundred)
    share = _pure_number(replace(q, factors=tuple(factors)), share=True)
    return replace(q, n=share, unit=_named_unit("pct"), factors=(), counts=(), part=())


def _names_in_one_size(a: Quantity, b: Quantity) -> tuple[Any, Any, Unit]:
    assert a.unit is not None and b.unit is not None
    if _same_size(a.unit.size, b.unit.size):
        return a.n, b.n, a.unit
    _reject_part(a, b.unit)
    _reject_part(b, a.unit)
    # mass_g / 1000 and limit_lb * 0.4536 have met in kg
    both = [(a, b.unit, _ways(a, b.unit)), (b, a.unit, _ways(b, a.unit))]
    met = [(x, y) for x in both[0][2] for y in both[1][2] if _same_size(x.size, y.size)]
    if met:
        pair = max(met, key=lambda pair: _explains(*pair))
        for q, way, other in zip((a, b), pair, (b, a)):
            _reject_tens(q, way, other, limit=a.literal or b.literal)
        known = next((u for u in (a.unit, b.unit) if _same_size(u.size, pair[0].size)), None)
        return a.n, b.n, known or _unit_of(a.unit, pair[0].size)
    for (q, _, ways), other in zip(both, (b, a)):
        _reject_third(q, ways, other)
    _reject_unclear(a, b)
    for q in (a, b):
        _reject_odd(q)
    return a.n, _convert(b.n, b.unit.size, a.unit.size), a.unit


def _limit_in_one_size(a: Quantity, b: Quantity) -> tuple[Any, Any, Unit]:
    """A name beside a value with a written unit. The formula can have converted the name into that unit, or into the
    standard unit of its kind, in which old recipes read every limit: load_kn * 1000 <= 2kN compares two loads in N."""
    written = a.unit
    a = at_home(a)
    assert written is not None and a.unit is not None and b.unit is not None
    there, home = _own(b.unit), replace(b.unit, size=b.unit.home)
    own = a.unit
    ways = _ways(a, there, home)
    to_there, to_home = _way_to(ways, there), _way_to(ways, home)
    _reject_part(a, there)
    if to_home is not None and to_home.used and _same_size(there.size, home.size):
        _reject_tens(a, to_home, b, limit=True)
        _reject_share(a, to_home)
        _reject_odd(replace(a, factors=to_home.left))
        return a.n, b.n, there
    if to_home is not None and to_home.used and (to_there is None or _explains(to_home) > _explains(to_there)):
        _reject_tens(a, to_home, b, limit=True)
        _reject_share(a, to_home)
        if not _same_size(own.size, there.size):
            a = replace(a, unit=replace(home, trust=own.trust), factors=to_home.left, counts=())
            ways = _ways(a, there, home)
        # but l10_h * 3600 >= 2000h was only the way around limits that were read in seconds, and 6 a gear ratio
        elif len(own.symbols) > 1 or units.registered_unit(own.symbols[0][0]) is None:
            _reject_odd(replace(a, factors=to_home.left))
            return a.n, at_home(b).n, home
        elif not _is_simple(_total(a.factors)):
            raise StepError(
                f"{_as_written(to_home.used)} converts {_text(own)} to {_text(home)}, but the other side is in {_text(own)} "
                "already",
                "to convert, leave it out; as a plain factor, make it a variable",
            )
    elif to_there is not None and to_there.used and not a.mixed:
        _reject_tens(a, to_there, b, limit=True)
        _reject_share(a, to_there)
        _reject_odd(replace(a, factors=to_there.left))
        return a.n, b.n, there
    elif a.mixed:
        # wall_mm / 1000 * 5m: in metres, or a thousandth? But 10 * wall_mm * 5cm are ten of them
        by_hand = _way_to(_ways(replace(a, unit=written), there), there)
        clear = _same_size(own.size, written.size) or _same_size(own.size, there.size)
        if by_hand is not None and by_hand.used and not clear:
            raise StepError(
                f"{_as_written(a.factors)} looks like a conversion by hand, but a written unit converts by itself",
                f"to convert, leave it out; as a plain factor, write the limit in {_text(own)}",
            )
    assert a.unit is not None
    _reject_third(a, ways, b)
    _reject_unclear(a, b)
    _reject_odd(a)
    return a.n, _convert(b.n, b.unit.size, a.unit.size), a.unit


def _beside(a: Quantity, b: Quantity, kind: Quantity, op: str) -> tuple[Any, Any, Quantity]:
    """A number of unknown kind beside a value with a unit counts in that unit; a quotient of one kind is a number."""
    known, other = (a, b) if a.unit is not None else (b, a)
    assert known.unit is not None
    if known.literal and not known.named:
        _reject_converted(other, known.unit)
    if other.guesses:  # box_h + 5mm is a height
        kind = replace(kind, open=True)
    if not known.unit.powers and not _own_ratio(known.unit, known.literal):
        known = replace(known, n=known.number, unit=_RATIO, factors=(), counts=(), part=())
    own = known.unit.size
    known = _beside_number(known)
    assert known.unit is not None
    if known.unit.size != own:
        kind = replace(kind, guesses=())
    first = a.unit is not None
    unit = _after_sum(known.unit, other.n, op, first)
    # 60C + 273.15 are 333.15 K and stay so
    kind = replace(kind, unit=unit, named=kind.named or unit == _KELVIN)
    kind = replace(kind, factors=known.factors, counts=known.counts, part=known.part)
    return (known.n, b.n, kind) if first else (a.n, known.n, kind)


def _as_ratio(q: Quantity) -> Quantity:
    """The quantity beside a plain number. wall_cm / gap_mm_min is a ratio there, and beside a time that of a feed."""
    ratio = next((u for u in q.guesses if not u.powers and u.trust is Trust.KIND), None) if q.guesses else None
    if ratio is None or not (q.partial or q.unit is None):
        return q
    return replace(q, unit=ratio, guesses=(), partial=False)


def _own_ratio(unit: Unit, literal: bool = False) -> bool:
    """A percentage or a rate of one kind by name, whose limits are given in that unit (squeeze_pct >= 15, sag_mm_per_m
    <= 3, fill_pct / yield_ratio), unlike h/s and 5pct / strain_pct. `literal`: a unit was written out."""
    signs = {p > 0 for symbol, p in unit.symbols if literal or p > 0 or symbol != "ratio"}
    share = any(symbol == "pct" and p < 0 for symbol, p in unit.symbols)  # parts / fill_pct is a number of parts
    return all(_is_ratio(symbol) for symbol, _ in unit.symbols) and len(signs) < 2 and not share


@_until_units_change
def _is_ratio(symbol: str) -> bool:
    return is_unit(symbol) and not _named_unit(symbol).powers


def _bare(a: Quantity, b: Quantity) -> bool:
    """Whether two kinds are compared as plain numbers: a factor can hide a unit. Beside a written unit only a number of
    unknown kind can, and only when it is in the standard unit of the missing kind then: a height in mm makes mm3 of
    mm2, but neither ml nor grams of g/cm3 * mm2. A density makes grams of volume_mm3 / 1000, though."""
    if not (a.literal or b.literal):
        return bool(a.open or b.open or a.factors or b.factors)
    assert a.unit is not None and b.unit is not None
    if not (a.open or b.open):
        return False
    missing = _standard_size(_add_powers(b.unit.powers, a.unit.powers, -1))
    mine, there = ([way.size for way in _ways(q)] if q.named and not q.mixed else [q.unit.home] for q in (a, b))
    if not any(_same_size(size * missing, other) for size in mine for other in there):
        return False
    for number, limit in ((a, b), (b, a)):
        if limit.unit is not None and limit.literal and not limit.named:
            _reject_converted(number, limit.unit)
    return True


# ---------------------------------------------------------------------------------------------------------------
# temperatures. A name that says so (temp_k) is a temperature (kind "temperature") or a difference (rise_k: zero is
# None). A literal, limit_k and bed_c can be both (kind ""). What they meet decides, and in a sum the size of a value in
# K: 350K is a temperature and 20K a difference. A temperature minus another is a difference for sure ("span"). top_degc
# - 20C ("drop") and top_degc - 20 ("less") can also be the temperature so many degrees lower, and rise_c + 20
# ("either") a higher one.
_RISES = ("span", "drop", "less", "either")


def _on_scale(q: Quantity, scale: Unit) -> Any:
    """The number of a temperature on another scale."""
    assert q.unit is not None and q.unit.zero is not None and scale.zero is not None
    if _one_scale(q.unit, scale):
        return q.n
    return (q.n * q.unit.size + q.unit.zero - scale.zero) / scale.size


def _one_scale(a: Unit, b: Unit) -> bool:
    return (a.size, a.zero) == (b.size, b.zero)


def _is_rise(unit: Unit) -> bool:
    return unit.zero is None or unit.kind in _RISES


def _in_one_scale(a: Quantity, b: Quantity, op: str) -> tuple[Any, Any, Unit]:
    """Two temperatures or differences as numbers of one scale."""
    if op:
        return (_warm_sum if op == "+" else _warm_difference)(_settled(a, b, op, True), _settled(b, a, op, False))
    assert a.unit is not None and b.unit is not None
    for name, other in ((a, b.unit), (b, a.unit)):
        way = _way_to(_ways(name, other), other) if name.named and name.factors else None
        if way is not None and way.used and not _same_size(way.size, a.unit.size if name is a else b.unit.size):
            return a.n, b.n, other  # top_degc * 1.8 + 32 <= 140F
    if _one_scale(a.unit, b.unit):
        return a.n, b.n, a.unit
    for value, rise in ((a.unit, b.unit), (b.unit, a.unit)):
        if value.kind == "temperature" and value.zero != 0 and rise.zero is None:  # top_degc <= rise_c
            raise KindError(a, b)
    if _meets_a_rise(a, b.unit) or _meets_a_rise(b, a.unit):
        return a.n * a.unit.size, b.n * b.unit.size, _DIFFERENCE
    scale = next((q.unit for q in (a, b) if q.named and q.unit is not None and not _is_rise(q.unit)), _CELSIUS)
    return _on_scale(a, scale), _on_scale(b, scale), scale


def _meets_a_rise(value: Quantity, rise: Unit) -> bool:
    """Whether a value is a difference because the `rise` that it is compared with is one."""
    unit = value.unit
    assert unit is not None
    if not _is_rise(rise):
        return False
    if _is_rise(unit) or rise.zero is None or rise.kind == "span":
        return True
    named, asked = unit.kind == "temperature", _is_asked(value.n)
    if named and (unit.zero != 0 or value.literal):  # 350K - 160K is a temperature, too, however low
        return False
    if unit.zero != 0:
        raise _two_meanings("the limit")  # top_degc - 20C <= 71F
    if rise.kind == "either":
        return not named if asked else bool(abs(value.n) < _LEAST_KELVINS)
    if abs(value.n) < _LEAST_KELVINS or (asked and not named) or (rise.kind == "drop" and (asked or not named)):
        return True
    if named and not asked:  # temp_k >= top_degc - 5
        return False
    raise _two_meanings("the number that is taken off the temperature")


def _settled(q: Quantity, beside: Quantity, op: str, first: bool) -> Quantity:
    """A value in K in a sum, as a temperature or as a difference."""
    assert q.unit is not None and beside.unit is not None
    if q.unit.zero != 0 or q.unit.kind not in ("", "temperature"):
        return q
    named, small = q.unit.kind == "temperature", abs(q.n) < _LEAST_KELVINS
    if beside.unit.zero in (None, 0) or _is_rise(beside.unit) or (op == "-" and first):
        rise = small and not named
    elif op == "+":  # nobody adds two temperatures, except for the mean of two names
        rise = small or not named
        if beside.named and rise and not small:
            raise _two_meanings("a value in K from 200 on")
    else:
        rise = small
        if named and small:
            raise _two_meanings("a value in K below 200")
    return replace(q, unit=_DIFFERENCE if rise else replace(q.unit, kind="temperature"))


def _warm_sum(a: Quantity, b: Quantity) -> tuple[Any, Any, Unit]:
    """20C + 5K: one of the two is a temperature, the other one a difference, unless both are names."""

    def rank(unit: Unit) -> int:  # what the sum is: a temperature, a span, 20C, a difference
        return 4 if unit.kind == "temperature" else 3 if unit.kind in _RISES else 1 if unit.zero is None else 2

    assert a.unit is not None and b.unit is not None
    if rank(b.unit) > rank(a.unit):
        nb, na, unit = _warm_sum(b, a)
        return na, nb, unit
    if a.unit.kind == b.unit.kind == "temperature":
        return a.n, _on_scale(b, a.unit), a.unit
    unit = a.unit
    if not b.unit.kind and _is_rise(unit):  # (top_degc - 20C) + 5C, or 5C + (top_degc - low_degc)
        if not _one_scale(unit, b.unit):
            raise _two_meanings("one of the two")
        unit = replace(unit, kind="either")
    elif not unit.kind and b.unit.zero is None:  # 20C + rise_c
        unit = replace(unit, kind="temperature")
    return a.n, b.n if a.unit.size == b.unit.size else b.n * b.unit.size / a.unit.size, unit


def _warm_difference(a: Quantity, b: Quantity) -> tuple[Any, Any, Unit]:
    """60C - 20C is a difference, 60C - 5K a temperature."""
    ua, ub = a.unit, b.unit
    assert ua is not None and ub is not None
    unlike = not ub.kind and ua.kind in _RISES and not _one_scale(ua, ub)  # (50F + (a_f - b_f)) - 20C
    if unlike or (ub.kind == "either" and not _is_rise(ua)):  # top_degc - (rise_c + 20)
        raise _two_meanings("the second value")
    if _is_rise(ub) or (not ub.kind and _is_rise(ua)):
        if _is_rise(ua):
            unit = _DIFFERENCE if ua.zero is None else replace(_SPAN, zero=ua.zero, kind=ua.kind)
            return a.n * ua.size, b.n * ub.size, unit
        return a.n, b.n * ub.size / ua.size, replace(ua, kind="temperature")
    if ua.zero is None:  # rise_c - top_degc
        raise KindError(a, b)
    if ub.zero == 0:  # nobody writes top_degc - 300K for a temperature
        return _on_scale(a, _KELVIN), b.n, _DIFFERENCE
    kind = "span" if ub.kind == "temperature" else "drop"
    if _one_scale(ua, ub):
        if a.named or b.named or ua.zero == _ZERO_C:
            return a.n, b.n, _span(ua, kind)
        return a.n * ua.size, b.n * ub.size, _DIFFERENCE  # 212F - 32F
    if not ub.kind and ub.size != 1:
        raise _two_meanings("a value in F")
    unit = _span(_CELSIUS, kind) if ub.zero == _ZERO_C else _DIFFERENCE
    return _on_scale(a, _CELSIUS), _on_scale(b, _CELSIUS), unit


def _two_meanings(what: str) -> StepError:
    advice = "write it in C as a temperature, in K as a difference"
    return StepError(f"{what} can be a temperature or a difference", advice)


def _span(unit: Unit, kind: str) -> Unit:
    return replace(_SPAN if _one_scale(unit, _SPAN) else unit, kind=kind)


def _after_sum(unit: Unit, other: Any, op: str, first: bool) -> Unit:
    """The unit of a sum with a number that has none; `first`: the value with the unit stands first. It is the same
    unit, but a temperature minus a number can be a difference, and 273.15 converts by hand between C and K."""
    if not op or unit.powers != _WARMTH:
        return unit
    if unit.zero is None:
        return replace(_EITHER, trust=unit.trust)
    if unit.size == 1 and unit.kind != "span" and _is_scalar(other) and (first or op == "+"):
        zero = unit.zero - (other if op == "+" else -other)
        for scale in (_CELSIUS, _KELVIN):
            if scale.zero != unit.zero and math.isclose(zero, scale.zero or 0.0, abs_tol=0.2):
                return replace(scale, trust=unit.trust)
    if op == "+" or unit.kind in _RISES:
        return unit
    return replace(_span(unit, "less" if first else "span" if unit.kind else "drop"), trust=unit.trust)


# ---------------------------------------------------------------------------------------------------------------
# products, functions


def product(a: Any, b: Any, sign: int = 1, written: Factors = ()) -> tuple[Any, Any, Quantity]:
    """The two numbers of a * b (sign 1) or a / b (sign -1) and the quantity (without its number) that describes the
    result. `written`: the numbers of the formula that make up the one without a Quantity, none if it was calculated."""
    x, y = (_small_kelvins(q) if isinstance(q, Quantity) else Quantity(q, factors=written) for q in (a, b))
    given = [isinstance(q, Quantity) for q in (a, b)]
    if sign < 0 and (x.guesses or y.guesses):  # time_hours / time_s is a ratio, but volume_mm3 / box_l an area
        p, q, _ = _read_endings(replace(x, open=True), replace(y, open=True))
        if _has_one_kind(x, p) and _has_one_kind(y, q):  # not so length_mm / x_mm_min: a feed or a minimum
            x, y = replace(p, open=x.open), replace(q, open=y.open)
    if x.unit is not None and y.unit is not None:
        x, y = _difference(x), _difference(y)
        if x.unit == _RADIAN and _more_than_an_angle(y):  # radius * radians(...) is a length
            x = replace(x, unit=_RATIO)
        elif y.unit == _RADIAN and _more_than_an_angle(x):
            y = replace(y, unit=_RATIO)
    elif not _keeps_scale(x):
        x = _difference(x)
    elif sign < 0 or not _keeps_scale(y):
        y = _difference(y)
    unknown = [q.unit is None and there for q, there in zip((x, y), given)]
    first, second = x.guesses, y.guesses
    pairs: list[tuple[Unit | None, Unit | None]] = []
    if first and second:  # nobody can tell what box_h * box_w is, but beside a pressure load_lb / face_in2 is one
        pairs = [
            (u, v) if u.trust is v.trust else (replace(u, trust=Trust.LIKELY), replace(v, trust=Trust.LIKELY))
            for u in first
            for v in second
            if Trust.KIND in (u.trust, v.trust)
        ]
        first, second = (tuple(u for u in some if u.trust is Trust.KIND) for some in (first, second))
    pairs += [(u, y.unit) for u in first if y.unit is not None or not second]
    pairs += [(x.unit, v) for v in second if x.unit is not None or not first]
    counts = [*x.counts, *((value, p * sign) for value, p in y.counts)]
    for q, other, p, there in ((x, y, 1, given[0]), (y, x, sign, given[1])):
        plain = q.unit is None and not any(u.trust is Trust.KIND for u in q.guesses)  # part_lb is no number of pieces
        if there and plain and (other.unit is not None or other.guesses) and _is_scalar(q.n) and q.n > 0:
            counts.append((float(q.n), p))
    out = Quantity(
        None,
        _joined(x.unit, y.unit, sign),
        _different(_joined(u, v, sign) for u, v in pairs),
        named=x.named or y.named,
        literal=x.literal or y.literal,
        open=x.open or y.open or any(unknown),
        partial=x.partial or y.partial or any(p.unit is None and p.guesses and q.unit for p, q in ((x, y), (y, x))),
        mixed=x.mixed or y.mixed or any(q.literal and not q.named for q in (x, y)),
        factors=(*x.factors, *((n, p * sign) for n, p in y.factors)),
        counts=tuple(counts),
        part=(*x.part, *((n, p * sign) for n, p in y.part)),
    )
    out = _settle_percent(out)
    if out.unit is not None and not out.unit.powers and out.named and out.factors and not out.guesses:
        way = _way_to(_ways(out, _RATIO), _RATIO)
        if way is not None and way.used:  # time_h * 3600 / time_s
            out = replace(out, unit=_RATIO, factors=way.left, counts=())
    return x.n, y.n, out


def _settle_percent(q: Quantity) -> Quantity:
    """The hundred beside a percentage belongs to it: mass_g * infill_pct / 100 is in g, and no number of it is a step
    between units of mass."""
    found = [unit for unit in (q.unit, *q.guesses) if unit is not None]
    factors = list(q.factors)
    while found and factors:
        power, ratio = (dict(found[0].symbols).get(symbol, 0) for symbol in ("pct", "ratio"))
        if not power or any(dict(unit.symbols).get("pct", 0) != power for unit in found):
            break
        if power * ratio < 0 and found[0].size != found[0].home:  # 5pct / strain_pct * 100 is a number in percent
            break
        sign = 1 if power > 0 else -1
        hundred = next((f for f in factors if _same_size(f[0] ** f[1], 100**-sign)), None)
        if hundred is None:
            break
        factors.remove(hundred)
        found = [_times(unit, _named_unit("pct"), -sign) for unit in found]
    if len(factors) == len(q.factors):
        return q
    unit = None if q.unit is None else found.pop(0)
    return replace(q, unit=unit, guesses=tuple(found), factors=tuple(factors))


def _small_kelvins(q: Quantity) -> Quantity:
    """3 * limit_k with a limit of 80 K is a difference, although 240 K alone would be a temperature."""
    if not any(u.zero == 0 and not u.kind for u in q.guesses) or not _is_scalar(q.n) or abs(q.n) >= _LEAST_KELVINS:
        return q
    rises = (replace(_DIFFERENCE, trust=u.trust) if u.zero == 0 and not u.kind else u for u in q.guesses)
    return replace(q, guesses=tuple(rises))


def _has_one_kind(q: Quantity, chosen: Quantity) -> bool:
    """Whether the ending of a name can mean nothing else than the `chosen` unit."""
    if chosen.unit is None or (q.unit is not None and _one_unit(q.unit, chosen.unit)):
        return True
    return all(u.trust < Trust.KIND or _one_unit(u, chosen.unit) for u in q.guesses)


def _different(found: Iterable[Unit | None]) -> tuple[Unit, ...]:
    """Each unit once. There are few, while their combinations double with every torque_n_m of a product."""
    out = {(unit.powers, f"{unit.size:.9g}", unit.trust): unit for unit in found if unit is not None}
    return tuple(out.values()) if len(out) <= _MOST_READINGS else ()


def _more_than_an_angle(q: Quantity) -> bool:
    return q.unit is not None and any(base != "A" for base, _ in q.unit.powers)


def _keeps_scale(q: Quantity) -> bool:
    """Whether a temperature times a number stays one: 0.9 * 70C and top_degc * 1.8, but 23e-6 * 50K is a difference."""
    return q.unit is None or q.unit.zero is None or q.named or _one_scale(q.unit, _CELSIUS)


def _difference(q: Quantity) -> Quantity:
    return q if q.unit is None or q.unit.zero is None else replace(q, unit=_step_unit(q.unit))


def distance(a: Any, b: Any) -> Quantity:
    """|a - b| for `within`: b is a value to meet, so a temperature is one here and no difference."""
    x, y, kind = align(a, b)
    if kind.unit is not None and kind.unit.zero is not None:
        kind = replace(kind, unit=replace(_DIFFERENCE, size=kind.unit.size))
    return replace(kind, n=abs(x - y))


def _is_scalar(n: Any) -> bool:
    return isinstance(n, (int, float)) and n != 0 and math.isfinite(n)


def _joined(a: Unit | None, b: Unit | None, sign: int) -> Unit | None:
    if b is None:
        return a
    if a is None:
        return b if sign > 0 else _times(_RATIO, b, sign)
    return _times(a, b, sign)


def power(q: Quantity, p: float) -> tuple[Any, Quantity]:
    """The number to raise and the quantity (without its number) that describes q ** p."""
    q = _difference(q)
    return q.n, replace(
        q,
        n=None,
        unit=q.unit and _raised(q.unit, p),
        guesses=tuple(_raised(unit, p) for unit in q.guesses),
        factors=tuple((n, e * p) for n, e in q.factors if 0 < abs(e * p) <= 8),
        counts=tuple((value, e * p) for value, e in q.counts if 0 < abs(e * p) <= 8),
        part=tuple((n, e * p) for n, e in q.part if 0 < abs(e * p) <= 8),
    )


def pure(x: Any) -> Any:
    """The value where a formula needs a plain number (sin, exp, log, an exponent): a quotient of one kind is a number,
    an angle counts in radians, a name gives its number, and a value with a written unit is a KindError."""
    if not isinstance(x, Quantity):
        return x
    if x.unit is None:
        return x.n
    if x.unit.powers == _ANGLE:
        return _pure_number(x)
    if x.unit.powers and x.literal and not x.open:
        raise KindError(x)
    return x.number


def radians(x: Any, convert: Callable[[Any], Any]) -> Quantity:
    """The angle in radians; `convert` turns a number without a unit, which is in degrees."""
    if isinstance(x, Quantity) and x.unit is not None and x.unit.powers == _ANGLE:
        return Quantity(_pure_number(x), _RADIAN)
    return Quantity(convert(pure(x)), _RADIAN)


def degrees(x: Any, convert: Callable[[Any], Any]) -> Quantity:
    """The angle in degrees; `convert` turns a number of radians."""
    return Quantity(convert(pure(x)), _named_unit("deg"))


# ---------------------------------------------------------------------------------------------------------------
# results and texts


def in_unit(x: Any, found: Ending) -> Any:
    """The number of `x` in the unit of the parameter or output it is for, whose name has these endings. KindError for
    another kind than that of a SURE one."""
    if not isinstance(x, Quantity):
        return x
    if x.literal and not x.named:  # 90min for t_h are 1.5: whoever writes a unit means the one in the name
        found = tuple((symbol, trust and max(trust, Trust.KIND)) for symbol, trust in found)
    return align(named(math.nan, found), x)[1]  # nobody knows the number yet


def symbol_of(x: Any) -> str:
    """The unit of a result ("mm", "nmm", "g/mm3"), or "" when the formula leaves it open: numbers without a unit were
    multiplied in, so the value can be of another kind."""
    if not isinstance(x, Quantity) or x.unit is None:
        return ""
    x = at_home(x)
    if x.open or (x.named and (x.factors or x.part)) or not (x.unit.powers or _own_ratio(x.unit)):
        return ""
    text = _text(x.unit)
    return "" if text in ("ratio", _OTHER) else text


def rate_of(x: Any) -> tuple[Any, str] | None:
    """6 and "mm/m" for bow_mm / span_m, None for anything else: beside its unit the number is no longer unclear."""
    if not isinstance(x, Quantity) or x.unit is None or x.literal or not x.alone:
        return None
    if not _is_slope(x) or x.unit.size > _FLAT:
        return None
    top, bottom = (symbol for symbol, _ in sorted(x.unit.symbols, key=lambda item: -item[1]))
    return x.n, f"{top}/{bottom}"


def key_of(q: Quantity) -> str:
    """The registered symbol of the unit that a number counts in, for the end of a key ("rhs_mm"), or ""."""
    symbol = "" if q.unit is None else _text(q.unit)
    return "" if units.registered_unit(symbol) is None else symbol


def _text(unit: Unit) -> str:
    """The home unit as a registered symbol, else composed: "g/mm3"."""
    if len(unit.symbols) == 1 and unit.symbols[0][1] == 1:
        return unit.symbols[0][0]
    if (symbol := _registered(unit)) is not None:
        return symbol
    for spelling, size in _spellings(unit.powers).items():  # cm for the root of cm2
        if unit.powers and _same_size(size, unit.home):  # mm/m is no permille
            return spelling
    top = "*".join(_spelled(s, p) for s, p in unit.symbols if p > 0)
    return "/".join([top or "1", *(_spelled(s, -p) for s, p in unit.symbols if p < 0)])


def _spelled(symbol: str, p: float) -> str:
    return symbol if p == 1 else f"{symbol}**{p:g}"


def describe(q: Quantity | None) -> str:
    """ "a length in mm", for the texts of errors."""
    unit = None if q is None else q.unit or next(iter(q.guesses), None)
    if unit is None:
        return "a number"
    name = unit.kind or next((d for d, _ in units.internal_units() if _powers_of(d) == unit.powers), "")
    if not name:
        return f"a value in {_text(unit)}"
    name = "temperature difference" if name in _RISES else name.replace("_", " ").replace("/", " per ")
    article = "an" if name[0] in "aeiou" else "a"
    return f"{article} {name}" if unit.size == 1 and name == "ratio" else f"{article} {name} in {_text(unit)}"

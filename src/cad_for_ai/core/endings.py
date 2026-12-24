"""The unit that the name of a variable ends in, and how sure that is (section 4.14).

The names of results end in the registered symbols (wall_mm, l10_h) and always mean them. The names of variables,
outputs and joints are chosen by people, who also write length_cm, limit_kn, stress_n_mm2, vc_m_min, load_kn_max,
time_hours, slope_mm_per_m or inch_to_mm, and who call a height box_h, a number of holes hole_n and a mean diameter d_m.
`ending` tells what a name can mean, and `core.quantity` decides where the variable meets another value.
"""

from __future__ import annotations

from cad_for_ai.core import units
from cad_for_ai.core.quantity import WORDS, Ending, Trust, is_unit, kind_of_word

__all__ = ["ending"]

# Words that make a unit of a short ending: load_n is a force, hole_n a number of holes.
_TIMES = {"cure", "cycle", "delay", "duration", "dwell", "life", "setup", "shift", "time", "wait"}
_WARM = {"ambient", "temp", "temperature"}
_FITTING = {
    "n": {"force", "load", "preload", "reaction", "tension", "thrust", "weight"},
    "g": {"mass", "weight"},
    "s": _TIMES,
    "h": {*_TIMES, "l10"},
    "d": _TIMES,
    "l": {"capacity", "volume"},
    "m": {
        *("arm", "cable", "depth", "distance", "height", "len", "length", "path", "reach", "span", "travel", "width"),
        *("circumference", "clearance", "diameter", "gap", "offset", "perimeter", "radius", "stroke", "thickness"),
    },
    "w": {"power"},
    "j": {"energy", "work"},
    "c": _WARM,
    "k": _WARM,
    "f": _WARM,
    "bar": {"p", "pressure"},
    "lb": {"mass", "weight"},
    "ms": _TIMES,
    "pa": {"p", "pressure"},
    "psi": {"p", "pressure", "stress"},
    "rad": {"angle", "rotation", "turn"},
    "m2": {"area", "surface"},
    "in2": {"area", "surface"},
    "m3": {"volume"},
    "in3": {"volume"},
}
_LIMITS = {"allowed", "limit", "max", "min", "need", "required", "target"}  # max_h: a height or a time
# Here a letter is as likely a size of the thing: tank_l is its volume or its length, print_h the hours or the height
_LIKELY = {
    "h": {"print"},
    "l": {"batch", "bottle", "cup", "fill", "tank", "vol"},
    "m": {"belt", "filament", "hose", "pipe", "rope", "size", "tube", "wire"},
}
# limit_c is a temperature, temp_rise_c a difference
_DIFFERENCES = {
    *(
        "delta",
        "deltat",
        "diff",
        "difference",
        "drop",
        "dt",
        "gradient",
        "margin",
        "range",
        "reserve",
        "rise",
        "spread",
    ),
    *("tol", "tolerance"),
}
_SPEEDS = {"feed", "feedrate", "speed", "v", "vc", "velocity", "vf"}  # feed_mm_min: no minimum in mm
_FLOWS = {"flow", "rate"}
_SIZES = {"d", "h", "l", "t", "w"}  # h_per_d: the height by the diameter
_OTHER_PARTS = {"bar", "lb", "mil", "ms", "psi", "rad"}  # a tie bar, a lower bound, the angle psi, a bend radius
_OTHER_SIZES = {"in2", "in3", "in4", "m2", "m3", "m4", "pa"}  # a second inlet, an M3 screw, the strength of PA in MPa
_SPELLED = {
    "h": ("hour", "hours", "hr", "hrs"),
    "min": ("minute", "minutes", "mins"),
    "s": ("second", "seconds", "sec", "secs"),
    "d": ("day", "days"),
    "ms": ("millisecond", "milliseconds"),
    "inch": ("inches",),
    "ft": ("foot", "feet"),
    "um": ("micron", "microns", "micrometer", "micrometers", "micrometre", "micrometres"),
    "mm": ("millimeter", "millimeters", "millimetre", "millimetres"),
    "cm": ("centimeter", "centimeters", "centimetre", "centimetres"),
    "m": ("meter", "meters", "metre", "metres"),
    "cm3": ("cc", "ccm"),
    "ml": ("milliliter", "milliliters", "millilitre", "millilitres"),
    "l": ("liter", "liters", "litre", "litres"),
    "lb": ("lbs", "pound", "pounds"),
    "g": ("gram", "grams"),
    "kg": ("kilo", "kilos", "kilogram", "kilograms"),
    "n": ("newton", "newtons"),
    "kn": ("kilonewton", "kilonewtons"),
    "pa": ("pascal", "pascals"),
    "kpa": ("kilopascal", "kilopascals"),
    "mpa": ("megapascal", "megapascals"),
    "gpa": ("gigapascal", "gigapascals"),
    "w": ("watt", "watts"),
    "kw": ("kilowatt", "kilowatts"),
    "j": ("joule", "joules"),
    "K": ("kelvin",),
    "F": ("fahrenheit",),
    "pct": ("percent", "percentage"),
    "ppm": ("microstrain", "ustrain"),
    "km/h": ("kmh", "kph"),
    "m/s": ("mps",),
}
_SYMBOLS = {word: symbol for symbol, words in _SPELLED.items() for word in words}
# Parts and places of a design as often: the foot of a stand, four feet, a flow meter, the distance centre to centre,
# the second of two. They are units only in a name that says what they measure (length_feet, vol_cc).
_ORDINARY = {
    **dict.fromkeys(("foot", "feet", "meter", "metre"), _FITTING["m"]),
    "cc": _FITTING["l"] | _LIKELY["l"],
    "second": _TIMES,
}


_ON_EACH = {"mm_m", "um_m", "um_mm", "ml_l", "g_kg"}  # slope_mm_m, strain_um_m
# hours_a_day and parts_an_hour are rates, but side_a_meters is a length
_EACH = {"day", "hour", "minute", "second", "month", "week", "year"}


def _symbol(word: str, words: list[str]) -> str:
    """One of the `words` of a name, a unit that is written out as its symbol (hours: h)."""
    return word if word in _ORDINARY and _ORDINARY[word].isdisjoint(words) else _SYMBOLS.get(word, word)


def ending(name: str) -> Ending:
    """The units that the name of a variable can end in, each with the `Trust` in it."""
    symbol = units.suffix_of(name) or ""
    if "_" in symbol and not symbol.startswith("per_"):  # rate_n_per_mm
        return ((symbol, Trust.SURE),)
    words = name.split("_")
    lower = [word.lower() for word in words]
    *before, unit = (_symbol(word, lower) for word in lower)
    spelled = unit != lower[-1]  # time_hours
    last = unit if spelled else words[-1]
    if before == ["to"]:  # to_mm: a number that converts
        return ()
    if before[-1:] == ["to"] and kind_of_word(before[-2]) is not None:  # inch_to_mm: 25.4 mm/inch
        return _rate(words[-1:], words[-3:-2]) or ()
    at = max((i for i, word in enumerate(before) if word == "per"), default=None)
    if at is None and lower[-1] in _EACH and before[-1:] in (["a"], ["an"]):
        at = len(before) - 1
    if at is not None and (rate := _rate(words[:at], words[at + 1 :])) is not None:
        return rate
    last = _kelvin(last)
    joined, whole = {}, False
    if before and (is_unit(last) or kind_of_word(last) is not None):  # s2 of accel_m_s2 is none of its own
        joined, whole = _joined(before, last)
    found: dict[str, Trust] = {}
    behind = _at_most_likely(words[:-1]) if len(before) > 1 else ()  # load_kn_max
    if last in ("max", "min") and Trust.SURE not in joined.values():
        found.update(behind)
    elif not is_unit(last) and kind_of_word(last) is None:  # load_kn_left, but box_h_inner is a height
        found.update((unit, trust) for unit, trust in behind if trust is Trust.KIND)
    found.update(joined)
    if spelled and not whole:  # height_foot: in feet, or of the foot; but a percentage is nothing else
        trust = Trust.SURE if last == "pct" else Trust.UNCLEAR if lower[-1] == "foot" else Trust.KIND
        found.setdefault(last, trust)
    elif before and not whole and is_unit(last):
        found.setdefault(*_short(last, before))
    if "lb" in found:  # load_lb
        found.setdefault("lbf", Trust.KIND)
    return tuple(found.items())


def _kelvin(word: str) -> str:
    """temp_k and w_per_m_k: K, not a thousand."""
    return word.upper() if word in ("k", "f") else word


def _at_most_likely(words: list[str]) -> Ending:
    """What the first words of a name mean, when others stand behind them."""
    return tuple((unit, min(trust, Trust.KIND)) for unit, trust in ending("_".join(words)))


def _rate(words: list[str], below: list[str]) -> Ending | None:
    """beam_g_per_mm is in g/mm and sag_mm_per_m in mm/m, load_kn_per_bolt in kN and force_per_mm at best a curvature;
    price_per_kg is nothing. None for load_per_bolt_n, which ends like any other name."""

    def symbol(word: str) -> str:
        found = _symbol(word.lower(), [w.lower() for w in (*words, *below)])
        return _kelvin(word if found == word.lower() else found)

    top, under = symbol(words[-1]) if words else "", [symbol(word) for word in below]
    if kind_of_word(top) is None:
        name = f"per_{under[0]}"
        if len(under) > 1:
            return None
        return ((name, Trust.KIND),) if units.registered_unit(name) is not None else ()
    if any(kind_of_word(word) is None for word in under):
        if len(words) > 1 and top != "min":  # nobody asks for the shortest time of each part: time_min_per_part
            return _at_most_likely(words)
        return ((top, Trust.KIND),) if len(top) > 1 and top != "in" else ()  # mm_per_layer, but n_per_side
    letters = len(words) == 1 and all(len(word) == 1 for word in (*words, *below))
    if letters and _SIZES >= {*words, *below} and kind_of_word(top) == kind_of_word(under[0]):
        return ()
    # l_per_h: litres in an hour, or a length by a height
    return (("/".join((top, *under)), Trust.KIND if letters else Trust.SURE),)


def _joined(before: list[str], last: str) -> tuple[dict[str, Trust], bool]:
    """The units that the last two words mean together: n_mm2 is N/mm2, n_m can be N*m and N/m. True: the last word has
    no meaning of its own, as it has in box_h_mm."""
    top = before[-1]
    if f"{top}_{last}" in _ON_EACH:
        return {f"{top}/{last}": Trust.KIND}, False
    first, second = kind_of_word(top), kind_of_word(last)
    if not first or not second or [base for base, _ in first] in (["T"], [base for base, _ in second]):
        return {}, False  # slot_l_mm and box_h_mm: no area, and no time per length
    texts = [f"{top}/{last}", f"{top}*{last}"]
    if "lb" in (top, last) and (first[0][0], second[0][0]) in (("M", "L"), ("L", "M")):  # torque_ft_lb, p_lb_in2
        texts += [text.replace("lb", "lbf") for text in texts]
    known = [text for text in texts if units.readings(text)]
    fast = _FLOWS | _SPEEDS if first == (("L", 1),) else _FLOWS
    speed = second == (("T", 1),) and not fast.isdisjoint(before)
    if not known and (speed or (top in ("g", "kg") and second == (("L", 3),))):  # flow_l_min, rho_g_ml
        known = [texts[0]]
    word = top in _OTHER_PARTS | _OTHER_SIZES or top in WORDS
    clear = known if len(known) == 1 and (speed or not (word or last.lower() in WORDS)) else []
    found = {text: Trust.SURE if text in clear else Trust.KIND for text in texts}
    return found, not word and (bool(known) or len(top) > 1)


def _short(symbol: str, before: list[str]) -> tuple[str, Trust]:
    """The unit of the last word of a name and the `Trust` in it."""
    word, others = symbol.lower(), set(before)
    if word in ("c", "k") and others & _DIFFERENCES:
        return "c", Trust.SURE if others & _WARM else Trust.KIND
    if word == "f" and others & _DIFFERENCES:  # there is no symbol for a difference in F
        return symbol, Trust.UNCLEAR
    symbol = "degc" if word == "c" else symbol
    if word in WORDS:
        # length_in can be in inches, and time_min in minutes: max_time_min is; but r_in and life_min are not
        unit = _FITTING["m"] - {"diameter", "radius"} if word == "in" else _TIMES - {"life"}
        if not others & unit:
            return symbol, Trust.WORD
        return symbol, Trust.KIND if word == "min" and others & _LIMITS else Trust.LIKELY
    if others & _FITTING.get(word, set()):
        # temp_limit_k: the limit of a temperature or of a rise
        return symbol, Trust.KIND if _FITTING[word] is _WARM and others & (_LIMITS - {"max", "min"}) else Trust.SURE
    if word in _OTHER_PARTS:
        return symbol, Trust.KIND
    if word in _OTHER_SIZES or (word == "cm" and before in (["x"], ["y"], ["z"])):  # x_cm: of the centre of mass
        return symbol, Trust.UNCLEAR
    if len(word) > 1:
        return symbol, Trust.SURE
    if others & (_LIMITS | _LIKELY.get(word, set())):
        return symbol, Trust.LIKELY
    return symbol, Trust.WORD if word == "m" else Trust.UNCLEAR

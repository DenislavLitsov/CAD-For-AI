"""ISO 286-1:2010 and Cor 1:2013. Work in micrometres through the fit classification."""

from __future__ import annotations

import math
import re
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError

_STEPS = (
    3,
    6,
    10,
    14,
    18,
    24,
    30,
    40,
    50,
    65,
    80,
    100,
    120,
    140,
    160,
    180,
    200,
    225,
    250,
    280,
    315,
    355,
    400,
    450,
    500,
)
_NEGATIVE = {"a", "b", "c", "cd", "d", "e", "ef", "f", "fg", "g"}
_POSITIVE = {"k", "m", "n", "p", "r", "s", "t", "u", "v", "x", "y", "z", "za", "zb", "zc"}


def band(ctx: Ctx, nominal: float) -> dict:
    if not 0 < nominal <= 500:
        raise CadError(
            "E_PARAM_RANGE", "outside the supported ISO 286 range", "use 0 < nominal_mm <= 500", param="nominal_mm"
        )
    step = next(s for s in _STEPS if nominal <= s)
    row = ctx.table("iso286", str(step))
    if not isinstance(row, dict):
        raise CadError("E_SCHEMA_INVALID", "invalid iso286 row", "check the iso286 standard table")
    return row


def _read(row: dict, key: str) -> float:
    v = row.get(f"{key}_um")
    if type(v) not in (int, float) or not math.isfinite(v):
        raise CadError("E_SCHEMA_INVALID", f"invalid iso286 field {key}_um", "check the iso286 standard table")
    return float(v)


def _it(row: dict, grade: int) -> float:
    # IT12..IT18 = ten times the grade five steps finer. IT01 is indexed by -1.
    if grade > 11:
        return 10 * _it(row, grade - 5)
    return _read(row, "it01" if grade == -1 else f"it{grade}")


def _deviations(row: dict, nominal: float, designation: str, internal: bool) -> tuple[float, float]:
    code = designation.strip()
    param, example = ("hole", "H7") if internal else ("shaft", "g6")
    error = CadError(
        "E_PARAM_RANGE",
        f"unsupported {param} {code!r} at {nominal:g} mm",
        f"use a defined ISO 286 {param} class, e.g. {example}",
        param=param,
    )
    match = re.fullmatch(r"([a-z]{1,2})(01|[0-9]|1[0-8])", code.lower())
    if not match or not (code.isupper() if internal else code.islower()):
        raise error
    zone, grade_text = match.groups()
    grade = -1 if grade_text == "01" else int(grade_text)
    width = _it(row, grade)
    if zone in ("a", "b") and nominal <= 1:
        raise error
    if zone in ("cd", "ef", "fg") and nominal > 50:
        raise error
    if zone == "js":
        return -width / 2, width / 2
    if zone == "h" or zone in _NEGATIVE:
        upper = 0.0 if zone == "h" else _read(row, zone)
        return (-upper, width - upper) if internal else (upper - width, upper)
    if zone == "j":
        if internal and grade in (6, 7, 8):
            upper = _read(row, f"hole_j{grade}")
            return upper - width, upper
        if not internal and (grade in (5, 6, 7) or (grade == 8 and nominal <= 3)):
            lower = -6.0 if grade == 8 else _read(row, "j7" if grade == 7 else "j56")
            return lower, lower + width
        raise error
    if (
        zone not in _POSITIVE
        or (zone == "t" and nominal <= 24)
        or (zone == "v" and nominal <= 14)
        or (zone == "y" and nominal <= 18)
    ):
        raise error
    lower = _read(row, zone)
    if not internal:
        if zone == "k" and not 4 <= grade <= 7:
            lower = 0
        return lower, lower + width

    # Holes have mirrored shaft limits, adjusted for one coarser grade in paired fits.
    # ISO 286-1 Tables 2 & 3 specify special cases at K, M6 and N.
    if zone == "k" and nominal > 3 and grade > 8:
        raise error
    if zone == "n" and grade > 8:
        if nominal <= 1:
            raise error
        upper = 0
    elif zone == "m" and grade == 6 and 250 < nominal <= 315:
        upper = -9
    else:
        ceiling = 8 if zone in ("k", "m", "n") else 7
        delta = width - _it(row, grade - 1) if nominal > 3 and 3 <= grade <= ceiling else 0
        upper = -lower + delta
    return upper - width, upper


def limits(row: dict, nominal: float, hole: str, shaft: str) -> dict[str, Any]:
    h0, h1 = _deviations(row, nominal, hole, True)
    s0, s1 = _deviations(row, nominal, shaft, False)
    low, high = round(h0 - s1, 8), round(h1 - s0, 8)
    return {
        "hole_min_mm": nominal + h0 / 1000,
        "hole_max_mm": nominal + h1 / 1000,
        "shaft_min_mm": nominal + s0 / 1000,
        "shaft_max_mm": nominal + s1 / 1000,
        "hole_dev_um": [h0, h1],
        "shaft_dev_um": [s0, s1],
        "clearance_min_mm": low / 1000,
        "clearance_max_mm": high / 1000,
        "kind": "clearance" if low >= 0 else "interference" if high <= 0 else "transition",
    }

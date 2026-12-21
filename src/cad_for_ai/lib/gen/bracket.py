"""Brackets (section 8.6, gen.bracket): the profile, the fillet edges, the gusset and the hole positions.

The bracket lies in the x-z plane and is extruded width_mm along +y (y from 0 to width): t = thickness_mm,
a = leg_a_mm (along x), b = leg_b_mm (along z), f = fillet_mm.
- L: a leg along x (0..a, z 0..t) and a leg up z at x 0..t (z 0..b); area t (a + b - t).
- T: a flange along x (0..a, z 0..t) and a web up z centred on it (x a/2 -+ t/2, z t..b); area t (a + b - t).
- corner: the L with a triangular gusset in the inner corner, legs g = 0.75 (min(a, b) - t), t thick, centred in
  y; volume t w (a + b - t) + t g^2 / 2.
Profile edges carry keys, so the extruded sides are named <feature>.side[<key>]: L bottom end_a inner_a inner_b
end_b back; T bottom end_r top_r web_r web_top web_l top_l end_l. The fillet takes the concave inner edges
(<feature>.side[inner_a]^<feature>.side[inner_b] for L and corner; both web roots for T).

Holes (one size d, through): each sits in the middle of the free part of its face, past the fillet: L one per leg;
T one per flange half and one in the web; corner two per leg at y = w/4 and 3w/4 (beside the gusset). Every hole
keeps EDGE_MM of material to the edges of its face, the fillet and the gusset; sizes that leave less are
E_PARAM_RANGE naming the size to change and the smallest one that fits.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from cad_for_ai.core.errors import CadError

__all__ = ["EDGE_MM", "BracketPlan", "plan"]

GUSSET_SHARE = 0.75
EDGE_MM = 1.0  # material kept round each hole to the edges of its face, the fillet and the gusset


@dataclass(frozen=True)
class BracketPlan:
    """What gen.bracket builds."""

    points: tuple[tuple[float, float], ...]  # profile (x, z), counter-clockwise
    keys: tuple[str, ...]  # key of edge i (points[i] -> points[i + 1])
    fillet_edges: tuple[tuple[str, str], ...]  # pairs of side keys meeting at a concave edge
    gusset: tuple[tuple[float, float], ...] | None  # triangle (x, z) or None
    gusset_y: tuple[float, float] | None  # y span of the gusset
    holes: tuple[tuple[str, tuple[float, float, float]], ...]  # (side key of the face, point on it)
    area_mm2: float  # profile area
    volume_mm3: float  # before fillets and holes
    seat_limit_mm: float  # largest concentric seating disk before applying the edge margin


def _up(value: float) -> float:
    """A size rounded up to 0.1 mm (retry values)."""
    return math.ceil(value * 10.0 - 1e-9) / 10.0


def _short(param: str, have: float, need: float, what: str, d: float) -> CadError:
    return CadError(
        "E_PARAM_RANGE",
        f"{param} {have:g} leaves no room for a d{d:g} footprint {what} ({need:g} mm needed with {EDGE_MM:g} mm round it)",
        f"use {param} >= {need:g}, a smaller screw size, or holes=null",
        param=param,
        retry={param: need},
    )


def plan(
    kind: str,
    t: float,
    a: float,
    b: float,
    w: float,
    fillet: float = 0.0,
    hole_d: float | None = None,
    seat_d: float | None = None,
) -> BracketPlan:
    """The bracket's plan (module docstring); E_PARAM_RANGE for legs not longer than the thickness or holes of
    diameter hole_d that do not fit their faces."""
    if not (t > 0 and a > 0 and b > 0 and w > 0):
        raise CadError("E_PARAM_RANGE", "bracket sizes must be > 0", "pass positive sizes", param="thickness_mm")
    f = max(0.0, float(fillet))
    d = None if hole_d is None else float(hole_d)
    if seat_d is not None:
        if d is None or seat_d <= d:
            raise CadError(
                "E_PARAM_RANGE",
                "The seat must span a clearance hole.",
                "Choose holes and a seat_d_mm larger than hole_d_mm.",
                param="seat_d_mm",
            )
        d = seat_d
    ring = 0.0 if d is None else d + 2.0 * EDGE_MM  # free length a hole needs along its face
    if d is not None and w < ring - 1e-9:
        raise _short("width_mm", w, _up(ring), "across the width", d)
    if kind == "T":
        if a <= 3 * t or b <= 2 * t:
            raise CadError(
                "E_PARAM_RANGE",
                f"a T bracket needs leg_a_mm > 3 x thickness and leg_b_mm > 2 x thickness (t = {t:g})",
                "lengthen the legs or use a thinner plate",
                param="leg_a_mm" if a <= 3 * t else "leg_b_mm",
            )
        h = t / 2.0
        c = a / 2.0
        if f >= min(c - h, b - t):
            bound = min(c - h, b - t)
            raise CadError(
                "E_PARAM_RANGE",
                f"fillet_mm {f:g} consumes the T bracket flange or web",
                f"use fillet_mm below {bound:g} or increase the free lengths",
                param="fillet_mm",
                retry={"fillet_mm": max(0.0, min(bound / 2, bound - ring))},
            )
        pts = ((0.0, 0.0), (a, 0.0), (a, t), (c + h, t), (c + h, b), (c - h, b), (c - h, t), (0.0, t))
        keys = ("bottom", "end_r", "top_r", "web_r", "web_top", "web_l", "top_l", "end_l")
        flange = c - h - f  # free flange from an end to the web's fillet
        web = b - t - f
        if d is not None and flange < ring - 1e-9:
            raise _short("leg_a_mm", a, _up(2.0 * (ring + h + f)), "in each flange half", d)
        if d is not None and web < ring - 1e-9:
            raise _short("leg_b_mm", b, _up(ring + t + f), "in the web", d)
        holes = (
            ("top_l", (flange / 2.0, w / 2.0, t)),
            ("top_r", (a - flange / 2.0, w / 2.0, t)),
            ("web_r", (c + h, w / 2.0, t + f + web / 2.0)),
        )
        area = t * (a + b - t)
        return BracketPlan(
            pts, keys, (("top_r", "web_r"), ("top_l", "web_l")), None, None, holes, area, area * w, min(flange, web, w)
        )
    if kind not in ("L", "corner"):
        raise CadError("E_PARAM_RANGE", f"unknown bracket kind {kind!r}", "use L, T or corner", param="kind")
    if a <= 2 * t or b <= 2 * t:
        raise CadError(
            "E_PARAM_RANGE",
            f"the legs must be longer than twice the thickness ({2 * t:g} mm)",
            "lengthen the legs or use a thinner plate",
            param="leg_a_mm" if a <= 2 * t else "leg_b_mm",
        )
    pts = ((0.0, 0.0), (a, 0.0), (a, t), (t, t), (t, b), (0.0, b))
    keys = ("bottom", "end_a", "inner_a", "inner_b", "end_b", "back")
    area = t * (a + b - t)
    free_a, free_b = a - t - f, b - t - f
    if d is not None and free_a < ring - 1e-9:
        raise _short("leg_a_mm", a, _up(ring + t + f), "on leg a past the fillet", d)
    if d is not None and free_b < ring - 1e-9:
        raise _short("leg_b_mm", b, _up(ring + t + f), "on leg b past the fillet", d)
    xa = t + f + free_a / 2.0
    zb = t + f + free_b / 2.0
    if kind == "L":
        holes: Sequence[tuple[str, tuple[float, float, float]]] = (
            ("inner_a", (xa, w / 2.0, t)),
            ("inner_b", (t, w / 2.0, zb)),
        )
        return BracketPlan(
            pts, keys, (("inner_a", "inner_b"),), None, None, tuple(holes), area, area * w, min(free_a, free_b, w)
        )
    g = GUSSET_SHARE * (min(a, b) - t)
    if w <= 3 * t:
        raise CadError(
            "E_PARAM_RANGE",
            f"a corner bracket needs width_mm > 3 x thickness ({3 * t:g} mm) for its gusset",
            "widen it or use kind=L",
            param="width_mm",
            retry={"width_mm": _up(3 * t + 0.1)},
        )
    if d is not None and w / 4.0 - t / 2.0 < d / 2.0 + EDGE_MM - 1e-9:
        # each hole at w/4 needs d/2 + EDGE_MM to the side (w/4) and to the gusset ((w - t)/2 - w/4)
        raise _short("width_mm", w, _up(4.0 * (d / 2.0 + EDGE_MM + t / 2.0)), "on each side of the gusset", d)
    gusset = ((t, t), (t + g, t), (t, t + g))
    holes = tuple(
        [("inner_a", (xa, y, t)) for y in (w / 4.0, 3.0 * w / 4.0)]
        + [("inner_b", (t, y, zb)) for y in (w / 4.0, 3.0 * w / 4.0)]
    )
    volume = area * w + t * g * g / 2.0
    return BracketPlan(
        pts,
        keys,
        (("inner_a", "inner_b"),),
        gusset,
        ((w - t) / 2.0, (w + t) / 2.0),
        holes,
        area,
        volume,
        min(free_a, free_b, w / 2 - t),
    )

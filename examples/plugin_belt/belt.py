"""A workspace calculator for uncrossed open belts."""

from __future__ import annotations

import math

from cad_for_ai.plugin import CadError, Metric, PosLength, op


@op(
    "x.belt.length",
    version="0.1.0",
    cost="instant",
    stability="beta",
    domain="Analytic calculators",
    returns={"length_mm": Metric("mm", "pitch length of an open belt", priority=0)},
    examples=[
        {"params": {"d_small_mm": 20, "d_large_mm": 40, "center_mm": 100}, "expect": {"length_mm": (295.2486, 1e-3)}}
    ],
)
def length(d_small_mm: PosLength, d_large_mm: PosLength, center_mm: PosLength) -> dict:
    """Open belt pitch length from pulley diameters and center distance.

    Args:
        d_small_mm: pitch diameter of the smaller pulley.
        d_large_mm: pitch diameter of the larger pulley.
        center_mm: distance between the pulley axes.
    """
    if d_small_mm > d_large_mm:
        raise CadError("E_PARAM_RANGE", "diameters reversed", "swap the pulley diameters", param="d_small_mm")
    total = (d_large_mm + d_small_mm) / 2
    if center_mm <= total:
        raise CadError("E_PARAM_RANGE", "pulleys touch or overlap", "increase center_mm", param="center_mm")
    delta = (d_large_mm - d_small_mm) / 2
    tangent = math.sqrt(center_mm**2 - delta**2)
    arc = math.pi * total + 2 * delta * math.asin(delta / center_mm)
    return {"length_mm": 2 * tangent + arc}

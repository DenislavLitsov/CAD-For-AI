"""A workspace-defined interface and an independent axial-module provider."""

from __future__ import annotations

import math

from cad_for_ai.plugin import CadError, Case, Metric, PosLength, interface, op


@interface(
    "x.drives.reduction",
    version="1.0.0",
    returns={
        "lead_angle_deg": Metric("deg", "lead angle at pitch diameter"),
        "ratio": Metric("factor", "worm speed divided by wheel speed"),
        "lead_mm": Metric("mm", "advance per revolution"),
    },
    acceptance=[
        Case(
            params={"module_mm": 2, "starts": 1, "d_mm": 20, "wheel_teeth": 30},
            expect={"ratio": (30, 0), "lead_mm": (math.tau, 1e-8)},
            derivation="30 teeth per start and an axial pitch of pi times 2 mm",
        )
    ],
)
def reduction(module_mm: PosLength, starts: int, d_mm: PosLength, wheel_teeth: int) -> dict:
    """Evaluate the workshop's worm-drive reduction.

    Args:
        module_mm: axial module.
        starts: number of starts.
        d_mm: pitch diameter.
        wheel_teeth: teeth on the wheel.
    """


@op(
    "x.drives.worm",
    version="0.1.0",
    implements="x.drives.reduction",
    stability="experimental",
    returns={
        "lead_angle_deg": Metric("deg", "lead angle at pitch diameter"),
        "ratio": Metric("factor", "worm speed divided by wheel speed"),
        "lead_mm": Metric("mm", "advance per revolution"),
    },
    examples=[
        {
            "params": {"module_mm": 2, "starts": 1, "d_mm": 20, "wheel_teeth": 30},
            "expect": {"lead_mm": (math.tau, 1e-8), "ratio": (30, 0), "lead_angle_deg": (5.710593, 1e-6)},
        }
    ],
)
def worm(module_mm: PosLength, starts: int, d_mm: PosLength, wheel_teeth: int) -> dict:
    """Calculate worm advance and speed reduction.

    Args:
        module_mm: axial module.
        starts: number of starts.
        d_mm: pitch diameter.
        wheel_teeth: teeth on the wheel.
    """
    if starts < 1:
        raise CadError("E_PARAM_RANGE", "invalid starts", "use at least one start", param="starts")
    if wheel_teeth < 1:
        raise CadError("E_PARAM_RANGE", "invalid wheel teeth", "use at least one tooth", param="wheel_teeth")
    return {
        "ratio": wheel_teeth / starts,
        "lead_mm": math.pi * module_mm * starts,
        "lead_angle_deg": math.degrees(math.atan2(module_mm * starts, d_mm)),
    }

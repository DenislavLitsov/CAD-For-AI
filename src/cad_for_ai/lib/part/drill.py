"""Shared point geometry for a blind tap and the features that contain it."""

from __future__ import annotations

import math

TIP_ANGLE_DEG = 118.0


def point_depth(diameter_mm: float, angle_deg: float = TIP_ANGLE_DEG) -> float:
    return (diameter_mm / 2) / math.tan(math.radians(angle_deg / 2))

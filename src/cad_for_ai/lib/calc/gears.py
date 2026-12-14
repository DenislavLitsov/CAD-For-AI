"""Geometry and nominal bending stress for unshifted external spur gears."""

from __future__ import annotations

import math
from bisect import bisect_left

# Shigley table 14-2, module-based Y for 20 degree full-depth teeth.
# Source link and interpolation limits are in docs/domains/calculators.md.
_LEWIS = (
    (12, 0.245),
    (13, 0.261),
    (14, 0.277),
    (15, 0.290),
    (16, 0.296),
    (17, 0.303),
    (18, 0.309),
    (19, 0.314),
    (20, 0.322),
    (21, 0.328),
    (22, 0.331),
    (24, 0.337),
    (26, 0.346),
    (28, 0.353),
    (30, 0.359),
    (34, 0.371),
    (38, 0.384),
    (43, 0.397),
    (50, 0.409),
    (60, 0.422),
    (75, 0.435),
    (100, 0.447),
    (150, 0.460),
    (300, 0.472),
    (400, 0.480),
    (math.inf, 0.485),
)


def lewis_factor(teeth: int) -> float:
    """Linear in tooth count between tabulated gears, inverse count out to the rack."""
    i = max(1, bisect_left(_LEWIS, teeth, key=lambda row: row[0]))
    n0, f0 = _LEWIS[i - 1]
    n1, f1 = _LEWIS[i]
    fraction = (teeth - n0) / (n1 - n0) if math.isfinite(n1) else 1 - n0 / teeth
    return f0 + fraction * (f1 - f0)


def contact_ratio(teeth_1: int, teeth_2: int, angle: float) -> float:
    """Path of contact divided by base pitch. The module cancels."""

    def approach(teeth: int) -> float:
        r = teeth / 2
        # sqrt((r+1)^2 - (r*cos(a))^2) - r*sin(a), rationalized.
        base = r * math.sin(angle)
        return (teeth + 1) / (math.sqrt(teeth + 1 + base * base) + base)

    return (approach(teeth_1) + approach(teeth_2)) / (math.pi * math.cos(angle))

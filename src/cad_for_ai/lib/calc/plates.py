"""Thin plates under a uniform pressure on the entire face."""

from __future__ import annotations

import math
from bisect import bisect_left

# (long/short span, center deflection coefficient, peak stress coefficient).
# Roark, table 26 cases 1a and 8a, nu=0.3. See docs/domains/calculators.md.
_SIMPLE = (
    (1.0, 0.0444, 0.2874),
    (1.2, 0.0616, 0.3762),
    (1.4, 0.0770, 0.4530),
    (1.6, 0.0906, 0.5172),
    (1.8, 0.1017, 0.5688),
    (2.0, 0.1110, 0.6102),
    (3.0, 0.1335, 0.7134),
    (4.0, 0.1400, 0.7410),
    (5.0, 0.1417, 0.7476),
    (math.inf, 0.1421, 0.7500),
)
_FIXED = (
    (1.0, 0.0138, 0.3078),
    (1.2, 0.0188, 0.3834),
    (1.4, 0.0226, 0.4356),
    (1.6, 0.0251, 0.4680),
    (1.8, 0.0267, 0.4872),
    (2.0, 0.0277, 0.4974),
    (math.inf, 0.0284, 0.5000),
)


def rectangle_coefficients(aspect: float, simple: bool, poisson: float) -> tuple[float, float]:
    """Scale deflection by rigidity. Fixed-edge maximum stress is independent of nu."""
    rows = _SIMPLE if simple else _FIXED
    i = max(1, bisect_left(rows, aspect, key=lambda row: row[0]))
    r0, a0, b0 = rows[i - 1]
    r1, a1, b1 = rows[i]
    # Interpolate against inverse aspect only for the final interval to the infinite strip.
    f = (aspect - r0) / (r1 - r0) if math.isfinite(r1) else 1 - r0 / aspect
    alpha = (a0 + f * (a1 - a0)) * (1 - poisson**2) / (1 - 0.3**2)
    beta = b0 + f * (b1 - b0)
    if simple and poisson != 0.3:
        # In a simply supported plate the short-span moment also contains nu
        # times the long-span curvature. Levy series for the curvature at center.
        for n in range(1, 21, 2):
            u = n * math.pi * aspect / 2
            if u > 40:
                break
            beta += (poisson - 0.3) * 12 / math.pi**3 * (-1) ** (n // 2) * u * math.tanh(u) / (n**3 * math.cosh(u))
    return alpha, beta


def supported_rectangle(aspect: float, poisson: float) -> tuple[float, float]:
    """Lévy solution at the centre, with the short edge as the sine-series span.

    The centre value of each odd mode relative to its infinite-strip value is
    1 - (1 + u*tanh(u)/2)/cosh(u). The transverse curvature contributes the
    term proportional to Poisson's ratio in the short-span moment. Sum the
    strip terms exactly so only exponentially decaying corrections remain.
    """
    displacement = [5 / 32]
    stress = [3 / 4]
    for n in range(1, 35, 2):
        u = n * math.pi * aspect / 2
        if u > 45:
            break
        curvature = u * math.tanh(u) / 2
        weight = (-1) ** (n // 2) / math.cosh(u)
        displacement.append(-48 / math.pi**5 * weight * (1 + curvature) / n**5)
        nu = 0 if aspect == 1 else poisson
        stress.append(-24 / math.pi**3 * weight * (1 + (1 - nu) * curvature) / n**3)
    # For a square the centre curvatures coincide. Factor out 1 + nu to
    # preserve accuracy for an auxetic material near the lower bound.
    beta = math.fsum(stress) * (1 + poisson if aspect == 1 else 1)
    return math.fsum(displacement) * (1 - poisson) * (1 + poisson), max(0.0, beta)


def circle_coefficients(simple: bool, poisson: float) -> tuple[float, float]:
    """Kirchhoff plate solution based on the outer radius."""
    if simple:
        # Both bending moments are affine in r². For nu below -1/3 the
        # circumferential moment at the edge exceeds both central moments.
        center = 3 * (3 + poisson) / 8
        rim = 3 * (1 - poisson) / 4
        return 3 * (1 - poisson) * (5 + poisson) / 16, max(center, rim)
    return 3 * (1 - poisson) * (1 + poisson) / 16, 3 / 4

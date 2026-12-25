"""How every finite element solve is judged: the factor on its load against 1, and when a linear solution says nothing.
All solvers share this, so the same part cannot fail in one of them and come back without a verdict from another."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

from cad_for_ai.core.result import Check

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

__all__ = ["LARGE_DISP", "explain_near", "factor_checks", "linear_holds"]

LARGE_DISP = 0.05  # max displacement over the largest extent above which the linear result is not valid


def factor_checks(metric: str, factor: float | None, band: float, why: str) -> list[Check]:
    """The check that the load can be raised `factor` >= 1 times, none when nothing was loaded. `band` is the relative
    uncertainty of the solve and the material: a factor that close to 1 is near, and below 1 it fails."""
    if factor is None:
        return []
    return [Check(f"fe.{metric}", factor, 1.0, ">=", unit="factor", tol=factor * band, near_policy="fail", why=why)]


def explain_near(
    ctx: Ctx, name: str, factor: float | None, doubts: Sequence[tuple[float, str]], advice: str = ""
) -> None:
    """Warn why `factor` cannot be told from 1 when it lies within its tolerance, the sum of `doubts` (share, reason).
    Nobody expects a safety factor of 4.6 to be near 1, so the reply gives the reasons and the factor that is enough."""
    tol = sum(share for share, _ in doubts)
    if factor is None or abs(factor - 1) > factor * tol:
        return
    reasons = " and ".join(f"{100 * share:.3g} % {why}" for share, why in doubts if share)
    enough = f"A factor above {math.ceil(100 / (1 - tol) - 1e-6) / 100:g} passes." if tol < 1 else "No factor passes."
    ctx.warn(
        "W_LOW_RESOLUTION" if advice else "W_ESTIMATE",
        f"{name} {factor:.3g} has a tolerance of {100 * tol:.3g} %: {reasons}. {enough} {advice}".rstrip(),
    )


def linear_holds(ctx: Ctx, max_disp_mm: float, extent_mm: float) -> bool:
    """False, with W_FE_LARGE_DISPLACEMENT, when the part moves so far that the linear solution is no evidence."""
    if max_disp_mm <= LARGE_DISP * extent_mm:
        return True
    ctx.warn(
        "W_FE_LARGE_DISPLACEMENT",
        f"max displacement {max_disp_mm:.4g} mm is over 5 % of the part's size {extent_mm:.4g} mm: "
        "the linear result is not valid",
    )
    return False

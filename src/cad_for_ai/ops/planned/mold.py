"""Reserved contract of the mold namespace (section 2.1: mould tooling)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, Length, SolidIn


@interface(
    "mold.split",
    version="1.0.0",
    produces="mesh",
    returns={"impression_mm3": Metric("mm3", "volume the core and cavity enclose together (the part)", priority=0)},
    acceptance=[
        Case(
            params={"model": "fixture:box:x_mm=20,y_mm=20,z_mm=10", "pull": "+z", "parting_mm": "auto"},
            expect={"impression_mm3": (4000.0, 1e-6)},
            derivation="the impression of core and cavity is the part: 20 x 20 x 10 = 4000 mm3",
        )
    ],
)
def split(ctx: Ctx, model: SolidIn, pull: Dir3 = "+z", parting_mm: Literal["auto"] | Length = "auto") -> Result:
    """Split a mould block into core and cavity around a part along the pull direction.

    Args:
        model: the part.
        pull: mould opening direction.
        parting_mm: height of a flat parting plane along pull, or auto (the largest silhouette).

    Notes:
        Produces models.core and models.cavity. Reserved contract.
    """

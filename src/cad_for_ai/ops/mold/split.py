"""Create a two-piece mold and sample straight extraction of each half."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, Length, PosLength, SolidIn


@op(
    "mold.split",
    version="1.0.0",
    produces="mesh",
    returns={
        "release_step_mm": Metric("mm", "spacing between opening samples"),
        "pull": Metric("factor", "normalized pull direction", shape="vec3"),
        "parting_mm": Metric("mm", "position along the opening axis from the world origin"),
        "area_mm2": Metric("mm2", "section area at parting"),
        "section_search": Metric("str", "given, piecewise or sampled"),
        "peak_overlap_mm3": Metric("mm3", "largest sampled overlap while opening"),
        "pieces": Metric("count", "number of connected mold pieces"),
        "opening": Metric("table", "sampled travel and remaining volume of interference per half", shape="table"),
        "impression_mm3": Metric("mm3", "volume the core and cavity enclose together (the part)", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box:x_mm=20,y_mm=20,z_mm=10", "pull": "+z", "parting_mm": "auto"},
            expect={"impression_mm3": (4000.0, 1e-6)},
            derivation="the impression of core and cavity is the part: 20 x 20 x 10 = 4000 mm3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_EMPTY", "E_TOO_LARGE", "E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH", "W_ESTIMATE"],
    keywords=["mold", "mould", "tooling", "core and cavity", "parting plane", "release", "undercut"],
    validated_by=["tests/ops/mold/test_split.py::test_two_halves", "tests/ops/mold/test_split.py::test_locked"],
    accepts=("mesh", "brep"),
)
def split(
    ctx: Ctx,
    model: SolidIn,
    pull: Dir3 = "+z",
    parting_mm: Literal["auto"] | Length = "auto",
    margin_mm: PosLength = 5,
    release_samples: int = 12,
) -> Result:
    """Split a mould block into core and cavity around a part along the pull direction.

    Args:
        model: the part.
        pull: mould opening direction.
        parting_mm: height of a flat parting plane along pull, or auto (the largest silhouette).
        margin_mm: extra stock around every side.
        release_samples: number of sampled shifts across the part height.

    Notes:
        Outputs core on the negative side of the plane and cavity on the positive side in model coordinates.
        The automatic plane maximizes section area, using a height grid for dense parts. Inspect section_search.
        The sampled opening check can miss collisions between steps. No shrinkage, gate or tool clearance is added.
    """
    from cad_for_ai.lib.mold.split import blocks

    return blocks(ctx, model, pull, parting_mm, margin_mm, release_samples)

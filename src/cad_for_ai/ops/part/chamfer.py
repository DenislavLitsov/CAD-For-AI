"""part.chamfer: bevel edges of a B-rep by distances or a distance and an angle (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, EdgeSel, PosLength
from cad_for_ai.lib.part import features


@op(
    "part.chamfer",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume after bevelling", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_PARAM_CONFLICT", "E_PARAM_RANGE"),
    exclusive=[("distance2_mm", "angle_deg")],
    keywords=("bevel", "edge break", "countersink edge"),
    validated_by=(
        "tests/ops/part/test_chamfer.py::test_d1_on_a_straight_edge_removes_the_closed_form",
        "tests/ops/part/test_chamfer.py::test_two_distances_and_distance_angle",
        "tests/ops/part/test_chamfer.py::test_bevel_names_and_too_large_distance",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "edges": "box.side[+x]^box.side[+y]", "distance_mm": 1},
            expect={"volume_mm3": (5985.0, 1e-3)},
        )
    ],
)
def chamfer(
    ctx: Ctx,
    model: BrepIn,
    edges: EdgeSel,
    distance_mm: PosLength,
    distance2_mm: PosLength | None = None,
    angle_deg: Angle | None = None,
) -> Result:
    """Bevel edges of a B-rep by equal distances, two distances, or a distance and an angle.

    Args:
        model: the solid.
        edges: the edges: names, edges(...) filters, or all.
        distance_mm: setback along the first face of each edge (the first operand of its name, byte-wise sorted).
        distance2_mm: setback along the second face (default: distance_mm).
        angle_deg: bevel angle from the first face, instead of distance2_mm.

    Notes:
        Roles bevel[<edge name>]. A distance that fails raises E_GEOM_OP_FAILED with retry.distance_mm = 0.95 x
        the largest distance that works.
    """
    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, edges if edges != "all" else "edges(all)", base, "edge", "edges")
    out = features.chamfer(
        base,
        list(sel.ids),
        float(distance_mm),
        distance2=None if distance2_mm is None else float(distance2_mm),
        angle_deg=None if angle_deg is None else float(angle_deg),
        feature=ctx.feature,
        ctx=ctx,
    )
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))

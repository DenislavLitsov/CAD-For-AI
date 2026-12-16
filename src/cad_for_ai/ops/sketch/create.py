"""sketch.create: a constrained 2D sketch from entities, constraints and named dimensions (section 8.3)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec
from cad_for_ai.lib.sketch.diagnostics import CODES, FINDINGS

for _code in ("E_SKETCH_CONFLICT", "E_SKETCH_UNDER"):
    register_error(_code, **CODES[_code])
for _code in ("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"):
    register_finding(_code, **FINDINGS[_code])


@op(
    "sketch.create",
    version="1.0.0",
    produces="sketch",
    returns={
        "status": Metric("enum", "well | under | over (conflicts raise E_SKETCH_CONFLICT)", priority=0),
        "dof": Metric("count", "degrees of freedom left: unknowns - rank(J)", priority=0),
        "residual_mm": Metric("mm", "largest constraint residual after solving"),
        "free": Metric("ref", "entities (or named points e0.p1, e2.r) that can still move", shape="list"),
        "redundant": Metric("ref", "constraint ids that repeat others (consistent)", shape="list"),
        "profiles": Metric("count", "closed profiles: outer loops with their holes"),
        "area_mm2": Metric("mm2", "area of the profiles (even-odd where outlines cross), exact", priority=0),
        "perimeter_mm": Metric("mm", "length of every profile loop"),
        "holes": Metric("count", "hole loops inside the profiles"),
    },
    accepts=(),
    cost="fast",
    stability="stable",
    errors=("E_SKETCH_CONFLICT", "E_SKETCH_UNDER"),
    findings=("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"),
    keywords=("constraint", "solver", "dimension", "dof", "parametric", "2d", "profile", "outline"),
    validated_by=(
        "tests/ops/sketch/test_create.py::test_rect_well",
        "tests/ops/sketch/test_create.py::test_rect_under",
        "tests/ops/sketch/test_create.py::test_triangle_345",
        "tests/ops/sketch/test_create.py::test_free_line",
        "tests/ops/sketch/test_create.py::test_tangent_arc",
        "tests/ops/sketch/test_create.py::test_conflict",
    ),
    examples=[
        Example(
            {
                "entities": [{"type": "circle", "c": [0, 0], "r": 4}],
                "constraints": [{"type": "radius", "refs": ["e0"], "value_mm": 5}, {"type": "fix", "refs": ["e0.c"]}],
            },
            expect={"area_mm2": (78.5398, 1e-4), "dof": (0, 0)},
            note="a circle drawn at r 4, solved to r 5 about a fixed centre: 25 pi",
        )
    ],
)
def create(
    ctx: Ctx,
    entities: list[dict],
    constraints: list[dict] = [],  # noqa: B006 - the signature of section 8.3; never mutated
    dims: dict[str, float] = {},  # noqa: B006 - the signature of section 8.3; never mutated
    plane: PlaneSpec = "xy",
    require: Literal["any", "well"] = "any",
) -> Result:
    """Solve a constrained 2D sketch: entities, constraints, named dimensions.

    Args:
        entities: line p0 p1 | arc c r a0_deg a1_deg (ccw) | circle c r | point p | polyline pts closed; id e<k>.
        constraints: {type, refs [e0, e0.p1], value_mm|value_deg}: coincident horizontal vertical parallel
            perpendicular tangent equal concentric symmetric midpoint fix distance angle radius diameter length on.
        dims: named values ("value_mm": "w").
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).
        require: well: E_SKETCH_UNDER if dof > 0.

    """
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.sketch.entities import normalise_entities, plane_frame_of, sketch_findings
    from cad_for_ai.lib.sketch.profiles import summarise
    from cad_for_ai.lib.sketch.solver import solve

    ents = normalise_entities(entities)
    sol = solve(ents, constraints, dims)
    if require == "well" and sol.status == "under":
        shown = ", ".join(sol.free[:6]) + (" ..." if len(sol.free) > 6 else "")
        raise CadError(
            "E_SKETCH_UNDER",
            f"the sketch is under-constrained: dof {sol.dof}, free {shown}",
            "add dimensions or fixes on the free entities, or pass require=any",
            param="constraints",
        )
    frame = plane_frame_of(ctx, plane)
    record = {
        "status": sol.status,
        "dof": sol.dof,
        "residual_mm": sol.residual_mm,
        "free": sol.free,
        "redundant": sol.redundant,
    }
    sketch = SketchModel(
        plane=frame,  # type: ignore[arg-type]
        entities=sol.entities,
        constraints=sol.constraints,
        dims={str(k): float(v) for k, v in dims.items()},
        solve=record,
    )
    summary = summarise(sol.entities)
    data = {
        **record,
        "profiles": summary.profiles,
        "area_mm2": summary.area_mm2,
        "perimeter_mm": summary.perimeter_mm,
        "holes": summary.holes,
    }
    text = {"well": "well-constrained", "under": "under-constrained", "over": "over-constrained (consistent)"}
    note = f", free {', '.join(sol.free[:3])}" if sol.free else ""
    return Result(
        data=data,
        findings=sketch_findings(summary, sketch.to_model),
        models={"out": sketch},
        method="analytic",
        accuracy={"abs_mm": 1e-6},
        summary=(
            f"{text[sol.status]}: dof {sol.dof}{note}; {summary.profiles} profile(s), area {summary.area_mm2:.6g} mm2"
        )[:160],
    )

"""sketch.info: profile metrics, open ends, crossings, the narrowest feature and the solve state of a sketch."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SketchIn
from cad_for_ai.lib.sketch.diagnostics import FINDINGS

for _code in ("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"):
    register_finding(_code, **FINDINGS[_code])


def _solve_state(model: Any) -> tuple[int | None, str | None]:
    """(dof, status) of a sketch: re-solved from its constraints, else its stored solve record, else every unknown
    free; (None, None) for flats."""
    from cad_for_ai.lib.sketch.entities import normalise_entities
    from cad_for_ai.lib.sketch.solver import solve

    if model.kind != "sketch":
        return None, None
    if model.constraints:
        try:
            sol = solve(
                normalise_entities([dict(e) for e in model.entities]),
                [dict(c) for c in model.constraints],
                dict(model.dims),
            )
        except CadError as err:
            if err.code == "E_SKETCH_CONFLICT":
                return None, "inconsistent"
            raise
        return sol.dof, sol.status
    rec = dict(model.solve)
    if "status" in rec:
        return int(rec.get("dof", 0)), str(rec["status"])
    sol = solve(normalise_entities([dict(e) for e in model.entities]), [], {})
    return sol.dof, sol.status


@op(
    "sketch.info",
    version="1.0.0",
    accepts=("sketch", "flat"),
    returns={
        "area_mm2": Metric("mm2", "area of the closed profiles (even-odd where they cross; exact)", priority=0),
        "perimeter_mm": Metric("mm", "length of the profile loops"),
        "loops": Metric("count", "closed loops (outer and holes)", priority=0),
        "holes": Metric("count", "loops inside an odd number of others"),
        "open_ends": Metric("table", "chain ends that do not close: at_mm, gap_mm to the next end", shape="table"),
        "min_feature_mm": Metric("mm", "narrowest wall or gap between facing outline parts"),
        "self_intersections": Metric("count", "points where outline entities cross, touch or overlap"),
        "dof": Metric("count", "degrees of freedom left (sketches)"),
        "status": Metric("enum", "well | under | over | inconsistent (sketches)"),
    },
    stability="stable",
    findings=("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"),
    keywords=("inspect", "area", "perimeter", "open contour", "gaps", "self intersection", "laser outline"),
    validated_by=(
        "tests/ops/sketch/test_info.py::test_plate",
        "tests/ops/sketch/test_info.py::test_open_ends",
        "tests/ops/sketch/test_info.py::test_crossing",
        "tests/ops/sketch/test_info.py::test_dof_states",
    ),
    examples=[
        Example(
            {"sketch": "fixture:sketch_plate"},
            expect={"area_mm2": (2321.460, 1e-3), "loops": (2, 0), "min_feature_mm": (10.0, 0.01)},
            note="60 x 40 with a d10 hole at (15, 0): 2400 - 25 pi",
        )
    ],
)
def info(ctx: Ctx, sketch: SketchIn) -> Result:
    """Area, loops, open ends, crossings, narrowest feature and solve state of a sketch.

    Args:
        sketch: the sketch (or flat: its CUT layer).

    Notes:
        min_feature_mm: rays along the outline normals to the facing side (within 45 deg), arcs at 0.001 mm.
    """
    from cad_for_ai.lib.sketch.entities import model_entities, sketch_findings
    from cad_for_ai.lib.sketch.profiles import min_feature, open_end_table, summarise

    model = ctx.load(sketch)
    ents, _plane = model_entities(model)
    s = summarise(ents)
    crossings = s.graph.crossings
    dof, status = _solve_state(model)
    to_model = model.to_model if model.kind == "sketch" else (lambda p: (float(p[0]), float(p[1]), 0.0))
    findings = sketch_findings(s, to_model)
    data: dict[str, Any] = {
        "area_mm2": s.area_mm2,
        "perimeter_mm": s.perimeter_mm,
        "loops": s.loops,
        "holes": s.holes,
        "open_ends": open_end_table(s.graph),
        "min_feature_mm": min_feature(s.regions),
        "self_intersections": len(crossings),
    }
    if dof is not None or status is not None:
        data["dof"] = dof
        data["status"] = status
    parts = [f"{s.loops} loop(s)", f"area {s.area_mm2:.6g} mm2"]
    if s.open_ends:
        parts.append(f"{s.open_ends} open end(s)")
    if crossings:
        parts.append(f"{len(crossings)} crossing(s)")
    if status is not None:
        parts.append(f"{status}" + (f", dof {dof}" if dof is not None else ""))
    return Result(
        data=data,
        findings=findings,
        method="analytic",
        accuracy={"abs_mm": 0.002},
        summary="; ".join(parts)[:160],
    )

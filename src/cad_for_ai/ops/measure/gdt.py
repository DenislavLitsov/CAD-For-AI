"""Evaluate a tolerance against a pinned solid."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SolidIn


@op(
    "measure.gdt",
    version="0.1.0",
    returns={
        "tol_mm": Metric("mm", "specified tolerance"),
        "margin_mm": Metric("mm", "signed tolerance remaining"),
        "direction": Metric("factor", "band normal or nominal axis", shape="vec3"),
        "point_a_mm": Metric("mm", "high point or extreme measured axis endpoint", shape="vec3"),
        "point_b_mm": Metric("mm", "low point or corresponding nominal point", shape="vec3"),
        "samples": Metric("count", "vertices in the region"),
        "basis": Metric("str", "method used for the region"),
        "value_mm": Metric(
            "mm", "the measured tolerance zone: e.g. flatness = max - min distance to the best plane", priority=0
        ),
        "ok": Metric("bool", "value_mm within the frame's tolerance (tol_mm)", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box", "frame": {"type": "flatness", "target": "box.top", "tol_mm": 0.01}},
            expect={"value_mm": (0.0, 1e-9), "ok": (True, 0.0)},
            derivation="the top face of the 10 x 20 x 30 box is planar: every point lies on its best plane, so max "
            "minus min distance to the best plane is 0.000 (within tol_mm 0.01: ok)",
        ),
        Case(
            params={
                "model": "fixture:torus:major_mm=20,minor_mm=0.025",
                "frame": {"type": "flatness", "target": "all", "tol_mm": 0.01},
            },
            expect={"value_mm": (0.05, 1e-3), "ok": (False, 0.0)},
            derivation="a nominally flat ring with a 0.05 mm rise: the torus R 20, r 0.025 resting on z = 0 fills "
            "0 <= z <= 2 r = 0.05; the best plane is z = 0.025 and the points lie -0.025 .. +0.025 from it, so max "
            "minus min distance = 0.050 (> tol_mm 0.01: not ok); relative tolerance 1e-3 for the polygonal tube",
        ),
    ],
    accepts=("brep", "mesh"),
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
    ],
    keywords=["GD&T", "flatness", "parallelism", "true position", "geometric tolerances", "inspection", "datum face"],
    validated_by=[
        "tests/ops/measure/test_gdt.py::test_flatness",
        "tests/ops/measure/test_gdt.py::test_cylinder_position",
    ],
)
def gdt(ctx: Ctx, model: SolidIn, frame: dict) -> Result:
    """Measure flatness, parallelism or cylindrical position against a tolerance frame.

    Args:
        model: the solid whose faces the frame controls.
        frame: {"type": "flatness" | "parallelism" | "position" | ..., "target": selector, "tol_mm": ..., "datums"}.

    Notes:
        Flatness uses a least-squares plane. Parallelism takes one planar datum face.
        Position uses twice the largest axis offset at either end relative to nominal_mm [x,y,z].
        Use an axis vector, a planar datum normal, or the default +Z. All coordinates are in the model frame.
    """
    from cad_for_ai.lib.measure.gdt import evaluate

    return evaluate(ctx, ctx.load(model), frame)

"""sketch.path: a sketch from SVG path data in mm (section 8.3)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec
from cad_for_ai.lib.sketch.diagnostics import FINDINGS
from cad_for_ai.lib.sketch.svgpath import parse_path

for _code in ("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"):
    register_finding(_code, **FINDINGS[_code])


@op(
    "sketch.path",
    version="1.0.0",
    produces="sketch",
    returns={
        "area_mm2": Metric("mm2", "area of the closed profiles (even-odd where they cross)", priority=0),
        "perimeter_mm": Metric("mm", "length of the closed profile loops"),
        "loops": Metric("count", "closed loops (outer and holes)"),
        "open_ends": Metric("count", "chain ends that do not close"),
    },
    stability="stable",
    errors=("E_PARAM_TYPE", "E_PARAM_RANGE"),
    findings=("SKETCH_OPEN_END", "SKETCH_BRANCH", "SKETCH_SELF_INTERSECTION"),
    keywords=("svg", "path data", "vector", "outline", "bezier", "arc", "import svg path"),
    validated_by=(
        "tests/ops/sketch/test_path.py::test_rect_path",
        "tests/ops/sketch/test_path.py::test_true_arc",
        "tests/ops/sketch/test_path.py::test_syntax_error",
    ),
    examples=[Example({"d": "M0 0 H60 V40 H0 Z"}, expect={"area_mm2": (2400.0, 1e-6), "loops": (1, 0)})],
)
def path(ctx: Ctx, d: str, scale: float = 1.0, plane: PlaneSpec = "xy") -> Result:
    """A sketch from SVG path data in mm (M L H V C S Q T A Z, absolute and relative).

    Args:
        d: path data, e.g. "M0 0 H60 V40 H0 Z"; coordinates in mm, y up.
        scale: factor applied to every coordinate.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).

    Notes:
        Circular arcs stay true arcs; Bezier curves and elliptical arcs become splines (tess_tol_mm).
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch, sketch_findings
    from cad_for_ai.lib.sketch.profiles import summarise

    if not (math.isfinite(scale) and scale != 0):
        raise CadError("E_PARAM_RANGE", f"scale must be finite and not 0, got {scale}", "pass scale=1", param="scale")
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    ents = parse_path(d, scale, tol)
    sketch = fixed_sketch(ctx, plane, ents, param="d")
    s = summarise(sketch.entities)
    curves = any(e["type"] == "spline" for e in sketch.entities)  # Bezier curves and elliptical arcs: fit points
    return Result(
        data={"area_mm2": s.area_mm2, "perimeter_mm": s.perimeter_mm, "loops": s.loops, "open_ends": s.open_ends},
        findings=sketch_findings(s, sketch.to_model),
        models={"out": sketch},
        method="tess" if curves else "analytic",
        accuracy={"abs_mm": tol} if curves else {"abs_mm": 1e-9},
    )

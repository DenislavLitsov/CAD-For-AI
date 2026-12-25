"""draw.dims: overall, hole-diameter and hole-distance dimensions of a 2D drawing (section 8.3)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FlatIn


@op(
    "draw.dims",
    version="1.0.0",
    produces="flat",
    edits="target",
    accepts=("flat", "sketch"),
    returns={
        "dims": Metric("table", "dimensions: kind (width height diameter distance) value_mm at_mm ref", shape="table"),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY",),
    keywords=("dimension", "annotate", "measure drawing", "hole size", "extents"),
    validated_by=(
        "tests/ops/draw/test_dims.py::test_box_views",
        "tests/ops/draw/test_dims.py::test_holes",
        "tests/ops/draw/test_dims.py::test_scale",
    ),
    examples=[
        Example(
            {"target": "fixture:flat_square", "style": "overall"},
            expect={"dims[0].value_mm": (50.0, 1e-6), "dims[1].value_mm": (50.0, 1e-6)},
        )
    ],
)
def dims(ctx: Ctx, target: FlatIn, style: Literal["overall", "holes", "both"] = "both") -> Result:
    """Dimension a drawing: overall sizes per view, hole diameters, hole distances (layer DIM).

    Args:
        target: a flat (views: VISIBLE_<v>/HIDDEN_<v>; other layers each a view) or a sketch.
        style: overall, holes or both.

    Notes:
        Values are true sizes (drawing size / the views' scale); holes are circles or circular polygons.
    """
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.lib.draw.dims import dimension
    from cad_for_ai.lib.sketch.entities import model_layers, note_drawing

    model = ctx.load(target)
    layers = model_layers(model)
    scale = float(dict(model.meta).get("scale", 1.0)) if model.kind == "flat" else 1.0
    rows, bodies = dimension(layers, style, scale)
    if not rows and style != "holes":
        raise CadError("E_GEOM_EMPTY", "the drawing has no geometry to dimension", "pass a drawing", param="target")
    layers["DIM"] = [{"id": f"e{k}", **b} for k, b in enumerate(bodies)]
    meta = dict(model.meta) if model.kind == "flat" else {}
    flat = FlatModel(layers=layers, meta=meta)
    note_drawing(flat, model)
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    text = ", ".join(f"{n} {k}" for k, n in kinds.items()) or "no holes"
    return Result(
        data={"dims": rows},
        models={"out": flat},
        method="analytic",
        accuracy={"abs_mm": 1e-6},
        summary=f"{len(rows)} dimension(s): {text}"[:160],
    )

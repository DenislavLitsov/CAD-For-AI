"""sketch.from_image: trace a raster image into closed outlines (section 8.3)."""

from __future__ import annotations

from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn, NonNegLength, PlaneSpec, Range, Unit

PxSize = Annotated[float, Unit("mm_per_px"), Range(gt=0)]
Threshold = Annotated[float, Range(gt=0, lt=1)]
MinArea = Annotated[float, Unit("mm2"), Range(ge=0)]


@op(
    "sketch.from_image",
    version="1.1.0",
    produces="sketch",
    returns={
        "loops": Metric("count", "traced loops kept (outer and holes)", priority=0),
        "holes": Metric("count", "loops inside an odd number of others"),
        "area_mm2": Metric("mm2", "area of the traced region (even-odd)", priority=0),
        "width_mm": Metric("mm", "extent of the loops along x"),
        "height_mm": Metric("mm", "extent of the loops along y"),
    },
    stability="stable",
    errors=("E_MODEL_LOAD", "E_GEOM_EMPTY"),
    keywords=("trace", "raster", "bitmap", "png", "drawing", "scan", "vectorize", "logo"),
    validated_by=(
        "tests/ops/sketch/test_from_image.py::test_black_rect",
        "tests/ops/sketch/test_from_image.py::test_pixel_calibration_units",
        "tests/ops/sketch/test_from_image.py::test_invert_frame",
        "tests/ops/sketch/test_from_image.py::test_min_area",
        "tests/ops/sketch/test_from_image.py::test_envelope_is_json",
    ),
    examples=[
        Example(
            {"path": "drawing.png", "mm_per_px": 0.5},
            expect={
                "width_mm": (100, 1e-6),
                "height_mm": (50, 1e-6),
                "loops": (1, 0),
                "holes": (0, 0),
                "area_mm2": (5000, 0.25),
            },
            note="manual: a centred black rectangle of 200 by 100 pixels on a 220 by 120 white drawing.png",
        )
    ],
)
def from_image(
    ctx: Ctx,
    path: FileIn,
    mm_per_px: PxSize,
    threshold: Threshold = 0.5,
    invert: bool = False,
    simplify_mm: NonNegLength = 0.1,
    min_area_mm2: MinArea = 1.0,
    plane: PlaneSpec = "xy",
) -> Result:
    """Trace the dark shapes of a raster image into closed outlines (polylines).

    Args:
        path: image file (PNG, JPEG, BMP, TIFF; alpha over white).
        mm_per_px: size of one pixel in mm. A number or a scale such as "0.025 cm/px".
        threshold: grey level (0 black .. 1 white) separating ink from paper.
        invert: trace light shapes instead of dark ones.
        simplify_mm: simplification tolerance (0 keeps every traced vertex).
        min_area_mm2: loops smaller than this are dropped.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>).

    Notes:
        Marching squares at the threshold: straight edges lie halfway between pixel centres, square corners lose
        0.125 px2. The image's bottom-left corner is at (0, 0), +y up.
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch, resolve_file
    from cad_for_ai.lib.sketch.image import grey_image, trace_image
    from cad_for_ai.lib.sketch.profiles import summarise

    file = resolve_file(ctx, path)
    grey = grey_image(file)
    tr = trace_image(grey, mm_per_px, threshold, invert, simplify_mm, min_area_mm2)
    if not tr.loops:
        raise CadError(
            "E_GEOM_EMPTY",
            f"no outline of at least {min_area_mm2:g} mm2 at threshold {threshold:g} in {file.name}",
            "lower min_area_mm2, change threshold, or pass invert=true for light shapes on dark",
            param="threshold",
        )
    ents = [
        {"id": f"e{k}", "type": "polyline", "pts": [[float(x), float(y)] for x, y in loop], "closed": True}
        for k, loop in enumerate(tr.loops)
    ]
    sketch = fixed_sketch(
        ctx, plane, ents, param="path", source_px=[int(tr.width_px), int(tr.height_px)], mm_per_px=mm_per_px
    )
    s = summarise(sketch.entities)
    xs = [float(p[0]) for loop in tr.loops for p in loop]
    ys = [float(p[1]) for loop in tr.loops for p in loop]
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    return Result(
        data={"loops": s.loops, "holes": s.holes, "area_mm2": s.area_mm2, "width_mm": width, "height_mm": height},
        models={"out": sketch},
        method="sampled",
        accuracy={"abs_mm": max(simplify_mm, mm_per_px / 2)},
        summary=f"{s.loops} loop(s), {s.holes} hole(s), area {s.area_mm2:.6g} mm2, {width:.6g} x {height:.6g} mm",
    )

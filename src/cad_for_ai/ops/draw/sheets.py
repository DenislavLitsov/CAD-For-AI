"""Plate dimensions, tolerance frames and scaled vector drawings."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, FileOut, FlatIn


@op(
    "draw.sheet",
    version="0.1.0",
    produces="flat",
    derives="target",
    returns={
        "sheet_mm": Metric("mm", "sheet size, landscape (width, height)", shape="vec2", priority=0),
        "scale": Metric("factor", "drawing scale chosen or given", priority=0),
    },
    acceptance=[
        Case(
            params={"target": "fixture:flat_square", "size": "A3"},
            expect={"sheet_mm[0]": (420.0, 1e-9), "sheet_mm[1]": (297.0, 1e-9)},
            derivation="ISO 216: A3 is 420 x 297 mm, landscape, whatever the drawing",
        )
    ],
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_RANGE",
        "E_GEOM_EMPTY",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_KERNEL_MISMATCH",
        "E_TOO_LARGE",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
    ],
    keywords=["sheet size", "A4", "A3", "title block", "scaled drawing", "blueprint"],
    validated_by=["tests/ops/draw/test_sheets.py::test_sheet", "tests/ops/draw/test_sheets.py::test_scale"],
    accepts=("flat", "sketch"),
)
def sheet(
    ctx: Ctx,
    target: FlatIn,
    size: Literal["A4", "A3", "A2", "A1", "A0"] = "A3",
    title: str = "",
    scale: float | None = None,
) -> Result:
    """Place a technical drawing on a landscape ISO A sheet with a title block.

    Args:
        target: the drawing (draw.views, draw.section, ...).
        size: sheet size, landscape.
        title: text of the title block.
        scale: drawing scale; None picks the largest standard scale that fits.

    Notes:
        Uses the largest fitting 1, 2 or 5 times a power of ten up to 50. Existing view scales are accounted for.
        Dimension the drawing before placing it on paper. An explicit scale must fit.
    """
    from cad_for_ai.lib.draw import sheet as paper

    return paper.sheet(ctx.load(target), size, title, scale)


@op(
    "draw.gdt",
    version="0.1.0",
    produces="flat",
    edits="target",
    returns={"frames": Metric("table", "frames placed, one row each: kind value_mm ref", shape="table", priority=0)},
    acceptance=[
        Case(
            params={
                "target": "fixture:sketch_plate",
                "model": "fixture:bracket",
                "frames": [{"kind": "flatness", "value_mm": 0.05, "ref": "plate.end"}],
            },
            expect={"frames[0].value_mm": (0.05, 1e-9), "frames[0].kind": ("flatness", 0.0)},
            derivation="one flatness frame of 0.05 mm on the bracket's plate.end is placed once and echoes its value",
        )
    ],
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_RANGE",
        "E_GEOM_EMPTY",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_KERNEL_MISMATCH",
        "E_TOO_LARGE",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
    ],
    keywords=["GD&T", "geometric tolerances", "technical drawing", "feature control frame", "datum"],
    validated_by=["tests/ops/draw/test_sheets.py::test_frames", "tests/ops/draw/test_sheets.py::test_invalid_frames"],
    requires=("brep",),
    accepts=("flat", "sketch", "brep"),
)
def gdt(ctx: Ctx, target: FlatIn, model: BrepIn, frames: list[dict]) -> Result:
    """Add face-referenced geometric tolerance frames to a drawing.

    Args:
        target: the drawing of the model.
        model: the B-rep the frames refer to.
        frames: [{kind (flatness, position, ...), value_mm, ref (face name), datums}].

    Notes:
        Use flatness, parallelism or position. Reference one face per control and one named planar datum for parallelism.
        These are named annotations. Evaluate the as-modeled geometry with measure.gdt.
    """
    from cad_for_ai.lib.draw import annotations

    return annotations.frames(ctx, ctx.load(target), ctx.load(model, "brep"), frames)


@op(
    "draw.pdf",
    version="0.1.0",
    returns={
        "scale": Metric("factor", "effective scale on paper"),
        "pages": Metric("count", "pages written", priority=0),
        "page_mm": Metric("mm", "page size (width, height); the MediaBox is this x 72/25.4 pt", shape="vec2"),
        "bytes": Metric("count", "file size in bytes"),
    },
    acceptance=[
        Case(
            params={"target": "fixture:flat_square", "path": "out/square.pdf", "size": "A4"},
            expect={"pages": (1.0, 0.0), "page_mm[0]": (210.0, 1e-9), "page_mm[1]": (297.0, 1e-9)},
            derivation="an A4 drawing is 1 page of 210 x 297 mm: a MediaBox of 595.28 x 841.89 pt at 72/25.4 pt/mm",
        )
    ],
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_RANGE",
        "E_GEOM_EMPTY",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_KERNEL_MISMATCH",
        "E_TOO_LARGE",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_PATH_OUTSIDE",
    ],
    keywords=["pdf", "technical drawing", "vector page", "print blueprint"],
    validated_by=["tests/ops/draw/test_sheets.py::test_pdf", "tests/ops/draw/test_sheets.py::test_pdf_path"],
    accepts=("flat", "sketch"),
    cacheable=False,
)
def pdf(ctx: Ctx, target: FlatIn, path: FileOut, size: Literal["A4", "A3"] = "A4") -> Result:
    """Export a drawing to a single-page vector PDF.

    Args:
        target: the drawing.
        path: the PDF file to write.
        size: page size.

    Notes:
        A framed sheet keeps its physical paper size and orientation. For unframed drawings, size selects a portrait page.
        Unframed drawings shrink to fit if necessary. Check scale before printing. Text uses Windows-1252.
    """
    from cad_for_ai.lib.draw import pdf as vector

    return vector.export(ctx, ctx.load(target), path, size)


@op(
    "draw.auto_dims",
    version="0.1.0",
    produces="flat",
    edits="target",
    returns={
        "dims": Metric(
            "table",
            "kind value_mm: overall width and height, then per hole its diameter and x, y from the centre, then rest",
            shape="table",
            priority=0,
        ),
        "fully_dimensioned": Metric("bool", "every defining size of the model is dimensioned", priority=0),
    },
    acceptance=[
        Case(
            params={"target": "fixture:sketch_plate", "model": "fixture:bracket"},
            expect={
                "dims[0].value_mm": (60.0, 1e-9),
                "dims[1].value_mm": (40.0, 1e-9),
                "dims[2].value_mm": (10.0, 1e-9),
                "dims[3].value_mm": (15.0, 1e-9),
                "fully_dimensioned": (True, 0.0),
            },
            derivation="the bracket's 60 x 40 plate with a d10 hole 15 from the centre: those sizes come first",
        )
    ],
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_RANGE",
        "E_GEOM_EMPTY",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_KERNEL_MISMATCH",
        "E_TOO_LARGE",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
    ],
    keywords=["automatic dimensions", "engineering drawing", "hole locations", "plate drawing"],
    validated_by=["tests/ops/draw/test_sheets.py::test_plate", "tests/ops/draw/test_sheets.py::test_partial"],
    requires=("brep",),
    accepts=("flat", "sketch", "brep"),
)
def auto_dims(ctx: Ctx, target: FlatIn, model: BrepIn) -> Result:
    """Dimension a plate, its through holes and corner radii from its B-rep.

    Args:
        target: the drawing of the model.
        model: the B-rep whose features are dimensioned.

    Notes:
        Requires a matching top view or XY sketch. The table gives signed hole coordinates relative to the centre.
        Check fully_dimensioned. Other solids and features can give partial coverage. A drawing that has these
        dimensions already stays as it is.
    """
    from cad_for_ai.lib.draw import annotations

    return annotations.auto_dims(ctx.load(target), ctx.load(model, "brep"))

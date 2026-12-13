"""Reserved contracts of the draw namespace (section 7.4): typed signatures with an analytic acceptance case, for
plugins to implement (`cadforai plugin new x.<you> --implements draw.sheet`).

Every case runs in a fresh workspace, so its inputs are fixtures: fixture:flat_square (a 50 mm square drawing),
fixture:sketch_plate (the 60 x 40 plate outline with a d10 hole at (15, 0); FlatIn takes sketches) and
fixture:bracket (the same plate as an 8 mm B-rep with r2 vertical edges and faces plate.start, plate.end, ...).
"""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import BrepIn, FileOut, FlatIn


@interface(
    "draw.sheet",
    version="0.1.0",
    produces="flat",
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
)
def sheet(
    target: FlatIn, size: Literal["A4", "A3", "A2", "A1", "A0"] = "A3", title: str = "", scale: float | None = None
) -> None:
    """Place a drawing on an ISO 216 sheet with a frame and a title block.

    Args:
        target: the drawing (draw.views, draw.section, ...).
        size: sheet size, landscape.
        title: text of the title block.
        scale: drawing scale; None picks the largest standard scale that fits.
    """


@interface(
    "draw.gdt",
    version="0.1.0",
    produces="flat",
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
)
def gdt(target: FlatIn, model: BrepIn, frames: list[dict]) -> None:
    """Add geometric tolerance frames (ISO 1101) for named model faces to a drawing.

    Args:
        target: the drawing of the model.
        model: the B-rep the frames refer to.
        frames: [{kind (flatness, position, ...), value_mm, ref (face name), datums}].
    """


@interface(
    "draw.pdf",
    version="0.1.0",
    returns={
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
)
def pdf(target: FlatIn, path: FileOut, size: Literal["A4", "A3"] = "A4") -> None:
    """Write a drawing as a vector PDF.

    Args:
        target: the drawing.
        path: the PDF file to write.
        size: page size.
    """


@interface(
    "draw.auto_dims",
    version="0.1.0",
    produces="flat",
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
)
def auto_dims(target: FlatIn, model: BrepIn) -> None:
    """Dimension a drawing from the model's defining features (sizes, holes, positions).

    Args:
        target: the drawing of the model.
        model: the B-rep whose features are dimensioned.

    Notes:
        dims rows come in a fixed order: overall width, overall height, then for each hole its diameter and its x
        and y from the part's centre, then every other size (thickness, radii, ...).
    """

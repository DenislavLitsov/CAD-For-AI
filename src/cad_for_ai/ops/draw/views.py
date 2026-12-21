"""draw.views: orthographic and iso views of a solid with hidden lines, as a flat drawing (section 8.3)."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, SolidIn

ViewName = Literal["front", "back", "top", "bottom", "left", "right", "iso"]


@op(
    "draw.views",
    version="1.0.0",
    produces="flat",
    accepts=("brep", "mesh"),
    returns={
        "views": Metric(
            "table",
            "per view: view width_mm height_mm visible_edges hidden_edges hidden_length_mm (drawing size)",
            shape="table",
            priority=0,
        ),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_DEP_MISSING", "E_KERNEL_MISMATCH"),
    keywords=("drawing", "projection", "orthographic", "hidden lines", "dxf", "three view", "blueprint"),
    validated_by=(
        "tests/ops/draw/test_views.py::test_box_extents",
        "tests/ops/draw/test_views.py::test_hidden_hole_brep",
        "tests/ops/draw/test_views.py::test_hidden_hole_mesh",
        "tests/ops/draw/test_views.py::test_first_angle_layout",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "views": ["front", "top", "right"]},
            expect={"views[0].width_mm": (10.0, 1e-6), "views[0].height_mm": (30.0, 1e-6)},
            note="front 10 x 30, top 10 x 20, right 20 x 30",
        )
    ],
)
def views(
    ctx: Ctx,
    model: SolidIn,
    views: list[ViewName] = ["front", "top", "right", "iso"],  # noqa: B006 - the signature of section 8.3
    hidden: bool = True,
    scale: float = 1.0,
    gap_mm: PosLength = 10,
) -> Result:
    """Views of a solid with visible and hidden edges, laid out in first-angle projection.

    Args:
        model: the solid (B-rep: exact hidden-line removal; mesh: feature edges, rays per 0.5 mm); the drawing is
            saved as <model>-views.
        views: front (looks along +y), back, top (-z), bottom, left, right (-x), iso.
        hidden: draw hidden edges (layers HIDDEN_<view>).
        scale: drawing scale (2 = twice the size).
        gap_mm: space between views on the drawing.
    """
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.lib.draw.hlr import bbox_of, brep_view_edges, entity_length, layout, move_entity, view_frame
    from cad_for_ai.lib.draw.mesh_edges import PIECE_MM, mesh_view_edges
    from cad_for_ai.lib.sketch.entities import save_derived

    if not scale > 0:
        raise CadError("E_PARAM_RANGE", f"scale must be > 0, got {scale}", "pass a positive scale", param="scale")
    names = list(dict.fromkeys(views))
    if not names:
        raise CadError("E_PARAM_RANGE", "views is empty", "pass at least one view", param="views")
    solid = ctx.load(model)
    if solid.kind not in ("brep", "mesh"):
        raise CadError(
            "E_KERNEL_MISMATCH", f"views need a brep or mesh, not {solid.kind}", "pass a solid", param="model"
        )
    if solid.kind == "brep":
        ctx.require("brep")
    raw: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]], float]] = {}
    for i, v in enumerate(names):
        ctx.progress(i / len(names), f"view {v}")
        if solid.kind == "brep":
            vis, hid, hlen = brep_view_edges(solid, v)
        else:
            f, right, up = view_frame(v)
            vis, hid, hlen = mesh_view_edges(solid, f, right, up, hidden=hidden)
        if not hidden:
            hid, hlen = [], 0.0
        raw[v] = (
            [move_entity(b, scale, 0.0, 0.0) for b in vis],
            [move_entity(b, scale, 0.0, 0.0) for b in hid],
            hlen * scale,
        )
    boxes = {v: bbox_of(raw[v][0] + raw[v][1]) for v in names}
    offsets = layout(boxes, gap_mm)
    layers: dict[str, list[dict[str, Any]]] = {}
    rows: list[dict[str, Any]] = []
    placement: dict[str, Any] = {}
    for v in names:
        vis, hid, hlen = raw[v]
        dx, dy = offsets[v]
        layers[f"VISIBLE_{v}"] = [{"id": f"e{k}", **move_entity(b, 1.0, dx, dy)} for k, b in enumerate(vis)]
        if hidden:
            layers[f"HIDDEN_{v}"] = [{"id": f"e{k}", **move_entity(b, 1.0, dx, dy)} for k, b in enumerate(hid)]
        box = boxes[v] or (0.0, 0.0, 0.0, 0.0)
        rows.append(
            {
                "view": v,
                "width_mm": box[2] - box[0],
                "height_mm": box[3] - box[1],
                "visible_edges": len(vis),
                "hidden_edges": len(hid),
                "hidden_length_mm": hlen if solid.kind == "brep" else sum(entity_length(b) for b in hid),
            }
        )
        f, right, up = view_frame(v)
        placement[v] = {
            "offset_mm": [dx, dy],
            "dir": [float(x) for x in f],
            "right": [float(x) for x in right],
            "up": [float(x) for x in up],
        }
    flat = FlatModel(
        layers=layers,
        meta={"scale": scale, "views": placement, "projection": "first_angle", "source_hash": solid.version_hash()},
    )
    sizes = ", ".join(f"{r['view']} {r['width_mm']:.4g} x {r['height_mm']:.4g}" for r in rows)
    exact = solid.kind == "brep"
    return Result(
        data={"views": rows},
        models={"out": save_derived(ctx, model, flat, "views")},
        method="exact_brep" if exact else "sampled",
        accuracy={"abs_mm": 0.01 if exact else PIECE_MM},
        summary=f"{len(rows)} view(s): {sizes}"[:160],
    )

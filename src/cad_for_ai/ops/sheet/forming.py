"""Jog, miter and form sheet metal."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, EdgeSel, Length, OneFace, Point2, PosLength, Ratio

# t 1, r 1, K 0.5: BD = 2 (r + t) - pi/2 (r + K t) per 90 deg bend; a 70 - 2 BD blank is the flat of a Z with
# outside legs 30/10/30
_BD = 2.0 * (1.0 + 1.0) - 0.5 * math.pi * (1.0 + 0.5 * 1.0)
_FLAT = f"fixture:part_sheet_flat:w_mm={70.0 - 2.0 * _BD:.8f},h_mm=10,t_mm=1,r_mm=1"


@op(
    "sheet.jog",
    version="1.0.0",
    returns={
        "run_mm": Metric("mm", "straight inclined web"),
        "rise_mm": Metric("mm", "signed step between like faces"),
        "flat_area_mm2": Metric("mm2", "unfolded area"),
        "volume_mm3": Metric("mm3", "volume of formed sheet"),
        "bends": Metric("count", "bends added", priority=0),
        "flat_length_mm": Metric("mm", "developed length across the jog", priority=0),
    },
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": _FLAT, "edge": "base.edge[e]", "offset_mm": 10},
            {"bends": (2.0, 0.0), "flat_length_mm": (70.0 - 2.0 * _BD, 1e-6)},
            "a jog bends material that is already there, so the developed length of the blank is kept by definition"
            " (70 - 2 BD, BD = 2 (r + t) - pi/2 (r + K t) = 1.6438, the flat of a 30/10/30 Z); the case pins the two"
            " bends and that invariant, not where the jog lies",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_KERNEL_MISMATCH",
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "W_ESTIMATE",
    ],
    keywords=["sheet metal offset", "jog", "Z bend", "joggle", "flat length"],
    validated_by=["tests/ops/sheet/test_forming.py::test_jog", "tests/ops/sheet/test_forming.py::test_invalid_jog"],
    accepts=("brep",),
)
def jog(
    ctx: Ctx,
    model: BrepIn,
    edge: EdgeSel,
    offset_mm: Length,
    angle_deg: Angle = 90,
    bend_radius_mm: PosLength | None = None,
    position_ratio: Ratio = 0.5,
) -> Result:
    """Offset a strip of a sheet by two opposite bends (a Z step) along a line.

    Args:
        model: a sheet-metal part.
        edge: the edge or line the jog runs along.
        offset_mm: height of the step (outside).
        angle_deg: angle of the two bends.
        bend_radius_mm: inside bend radius (default: the sheet's).
        position_ratio: share of the remaining straight length that stays on the stationary side.

    Notes:
        Choose a straight outside edge on one flat face. The step moves that side toward the face normal for positive offset_mm.
        The magnitude is the outside height including one thickness. The operation checks developed area and both bend directions.
    """
    from cad_for_ai.lib.sheet import forming

    return forming.jog(ctx, model, edge, offset_mm, angle_deg, bend_radius_mm, position_ratio)


@op(
    "sheet.miter",
    version="1.0.0",
    returns={
        "removed_mm2": Metric("mm2", "signed removed area"),
        "corners": Metric("count", "number of corners"),
        "volume_mm3": Metric("mm3", "volume after miter"),
        "flange_area_mm2": Metric("mm2", "area of the mitered flange", priority=0),
    },
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": "fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30", "vertices": "fl.edge[tip]", "angle_deg": 45},
            {"flange_area_mm2": (600.0 - 200.0, 1e-6)},
            "the 20 x 30 wall (24 outside - r 2 - t 2) mitered 45 deg at one end loses 20 x 20 / 2 = 200",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_KERNEL_MISMATCH",
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "W_ESTIMATE",
    ],
    keywords=["sheet metal miter", "mitre", "flange corner", "trim ends"],
    validated_by=["tests/ops/sheet/test_forming.py::test_miter", "tests/ops/sheet/test_forming.py::test_invalid_miter"],
    accepts=("brep",),
)
def miter(
    ctx: Ctx,
    model: BrepIn,
    vertices: str,
    angle_deg: Angle,
    end: Literal["first", "last", "both"] = "first",
) -> Result:
    """Cut the corner of a flange at an angle so neighbouring flanges meet.

    Args:
        model: a sheet-metal part.
        vertices: the corner vertices (or the flange edge ending there) to miter.
        angle_deg: miter angle from the flange's end.
        end: corner to select for a free rim edge.

    Notes:
        Choose flange rim endpoints on a single wall. Positive angles trim, negative angles extend.
        An edge selects its first corner in increasing XYZ coordinate order by default. The bend remains square.
    """
    from cad_for_ai.lib.sheet import forming

    return forming.miter(ctx, model, vertices, angle_deg, end)


@op(
    "sheet.form_tool",
    version="1.0.0",
    returns={
        "blank_volume_mm3": Metric("mm3", "original metal volume"),
        "relief_mm3": Metric("mm3", "metal removed in relief slots"),
        "features": Metric("count", "formed features", priority=0),
        "volume_mm3": Metric("mm3", "metal volume after forming", priority=0),
    },
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {
                "model": "fixture:part_sheet_flat:w_mm=40,h_mm=40,t_mm=1",
                "face": "base.face",
                "tool": "emboss",
                "at_mm": [[0, 0]],
                "depth_mm": 1,
            },
            {"volume_mm3": (1600.0, 0.01)},
            "a 10 x 10 emboss 1 deep on 1 mm sheet keeps the metal volume (forming conserves area x t) within 1 %",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_KERNEL_MISMATCH",
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "W_ESTIMATE",
    ],
    keywords=["sheet metal forming", "dimple", "emboss", "louver", "pressed feature", "vent"],
    validated_by=["tests/ops/sheet/test_forming.py::test_press", "tests/ops/sheet/test_forming.py::test_invalid_press"],
    accepts=("brep",),
)
def form_tool(
    ctx: Ctx,
    model: BrepIn,
    face: OneFace,
    tool: Literal["dimple", "louver", "emboss"],
    at_mm: list[Point2],
    depth_mm: PosLength,
    width_mm: PosLength = 10,
    length_mm: PosLength | None = None,
) -> Result:
    """Press a forming tool (dimple, louver, emboss) into a sheet face at positions.

    Args:
        model: a sheet-metal part.
        face: the planar sheet face.
        tool: dimple, louver or emboss.
        at_mm: tool centres in the face frame (as part.hole).
        depth_mm: forming depth.
        width_mm: diameter or transverse tool width.
        length_mm: tool length, defaults to width. Dimple requires the same width and length.

    Notes:
        Dimple and emboss translate a spherical or tapered cap through the thickness. A louver cuts two relief slots and bends a tongue.
        Returns the formed solid. Keep the original sheet to unfold. Idealized geometry warns W_ESTIMATE.
    """
    from cad_for_ai.lib.sheet import forming

    return forming.form_tool(ctx, model, face, tool, at_mm, depth_mm, width_mm, length_mm)

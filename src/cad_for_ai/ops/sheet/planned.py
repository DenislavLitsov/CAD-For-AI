"""Reserved contracts of the sheet namespace (section 2.1, work_packages.json WP-part "reserved"): typed signatures
with one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command (section 7.4)."""

from __future__ import annotations

import math
from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import Angle, BrepIn, EdgeSel, Length, OneFace, Point2, PosLength

# t 1, r 1, K 0.5: BD = 2 (r + t) - pi/2 (r + K t) per 90 deg bend; a 70 - 2 BD blank is the flat of a Z with
# outside legs 30/10/30
_BD = 2.0 * (1.0 + 1.0) - 0.5 * math.pi * (1.0 + 0.5 * 1.0)
_FLAT = f"fixture:part_sheet_flat:w_mm={70.0 - 2.0 * _BD:.8f},h_mm=10,t_mm=1,r_mm=1"


@interface(
    "sheet.jog",
    version="1.0.0",
    returns={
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
)
def jog(
    model: BrepIn, edge: EdgeSel, offset_mm: Length, angle_deg: Angle = 90, bend_radius_mm: PosLength | None = None
) -> Any:
    """Offset a strip of a sheet by two opposite bends (a Z step) along a line (planned).

    Args:
        model: a sheet-metal part.
        edge: the edge or line the jog runs along.
        offset_mm: height of the step (outside).
        angle_deg: angle of the two bends.
        bend_radius_mm: inside bend radius (default: the sheet's).
    """


@interface(
    "sheet.miter",
    version="1.0.0",
    returns={"flange_area_mm2": Metric("mm2", "area of the mitered flange", priority=0)},
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": "fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30", "vertices": "fl.edge[tip]", "angle_deg": 45},
            {"flange_area_mm2": (600.0 - 200.0, 1e-6)},
            "the 20 x 30 wall (24 outside - r 2 - t 2) mitered 45 deg at one end loses 20 x 20 / 2 = 200",
        )
    ],
)
def miter(model: BrepIn, vertices: str, angle_deg: Angle) -> Any:
    """Cut the corner of a flange at an angle so neighbouring flanges meet (planned).

    Args:
        model: a sheet-metal part.
        vertices: the corner vertices (or the flange edge ending there) to miter.
        angle_deg: miter angle from the flange's end.
    """


@interface(
    "sheet.form_tool",
    version="1.0.0",
    returns={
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
)
def form_tool(
    model: BrepIn,
    face: OneFace,
    tool: Literal["dimple", "louver", "emboss"],
    at_mm: list[Point2],
    depth_mm: PosLength,
) -> Any:
    """Press a forming tool (dimple, louver, emboss) into a sheet face at positions (planned).

    Args:
        model: a sheet-metal part.
        face: the planar sheet face.
        tool: dimple, louver or emboss.
        at_mm: tool centres in the face frame (as part.hole).
        depth_mm: forming depth.
    """

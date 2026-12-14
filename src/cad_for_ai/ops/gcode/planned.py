"""Reserved contracts of the gcode namespace (section 7.4, work_packages.json WP-gcode "reserved"): typed signatures
with one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import PosLength, ToolpathIn
from cad_for_ai.lib.gcode import synth  # noqa: F401 - registers fixture:gcode_square_loop (the case's input)


@interface(
    "gcode.thermal_history",
    version="1.0.0",
    returns={
        "layer_time_min_s": Metric("s", "shortest layer time (first to last move of a layer)", priority=0),
        "layer_time_max_s": Metric("s", "longest layer time", priority=0),
        "reheat_count": Metric("count", "voxels heated again above the glass transition after cooling", priority=0),
    },
    accepts=("toolpath",),
    acceptance=[
        Case(
            {"toolpath": "fixture:gcode_square_loop:side_mm=20,feed_mm_s=20", "voxel_mm": 0.5},
            {"layer_time_min_s": (4.0, 0.01)},
            "one 20 mm square perimeter per layer at 20 mm/s: 4 x 20 mm / 20 mm/s = 4.0 s (z moves within 1 %)",
        )
    ],
)
def thermal_history(toolpath: ToolpathIn, voxel_mm: PosLength = 0.5) -> Any:
    """Layer times and reheating of a printed toolpath (planned).

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        voxel_mm: voxel edge of the heat model.

    Notes:
        Layer time is the feed-rate time of a layer's moves; reheat_count needs a transient heat model on the
        voxels of gcode.voxelize (bead deposition temperature, conduction to the layer below, convection).
    """

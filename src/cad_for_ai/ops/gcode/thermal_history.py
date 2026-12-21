"""Screen layer cooling and reheating on a printed bead grid."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, Temperature, Time, ToolpathIn


@op(
    "gcode.thermal_history",
    version="1.0.0",
    returns={
        "layer_time_min_s": Metric("s", "shortest layer time (first to last move of a layer)", priority=0),
        "layer_time_max_s": Metric("s", "longest layer time", priority=0),
        "reheat_count": Metric("count", "voxels heated again above the glass transition after cooling", priority=0),
        "voxels": Metric("count", "occupied voxels in the thermal calculation"),
        "cooled_count": Metric("count", "voxels crossing below glass before the last move"),
        "layers": Metric("table", "layer, start time, duration, deposited voxels and new reheats", shape="table"),
        "assumptions": Metric("factor", "grid, temperatures, time constants and model frame", shape="map"),
    },
    accepts=("toolpath",),
    acceptance=[
        Case(
            {"toolpath": "fixture:gcode_square_loop:side_mm=20,feed_mm_s=20", "voxel_mm": 0.5},
            {"layer_time_min_s": (4.0, 0.01)},
            "one 20 mm square perimeter per layer at 20 mm/s: 4 x 20 mm / 20 mm/s = 4.0 s (z moves within 1 %)",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_GEOM_EMPTY", "E_TOO_LARGE", "E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH"],
    keywords=[
        "layer time",
        "heat model",
        "glass transition",
        "thermal history",
        "reheat",
        "interlayer cooling",
        "convection",
    ],
    validated_by=[
        "tests/ops/gcode/test_thermal.py::test_layer_time",
        "tests/ops/gcode/test_thermal.py::test_reheat",
        "tests/ops/gcode/test_thermal.py::test_conduction",
    ],
)
def thermal_history(
    ctx: Ctx,
    toolpath: ToolpathIn,
    voxel_mm: PosLength = 0.5,
    nozzle_degc: Temperature = 210,
    glass_degc: Temperature = 60,
    ambient_degc: Temperature = 25,
    cooling_s: Time = 8,
    diffusion_s: Time = 10,
) -> Result:
    """Layer times and reheating of a printed toolpath.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        voxel_mm: voxel edge of the heat model.
        nozzle_degc: assumed bead deposition temperature.
        glass_degc: glass-transition threshold for reheat counts.
        ambient_degc: surrounding air temperature.
        cooling_s: exponential cooling time constant.
        diffusion_s: conduction time scale over 1 mm.

    Notes:
        Screening model with midpoint layer deposition, vertical conduction and ambient convection.
        Uses feed time and the supplied constants. Ignores fan changes, in-plane conduction and heated bed.
        A reheat is a distinct occupied voxel crossing back above glass after cooling. Check resolution.
    """
    from cad_for_ai.lib.gcode.register import load_toolpath
    from cad_for_ai.lib.gcode.thermal import history

    data, record = history(
        ctx,
        load_toolpath(ctx, toolpath),
        float(voxel_mm),
        float(nozzle_degc),
        float(glass_degc),
        float(ambient_degc),
        float(cooling_s),
        float(diffusion_s),
    )
    return Result(
        data=data,
        files={"thermal": ctx.artifact("thermal", record, "npz")},
        method="transient_voxel",
        accuracy={"voxel_mm": float(voxel_mm)},
    )

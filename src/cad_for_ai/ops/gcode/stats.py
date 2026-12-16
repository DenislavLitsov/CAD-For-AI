"""gcode.stats: time, travel, retractions, z hops, layers and per-feature volume of a toolpath (section 8.13)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ToolpathIn

__all__ = ["stats"]

_TESTS = "tests/ops/gcode/test_stats.py::"


@op(
    "gcode.stats",
    version="1.0.0",
    returns={
        "time_s": Metric("s", "print time: the slicer's estimate in the file, else the feed-rate time", priority=0),
        "travel_m": Metric("m", "length of the travel moves", priority=0),
        "retractions": Metric("count", "retractions (a retract block or a G10 counts once)", priority=0),
        "z_hops": Metric("count", "non-printing rises followed by a fall before the next extrusion"),
        "layers": Metric("count", "printed layers"),
        "features": Metric("table", "per feature: feature extruded_mm3 length_m time_s (feed-rate time)", "table"),
    },
    accepts=("toolpath",),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY"),
    keywords=("print time", "travel", "retraction", "z hop", "filament", "per feature", "statistics"),
    validated_by=(
        _TESTS + "test_box_stats_are_exact",
        _TESTS + "test_retractions_and_z_hops",
        _TESTS + "test_feature_volumes_add_up",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box:z_mm=0.4"},
            expect={"layers": (2, 0), "retractions": (0, 0)},
            note="a 20 x 20 mm box, 2 layers of 2 walls and solid infill",
        )
    ],
)
def stats(ctx: Ctx, toolpath: ToolpathIn) -> Result:
    """Time, travel, retractions, z hops, layers and per-feature volume of a toolpath.

    Args:
        toolpath: the toolpath (gcode.read output, slice.run's models.toolpath, or a .gcode path).

    Notes:
        Per-feature times are feed-rate times (length / feed, no acceleration); time_s is the slicer's own
        estimate when the file has one.
    """
    from cad_for_ai.lib.gcode.compare import toolpath_stats

    tp = ctx.load(toolpath, "toolpath")
    if getattr(tp, "kind", None) != "toolpath":
        raise CadError("E_KERNEL_MISMATCH", "gcode.stats reads toolpaths", "pass a toolpath", param="toolpath")
    if len(tp) == 0:
        raise CadError("E_GEOM_EMPTY", "the toolpath has no moves", "read a G-code file with moves", param="toolpath")
    st = toolpath_stats(tp)
    rows = [
        [name, v["extruded_mm3"], v["length_m"], v["time_s"]]
        for name, v in sorted(st.features.items(), key=lambda kv: -kv[1]["extruded_mm3"])
    ]
    data: dict[str, Any] = {
        "time_s": st.time_s,
        "travel_m": st.travel_m,
        "retractions": st.retractions,
        "z_hops": st.z_hops,
        "layers": st.layers,
        "features": {"cols": ["feature", "extruded_mm3", "length_m", "time_s"], "rows": rows},
    }
    top = ", ".join(f"{r[0]} {r[1]:.1f}" for r in rows[:2] if r[1] > 0)
    summary = (
        f"{st.layers} layers, {_duration(st.time_s)}, travel {st.travel_m:.2f} m, {st.retractions} retractions, "
        f"{st.z_hops} z hops; mm3 {top}"
    )
    return Result(data=data, method="toolpath", accuracy={"rel": 1e-6}, summary=summary[:160])


def _duration(seconds: float) -> str:
    s = round(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {sec:02d}s"

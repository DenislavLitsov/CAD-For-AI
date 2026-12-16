"""gcode.compare: slice-to-slice comparison: time, travel, filament, retractions, solid fill per layer and seams
(section 8.13; slice.run calls it after every slice)."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, PathLength, Percent, ToolpathIn

if TYPE_CHECKING:
    import numpy as np

__all__ = ["compare"]

register_error(
    "W_GCODE_PLATE_FRAME",
    exit=0,
    fix="compare toolpaths that carry their plate transforms (slice.run records them; gcode.read plate_transform=)",
    doc="slices compared on the plate: a print placed elsewhere also shows moved seams and changed layers",
    critical=True,
    marker="plate frame",
)

_TESTS = "tests/ops/gcode/test_compare.py::"


@op(
    "gcode.compare",
    version="1.0.0",
    returns={
        "time_a_s": Metric("s", "print time of a"),
        "time_b_s": Metric("s", "print time of b"),
        "time_delta_pct": Metric("pct", "(b - a) / a print time"),
        "travel_delta_m": Metric("m", "travel of b minus travel of a"),
        "filament_delta_g": Metric("g", "filament of b minus a (density from the file, else 1.24)"),
        "retractions_delta": Metric("count", "retractions of b minus a"),
        "layers_compared": Metric("count", "layers at the same model height in both"),
        "solid_fill_short_layers": Metric("count", "unchanged layers where b lays less solid fill"),
        "seams_moved": Metric("count", "seams of b over 1 mm from every seam of a on its layer", priority=0),
        "features": Metric("table", "per feature: feature delta_mm3 delta_pct (b - a)", "table"),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_TWIN_REGISTRATION", "E_PARAM_RANGE"),
    findings=("GCODE_SOLID_FILL_SHORT", "GCODE_SEAM_MOVED"),
    keywords=(
        "compare slices",
        "compare G-code files",
        "diff",
        "regression",
        "seam jump",
        "travel",
        "dropped infill",
        "before after",
    ),
    validated_by=(
        _TESTS + "test_identical_files_have_all_deltas_zero",
        _TESTS + "test_seam_jump_pair_fails_the_default_comparison",
        _TESTS + "test_dropped_solid_fill_is_short_and_counted",
        _TESTS + "test_model_names_the_faces_of_moved_seams",
        _TESTS + "test_moved_print_compares_in_the_model_frame",
    ),
    examples=[
        Example(
            {"a": "fixture:gcode_box", "b": "fixture:gcode_box"},
            expect={"travel_delta_m": (0.0, 1e-12), "seams_moved": (0, 0)},
            note="a toolpath compared with itself: every delta is 0",
        )
    ],
)
def compare(
    ctx: Ctx,
    a: ToolpathIn,
    b: ToolpathIn,
    model: MeshIn | None = None,
    max_time_delta_pct: Percent = 3,
    max_travel_delta_m: PathLength = 5,
    max_solid_fill_short_layers: int = 0,
) -> Result:
    """Compare two slices: time, travel, filament, solid fill per layer and seams.

    Args:
        a: earlier toolpath.
        b: new toolpath.
        model: model of b (names moved seams' faces).
        max_time_delta_pct: most extra print time.
        max_travel_delta_m: most extra travel.
        max_solid_fill_short_layers: most short unchanged layers.

    Notes:
        Model frame via plate transforms; unchanged: same outer walls.
    """
    from cad_for_ai.lib.gcode.compare import SEAM_MOVED_MM
    from cad_for_ai.lib.gcode.compare import compare as compare_toolpaths
    from cad_for_ai.lib.gcode.register import load_mesh, load_toolpath, register
    from cad_for_ai.lib.gcode.seams import face_name, wall_faces_near

    ta = load_toolpath(ctx, a, "a")
    tb = load_toolpath(ctx, b, "b")
    cmp = compare_toolpaths(ta, tb)
    if cmp.density_assumed:
        ctx.warn("W_ESTIMATE", "no filament density in the files: filament_delta_g uses 1.24 g/cm3")
    moved = cmp.moved
    refs: list[str | None] = [None] * len(moved)
    if model is not None and len(moved):
        mesh = load_mesh(ctx, model)
        reg = register(tb, mesh)
        moved = reg.points(cmp.moved_plate)
        near = wall_faces_near(moved, mesh, 0.8)
        refs = [face_name(mesh, labs[0]) if labs else None for labs in near]
    changed = cmp.unchanged_layers < cmp.layers_compared or cmp.layers_compared == 0
    if cmp.frame == "plate" and cmp.plate_why and (cmp.seams_moved or changed):
        ctx.warn(
            "W_GCODE_PLATE_FRAME",
            f"{cmp.plate_why}: layers and seams compared on the plate, where a print placed elsewhere also moves",
        )
    data: dict[str, Any] = {
        "time_a_s": cmp.time_a_s,
        "time_b_s": cmp.time_b_s,
        "time_delta_pct": cmp.time_delta_pct,
        "travel_delta_m": cmp.travel_delta_m,
        "filament_delta_g": cmp.filament_delta_g,
        "retractions_delta": cmp.retractions_delta,
        "layers_compared": cmp.layers_compared,
        "solid_fill_short_layers": cmp.solid_fill_short_layers,
        "seams_moved": cmp.seams_moved,
        "features": {"cols": ["feature", "delta_mm3", "delta_pct"], "rows": cmp.features},
    }
    if cmp.unchanged_layers:
        solid = Check(
            "gcode.solid_fill_short_layers",
            cmp.solid_fill_short_layers,
            int(max_solid_fill_short_layers),
            "<=",
            tol=0.0,
            why=f"{cmp.unchanged_layers} unchanged layers",
        )
    else:  # nothing to compare: say so instead of passing
        solid = Check(
            "gcode.solid_fill_short_layers",
            None,  # type: ignore[arg-type]
            int(max_solid_fill_short_layers),
            "<=",
            sev="warn",
            tol=0.0,
            why="no unchanged layer: solid fill not compared",
        )
    checks = [
        Check("gcode.time_delta_pct", cmp.time_delta_pct, float(max_time_delta_pct), "<=", unit="pct", tol=0.0),
        Check("gcode.travel_delta_m", cmp.travel_delta_m, float(max_travel_delta_m), "<=", unit="m", tol=0.0),
        solid,
    ]
    findings = [_short_finding(s) for s in cmp.short]
    findings += _seam_findings(moved, refs)
    files: dict[str, str] = {}
    with contextlib.suppress(NotImplementedError):
        lines = ["z_mm,a_mm3,b_mm3,solid_a_mm3,solid_b_mm3,unchanged,seams_moved"]
        lines += [",".join(f"{v:.6g}" for v in row) for row in cmp.per_layer]
        files["per_layer"] = ctx.artifact("per_layer", ("\n".join(lines) + "\n").encode("ascii"), ext="csv")
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        files=files,
        method="toolpath",
        accuracy={"rel": 1e-6, "abs_mm": SEAM_MOVED_MM},
        summary=_summary(cmp)[:160],
    )


def _signed(value: float, digits: int) -> str:
    text = f"{value:+.{digits}f}"
    zero = "+" + f"{0.0:.{digits}f}"
    return f"{0.0:.{digits}f}" if text in (zero, "-" + zero[1:]) else text


def _summary(cmp: Any) -> str:
    parts = []
    if abs(cmp.travel_delta_m) >= 0.005:
        parts.append(f"travel {_signed(cmp.travel_delta_m, 2)} m")
    if cmp.solid_fill_short_layers:
        n = cmp.solid_fill_short_layers
        parts.append(f"{n} layer{'' if n == 1 else 's'} lost solid infill")
    if cmp.seams_moved:
        parts.append(f"{cmp.seams_moved} seams moved")
    if abs(cmp.time_delta_pct) >= 0.005:
        parts.append(f"time {_signed(cmp.time_delta_pct, 2)} %")
    if abs(cmp.filament_delta_g) >= 0.005:
        parts.append(f"filament {_signed(cmp.filament_delta_g, 2)} g")
    head = ", ".join(parts) if parts else "no change"
    if cmp.layers_compared == 0:
        head += "; no layer at a matching height"
    elif cmp.unchanged_layers == 0:
        head += "; no unchanged layer: solid fill not compared"
    return head


def _short_finding(s: dict[str, float]) -> Finding:
    return Finding(
        "GCODE_SOLID_FILL_SHORT",
        "fail",
        at=(s["x_mm"], s["y_mm"], s["z_mm"]),
        value=s["delta_mm3"],
        size=s["delta_mm3"],
        unit="mm3",
        z_mm=(s["z_mm"], s["z_mm"]),
        hint="solid infill missing on an unchanged layer: slice again and compare",
    )


def _seam_findings(moved: np.ndarray, refs: list[str | None]) -> list[Finding]:
    """One GCODE_SEAM_MOVED finding per face (or one for all without a model), with the moved seams' extent."""
    groups: dict[str | None, list[int]] = {}
    for i, ref in enumerate(refs):
        groups.setdefault(ref, []).append(i)
    out = []
    for ref, idx in groups.items():
        pts = moved[idx]
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        out.append(
            Finding(
                "GCODE_SEAM_MOVED",
                "warn",
                at=(float(pts[0, 0]), float(pts[0, 1]), float(pts[0, 2])),
                extent=(float(lo[0]), float(lo[1]), float(lo[2]), float(hi[0]), float(hi[1]), float(hi[2])),
                count=len(idx),
                size=float(len(idx)),
                unit="count",
                ref=ref,
                hint="seams jumped: check the seam position setting or paint a seam",
            )
        )
    return out

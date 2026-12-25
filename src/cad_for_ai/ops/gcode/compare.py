"""gcode.compare: slice-to-slice comparison: time, travel, filament, retractions, missing layers, plastic per layer and
seams (section 8.13; slice.run calls it after every slice)."""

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
SETTINGS_SHOWN = 12  # of another slicer nearly all are different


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
        "layers_a": Metric("count", "layers of a that print the part"),
        "layers_b": Metric("count", "layers of b that print the part"),
        "layers_compared": Metric("count", "layers of b at heights that a prints too"),
        "layers_judged": Metric("count", "unchanged layers of b: their plastic was compared"),
        "layers_missing": Metric("count", "layers of a that b lacks or prints without an outer wall", priority=0),
        "layers_added": Metric("count", "layers of b at heights that a does not print"),
        "settings_changed": Metric(
            "str",
            "settings of walls and infill that differ (first 12): then less plastic only warns; null: the files name none",
            "list",
        ),
        "solid_fill_short_layers": Metric(
            "count", "unchanged layers where b lays less plastic: solid fill, walls or infill"
        ),
        "seams_moved": Metric("count", "seams of b over 1 mm from every seam of a on its layer", priority=0),
        "features": Metric("table", "per feature: feature delta_mm3 delta_pct (b - a)", "table"),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_TWIN_REGISTRATION", "E_PARAM_RANGE"),
    findings=("GCODE_LAYER_MISSING", "GCODE_SOLID_FILL_SHORT", "GCODE_SEAM_MOVED"),
    keywords=(
        "compare slices",
        "compare G-code files",
        "diff",
        "regression",
        "seam jump",
        "travel",
        "dropped infill",
        "lost walls",
        "lost layers",
        "truncated file",
        "before after",
    ),
    validated_by=(
        _TESTS + "test_identical_files_have_all_deltas_zero",
        _TESTS + "test_seam_jump_pair_fails_the_default_comparison",
        _TESTS + "test_dropped_solid_fill_is_short_and_counted",
        _TESTS + "test_model_names_the_faces_of_moved_seams",
        _TESTS + "test_moved_print_compares_in_the_model_frame",
        _TESTS + "test_lost_walls_and_infill_fail",
        _TESTS + "test_infill_that_lies_elsewhere",
        _TESTS + "test_other_settings_leave_a_doubt",
        _TESTS + "test_lost_layers_fail",
        _TESTS + "test_a_part_made_lower_misses_nothing",
        _TESTS + "test_a_taller_part_lost_no_infill",
        _TESTS + "test_other_layer_height_is_compared_per_mm",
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
    """Compare two slices: time, travel, filament, lost layers, lost plastic and seams.

    Args:
        a: earlier toolpath.
        b: new toolpath.
        model: model of b. Tells a part made lower from lost layers and names moved seams' faces.
        max_time_delta_pct: most extra print time.
        max_travel_delta_m: most extra travel.
        max_solid_fill_short_layers: most unchanged layers with less plastic.

    Notes:
        Layers pair by height. Walls, solid fill and infill are judged where the outline of the layer and of those
        around it is unchanged; at another layer height solid fill alone, per mm. Not every layer of b judged, or other
        settings of walls or infill: warn.
    """
    from cad_for_ai.lib.gcode.beads import section_at
    from cad_for_ai.lib.gcode.compare import SEAM_MOVED_MM
    from cad_for_ai.lib.gcode.compare import compare as compare_toolpaths
    from cad_for_ai.lib.gcode.register import load_mesh, load_toolpath, register
    from cad_for_ai.lib.gcode.seams import face_name, wall_faces_near

    ta = load_toolpath(ctx, a, "a")
    tb = load_toolpath(ctx, b, "b")

    def material(height_mm: float) -> bool:
        mesh = load_mesh(ctx, model)
        return not section_at(mesh, float(mesh.bbox()[0][2]) + height_mm).is_empty()

    cmp = compare_toolpaths(ta, tb, None if model is None else material)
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
    changed = cmp.outlines_changed > 0 or cmp.layers_compared == 0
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
        "layers_a": cmp.layers_a,
        "layers_b": cmp.layers_b,
        "layers_compared": cmp.layers_compared,
        "layers_judged": cmp.judged_layers,
        "layers_missing": cmp.layers_missing,
        "layers_added": cmp.layers_added,
        "settings_changed": None if cmp.settings_changed is None else cmp.settings_changed[:SETTINGS_SHOWN],
        "solid_fill_short_layers": cmp.solid_fill_short_layers,
        "seams_moved": cmp.seams_moved,
        "features": {"cols": ["feature", "delta_mm3", "delta_pct"], "rows": cmp.features},
    }
    if cmp.judged_layers:
        solid = Check(
            "gcode.solid_fill_short_layers",
            cmp.solid_fill_short_layers,
            int(max_solid_fill_short_layers),
            "<=",
            sev="warn" if cmp.settings_changed else "fail",
            tol=0.0,
            why=f"{cmp.judged_layers} unchanged layers",
        )
    else:  # nothing to compare: say so instead of passing
        solid = Check(
            "gcode.solid_fill_short_layers",
            None,  # type: ignore[arg-type]
            int(max_solid_fill_short_layers),
            "<=",
            sev="warn",
            tol=0.0,
            why="no unchanged layer: plastic not compared",
        )
    checks = [
        Check("gcode.time_delta_pct", cmp.time_delta_pct, float(max_time_delta_pct), "<=", unit="pct", tol=0.0),
        Check("gcode.travel_delta_m", cmp.travel_delta_m, float(max_travel_delta_m), "<=", unit="m", tol=0.0),
        Check("gcode.layers_missing", cmp.layers_missing, 0, "<=", tol=0.0, why="layers of a that b lacks"),
        solid,
        Check(
            "gcode.layers_judged",
            cmp.judged_layers,
            cmp.layers_b,
            ">=",
            sev="warn",
            tol=0.0,
            why="plastic is compared on unchanged layers only",
        ),
    ]
    if cmp.settings_changed is not None:
        why = "with other settings of walls or infill less plastic may be right"
        checks.append(Check("gcode.settings_changed", len(cmp.settings_changed), 0, "<=", sev="warn", tol=0.0, why=why))
    findings = [_missing_finding(m, model is not None) for m in cmp.missing]
    findings += [_short_finding(s, cmp.settings_changed) for s in cmp.short]
    findings += _seam_findings(moved, refs)
    files: dict[str, str] = {}
    with contextlib.suppress(NotImplementedError):
        lines = ["z_mm,a_mm3,b_mm3,solid_a_mm3,solid_b_mm3,unchanged,seams_moved,state"]
        lines += [",".join(v if isinstance(v, str) else f"{v:.6g}" for v in row) for row in cmp.per_layer]
        files["per_layer"] = ctx.artifact("per_layer", ("\n".join(lines) + "\n").encode("ascii"), ext="csv")
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        files=files,
        method="toolpath",
        accuracy={"rel": 1e-6, "abs_mm": SEAM_MOVED_MM},
        summary=_summary(cmp),
    )


def _signed(value: float, digits: int) -> str:
    text = f"{value:+.{digits}f}"
    zero = "+" + f"{0.0:.{digits}f}"
    return f"{0.0:.{digits}f}" if text in (zero, "-" + zero[1:]) else text


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _names(settings: list[str]) -> str:
    more = f" and {len(settings) - 2} more" if len(settings) > 2 else ""
    return ", ".join(settings[:2]) + more


def _summary(cmp: Any) -> str:
    parts = []
    bare = sum(m["layers"] for m in cmp.missing if m["printed"])
    if cmp.layers_missing > bare:
        parts.append(f"{cmp.layers_missing - bare} of {_count(cmp.layers_a, 'layer')} missing")
    if bare:
        parts.append(f"{_count(bare, 'layer')} without outer walls")
    if cmp.solid_fill_short_layers:
        lost = "with less plastic in" if cmp.settings_changed else "lost"
        kinds = "/".join(sorted({s["what"] for s in cmp.short}))
        parts.append(f"{_count(cmp.solid_fill_short_layers, 'layer')} {lost} {kinds}")
    if cmp.settings_changed:
        parts.append(f"{_names(cmp.settings_changed)} changed")
    if cmp.layers_added:
        parts.append(f"{_count(cmp.layers_added, 'layer')} added")
    if abs(cmp.layer_mm[1] - cmp.layer_mm[0]) > 1e-3:
        parts.append(f"layer height {cmp.layer_mm[0]:.3g} to {cmp.layer_mm[1]:.3g} mm")
    if 0 < cmp.judged_layers < cmp.layers_b:
        parts.append(f"plastic compared on {cmp.judged_layers} of {cmp.layers_b} layers")
    if abs(cmp.travel_delta_m) >= 0.005:
        parts.append(f"travel {_signed(cmp.travel_delta_m, 2)} m")
    if cmp.seams_moved:
        parts.append(f"{_count(cmp.seams_moved, 'seam')} moved")
    if abs(cmp.time_delta_pct) >= 0.005:
        parts.append(f"time {_signed(cmp.time_delta_pct, 2)} %")
    if abs(cmp.filament_delta_g) >= 0.005:
        parts.append(f"filament {_signed(cmp.filament_delta_g, 2)} g")
    head = ", ".join(parts) if parts else "no change"
    if cmp.layers_compared == 0:
        head += "; no layer at a matching height"
    elif cmp.judged_layers == 0:
        head += "; no unchanged layer: plastic not compared"
    return head


def _missing_finding(m: dict[str, Any], model_known: bool) -> Finding:
    low, high = m["z_mm"]
    if m["printed"]:
        hint = "b prints these layers without an outer wall: slice again and compare"
    elif model_known:
        hint = "b prints nothing here, but its model has material: a truncated file or dropped layers?"
    else:
        hint = "b prints nothing here: a truncated file? Pass model= of b if the part was made lower"
    return Finding(
        "GCODE_LAYER_MISSING",
        "fail",
        at=(m["x_mm"], m["y_mm"], (low + high) / 2.0),
        value=float(m["layers"]),
        size=float(m["layers"]),
        limit=0.0,
        unit="count",
        z_mm=(low, high),
        hint=hint,
    )


def _short_finding(s: dict[str, Any], changed: list[str] | None) -> Finding:
    hint = f"{s['what']} missing on an unchanged layer: slice again and compare"
    if changed:
        hint = f"less plastic in {s['what']} than in a: the changed settings (settings_changed) may explain it"
    elif changed is None:
        hint = f"{s['what']} missing on an unchanged layer, or other settings: the files name none"
    return Finding(
        "GCODE_SOLID_FILL_SHORT",
        "warn" if changed else "fail",
        at=(s["x_mm"], s["y_mm"], s["z_mm"]),
        value=s["delta_mm3"],
        size=-s["delta_mm3"],
        unit="mm3",
        z_mm=(s["z_mm"], s["z_mm"]),
        hint=hint,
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

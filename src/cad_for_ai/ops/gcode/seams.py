"""gcode.seams: where the outer-wall loops start, counted per named face of the model (section 8.13)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength, ToolpathIn

__all__ = ["seams"]

_TESTS = "tests/ops/gcode/test_seams.py::"


@op(
    "gcode.seams",
    version="1.0.0",
    returns={
        "seams": Metric("table", "per wall face: ref count (seams within near_mm of its outline)", "table", 0),
        "seams_on_tagged_faces": Metric("count", "seams on the faces of the model's no_seam intents", priority=0),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    findings=("GCODE_SEAM_ON_FACE",),
    keywords=("seam", "z seam", "blob", "zit", "loop start", "no_seam", "visible face"),
    validated_by=(
        _TESTS + "test_seams_counted_on_the_start_face",
        _TESTS + "test_corner_seam_counts_on_both_faces",
        _TESTS + "test_no_seam_intent_warns_and_clean_face_passes",
        _TESTS + "test_top_and_bottom_faces_carry_no_seams",
        _TESTS + "test_unknown_seams_do_not_pass",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box:seam=+x", "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2"},
            expect={"seams[0].count": (10, 0)},
            note="10 layers, each outer wall starting mid-way along side +x",
        )
    ],
)
def seams(ctx: Ctx, toolpath: ToolpathIn, model: MeshIn, near_mm: PosLength = 0.8) -> Result:
    """Where the outer-wall loops start, counted per named face of the model.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from (named faces; no_seam intents mark faces to keep clean).
        near_mm: a seam counts on every wall face whose outline passes within this distance.

    Notes:
        A seam is the start of a continuous path that prints outer wall, mapped to the wall faces of its layer's
        outline. With no_seam intents the check gcode.seams_on_tagged_faces <= 0 warns.
    """
    from cad_for_ai.lib.gcode.register import (
        accuracy_of,
        check_residual,
        load_mesh,
        load_toolpath,
        register,
        warn_registration,
    )
    from cad_for_ai.lib.gcode.seams import seam_check, seam_report

    tp = load_toolpath(ctx, toolpath)
    mesh = load_mesh(ctx, model)
    reg = register(tp, mesh)
    check_residual(reg)
    warn_registration(ctx, reg)
    rep = seam_report(ctx, tp, mesh, reg, float(near_mm))
    data: dict[str, Any] = {
        "seams": {"cols": ["ref", "count"], "rows": rep.rows},
        "seams_on_tagged_faces": rep.on_tagged,
    }
    check = seam_check(rep)
    checks = [check] if check is not None else []
    if not rep.walls:
        summary = "seams unknown: the toolpath has no outer walls (feature comments missing?)"
    else:
        top = ", ".join(f"{r[0]} {r[1]}" for r in rep.rows[:3]) or "none"
        summary = f"{rep.total} seams; most on {top}"
        if rep.no_seam:
            summary += f"; {rep.on_tagged} on no_seam faces" + (" (targets lost)" if rep.lost else "")
        if rep.unmapped:
            summary += f"; {rep.unmapped} farther than {float(near_mm):g} mm from any wall"
    return Result(
        data=data,
        checks=checks,
        findings=rep.findings,
        method="toolpath",
        accuracy={"abs_mm": accuracy_of(reg)},
        summary=summary[:160],
    )

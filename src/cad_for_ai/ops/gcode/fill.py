"""gcode.fill: per-layer extruded volume against the model's sections, with low layers and reasons (8.13)."""

from __future__ import annotations

import contextlib
from collections import Counter
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import AsmIn, MeshIn, Ratio, ToolpathIn

if TYPE_CHECKING:
    from cad_for_ai.lib.gcode.fill import FillLayer

__all__ = ["fill"]

_TESTS = "tests/ops/gcode/test_fill.py::"
_ABS_RATIO = 0.001


@op(
    "gcode.fill",
    version="1.1.0",
    returns={
        "layers_compared": Metric("count", "judged layers (no sparse infill or bridges on the plate)", priority=0),
        "layers_total": Metric("count", "model layers considered, including missing layers"),
        "layers_in_minimum": Metric(
            "count", "compared layers without geometry exceptions used for min_ratio", priority=0
        ),
        "layers_excluded": Metric("count", "layers outside the comparison"),
        "missing_layers": Metric("count", "expected but unprinted layers, counted as zero fill"),
        "layer_reasons": Metric("table", "one count per exclusion or geometry exception: group reason layers", "table"),
        "min_ratio": Metric("ratio", "lowest extruded / section volume of judged layers without a reason", priority=0),
        "low_layers": Metric(
            "table", "judged layers under min_ratio: z_mm extruded_mm3 expected_mm3 ratio reason", "table", 0
        ),
    },
    accepts=("toolpath", "mesh", "brep", "asm"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    findings=("GCODE_LOW_FILL", "GCODE_HIGH_FILL"),
    keywords=(
        "fill",
        "under-extrusion",
        "missing infill",
        "missing material",
        "dropped lines",
        "extruded volume",
        "per layer",
    ),
    validated_by=(
        _TESTS + "test_solid_box_ratio_is_the_stadium_edge_loss",
        _TESTS + "test_dropped_lines_fail_and_repaired_passes",
        _TESTS + "test_first_layer_and_sparse_layers",
        _TESTS + "test_narrow_and_shell_reasons",
        _TESTS + "test_missing_layers_are_judged_empty",
        _TESTS + "test_wrong_model_raises_and_over_extrusion_warns",
        _TESTS + "test_summary_says_what_was_judged",
        _TESTS + "test_reason_counts_do_not_double_count_bridge_and_sparse_layers",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box", "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2"},
            expect={"layers_compared": (10, 0), "layers_in_minimum": (9, 0), "layers_excluded": (0, 0)},
            note="A solid 20 x 20 x 2 mm box. All ten layers are compared and nine contribute to the minimum.",
        )
    ],
)
def fill(ctx: Ctx, toolpath: ToolpathIn, model: MeshIn | AsmIn, min_ratio: Ratio = 0.95) -> Result:
    """Per-layer extruded volume against the model's sections; low layers with reasons.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the original solid or saved print.plate.
        min_ratio: least extruded / (section area x layer height) of a judged layer.

    Notes:
        Registers first. Judged: layers without sparse infill or bridges, and layers never printed (ratio 0).
        Reasons: first_layer, shell, narrow (under two line widths), face (the model has one in the middle of the
        layer). files.per_layer: every layer, with exclusion reasons. Verdict incomplete when no layer contributes to
        the minimum. Missing layers count as zero fill.
    """
    from cad_for_ai.lib.gcode.fill import features_known, fill_findings, fill_layers
    from cad_for_ai.lib.gcode.register import check_residual, load_mesh, load_toolpath, register, warn_registration

    tp = load_toolpath(ctx, toolpath)
    source = ctx.load(model)
    if source.kind == "asm":
        from cad_for_ai.kernel.plate import inspect_plate

        mesh = inspect_plate(source).combined()
    else:
        mesh = load_mesh(ctx, source)
    reg = register(tp, mesh)
    check_residual(reg)
    warn_registration(ctx, reg)
    known = features_known(tp)
    if not known:
        ctx.warn("W_GCODE_NO_FEATURES", "the toolpath names no features: printed layers are not judged")
    layers = fill_layers(tp, mesh, xy=reg.transform)
    limit = float(min_ratio)
    judged = [fl for fl in layers if fl.judged]
    plain = [fl for fl in judged if not fl.reason and fl.ratio is not None]
    low = [fl for fl in judged if fl.ratio is not None and fl.ratio < limit]
    missing = [fl for fl in layers if fl.layer < 0]
    worst = min((fl.ratio for fl in plain if fl.ratio is not None), default=None)
    rows = [[fl.z_mm, fl.extruded_mm3, fl.expected_mm3, fl.ratio, fl.reason] for fl in low]
    reasons = Counter(("exception" if fl.judged else "excluded", fl.reason) for fl in layers if fl.reason)
    data: dict[str, Any] = {
        "layers_compared": len(judged),
        "layers_total": len(layers),
        "layers_in_minimum": len(plain),
        "layers_excluded": len(layers) - len(judged),
        "missing_layers": len(missing),
        "layer_reasons": {
            "cols": ["group", "reason", "layers"],
            "rows": [[group, reason, count] for (group, reason), count in sorted(reasons.items())],
        },
        "min_ratio": worst,
        "low_layers": {"cols": ["z_mm", "extruded_mm3", "expected_mm3", "ratio", "reason"], "rows": rows},
    }
    checks = []
    if worst is not None:
        checks.append(Check("gcode.min_ratio", worst, limit, ">=", unit="ratio", why="judged layers"))
    findings = fill_findings(low, plain, limit, _ABS_RATIO, reg.transform)
    files: dict[str, str] = {}
    with contextlib.suppress(NotImplementedError):
        lines = ["layer,z_mm,z_model_mm,height_mm,extruded_mm3,expected_mm3,ratio,judged,reason"]
        for fl in layers:
            ratio = "" if fl.ratio is None else f"{fl.ratio:.6f}"
            lines.append(
                f"{fl.layer},{fl.z_mm:.4f},{fl.z_model_mm:.4f},{fl.height_mm:.4f},{fl.extruded_mm3:.6f},"
                f"{fl.expected_mm3:.6f},{ratio},{int(fl.judged)},{fl.reason}"
            )
        files["per_layer"] = ctx.artifact("per_layer", ("\n".join(lines) + "\n").encode("ascii"), ext="csv")
    return Result(
        data=data,
        checks=checks,
        verdict="incomplete" if worst is None else None,
        findings=findings,
        files=files,
        method="toolpath",
        accuracy={"rel": 1e-4, "abs_ratio": _ABS_RATIO},
        summary=_summary(layers, judged, plain, low, missing, worst, limit, known),
    )


def _summary(
    layers: list[FillLayer],
    judged: list[FillLayer],
    plain: list[FillLayer],
    low: list[FillLayer],
    missing: list[FillLayer],
    worst: float | None,
    limit: float,
    known: bool,
) -> str:
    if worst is not None:
        head = f"min ratio {worst:.3f} over {len(plain)} layers without exceptions ({len(judged)} compared, {len(layers)} total)"
    elif not known:
        head = f"nothing judged: the toolpath names no features ({len(layers)} layers)"
    elif not judged and any(fl.reason == "no_model_section" for fl in layers):
        head = f"nothing judged: no comparable solid sections ({len(layers)} layers)"
    elif not judged:
        head = f"nothing judged: every layer prints sparse infill or bridges ({len(layers)} layers)"
    else:
        reasons = sorted({fl.reason for fl in judged if fl.reason})
        head = f"min ratio not checked: only {'/'.join(reasons)} layers judged"
    unexplained = sum(1 for fl in low if not fl.reason)
    tail = f"; {len(low)} under {limit:g}" + (f" ({unexplained} without a reason)" if unexplained else "")
    if missing:
        tail += f"; {len(missing)} layer{'' if len(missing) == 1 else 's'} not printed"
    return head + tail

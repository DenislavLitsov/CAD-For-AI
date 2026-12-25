"""gcode.twin: the as-printed twin in one call: registration, per-layer fill, zone coverage, bead gaps between
parts and seams on no_seam faces (section 8.13)."""

from __future__ import annotations

import math
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, ToolpathIn

__all__ = ["twin"]

_TESTS = "tests/ops/gcode/test_twin.py::"
_MIN_RATIO = 0.95
_MIN_GAP_MM = 0.25
_NEAR_MM = 0.8
_FILL_TOL = 0.001  # gcode.fill's accuracy (volumes exact to the file's digits)
_GAP_TOL_MM = 0.001  # gcode.gaps' accuracy


@op(
    "gcode.twin",
    version="1.0.1",
    returns={
        "registration_mm": Metric("mm", "print's offset from its placement (null: none recorded)", priority=0),
        "wall_residual_mm": Metric("mm", "RMS of the outer walls from the model outline inset by w/2", priority=0),
        "extruded_vs_model_min_ratio": Metric("ratio", "gcode.fill min_ratio (judged layers, no reason)", priority=0),
        "zones": Metric("table", "per zone: zone fill_min_ratio along_min_ratio bare_spot_max_mm layers", "table", 0),
        "min_bead_gap_mm": Metric(
            "mm",
            "smallest bead gap between parts, 0 where one is printed on the other (null: none near, or they touch in the "
            "model)",
            priority=0,
        ),
        "seams_on_tagged_faces": Metric("count", "seams on the faces of no_seam intents"),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY"),
    findings=(
        "GCODE_LOW_FILL",
        "GCODE_HIGH_FILL",
        "GCODE_ZONE_FILL",
        "GCODE_ZONE_ACROSS",
        "GCODE_BARE_SPOT",
        "GCODE_FUSED",
        "GCODE_GAP_NARROW",
        "GCODE_BODIES_TOUCH",
        "GCODE_SEAM_ON_FACE",
    ),
    keywords=("as printed", "digital twin", "printed part", "check the slice", "solid zone", "joint gap"),
    validated_by=(
        _TESTS + "test_twin_of_a_clean_box",
        _TESTS + "test_no_solid_layers_is_incomplete",
        _TESTS + "test_twin_with_zone_intent_gap_and_no_seam",
        "tests/ops/gcode/test_gaps.py::test_parts_printed_on_each_other_are_fused",
        _TESTS + "test_twin_raises_on_a_wrong_model",
        _TESTS + "test_twin_without_placement_or_intents",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_joint:gap_mm=0.5", "model": "fixture:two_boxes:gap_mm=0.5"},
            expect={"min_bead_gap_mm": (0.5, 1e-4), "registration_mm": (0.0, 1e-6)},
            note="two cubes 0.5 mm apart printed where they were placed: beads 0.5 mm apart, no offset",
        )
    ],
)
def twin(
    ctx: Ctx,
    toolpath: ToolpathIn,
    model: MeshIn,
    zones: Literal["intents"] | list[str] = "intents",
) -> Result:
    """The as-printed twin: registration, per-layer fill, zone coverage, bead gaps and seams.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from (intents name zones and no-seam faces).
        zones: intents (the model's solid_zone intents; none: no zones), or zone specs as in gcode.coverage.

    Notes:
        One registration (E_TWIN_REGISTRATION over 0.05 mm), then gcode.fill (min ratio 0.95), gcode.coverage
        per zone, gcode.gaps (0.25 mm) and gcode.seams (0.8 mm) on it; their checks and findings together.
    """
    from cad_for_ai.lib.gcode.beads import beads_of
    from cad_for_ai.lib.gcode.coverage import cover_zone, resolve_zones, zone_checks, zone_tol
    from cad_for_ai.lib.gcode.fill import features_known, fill_findings, fill_layers
    from cad_for_ai.lib.gcode.gaps import gap_findings, pair_gaps
    from cad_for_ai.lib.gcode.register import (
        RESIDUAL_LIMIT_MM,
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
    if zones == "intents" and not any(i.kind == "solid_zone" for i in getattr(mesh, "intents", ())):
        found_zones = []
        ctx.warn("W_NO_INTENTS", "the model has no solid_zone intents: no zones measured (pass zones= to name some)")
    else:
        found_zones = resolve_zones(ctx, mesh, zones)
    ctx.progress(0.05, "registration")
    reg = register(tp, mesh)
    check_residual(reg)
    warn_registration(ctx, reg)
    checks: list[Check] = []
    findings: list[Finding] = []
    if reg.residual_mm is not None:
        checks.append(Check("gcode.wall_residual_mm", reg.residual_mm, RESIDUAL_LIMIT_MM, "<=", unit="mm", tol=0.0))
    ctx.progress(0.2, "fill")
    if not features_known(tp):
        ctx.warn("W_GCODE_NO_FEATURES", "the toolpath names no features: printed layers are not judged")
    layers = fill_layers(tp, mesh, xy=reg.transform)
    judged = [fl for fl in layers if fl.judged]
    plain = [fl for fl in judged if not fl.reason and fl.ratio is not None]
    low = [fl for fl in judged if fl.ratio is not None and fl.ratio < _MIN_RATIO]
    min_ratio = min((fl.ratio for fl in plain if fl.ratio is not None), default=None)
    if min_ratio is not None:
        checks.append(
            Check(
                "gcode.extruded_vs_model_min_ratio",
                min_ratio,
                _MIN_RATIO,
                ">=",
                unit="ratio",
                tol=_FILL_TOL,
                why="judged layers",
            )
        )
    findings += fill_findings(low, plain, _MIN_RATIO, _FILL_TOL, reg.transform)
    beads = reg.beads(beads_of(tp))
    ctx.progress(0.4, "zones")
    results = [(z, cover_zone(z, beads, mesh, 30.0)) for z in found_zones]
    zone_data, zone_c, zone_f = zone_checks(results)
    checks += zone_c
    findings += zone_f
    ctx.progress(0.7, "gaps")
    pairs, _names = pair_gaps(beads, mesh)
    gap_data, gap_c, gap_f = gap_findings(pairs, _MIN_GAP_MM, _GAP_TOL_MM)
    checks += gap_c
    findings += gap_f
    ctx.progress(0.85, "seams")
    rep = seam_report(ctx, tp, mesh, reg, _NEAR_MM)
    check = seam_check(rep)
    if check is not None:
        checks.append(check)
    findings += rep.findings
    data: dict[str, Any] = {
        "registration_mm": math.hypot(*reg.offset_mm) if reg.placed else None,
        "wall_residual_mm": reg.residual_mm,
        "extruded_vs_model_min_ratio": min_ratio,
        "zones": zone_data["zones"],
        "min_bead_gap_mm": gap_data["min_bead_gap_mm"],
        "seams_on_tagged_faces": rep.on_tagged,
    }
    missing = sum(1 for fl in layers if fl.layer < 0)
    parts = ["unplaced" if data["registration_mm"] is None else f"offset {data['registration_mm']:.3f} mm"]
    parts.append("walls unchecked" if reg.residual_mm is None else f"walls {reg.residual_mm:.3f} mm")
    parts.append("fill n/a" if min_ratio is None else f"fill {min_ratio:.3f}")
    if missing:
        parts[-1] += f" ({missing} layers not printed)"
    zone_fill = zone_data["fill_min_ratio"]
    parts.append("no zones" if not results else ("zones n/a" if zone_fill is None else f"zones {zone_fill:.3f}"))
    if gap_data["min_bead_gap_mm"] is not None:
        fused = " (fused)" if gap_data["fused_pairs"] else ""
        parts.append(f"gap {gap_data['min_bead_gap_mm']:.3f} mm{fused}")
    if gap_data["touching_pairs"]:
        parts.append(f"{gap_data['touching_pairs']} pair(s) touch in the model")
    parts.append(f"{rep.on_tagged} seams on no_seam faces" if rep.no_seam else "no no_seam faces")
    tol = max([_FILL_TOL] + [zone_tol(r) for _, r in results])
    return Result(
        data=data,
        checks=checks,
        verdict="incomplete" if min_ratio is None else None,
        findings=findings,
        method="toolpath",
        accuracy={"abs_mm": accuracy_of(reg), "abs_ratio": tol},
        summary=", ".join(parts),
    )

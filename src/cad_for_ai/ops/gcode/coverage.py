"""gcode.coverage: per-zone fill, line direction along the load and bare spots of the printed beads (8.13)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, MeshIn, PosLength, Range, ToolpathIn, Unit

__all__ = ["coverage"]

_TESTS = "tests/ops/gcode/test_coverage.py::"
AlongAngle = Annotated[float, Unit("deg"), Range(gt=0, le=90)]


@op(
    "gcode.coverage",
    version="1.0.0",
    returns={
        "fill_min_ratio": Metric(
            "ratio", "least bead-covered share of a zone section (zone nearest its limit)", priority=0
        ),
        "along_min_ratio": Metric("ratio", "least share of bead length within along_deg of the load", priority=0),
        "zones": Metric("table", "per zone: zone fill_min_ratio along_min_ratio bare_spot_max_mm layers", "table", 0),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_PARAM_RANGE", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_KERNEL_MISMATCH"),
    findings=("GCODE_ZONE_FILL", "GCODE_ZONE_ACROSS", "GCODE_BARE_SPOT"),
    keywords=("solid zone", "infill", "hollow neck", "line direction", "load path", "printed solid", "coverage"),
    validated_by=(
        _TESTS + "test_two_wall_hollow_neck_matches_filled_area",
        _TESTS + "test_solid_zone_reach_is_preserved_in_intent_checks",
        _TESTS + "test_solid_neck_fills_and_passes",
        _TESTS + "test_lines_across_the_load_fail_along",
        _TESTS + "test_intents_and_face_zones",
        _TESTS + "test_missing_line_leaves_a_bare_spot",
        _TESTS + "test_truncated_print_fills_zero",
        _TESTS + "test_near_result_warns",
    ),
    examples=[
        Example(
            {
                "toolpath": "fixture:gcode_neck",
                "model": "fixture:cylinder:r_mm=2.8,h_mm=10,segments=64",
                "zones": ["bodies()"],
            },
            expect={"fill_min_ratio": (0.519, 0.01)},
            note="the two-wall hollow neck: 1 - ((a - w - s) / a)^2 = 0.519 of the 64-gon section is plastic",
        )
    ],
)
def coverage(
    ctx: Ctx,
    toolpath: ToolpathIn,
    model: MeshIn,
    zones: Literal["intents"] | list[str] = "intents",
    load_dir: Dir3 | None = None,
    along_deg: AlongAngle = 30,
    reach_mm: PosLength | None = None,
) -> Result:
    """Per-zone fill, line direction along the load and bare spots of the printed beads.

    Args:
        toolpath: the printed toolpath (or a .gcode path).
        model: the model sliced (solid_zone intents name zones).
        zones: intents, or zone models or selectors (bodies, faces + 4 mm).
        load_dir: load direction for every zone (default: the intent's).
        along_deg: a bead within this angle of the projected load runs along it.
        reach_mm: distance from selected faces, default from the intent or 4 mm.

    Notes:
        Limits from the intents (fill 0.9, along 0.7); unprinted layers fill 0.
    """
    from cad_for_ai.lib.gcode.beads import beads_of
    from cad_for_ai.lib.gcode.coverage import PITCH_MM, cover_zone, resolve_zones, zone_checks, zone_tol
    from cad_for_ai.lib.gcode.register import check_residual, load_mesh, load_toolpath, register, warn_registration

    tp = load_toolpath(ctx, toolpath)
    mesh = load_mesh(ctx, model)
    found = resolve_zones(ctx, mesh, zones, load_dir, reach_mm)
    reg = register(tp, mesh)
    check_residual(reg)
    warn_registration(ctx, reg)
    beads = reg.beads(beads_of(tp))
    results = []
    for i, zone in enumerate(found):
        ctx.progress(0.1 + 0.8 * i / max(len(found), 1), f"zone {zone.name}")
        results.append((zone, cover_zone(zone, beads, mesh, float(along_deg))))
    data, checks, findings = zone_checks(results)
    worst_bare = max((r.bare_spot_max_mm for _, r in results), default=0.0)
    missing = max((r.missing for _, r in results), default=0)
    summary = f"fill {_fmt(data['fill_min_ratio'])}, along {_fmt(data['along_min_ratio'])}, bare {worst_bare:.2f} mm"
    if len(results) > 1:
        summary += f"; {len(results)} zones: " + ", ".join(f"{z.name} {_fmt(r.fill_min_ratio)}" for z, r in results[:3])
    if missing:
        summary += f"; {missing} layers not printed"
    pitch = max((r.pitch_mm for _, r in results), default=PITCH_MM)
    tol = max((zone_tol(r) for _, r in results), default=0.01)
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="toolpath",
        accuracy={"abs_ratio": tol, "abs_mm": 2.0 * pitch},
        summary=summary[:160],
    )


def _fmt(v: Any) -> str:
    return "n/a" if v is None else f"{float(v):.3f}"

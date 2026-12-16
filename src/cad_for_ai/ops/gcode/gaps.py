"""gcode.gaps: bead gaps between the model's parts per layer, at the widths the extruded volume gives (8.13)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, NonNegLength, ToolpathIn
from cad_for_ai.lib.gcode.gaps import gap_findings, pair_gaps

__all__ = ["gap_findings", "gaps"]

_TESTS = "tests/ops/gcode/test_gaps.py::"
_ABS_MM = 0.001  # bead gaps: exact segment distances, widths from volumes written to 7 decimals


@op(
    "gcode.gaps",
    version="1.0.0",
    returns={
        "min_bead_gap_mm": Metric("mm", "smallest edge-to-edge gap between beads of two parts", priority=0),
        "at_layer": Metric("count", "layer (0-based) of that gap"),
        "pairs": Metric("table", "per pair of bodies: a b min_gap_mm layer", "table"),
        "fused_pairs": Metric("count", "pairs of bodies whose beads touch or overlap", priority=0),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    findings=("GCODE_FUSED", "GCODE_GAP_NARROW"),
    keywords=("print in place", "joint gap", "fused", "clearance", "bead widening", "beads touch", "gap"),
    validated_by=(
        _TESTS + "test_gap_is_exact_from_volume_widths",
        _TESTS + "test_widened_beads_fuse_and_nominal_pass",
        _TESTS + "test_one_body_has_no_pairs",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_joint:gap_mm=0.5", "model": "fixture:two_boxes:gap_mm=0.5"},
            expect={"min_bead_gap_mm": (0.5, 1e-4), "fused_pairs": (0, 0)},
            note="two cubes 0.5 mm apart, outer walls w/2 inside each: the beads are 0.5 mm apart edge to edge",
        )
    ],
)
def gaps(ctx: Ctx, toolpath: ToolpathIn, model: MeshIn, min_gap_mm: NonNegLength = 0.25) -> Result:
    """Bead gaps between the model's parts per layer, at widths from the extruded volume.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from, with two or more bodies (print-in-place parts).
        min_gap_mm: least gap between the beads of two parts.

    Notes:
        Beads belong to the body whose section is nearest; gap = segment distance - (w_a + w_b)/2 with w from
        the extruded volume (a slicer's ;WIDTH can claim a gap the plastic closes). gap <= 0: fused.
    """
    from cad_for_ai.lib.gcode.beads import beads_of
    from cad_for_ai.lib.gcode.register import check_residual, load_mesh, load_toolpath, register, warn_registration

    tp = load_toolpath(ctx, toolpath)
    mesh = load_mesh(ctx, model)
    reg = register(tp, mesh)
    check_residual(reg)
    warn_registration(ctx, reg)
    found, names = pair_gaps(reg.beads(beads_of(tp)), mesh)
    data, checks, findings = gap_findings(found, float(min_gap_mm), _ABS_MM)
    if len(names) < 2:
        summary = "one body: no gaps between parts"
    elif not found:
        summary = f"{len(names)} bodies, no beads of two parts within reach of each other"
    else:
        w = min(found, key=lambda g: g.min_gap_mm)
        summary = (
            f"min bead gap {w.min_gap_mm:.3f} mm between {w.a} and {w.b} at layer {w.layer}; "
            f"{data['fused_pairs']} fused pair(s) of {len(found)}"
        )
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="toolpath",
        accuracy={"abs_mm": _ABS_MM},
        summary=summary[:160],
    )

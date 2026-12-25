"""gcode.gaps: bead gaps between the model's parts in a layer and from layer to layer, at the widths the extruded volume
gives (8.13)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, NonNegLength, ToolpathIn
from cad_for_ai.lib.gcode.gaps import PairGap, gap_findings, pair_gaps

__all__ = ["gap_findings", "gaps"]

_TESTS = "tests/ops/gcode/test_gaps.py::"
_ABS_MM = 0.001  # bead gaps: exact segment distances, widths from volumes written to 7 decimals


@op(
    "gcode.gaps",
    version="1.0.0",
    returns={
        "min_bead_gap_mm": Metric(
            "mm",
            "smallest edge-to-edge gap between beads of two parts, 0 where one is printed on the other",
            priority=0,
        ),
        "at_layer": Metric("count", "layer (0-based) of that gap"),
        "pairs": Metric(
            "table",
            "per pair: a b min_gap_mm layer empty_layers (in height, where one lies above the other); null: they touch in "
            "the model",
            "table",
        ),
        "fused_pairs": Metric(
            "count",
            "pairs whose beads touch, overlap or lie on each other; without the touching_pairs",
            priority=0,
        ),
        "touching_pairs": Metric(
            "count", "pairs of bodies that touch or overlap in the model itself: they print as one part", priority=0
        ),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    findings=("GCODE_FUSED", "GCODE_GAP_NARROW", "GCODE_BODIES_TOUCH"),
    keywords=(
        "print in place",
        "joint gap",
        "fused",
        "clearance",
        "bead widening",
        "beads touch",
        "gap",
        "empty layers",
        "vertical gap",
    ),
    validated_by=(
        _TESTS + "test_gap_is_exact_from_volume_widths",
        _TESTS + "test_widened_beads_fuse_and_nominal_pass",
        _TESTS + "test_one_body_has_no_pairs",
        _TESTS + "test_parts_printed_on_each_other_are_fused",
        _TESTS + "test_empty_layers_between_stacked_parts",
        _TESTS + "test_bodies_that_touch_in_the_model_are_one_part",
        _TESTS + "test_a_pin_that_touches_its_ring",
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
    """Bead gaps between the model's parts, in a layer and from layer to layer.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from, with two or more bodies (print-in-place parts).
        min_gap_mm: least gap between the beads of two parts in a layer.

    Notes:
        Beads belong to the body whose section is nearest; gap = segment distance - (w_a + w_b)/2 with w from
        the extruded volume (a slicer's ;WIDTH can claim a gap the plastic closes). gap <= 0: fused. Parts
        above each other need an empty layer: a gap in height under one layer can vanish in the slice.
        Bodies that touch in the model itself are one part, with a warning. Parts that should move need both
        fused_pairs and touching_pairs at 0.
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
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="toolpath",
        accuracy={"abs_mm": _ABS_MM},
        summary=_summary(len(names), found, data["fused_pairs"]),
    )


def _summary(bodies: int, found: list[PairGap], fused: int) -> str:
    if bodies < 2:
        return "one body: no gaps between parts"
    if not found:
        return f"{bodies} bodies, no beads of two parts within reach of each other"
    joined = [g for g in found if g.one_part]
    if joined:
        found = [g for g in found if not g.one_part]
        head = _summary(bodies, found, fused) + "; " if found else ""
        more = f" and {len(joined) - 1} more pair(s)" if len(joined) > 1 else ""
        return f"{head}{joined[0].a} and {joined[0].b}{more} touch in the model: one part"
    stacked = [g for g in found if g.empty_layers is not None]
    height = min(stacked, key=lambda g: g.empty_layers or 0, default=None)
    if height is None or height.contact_mm2 > 0:
        layers = ""
    else:
        n = height.empty_layers
        layers = f"{n} empty layer{'' if n == 1 else 's'} between {height.a} and {height.b} in height"
    side = [g for g in found if g.min_gap_mm is not None]
    if not side:
        return f"{layers}, no beads side by side within reach; 0 fused pair(s) of {len(found)}"
    w = min(side, key=lambda g: g.min_gap_mm or 0.0)
    if w.contact_mm2 > 0 and w.min_gap_mm == 0.0:
        head = f"{w.a} and {w.b} lie on each other at layer {w.layer}: no empty layer over {w.contact_mm2:.3g} mm2"
    else:
        head = f"min bead gap {w.min_gap_mm:.3f} mm between {w.a} and {w.b} at layer {w.layer}"
    return f"{head}; {fused} fused pair(s) of {len(found)}" + (f"; {layers}" if layers else "")

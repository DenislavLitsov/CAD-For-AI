"""gcode.register: where a toolpath lies on its model (plate transform, FFT cross-correlation, ICP; section 8.13)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import MeshIn, ToolpathIn

__all__ = ["register_op"]

_TESTS = "tests/ops/gcode/test_register.py::"


@op(
    "gcode.register",
    version="1.0.0",
    returns={
        "offset_mm": Metric("mm", "shift of the printed model centre against the reference (x, y)", "vec2", 0),
        "rotation_deg": Metric("deg", "turn of the print about the model centre (0: not observable)", priority=0),
        "residual_mm": Metric("mm", "RMS of the outer walls from the outline inset by w/2 (nearest 95 %)", priority=0),
        "transform": Metric("factor", "4x4 toolpath (plate) -> model frame transform", "list"),
        "reference": Metric("str", "what offset_mm is measured against: plate_transform or model_frame"),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_TWIN_REGISTRATION", "E_PARAM_RANGE"),
    keywords=("registration", "plate offset", "alignment", "placement", "icp", "cross-correlation", "twin"),
    validated_by=(
        _TESTS + "test_minus_two_mm_x_shift_within_002",
        _TESTS + "test_turned_print_is_recovered",
        _TESTS + "test_model_given_in_plate_frame",
        _TESTS + "test_wrong_model_fails_the_residual_check",
        _TESTS + "test_tilted_placement_is_refused",
        _TESTS + "test_round_outline_turn_is_not_observable",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box:shift_x_mm=-2", "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2"},
            expect={"offset_mm[0]": (-2.0, 0.02), "rotation_deg": (0.0, 0.01)},
            note="a box printed 2 mm left of its recorded placement (a hidden plate offset)",
        )
    ],
)
def register_op(ctx: Ctx, toolpath: ToolpathIn, model: MeshIn) -> Result:
    """Register a toolpath on its model: plate offset, turn and wall residual.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from (its own frame, or as placed on the plate).

    Notes:
        Plate transform (or identity, or boxes), FFT on the first layer, ICP of the outer walls onto the
        outline inset by w/2. Offsets: the print against its placement (hidden plate offsets show); round
        outlines: turn unknown (abs_deg 180). Twin ops raise over 0.05 mm.
    """
    from cad_for_ai.lib.gcode.register import (
        RESIDUAL_LIMIT_MM,
        accuracy_of,
        load_mesh,
        load_toolpath,
        register,
        summary_of,
        warn_registration,
    )

    tp = load_toolpath(ctx, toolpath)
    mesh = load_mesh(ctx, model)
    reg = register(tp, mesh)
    warn_registration(ctx, reg)
    data: dict[str, Any] = {
        "offset_mm": [reg.offset_mm[0], reg.offset_mm[1]],
        "rotation_deg": reg.rotation_deg,
        "residual_mm": reg.residual_mm,
        "transform": reg.transform.tolist(),
        "reference": reg.reference,
    }
    checks = []
    if reg.residual_mm is not None:
        checks.append(
            Check(
                "gcode.residual_mm",
                reg.residual_mm,
                RESIDUAL_LIMIT_MM,
                "<=",
                unit="mm",
                tol=0.0,
                why="outer walls must lie w/2 inside the model outline",
            )
        )
    turn_acc = round(reg.turn_accuracy_deg, 4) if reg.turn_observable else 180.0
    return Result(
        data=data,
        checks=checks,
        method="toolpath",
        accuracy={"abs_mm": accuracy_of(reg), "abs_deg": turn_acc},
        summary=summary_of(reg)[:160],
    )

"""Printer-specific joint allowances, including print-in-place settings."""

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ProfileRef


@op(
    "fit.print_clearance",
    version="1.0.0",
    returns={
        "clearance_mm": Metric("mm", "signed gap from the profile, negative for interference", priority=0),
        "source": Metric("str", "printer profile and exact setting"),
    },
    stability="stable",
    cost="instant",
    keywords=("print in place", "clearance fit", "FDM gap", "slip", "interference", "allowance"),
    errors=("E_PROFILE_INVALID",),
    validated_by=("tests/ops/fit/test_print_clearance.py::test_joints",),
    examples=[Example({"joint": "pip_radial"}, expect={"clearance_mm": (0.35, 1e-10)})],
)
def print_clearance(
    ctx: Ctx,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    joint: Literal["sliding", "running", "press", "snap", "pip_radial", "pip_face", "pip_bridge"] = "sliding",
) -> Result:
    """Read the printer's signed clearance for a joint. Calibrate with print.fit_gauge.

    Args:
        printer: printer profile with fit settings.
        joint: pip means print in place. pip_radial is the gap on one side.
    """
    profile = ctx.profile(printer)
    if profile.kind != "printer":
        raise CadError("E_PROFILE_INVALID", f"{printer} is not a printer", "pass a printer profile", param="printer")
    key = f"fit.{joint}_mm"
    value = float(profile[key])
    return Result(
        data={"clearance_mm": value, "source": f"{printer} {key}"},
        method="analytic",
        accuracy={"rel": 0.0},
        summary=f"{joint} clearance {value:g} mm from {printer}"[:160],
    )

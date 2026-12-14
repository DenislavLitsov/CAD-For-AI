"""ISO tolerance zones for a mating pair."""

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.lib.fits.iso286 import band, limits


@op(
    "fit.iso286",
    version="1.0.0",
    returns={
        "hole_min_mm": Metric("mm", "smallest permitted hole"),
        "hole_max_mm": Metric("mm", "largest permitted hole"),
        "shaft_min_mm": Metric("mm", "smallest permitted shaft"),
        "shaft_max_mm": Metric("mm", "largest permitted shaft"),
        "clearance_min_mm": Metric("mm", "smallest hole minus largest shaft", priority=0),
        "clearance_max_mm": Metric("mm", "largest hole minus smallest shaft", priority=0),
        "kind": Metric("enum", "clearance, transition or interference", priority=0),
        "hole_dev_um": Metric("um", "hole deviations [lower, upper]", "vec2"),
        "shaft_dev_um": Metric("um", "shaft deviations [lower, upper]", "vec2"),
    },
    cost="instant",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_SCHEMA_INVALID"),
    keywords=("limits and fits", "H7/g6", "diametral clearance", "press fit", "ISO tolerance class", "interference"),
    validated_by=("tests/ops/fit/test_iso286.py::test_limits", "tests/ops/fit/test_iso286.py::test_delta"),
    examples=[
        Example({"nominal_mm": 25}, expect={"clearance_min_mm": (0.007, 1e-12), "clearance_max_mm": (0.041, 1e-12)})
    ],
)
def iso286(ctx: Ctx, nominal_mm: PosLength, hole: str = "H7", shaft: str = "g6") -> Result:
    """Compute ISO 286 size limits and clearance. Negative clearance means interference.

    Args:
        nominal_mm: basic size up to 500 mm.
        hole: uppercase zone and grade, e.g. H7.
        shaft: lowercase zone and grade, e.g. g6.
    """
    data = limits(band(ctx, nominal_mm), nominal_mm, hole, shaft)
    return Result(
        data=data,
        method="analytic",
        accuracy={"rel": 0.0},
        summary=f"{nominal_mm:g} {hole.strip()}/{shaft.strip()} {data['kind']}, gap {data['clearance_min_mm']:g} to {data['clearance_max_mm']:g} mm",
    )
